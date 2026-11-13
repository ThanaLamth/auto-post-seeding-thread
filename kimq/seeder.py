import random
from datetime import datetime, timedelta, timezone

from kimq import brain as brand
from kimq import llm, qc
from kimq.db import get_state, now
from kimq.guards import account_paused, kill_switch_on, local_day, record_error, record_success
from kimq.notify import logger, notify
from kimq.threads_web import AccountBlocked

SEED_SYSTEM = """Bạn viết 1 reply Threads tiếng Việt cho một acc cá nhân có thật trong hệ sinh thái KimQ.
Acc này nói bằng danh tính thật của mình, KHÔNG đóng vai khách hàng, KHÔNG bịa trải nghiệm đã dùng, KHÔNG khen chung chung.
Chỉ trả về JSON hợp lệ."""

SEED_USER = """PERSONA CỦA ACC: {persona}

BÀI GỐC CỦA @kimqtech:
{post}

MẪU TRONG BÀI: {title} — {description}

CÁC REPLY ĐÃ CÓ CỦA ACC KHÁC (không được lặp ý):
{others}

Viết 1 reply 40-{max_chars} ký tự, chọn 1 trong các hướng: gợi ý biến tấu câu lệnh (đổi bối cảnh, ánh sáng, phong cách), ý tưởng dùng mẫu này cho việc cụ thể (bán hàng, ảnh đại diện, quà tặng...), hoặc một câu hỏi gợi mở thật sự về cách dùng.
Phải có ý mới so với bài gốc. Không link, không hashtag, không từ ngữ quảng cáo, tối đa 1 emoji, giọng tự nhiên như người thật nói chuyện.
Trả về: {{"reply": "...", "angle": "bien_tau|y_tuong|cau_hoi"}}"""


def _parse(iso: str) -> datetime:
    return datetime.fromisoformat(iso)


def s2_paused(conn) -> bool:
    until = get_state(conn, "s2_paused_until")
    return bool(until and until > now())


def replies_today(conn, handle: str) -> int:
    rows = conn.execute("SELECT done_at FROM seeding_actions WHERE account=? AND status='done'", (handle,))
    today = local_day()
    return sum(1 for r in rows if r["done_at"] and local_day(r["done_at"]) == today)


def share_14d(conn, handle: str) -> float:
    since = (datetime.now(timezone.utc) - timedelta(days=14)).isoformat()
    total = conn.execute("SELECT COUNT(*) FROM posts WHERE status='posted' AND posted_at>=?", (since,)).fetchone()[0]
    if total < 5:
        return 0.0
    seeded = conn.execute("""SELECT COUNT(DISTINCT s.post_id) FROM seeding_actions s JOIN posts p ON p.id=s.post_id
                             WHERE s.account=? AND s.status IN ('done','pending') AND p.posted_at>=?""",
                          (handle, since)).fetchone()[0]
    return seeded / total


def eligible_seeders(conn, rules: dict) -> list[dict]:
    seeding = rules["seeding"]
    if kill_switch_on(conn) or s2_paused(conn):
        return []
    return [a for a in brand.accounts("seeder")
            if not account_paused(conn, a["handle"])
            and replies_today(conn, a["handle"]) < seeding["per_account_per_day"]
            and share_14d(conn, a["handle"]) < seeding["max_share_14d"]]


def check_reply(text: str, others: list[str], post_text: str, rules: dict) -> list[str]:
    seeding = rules["seeding"]
    reasons = []
    if not 20 <= len(text) <= seeding["max_chars"]:
        reasons.append(f"độ dài {len(text)}")
    if qc.URL_RE.search(text) or "#" in text:
        reasons.append("có link/hashtag")
    banned = qc.find_banned(text, rules["banned_phrases"])
    if banned:
        reasons.append(f"từ cấm {banned}")
    for other in others + [post_text]:
        if qc.jaccard(text, other) >= seeding["reply_jaccard_max"]:
            reasons.append("trùng ý reply khác/bài gốc")
            break
    return reasons


def compose(conn, action, post, rules, client=None, attempts: int = 3) -> str | None:
    account = next(a for a in brand.accounts("seeder") if a["handle"] == action["account"])
    template = conn.execute("SELECT * FROM templates WHERE url=?", (post["template_url"],)).fetchone()
    others = [r["text"] for r in conn.execute(
        "SELECT text FROM seeding_actions WHERE post_id=? AND status='done' AND text IS NOT NULL", (post["id"],))]
    for _ in range(attempts):
        result, _ = llm.chat("writer", SEED_SYSTEM, SEED_USER.format(
            persona=account.get("persona", ""), post=post["text"], title=template["title"] if template else "",
            description=template["description"] if template else "", others="\n".join(others) or "(chưa có)",
            max_chars=rules["seeding"]["max_chars"]), as_json=True, temperature=1.0, client=client)
        text = (result.get("reply") or "").strip()
        if not check_reply(text, others, post["text"] or "", rules):
            return text
    return None


def run_due(conn, live: bool = True, client=None, session_factory=None) -> list[dict]:
    from kimq.threads_web import session_for

    session_factory = session_factory or session_for
    rules = brand.guardrails()
    log = logger()
    if kill_switch_on(conn):
        return []
    due = conn.execute("""SELECT * FROM seeding_actions WHERE status='pending' AND run_after<=?
                          ORDER BY run_after""", (now(),)).fetchall()
    results = []
    for action in due:
        post = conn.execute("SELECT * FROM posts WHERE id=?", (action["post_id"],)).fetchone()
        expired = _parse(action["run_after"]) + timedelta(hours=rules["seeding"]["expire_hours"]) < datetime.now(timezone.utc)
        skip = None
        if expired:
            skip = "expired"
        elif s2_paused(conn):
            skip = "s2_paused"
        elif account_paused(conn, action["account"]):
            skip = "account_paused"
        elif replies_today(conn, action["account"]) >= rules["seeding"]["per_account_per_day"]:
            skip = "daily_limit"
        elif not post or not post["url"]:
            skip = "no_post_url"
        if skip:
            conn.execute("UPDATE seeding_actions SET status='skipped', error=?, done_at=? WHERE id=?",
                         (skip, now(), action["id"]))
            conn.commit()
            results.append({"id": action["id"], "status": "skipped", "reason": skip})
            continue
        text = compose(conn, action, post, rules, client=client)
        if not text:
            conn.execute("UPDATE seeding_actions SET status='skipped', error='qc', done_at=? WHERE id=?",
                         (now(), action["id"]))
            conn.commit()
            results.append({"id": action["id"], "status": "skipped", "reason": "qc"})
            continue
        account = next(a for a in brand.accounts("seeder") if a["handle"] == action["account"])
        try:
            with session_factory(account["genlogin_profile"]) as session:
                session.reply(post["url"], text, dry_run=not live)
        except AccountBlocked as error:
            from kimq.guards import pause_account
            pause_account(conn, account["handle"], rules["pause_hours"], f"blocked: {error}")
            conn.execute("UPDATE seeding_actions SET status='failed', error=? WHERE id=?", ("blocked", action["id"]))
            conn.commit()
            notify(f"[KimQ] Seeder @{account['handle']} bị checkpoint/đăng xuất — đã tạm dừng.")
            continue
        except Exception as error:
            record_error(conn, account["handle"], rules, str(error))
            conn.execute("UPDATE seeding_actions SET status='pending', error=?, run_after=? WHERE id=?",
                         (str(error)[:300], (datetime.now(timezone.utc) + timedelta(minutes=15)).isoformat(timespec="seconds"),
                          action["id"]))
            conn.commit()
            log.warning("seed failed %s: %s", account["handle"], error)
            continue
        status = "done" if live else "dry_run"
        conn.execute("UPDATE seeding_actions SET status=?, text=?, done_at=? WHERE id=?",
                     (status, text, now(), action["id"]))
        conn.commit()
        record_success(conn, account["handle"])
        log.info("seeded @%s on %s: %s", account["handle"], post["url"], text)
        results.append({"id": action["id"], "status": status, "text": text})
        if live and len(due) > 1:
            import time
            time.sleep(random.uniform(30, 90))
    return results