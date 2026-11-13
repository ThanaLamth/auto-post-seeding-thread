import json
import statistics
from datetime import datetime, timedelta, timezone

from kimq import bandit, learnings, llm
from kimq.db import get_state, log_event, now, set_state
from kimq.notify import notify

ROLLBACK_DROP = 0.2
S2_VIEWS_DROP = 0.4
WINDOW = 7
MIN_POSTS_FOR_LEARNING = 6


def apply_rewards(conn) -> list[dict]:
    rows = conn.execute("""SELECT p.id, p.arm, p.is_holdout, m.reward FROM posts p JOIN metrics m ON m.post_id=p.id
                           WHERE m.checkpoint='48h' AND m.reward IS NOT NULL AND p.bandit_applied=0""").fetchall()
    applied = []
    for row in rows:
        if not row["is_holdout"] and row["arm"]:
            bandit.update(conn, row["arm"], row["reward"] > 0)
        conn.execute("UPDATE posts SET bandit_applied=1 WHERE id=?", (row["id"],))
        applied.append({"post_id": row["id"], "arm": row["arm"], "win": row["reward"] > 0, "holdout": bool(row["is_holdout"])})
    conn.commit()
    return applied


def _series(conn, column: str, checkpoint: str = "48h") -> list[float]:
    rows = conn.execute(f"""SELECT m.{column} AS v FROM metrics m JOIN posts p ON p.id=m.post_id
                            WHERE m.checkpoint=? AND p.status='posted' ORDER BY p.posted_at DESC""", (checkpoint,))
    return [r["v"] for r in rows if r["v"] is not None]


def dropped(series: list[float], threshold: float) -> bool:
    if len(series) < 2 * WINDOW:
        return False
    recent = statistics.mean(series[:WINDOW])
    previous = statistics.mean(series[WINDOW:2 * WINDOW])
    return previous > 0 and (previous - recent) / previous > threshold


def check_rollback(conn) -> int | None:
    last = get_state(conn, "last_rollback_at")
    if last and datetime.fromisoformat(last) > datetime.now(timezone.utc) - timedelta(days=WINDOW):
        return None
    if not dropped(_series(conn, "engagement_rate"), ROLLBACK_DROP):
        return None
    version = learnings.rollback(conn)
    set_state(conn, "last_rollback_at", now())
    log_event(conn, "rollback", None, f"learnings v{version}")
    notify(f"[KimQ] Tương tác 7 bài gần nhất giảm >20% — đã rollback Learnings v{version}.")
    return version


def check_s2_pause(conn) -> bool:
    if get_state(conn, "s2_paused_until", "") > now():
        return False
    if not dropped(_series(conn, "views"), S2_VIEWS_DROP):
        return False
    until = (datetime.now(timezone.utc) + timedelta(days=7)).isoformat(timespec="seconds")
    set_state(conn, "s2_paused_until", until)
    log_event(conn, "s2_pause", None, "views drop >40%")
    notify("[KimQ] Views acc chính giảm >40% — tạm dừng seeding chéo 7 ngày.")
    return True


LEARN_SYSTEM = """Bạn là growth analyst cho Threads của KimQ Studio. Rút ra quy luật từ dữ liệu, chỉ khi có bằng chứng.
Chỉ trả về JSON hợp lệ."""
LEARN_USER = """BẢNG ARM (kiểu hook) theo bandit:
{board}

CÁC BÀI GẦN ĐÂY (mốc 48h):
{posts}

LEARNINGS ĐANG ÁP DỤNG:
{current}

Viết tối đa 3 quy luật ngắn (≤200 ký tự), hành động được ngay cho người viết bài (ví dụ về hook, độ dài, chủ đề mẫu, cách trích câu lệnh).
Mỗi quy luật kèm bằng chứng từ số liệu ở trên. Không lặp lại learnings đang có. Không có bằng chứng đủ thì trả về danh sách rỗng.
Trả về: {{"rules": [{{"rule": "...", "evidence": "..."}}]}}"""


def write_learnings(conn, client=None) -> int | None:
    last = get_state(conn, "last_learning_at")
    if last and datetime.fromisoformat(last) > datetime.now(timezone.utc) - timedelta(days=WINDOW):
        return None
    posts = conn.execute("""SELECT p.post_key, p.arm, p.text, t.category, m.views, m.likes, m.external_replies,
                            m.reposts, m.shares, m.engagement_rate, m.reward
                            FROM posts p JOIN metrics m ON m.post_id=p.id LEFT JOIN templates t ON t.url=p.template_url
                            WHERE m.checkpoint='48h' ORDER BY p.posted_at DESC LIMIT 30""").fetchall()
    if len(posts) < MIN_POSTS_FOR_LEARNING:
        return None
    rows = [{**dict(p), "text": (p["text"] or "")[:160]} for p in posts]
    current = "\n".join(f"- {r['rule']}" for r in learnings.active(conn)) or "(chưa có)"
    result, _ = llm.chat("research", LEARN_SYSTEM, LEARN_USER.format(
        board=json.dumps(bandit.leaderboard(conn), ensure_ascii=False),
        posts=json.dumps(rows, ensure_ascii=False, indent=0), current=current), as_json=True, temperature=0.3,
        client=client)
    rules = [r for r in result.get("rules", [])[:3] if learnings.valid_rule(r.get("rule", ""))]
    set_state(conn, "last_learning_at", now())
    if not rules:
        return None
    version = learnings.add_version(conn, rules)
    notify("[KimQ] Learnings v{}:\n{}".format(version, "\n".join(f"- {r['rule']}" for r in rules)))
    return version


def run(conn, client=None) -> dict:
    return {
        "applied": apply_rewards(conn),
        "rollback": check_rollback(conn),
        "s2_paused": check_s2_pause(conn),
        "learnings": write_learnings(conn, client),
        "leaderboard": bandit.leaderboard(conn),
    }