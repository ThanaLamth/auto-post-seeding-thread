import json
import random
import secrets
from datetime import datetime, timedelta, timezone

from kimq import brain as brand
from kimq import catalog, producer, qc, writer
from kimq.config import ROOT
from kimq.db import now
from kimq.guards import VN, can_post, record_error, record_success
from kimq.notify import logger, notify
from kimq.threads_web import AccountBlocked
from kimq.utm import build_link

MEDIA_DIR = ROOT / "media"


def new_post_key() -> str:
    return datetime.now(VN).strftime("p%Y%m%d-") + secrets.token_hex(2)


def recent_categories(conn, limit: int = 3) -> list[str]:
    rows = conn.execute("""SELECT t.category FROM posts p JOIN templates t ON t.url = p.template_url
                           WHERE p.status IN ('posted','unconfirmed') ORDER BY p.id DESC LIMIT ?""", (limit,))
    return [r["category"] for r in rows if r["category"]]


def choose_hook(conn, rng=random) -> dict:
    from kimq import bandit

    return bandit.choose(conn, rng)


def research_inspiration(conn) -> str:
    from kimq.researcher import inspiration

    try:
        return inspiration(conn)
    except Exception:
        return ""


def headline_of(text: str, limit: int = 90) -> str:
    first = qc.EMOJI_RE.sub("", text.strip().split("\n")[0]).strip()
    return first if len(first) <= limit else first[: limit - 1].rsplit(" ", 1)[0] + "…"


def log_qc(conn, post_key, attempt, variant, step, passed, score=None, reasons=None):
    conn.execute("""INSERT INTO qc_results(post_key, attempt, variant, step, passed, score, reasons, created_at)
                    VALUES(?,?,?,?,?,?,?,?)""",
                 (post_key, attempt, variant, step, int(passed), score,
                  json.dumps(reasons or [], ensure_ascii=False), now()))
    conn.commit()


def create_draft(conn, template: dict, hook_type: str, handle: str, post_key: str, rules: dict, client=None,
                 hook_desc: str | None = None):
    brain_text = brand.load_brain()
    link = build_link(template["url"], handle, post_key)
    feedback = ""
    for attempt in range(rules["max_rewrites"] + 1):
        raw, writer_model = writer.write_variants(brain_text, template, hook_type, feedback, client=client,
                                                          hook_desc=hook_desc)
        variants = [writer.fill_link(v, link) for v in raw]
        survivors, problems = [], []
        for index, variant in enumerate(variants):
            reasons = qc.hard_check(variant["text"], variant["first_reply"], rules, post_key)
            reasons += qc.dup_check(conn, variant["text"], rules)
            log_qc(conn, post_key, attempt, index, "hard", not reasons, reasons=reasons)
            if reasons:
                problems.extend(reasons)
            else:
                survivors.append((index, variant))
        if survivors:
            results, qc_model = qc.llm_check(brain_text, template, [v for _, v in survivors], client=client)
            best = None
            for result in results:
                position = int(result.get("variant", -1))
                if not 0 <= position < len(survivors):
                    continue
                index, variant = survivors[position]
                score = float(result.get("score", 0))
                passed = bool(result.get("claims_ok")) and score >= rules["qc_min_score"]
                reasons = list(result.get("unsupported_claims", [])) + list(result.get("reasons", []))
                log_qc(conn, post_key, attempt, index, f"llm:{qc_model}", passed, score, reasons)
                if passed and (best is None or score > best[0]):
                    best = (score, variant)
                elif not passed:
                    problems.extend(reasons)
            if best:
                return {**best[1], "score": best[0], "writer_model": writer_model, "qc_model": qc_model}
        feedback = "\n".join(f"- {p}" for p in dict.fromkeys(problems))[:1500]
    return None


def schedule_seeding(conn, post_id: int, posted_at: datetime, rules: dict, rng=random) -> list[dict]:
    seeding = rules.get("seeding", {})
    if rng.random() < seeding.get("holdout", 0.2):
        conn.execute("UPDATE posts SET s2_holdout=1 WHERE id=?", (post_id,))
        conn.commit()
        return []
    from kimq.seeder import eligible_seeders

    seeders = eligible_seeders(conn, rules)
    rng.shuffle(seeders)
    count = min(len(seeders), rng.randint(seeding.get("min_seeders", 1), seeding.get("max_seeders", 3)))
    chosen = seeders[:count]
    low, high = seeding.get("delay_minutes", [10, 90])
    gap = seeding.get("min_gap_minutes", 10)
    times = []
    for _ in chosen:
        for _ in range(50):
            minute = rng.uniform(low, high)
            if all(abs(minute - t) >= gap for t in times):
                times.append(minute)
                break
    planned = []
    for account, minute in zip(chosen, sorted(times)):
        run_after = (posted_at + timedelta(minutes=minute)).isoformat(timespec="seconds")
        conn.execute("""INSERT OR IGNORE INTO seeding_actions(post_id, step, account, run_after, status, created_at)
                        VALUES(?,?,?,?,?,?)""", (post_id, "S2", account["handle"], run_after, "pending", now()))
        planned.append({"account": account["handle"], "run_after": run_after})
    conn.commit()
    return planned


def run_daily(conn, live: bool = False, client=None, session_factory=None, rng=random) -> dict:
    from kimq.threads_web import session_for

    session_factory = session_factory or session_for
    log = logger()
    rules = brand.guardrails()
    main = brand.accounts("main")[0]
    allowed, reason = can_post(conn, main, rules)
    if not allowed:
        log.info("daily skipped: %s", reason)
        return {"status": "skipped", "reason": reason}

    if not conn.execute("SELECT 1 FROM templates LIMIT 1").fetchone():
        catalog.sync(conn)
    template = catalog.pick(conn, kind="image", avoid_categories=recent_categories(conn), rng=rng)
    arm = choose_hook(conn, rng)
    hook_type = arm["name"]
    post_key = new_post_key()
    draft = create_draft(conn, template, hook_type, main["handle"], post_key, rules, client=client,
                         hook_desc=arm["description"] + research_inspiration(conn))
    if not draft:
        conn.execute("""INSERT INTO posts(post_key, account, template_url, arm, status, created_at)
                        VALUES(?,?,?,?,?,?)""", (post_key, main["handle"], template["url"], hook_type, "qc_failed", now()))
        conn.commit()
        notify(f"[KimQ] QC loại hết bản nháp cho mẫu {template['title']} — hôm nay không đăng.")
        return {"status": "qc_failed", "post_key": post_key}

    media = producer.produce(template, headline_of(draft["text"]), MEDIA_DIR / f"{post_key}.jpg")
    cursor = conn.execute(
        """INSERT INTO posts(post_key, account, template_url, arm, text, first_reply, media_path, status, model,
           created_at, is_holdout) VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
        (post_key, main["handle"], template["url"], hook_type, draft["text"], draft["first_reply"], str(media),
         "publishing" if live else "dry_run", f"{draft['writer_model']}|{draft['qc_model']}", now(),
         int(arm["holdout"])))
    post_id = cursor.lastrowid
    conn.commit()

    shot = str(MEDIA_DIR / f"{post_key}-preview.png")
    try:
        with session_factory(main["genlogin_profile"]) as session:
            result = session.publish(main["handle"], draft["text"], str(media), dry_run=not live, screenshot=shot)
            if not live:
                return {"status": "dry_run", "post_key": post_key, "text": draft["text"],
                        "first_reply": draft["first_reply"], "media": str(media), "preview": shot,
                        "score": draft["score"]}
            url = result.get("url")
            status = result["status"]
            if url and status == "posted":
                session.reply(url, draft["first_reply"], dry_run=False)
    except AccountBlocked as error:
        from kimq.guards import pause_account
        pause_account(conn, main["handle"], rules["pause_hours"], f"blocked: {error}")
        conn.execute("UPDATE posts SET status='failed', error=? WHERE id=?", (f"blocked {error}", post_id))
        conn.commit()
        notify(f"[KimQ] @{main['handle']} gặp checkpoint/đăng xuất — đã tạm dừng acc. Kiểm tra GenLogin.")
        return {"status": "blocked"}
    except Exception as error:
        conn.execute("UPDATE posts SET status='failed', error=? WHERE id=?", (str(error)[:500], post_id))
        conn.commit()
        record_error(conn, main["handle"], rules, str(error))
        notify(f"[KimQ] Đăng bài lỗi: {str(error)[:300]}")
        raise

    posted_at = datetime.now(timezone.utc)
    conn.execute("UPDATE posts SET status=?, url=?, posted_at=? WHERE id=?",
                 (status, url, posted_at.isoformat(timespec="seconds"), post_id))
    conn.commit()
    catalog.mark_used(conn, template["url"])
    record_success(conn, main["handle"])
    planned = schedule_seeding(conn, post_id, posted_at, rules, rng) if status == "posted" else []
    notify(f"[KimQ] Đã đăng ({status}): {url}\nMẫu: {template['title']}\nHook: {hook_type} · QC {draft['score']}"
           f"\nSeeding: {len(planned)} acc")
    return {"status": status, "url": url, "post_key": post_key, "seeding": planned}