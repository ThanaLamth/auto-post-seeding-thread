from datetime import datetime, timedelta, timezone

from kimq.db import now
from kimq.guards import kill_switch_on, local_day


def status_text(conn) -> str:
    lines = [f"Kill switch: {'BẬT' if kill_switch_on(conn) else 'tắt'}"]
    last = conn.execute("SELECT post_key, status, url, created_at FROM posts ORDER BY id DESC LIMIT 3").fetchall()
    for row in last:
        lines.append(f"- {local_day(row['created_at'])} {row['post_key']} {row['status']} {row['url'] or ''}")
    pending = conn.execute("SELECT COUNT(*) FROM seeding_actions WHERE status='pending'").fetchone()[0]
    lines.append(f"Seeding chờ: {pending}")
    paused = conn.execute("SELECT handle, paused_until FROM account_state WHERE paused_until > ?", (now(),)).fetchall()
    for row in paused:
        lines.append(f"Tạm dừng: @{row['handle']} tới {row['paused_until']}")
    return "\n".join(lines)


def _today(rows, column):
    today = local_day()
    return [r for r in rows if r[column] and local_day(r[column]) == today]


def daily_report(conn) -> str:
    from kimq import bandit

    since = (datetime.now(timezone.utc) - timedelta(days=2)).isoformat()
    posts = _today(conn.execute("SELECT * FROM posts WHERE created_at>=?", (since,)).fetchall(), "created_at")
    seeds = _today(conn.execute("SELECT * FROM seeding_actions WHERE done_at>=?", (since,)).fetchall(), "done_at")
    comments = _today(conn.execute("SELECT * FROM comments WHERE handled_at>=?", (since,)).fetchall(), "handled_at")
    metrics = _today(conn.execute("""SELECT m.*, p.post_key, p.arm FROM metrics m JOIN posts p ON p.id=m.post_id
                                     WHERE m.collected_at>=?""", (since,)).fetchall(), "collected_at")
    events = _today(conn.execute("SELECT * FROM guardrail_events WHERE created_at>=? AND rule<>'error'", (since,)).fetchall(),
                    "created_at")
    errors = _today(conn.execute("SELECT * FROM guardrail_events WHERE created_at>=? AND rule='error'", (since,)).fetchall(),
                    "created_at")
    lines = [f"📊 KimQ báo cáo {local_day()}"]
    for p in posts:
        lines.append(f"Bài: {p['status']} · hook {p['arm']} · {p['url'] or p['error'] or ''}")
    if not posts:
        lines.append("Bài: hôm nay chưa đăng")
    lines.append(f"Seeding: {sum(1 for s in seeds if s['status'] == 'done')} reply, "
                 f"{sum(1 for s in seeds if s['status'] == 'skipped')} bỏ qua")
    lines.append(f"Comment: {sum(1 for c in comments if c['action'] == 'replied')} đã trả lời / {len(comments)} mới")
    for m in metrics:
        reward = "chưa đủ dữ liệu" if m["reward"] is None else f"{m['reward']:+.2f}"
        lines.append(f"Số liệu {m['post_key']} @{m['checkpoint']}: {m['views']} views, {m['likes']} tim, "
                     f"{m['external_replies']} reply ngoài, {m['reposts']} repost, {m['shares']} share · reward {reward}")
    from kimq.researcher import usage_key
    from kimq.db import get_state
    src = {r[0]: r[1] for r in conn.execute(
        "SELECT kind, COUNT(*) FROM research_sources WHERE status IN ('active','cooldown') GROUP BY kind")}
    found = conn.execute("SELECT COUNT(*) FROM outliers WHERE found_at>=?", (since,)).fetchone()[0]
    lines.append(f"Research: {src.get('creator', 0)} creator, {src.get('keyword', 0)} keyword, "
                 f"{found} outlier 48h, {get_state(conn, usage_key(), '0')} bài quét tháng này")
    board = bandit.leaderboard(conn)[:6]
    lines.append("Bandit: " + ", ".join(f"{a['name']} {a['p_win']:.2f} (n={a['n']}, {a['status']})" for a in board))
    for e in events:
        lines.append(f"⚠️ {e['rule']}: {e['account'] or ''} {e['detail']}")
    if errors:
        lines.append(f"Lỗi: {len(errors)} (xem logs/kimq.log)")
    lines.append(f"Kill switch: {'BẬT' if kill_switch_on(conn) else 'tắt'}")
    return "\n".join(lines)