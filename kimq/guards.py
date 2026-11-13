from datetime import datetime, timedelta, timezone

from kimq.db import get_state, log_event, now, set_state

VN = timezone(timedelta(hours=7))
CAP_STATUSES = ("publishing", "posted", "unconfirmed")


def local_day(iso: str | None = None) -> str:
    moment = datetime.fromisoformat(iso) if iso else datetime.now(timezone.utc)
    return moment.astimezone(VN).date().isoformat()


def kill_switch_on(conn) -> bool:
    return get_state(conn, "kill_switch", "false") == "true"


def set_kill_switch(conn, on: bool, reason: str = "") -> None:
    set_state(conn, "kill_switch", "true" if on else "false")
    log_event(conn, "kill_switch", None, f"{'on' if on else 'off'} {reason}".strip())


def account_paused(conn, handle: str) -> bool:
    row = conn.execute("SELECT paused_until FROM account_state WHERE handle=?", (handle,)).fetchone()
    return bool(row and row["paused_until"] and row["paused_until"] > now())


def pause_account(conn, handle: str, hours: float, reason: str) -> None:
    until = (datetime.now(timezone.utc) + timedelta(hours=hours)).isoformat(timespec="seconds")
    conn.execute("""INSERT INTO account_state(handle, paused_until, consecutive_errors) VALUES(?,?,0)
                    ON CONFLICT(handle) DO UPDATE SET paused_until=excluded.paused_until, consecutive_errors=0""",
                 (handle, until))
    conn.commit()
    log_event(conn, "pause_account", handle, f"{hours}h: {reason}")


def record_error(conn, handle: str, rules: dict, reason: str) -> bool:
    if reason.startswith("GENLOGIN_DOWN"):
        from kimq.db import get_state, set_state
        from kimq.notify import notify
        last = get_state(conn, "genlogin_down_notified", "")
        if last[:13] != now()[:13]:
            set_state(conn, "genlogin_down_notified", now())
            notify("[KimQ] GenLogin đang tắt và không tự mở được - job tạm bỏ qua, không tính lỗi cho acc.")
        return False
    conn.execute("""INSERT INTO account_state(handle, consecutive_errors) VALUES(?,1)
                    ON CONFLICT(handle) DO UPDATE SET consecutive_errors=consecutive_errors+1""", (handle,))
    conn.commit()
    count = conn.execute("SELECT consecutive_errors FROM account_state WHERE handle=?", (handle,)).fetchone()[0]
    log_event(conn, "error", handle, f"#{count}: {reason[:300]}")
    if count >= rules["consecutive_errors_pause"]:
        pause_account(conn, handle, rules["pause_hours"], f"{count} lỗi liên tiếp")
        return True
    return False


def record_success(conn, handle: str) -> None:
    conn.execute("""INSERT INTO account_state(handle, consecutive_errors) VALUES(?,0)
                    ON CONFLICT(handle) DO UPDATE SET consecutive_errors=0""", (handle,))
    conn.commit()


def posts_today(conn) -> int:
    today = local_day()
    rows = conn.execute(f"SELECT created_at FROM posts WHERE status IN ({','.join('?' * len(CAP_STATUSES))})",
                        CAP_STATUSES).fetchall()
    return sum(1 for r in rows if local_day(r["created_at"]) == today)


def can_post(conn, account: dict, rules: dict) -> tuple[bool, str]:
    if kill_switch_on(conn):
        return False, "kill switch đang bật"
    if account["role"] != "main" or account.get("posts_per_day", 0) <= 0:
        return False, f"{account['handle']} không được phép đăng bài"
    if account_paused(conn, account["handle"]):
        return False, f"{account['handle']} đang tạm dừng"
    if posts_today(conn) >= rules["posts_per_day_total"]:
        return False, "đã đủ số bài hôm nay"
    return True, ""