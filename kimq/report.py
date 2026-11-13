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