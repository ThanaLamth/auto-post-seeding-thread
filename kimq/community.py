import hashlib
from datetime import datetime, timedelta, timezone

from kimq import brain as brand
from kimq import llm, qc
from kimq.db import now
from kimq.guards import account_paused, kill_switch_on, record_error, record_success
from kimq.notify import logger, notify
from kimq.threads_web import AccountBlocked
from kimq.utm import build_link

CATEGORIES = ["faq", "khen", "hoi_dung", "phan_nan", "toxic_spam", "khac"]

TRIAGE_SYSTEM = "Bạn phân loại bình luận Threads tiếng Việt cho thương hiệu KimQ Studio. Chỉ trả về JSON."
TRIAGE_USER = """Bài gốc: {post}
Bình luận: {comment}

Phân loại vào 1 nhóm: faq (hỏi giá, hỏi cách dùng, hỏi tính năng), khen, hoi_dung (muốn thử/xin link/xin prompt), phan_nan, toxic_spam, khac.
Trả về: {{"category": "...", "confidence": 0.0}}"""

REPLY_SYSTEM = """Bạn là @kimqtech trả lời bình luận trên Threads. Tuân thủ Brand Brain, chỉ dùng claim được phép và FAQ chuẩn.
Ngắn gọn, thân thiện, xưng "mình", tiếng Việt có dấu. Không hứa hẹn, không nói giá. Chỉ trả về JSON."""
REPLY_USER = """BRAND BRAIN:
{brain}

Bài gốc: {post}
Bình luận (nhóm {category}): {comment}

Viết reply 20-220 ký tự. {link_rule}
Trả về: {{"reply": "..."}}"""

COMPLAINT_REPLY = "Cảm ơn bạn đã góp ý, mình xin lỗi vì trải nghiệm chưa tốt. Team KimQ sẽ xem ngay, bạn để lại chi tiết giúp mình qua mục Liên hệ, hỗ trợ trên studio.kimq.tech nha."


def digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:16]


def ecosystem_handles() -> set[str]:
    return {a["handle"].lower() for a in brand.accounts()}


def replies_last_hour(conn) -> int:
    since = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    return conn.execute("SELECT COUNT(*) FROM comments WHERE action='replied' AND handled_at>=?", (since,)).fetchone()[0]


def draft_reply(brain_text, post, comment, category, link, rules, client=None) -> str | None:
    if category == "phan_nan":
        return COMPLAINT_REPLY
    link_rule = f"Kết thúc bằng link này: {link}" if category in ("faq", "hoi_dung") else "Không chèn link."
    for _ in range(2):
        result, _ = llm.chat("writer", REPLY_SYSTEM, REPLY_USER.format(
            brain=brain_text, post=post["text"], comment=comment, category=category, link_rule=link_rule),
            as_json=True, temperature=0.6, client=client)
        text = (result.get("reply") or "").strip()
        problems = qc.find_banned(text, rules["banned_phrases"])
        for url in qc.URL_RE.findall(text):
            if url != link:
                problems.append(url)
        if text and len(text) <= 300 and not problems:
            return text
    return None


def run(conn, live: bool = True, client=None, session_factory=None) -> list[dict]:
    from kimq.threads_web import session_for

    session_factory = session_factory or session_for
    rules = brand.guardrails()
    main = brand.accounts("main")[0]
    log = logger()
    if kill_switch_on(conn) or account_paused(conn, main["handle"]):
        return []
    since = (datetime.now(timezone.utc) - timedelta(days=rules["community_post_age_days"])).isoformat()
    posts = conn.execute("SELECT * FROM posts WHERE status='posted' AND url IS NOT NULL AND posted_at>=?",
                         (since,)).fetchall()
    if not posts:
        return []
    budget = min(rules["community_max_replies_per_run"], rules["replies_per_account_per_hour"] - replies_last_hour(conn))
    ignore = ecosystem_handles()
    brain_text = brand.load_brain()
    handled = []
    try:
        with session_factory(main["genlogin_profile"]) as session:
            for post in posts:
                for item in session.read_replies(post["url"]):
                    if item["author"].lower() in ignore or not item["text"]:
                        continue
                    if conn.execute("SELECT 1 FROM comments WHERE comment_url=?", (item["url"],)).fetchone():
                        continue
                    triage, _ = llm.chat("triage", TRIAGE_SYSTEM,
                                         TRIAGE_USER.format(post=post["text"], comment=item["text"]),
                                         as_json=True, temperature=0, client=client)
                    category = triage.get("category") if triage.get("category") in CATEGORIES else "khac"
                    confidence = float(triage.get("confidence", 0))
                    action, reply_text = "skipped", None
                    if category == "toxic_spam":
                        action = "flagged"
                    elif category == "khac" or confidence < rules["community_min_confidence"]:
                        action = "skipped_low_confidence"
                    elif budget <= 0:
                        continue
                    else:
                        link = build_link(post["template_url"] or "https://studio.kimq.tech/", main["handle"], post["post_key"])
                        reply_text = draft_reply(brain_text, post, item["text"], category, link, rules, client)
                        if reply_text:
                            session.reply(item["url"], reply_text, dry_run=not live)
                            action = "replied" if live else "dry_run"
                            budget -= 1
                    conn.execute("""INSERT OR IGNORE INTO comments(comment_url, post_id, author_hash, text_hash, category,
                                    confidence, action, reply_text, handled_at) VALUES(?,?,?,?,?,?,?,?,?)""",
                                 (item["url"], post["id"], digest(item["author"]), digest(item["text"]), category,
                                  confidence, action, reply_text, now()))
                    conn.commit()
                    if category == "phan_nan":
                        notify(f"[KimQ] Có phàn nàn dưới bài: {item['url']}")
                    if category == "toxic_spam":
                        notify(f"[KimQ] Bình luận toxic/spam cần ẩn tay: {item['url']}")
                    handled.append({"url": item["url"], "category": category, "action": action, "reply": reply_text})
        record_success(conn, main["handle"])
    except AccountBlocked as error:
        from kimq.guards import pause_account
        pause_account(conn, main["handle"], rules["pause_hours"], f"blocked: {error}")
        notify(f"[KimQ] @{main['handle']} bị checkpoint/đăng xuất khi đọc comment — đã tạm dừng.")
    except Exception as error:
        record_error(conn, main["handle"], rules, str(error))
        log.warning("community failed: %s", error)
    return handled