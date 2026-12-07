import os
import shutil
from contextlib import contextmanager
from pathlib import Path

import yaml

from kimq.config import ROOT

PREFIX = "chrome:"
PROFILE_DIR = Path(os.environ.get("KIMQ_PROFILE_DIR", ROOT / "profiles"))
CONFIG = ROOT / "config" / "browsers.yaml"
ARGS = ["--disable-blink-features=AutomationControlled", "--no-first-run", "--no-default-browser-check"]


def is_chrome(profile) -> bool:
    return isinstance(profile, str) and profile.startswith(PREFIX)


def profile_name(profile: str) -> str:
    name = profile[len(PREFIX):] if is_chrome(profile) else profile
    if not name or not all(c.isalnum() or c in "-_." for c in name):
        raise ValueError(f"bad chrome profile name: {profile!r}")
    return name


def settings(name: str) -> dict:
    data = yaml.safe_load(CONFIG.read_text(encoding="utf-8")) if CONFIG.exists() else {}
    data = data or {}
    merged = {**(data.get("defaults") or {}), **((data.get("profiles") or {}).get(name) or {})}
    merged.setdefault("locale", "vi-VN")
    merged.setdefault("timezone", "Asia/Ho_Chi_Minh")
    merged.setdefault("viewport", [1366, 768])
    return merged


def channel() -> str | None:
    if os.environ.get("KIMQ_CHROME_CHANNEL"):
        return os.environ["KIMQ_CHROME_CHANNEL"] or None
    return "chrome" if shutil.which("google-chrome") or Path(
        os.environ.get("PROGRAMFILES", "C:/Program Files"), "Google/Chrome/Application/chrome.exe").exists() else None


def launch_options(name: str, headless: bool) -> dict:
    cfg = settings(name)
    width, height = cfg["viewport"]
    options = {"user_data_dir": str(PROFILE_DIR / name), "headless": headless, "args": ARGS,
               "ignore_default_args": ["--enable-automation"], "locale": cfg["locale"],
               "timezone_id": cfg["timezone"], "viewport": {"width": width, "height": height}}
    if channel():
        options["channel"] = channel()
    if cfg.get("proxy"):
        options["proxy"] = cfg["proxy"]
    return options


@contextmanager
def browser_for(profile: str, headless: bool | None = None):
    from playwright.sync_api import sync_playwright

    name = profile_name(profile)
    if headless is None:
        headless = os.environ.get("KIMQ_HEADLESS", "1") != "0"
    (PROFILE_DIR / name).mkdir(parents=True, exist_ok=True)
    with sync_playwright() as playwright:
        ctx = playwright.chromium.launch_persistent_context(**launch_options(name, headless))
        try:
            yield ctx
        finally:
            ctx.close()


def login(profile: str, url: str = "https://www.threads.com/login", wait_minutes: int = 10) -> bool:
    import time

    with browser_for(profile, headless=False) as ctx:
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        page.goto(url)
        deadline = time.time() + wait_minutes * 60
        while time.time() < deadline:
            time.sleep(3)
            try:
                if logged_in(ctx):
                    time.sleep(5)
                    return True
            except Exception:
                continue
    return False


def logged_in(ctx) -> bool:
    return any(c["name"] == "sessionid" and c["value"] for c in ctx.cookies("https://www.threads.com"))


def main(argv=None):
    import argparse

    parser = argparse.ArgumentParser(prog="kimq.chrome")
    sub = parser.add_subparsers(dest="cmd", required=True)
    log = sub.add_parser("login", help="mo cua so Chrome de dang nhap Threads 1 lan")
    log.add_argument("name")
    log.add_argument("--minutes", type=int, default=10)
    check = sub.add_parser("check", help="kiem tra profile da dang nhap chua (chay an)")
    check.add_argument("name")
    args = parser.parse_args(argv)
    profile = PREFIX + profile_name(args.name)
    if args.cmd == "login":
        print("OK: da dang nhap" if login(profile, wait_minutes=args.minutes) else "Het gio, chua thay dang nhap")
    else:
        with browser_for(profile) as ctx:
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            page.goto("https://www.threads.com/", timeout=90000)
            page.wait_for_timeout(5000)
            print({"logged_in": logged_in(ctx), "url": page.url, "webdriver": page.evaluate("navigator.webdriver")})


if __name__ == "__main__":
    main()