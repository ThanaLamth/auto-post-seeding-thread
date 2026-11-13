import json
import re
from datetime import datetime, timedelta, timezone

from kimq import bandit, llm
from kimq import brain as brand
from kimq.db import now
from kimq.guards import account_paused, kill_switch_on
from kimq.notify import logger, notify


def config() -> dict:
    return brand.load_yaml("research.yaml")


def is_outlier(post: dict, cfg: dict, at: datetime | None = None) -> bool:
    at = at or datetime.now(timezone.utc)
    if post.get("posted_at"):
        posted = datetime.fromisoformat(post["posted_at"].replace("Z", "+00:00"))
        if at - posted > timedelta(days=cfg["max_age_days"]):
            return False
    spread = post.get("reposts", 0) + post.get("shares", 0)
    return post.get("likes", 0) >= cfg["min_likes"] or spread >= cfg["min_spread"]


def score(post: dict) -> float:
    return post.get("likes", 0) + 2 * post.get("replies", 0) + 3 * (post.get("reposts", 0) + post.get("shares", 0))


def collect(conn, session, cfg: dict) -> int:
    ecosystem = {a["handle"].lower() for a in brand.accounts()}
    added = 0
    for query in cfg["queries"]:
        for post in session.search(query, limit=cfg["per_query"]):
            if post["author"].lower() in ecosystem or not is_outlier(post, cfg):
                continue
            cursor = conn.execute("""INSERT OR IGNORE INTO outliers(url, author, query, text, posted_at, likes, replies,
                                     reposts, shares, score, found_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                                  (post["url"], post["author"], query, post["text"][:1500], post["posted_at"],
                                   post["likes"], post["replies"], post["reposts"], post["shares"], score(post), now()))
            added += cursor.rowcount
        conn.commit()
    return added


ANALYZE_SYSTEM = """Bạn là nhà nghiên cứu content viral trên Threads Việt Nam. Chỉ phân tích CẤU TRÚC (hook, format, góc tiếp cận),
không chép lời. Chỉ trả về JSON hợp lệ."""
ANALYZE_USER = """Các bài nổi bật gần đây trong ngách ảnh/video AI:
{posts}

Kiểu hook đã có (không đề xuất trùng):
{existing}

Đề xuất tối đa {limit} kiểu hook MỚI mà KimQ Studio có thể dùng khi khoe một mẫu ảnh AI (bài kèm ảnh kết quả + trích câu lệnh tiếng Việt),
phải hợp Brand Brain (không giật tít sai sự thật, không hứa hẹn).
name: snake_case không dấu ≤20 ký tự. description: hướng dẫn viết hook ≤160 ký tự.
Trả về: {{"arms": [{{"name": "...", "description": "...", "inspired_by": [0, 2]}}]}}"""


def analyze(conn, cfg: dict, client=None) -> list[str]:
    candidates = conn.execute("SELECT COUNT(*) FROM arms WHERE status='candidate'").fetchone()[0]
    room = min(cfg["max_new_arms"], cfg["max_candidates"] - candidates)
    rows = conn.execute("SELECT * FROM outliers WHERE analyzed=0 ORDER BY score DESC LIMIT ?", (cfg["analyze_top"],)).fetchall()
    if room <= 0 or not rows:
        return []
    posts = [{"i": i, "text": r["text"][:400], "likes": r["likes"], "replies": r["replies"],
              "reposts": r["reposts"], "shares": r["shares"]} for i, r in enumerate(rows)]
    existing = "\n".join(f"- {a['name']}: {a['description']}" for a in bandit.arms(conn))
    result, _ = llm.chat("research", ANALYZE_SYSTEM, ANALYZE_USER.format(
        posts=json.dumps(posts, ensure_ascii=False, indent=0), existing=existing, limit=room),
        as_json=True, temperature=0.5, client=client)
    added = []
    for arm in result.get("arms", [])[:room]:
        name = re.sub(r"[^a-z0-9_]", "", (arm.get("name") or "").lower())[:20]
        description = (arm.get("description") or "").strip()[:200]
        if not name or not description:
            continue
        sources = [rows[i]["url"] for i in arm.get("inspired_by", []) if isinstance(i, int) and 0 <= i < len(rows)]
        if bandit.add_candidate(conn, name, description, json.dumps(sources)):
            added.append(name)
            for url in sources:
                conn.execute("UPDATE outliers SET arm=? WHERE url=? AND arm IS NULL", (name, url))
    conn.execute(f"UPDATE outliers SET analyzed=1 WHERE url IN ({','.join('?' * len(rows))})", [r["url"] for r in rows])
    conn.commit()
    return added


def run(conn, client=None, session_factory=None) -> dict:
    from kimq.threads_web import session_for

    session_factory = session_factory or session_for
    if kill_switch_on(conn):
        return {}
    cfg = config()
    seeders = [a for a in brand.accounts("seeder") if not account_paused(conn, a["handle"])]
    reader = seeders[0] if seeders else brand.accounts("main")[0]
    try:
        with session_factory(reader["genlogin_profile"]) as session:
            found = collect(conn, session, cfg)
    except Exception as error:
        logger().warning("research collect failed: %s", error)
        found = 0
    arms = analyze(conn, cfg, client)
    if arms:
        notify(f"[KimQ] Research: {found} bài viral mới, thêm arm thử nghiệm: {', '.join(arms)}")
    return {"outliers": found, "new_arms": arms}