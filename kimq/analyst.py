import statistics
from datetime import datetime, timedelta, timezone

from kimq import brain as brand
from kimq.db import now
from kimq.guards import account_paused, kill_switch_on, record_error
from kimq.notify import logger
from kimq.threads_web import AccountBlocked

CHECKPOINTS = {"24h": 24, "48h": 48, "7d": 168}
HISTORY = 30
MIN_HISTORY = 3


def own_replies(conn, post_id: int) -> int:
    seeded = conn.execute("SELECT COUNT(*) FROM seeding_actions WHERE post_id=? AND status='done'", (post_id,)).fetchone()[0]
    answered = conn.execute("SELECT COUNT(*) FROM comments WHERE post_id=? AND action='replied'", (post_id,)).fetchone()[0]
    return 1 + seeded + answered


def engagement_rate(m: dict) -> float:
    return (m["likes"] + 2 * m["external_replies"] + 3 * m["reposts"] + 3 * m["shares"]) / max(m["views"], 1)


def robust_z(value: float, history: list[float]) -> float:
    median = statistics.median(history)
    mad = statistics.median([abs(x - median) for x in history])
    scale = max(1.4826 * mad, 0.1 * abs(median), 1e-6)
    return (value - median) / scale


def compute_reward(conn, post_id: int, checkpoint: str) -> float | None:
    row = conn.execute("SELECT * FROM metrics WHERE post_id=? AND checkpoint=?", (post_id, checkpoint)).fetchone()
    history = conn.execute("""SELECT * FROM metrics WHERE checkpoint=? AND post_id<>? AND post_id IN
                              (SELECT id FROM posts WHERE status='posted') ORDER BY post_id DESC LIMIT ?""",
                           (checkpoint, post_id, HISTORY)).fetchall()
    if not row or len(history) < MIN_HISTORY:
        return None
    parts = [(0.6, robust_z(row["engagement_rate"], [h["engagement_rate"] for h in history])),
             (0.4, robust_z(row["views"], [h["views"] for h in history]))]
    clicks = [h for h in history if h["clicks"] is not None]
    if row["clicks"] is not None and len(clicks) >= MIN_HISTORY:
        rate = row["clicks"] / max(row["views"], 1)
        parts = [(0.5, robust_z(rate, [h["clicks"] / max(h["views"], 1) for h in clicks])),
                 (0.3, parts[0][1]), (0.2, parts[1][1])]
    return round(sum(w * z for w, z in parts), 4)


def due_checkpoints(conn, at: datetime | None = None) -> list[tuple]:
    at = at or datetime.now(timezone.utc)
    due = []
    for post in conn.execute("SELECT * FROM posts WHERE status='posted' AND url IS NOT NULL AND posted_at IS NOT NULL"):
        age = (at - datetime.fromisoformat(post["posted_at"])).total_seconds() / 3600
        for name, hours in CHECKPOINTS.items():
            if age >= hours and not conn.execute("SELECT 1 FROM metrics WHERE post_id=? AND checkpoint=?",
                                                 (post["id"], name)).fetchone():
                if age < hours + 72 or name == "7d":
                    due.append((post, name))
    return due


def clicks_for(post_key: str):
    return None


def run(conn, session_factory=None) -> list[dict]:
    from kimq.threads_web import session_for

    session_factory = session_factory or session_for
    rules = brand.guardrails()
    main = brand.accounts("main")[0]
    if kill_switch_on(conn) or account_paused(conn, main["handle"]):
        return []
    due = due_checkpoints(conn)
    if not due:
        return []
    collected = []
    try:
        with session_factory(main["genlogin_profile"]) as session:
            for post, checkpoint in due:
                raw = session.post_metrics(post["url"])
                m = {**raw, "external_replies": max(raw["replies"] - own_replies(conn, post["id"]), 0)}
                m["engagement_rate"] = engagement_rate(m)
                conn.execute("""INSERT OR IGNORE INTO metrics(post_id, checkpoint, views, likes, replies, reposts, shares,
                                external_replies, clicks, engagement_rate, collected_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                             (post["id"], checkpoint, m["views"], m["likes"], m["replies"], m["reposts"], m["shares"],
                              m["external_replies"], clicks_for(post["post_key"]), m["engagement_rate"], now()))
                conn.commit()
                reward = compute_reward(conn, post["id"], checkpoint)
                conn.execute("UPDATE metrics SET reward=? WHERE post_id=? AND checkpoint=?", (reward, post["id"], checkpoint))
                conn.commit()
                collected.append({"post_key": post["post_key"], "checkpoint": checkpoint, "reward": reward, **m})
    except AccountBlocked as error:
        from kimq.guards import pause_account
        pause_account(conn, main["handle"], rules["pause_hours"], f"blocked: {error}")
    except Exception as error:
        record_error(conn, main["handle"], rules, str(error))
        logger().warning("analyst failed: %s", error)
    return collected