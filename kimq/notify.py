import logging
import os

import requests
from pathlib import Path

from kimq.config import ROOT

LOG_PATH = Path(os.environ.get("KIMQ_LOG", ROOT / "logs" / "kimq.log"))


def logger() -> logging.Logger:
    log = logging.getLogger("kimq")
    if not log.handlers:
        LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        handler = logging.FileHandler(LOG_PATH, encoding="utf-8")
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        log.addHandler(handler)
        log.addHandler(logging.StreamHandler())
        log.setLevel(logging.INFO)
    return log


def telegram_configured() -> bool:
    return bool(os.environ.get("TELEGRAM_BOT_TOKEN") and os.environ.get("TELEGRAM_CHAT_ID"))


def notify(message: str) -> None:
    logger().info("NOTIFY %s", message)
    if not telegram_configured():
        return
    try:
        requests.post(f"https://api.telegram.org/bot{os.environ['TELEGRAM_BOT_TOKEN']}/sendMessage",
                      json={"chat_id": os.environ["TELEGRAM_CHAT_ID"], "text": message[:4000]}, timeout=20)
    except Exception as error:
        logger().warning("telegram failed: %s", error)


def poll_commands(conn) -> list[str]:
    from kimq.db import get_state, set_state
    from kimq.guards import set_kill_switch

    if not telegram_configured():
        return []
    token, chat_id = os.environ["TELEGRAM_BOT_TOKEN"], str(os.environ["TELEGRAM_CHAT_ID"])
    offset = int(get_state(conn, "telegram_offset", "0"))
    updates = requests.get(f"https://api.telegram.org/bot{token}/getUpdates",
                           params={"offset": offset, "timeout": 0}, timeout=30).json().get("result", [])
    handled = []
    for update in updates:
        set_state(conn, "telegram_offset", str(update["update_id"] + 1))
        message = update.get("message") or {}
        if str(message.get("chat", {}).get("id")) != chat_id:
            continue
        command = (message.get("text") or "").strip().split()[0].split("@")[0].lower() if message.get("text") else ""
        if command == "/stop":
            set_kill_switch(conn, True, "telegram")
            notify("Đã bật kill switch. Mọi job dừng. Gõ /start để chạy lại.")
        elif command == "/start":
            set_kill_switch(conn, False, "telegram")
            notify("Đã tắt kill switch. Hệ thống chạy lại.")
        elif command == "/status":
            from kimq.report import status_text
            notify(status_text(conn))
        else:
            continue
        handled.append(command)
    return handled