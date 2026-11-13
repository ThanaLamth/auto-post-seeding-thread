import re
import time
from pathlib import Path

from kimq.genlogin import browser_for

HOME = "https://www.threads.com/"
COMPOSE_LABEL = "Empty text field. Type to compose a new post."
MAX_CHARS = 500
POST_URL_RE = re.compile(r"https://www\.threads\.(?:com|net)/@([\w.]+)/post/([\w-]+)")


def validate_text(text: str) -> str:
    cleaned = text.strip()
    if not cleaned:
        raise ValueError("empty post")
    if len(cleaned) > MAX_CHARS:
        raise ValueError(f"post exceeds {MAX_CHARS} chars ({len(cleaned)})")
    return cleaned


def parse_post_url(url: str):
    match = POST_URL_RE.match(url.split("?")[0])
    if not match:
        raise ValueError(f"not a Threads post url: {url}")
    return match.group(1), match.group(2)


def _page(ctx):
    return ctx.new_page()


def _goto(page, url, attempts=3):
    for attempt in range(attempts):
        try:
            page.goto(url, wait_until="load", timeout=60000)
            return
        except Exception:
            if attempt == attempts - 1:
                raise
            time.sleep(5)


def _type(page, locator, text):
    locator.click()
    for index, line in enumerate(text.split("\n")):
        if index:
            page.keyboard.press("Shift+Enter")
        if line:
            page.keyboard.insert_text(line)


def _discard(page):
    page.keyboard.press("Escape")
    time.sleep(1)
    discard = page.get_by_role("button", name="Discard")
    if discard.count():
        discard.first.click()


def _latest_post_url(page, username: str) -> str | None:
    _goto(page, f"{HOME}@{username}")
    time.sleep(5)
    for href in page.locator(f'a[href*="/@{username}/post/"]').evaluate_all("els=>els.map(e=>e.href)"):
        try:
            parse_post_url(href)
            return href.split("?")[0]
        except ValueError:
            continue
    return None


def publish(profile_id: int, username: str, text: str, image: str | None = None,
            dry_run: bool = True, screenshot: str | None = None) -> dict:
    text = validate_text(text)
    if image and not Path(image).is_file():
        raise FileNotFoundError(image)
    with browser_for(profile_id) as ctx:
        page = _page(ctx)
        _goto(page, HOME)
        time.sleep(4)
        page.get_by_role("button", name=COMPOSE_LABEL).click(timeout=20000)
        dialog = page.get_by_role("dialog").first
        _type(page, dialog.get_by_role("textbox").first, text)
        if image:
            dialog.locator("input[type=file]").first.set_input_files(image)
            time.sleep(4)
        if screenshot:
            page.screenshot(path=screenshot)
        if dry_run:
            _discard(page)
            return {"status": "dry_run", "url": None}
        dialog.get_by_role("button", name="Post", exact=True).click()
        page.get_by_role("dialog").first.wait_for(state="detached", timeout=60000)
        time.sleep(5)
        return {"status": "posted", "url": _latest_post_url(page, username)}


def reply(profile_id: int, post_url: str, text: str, dry_run: bool = True,
          screenshot: str | None = None) -> dict:
    parse_post_url(post_url)
    text = validate_text(text)
    with browser_for(profile_id) as ctx:
        page = _page(ctx)
        _goto(page, post_url)
        time.sleep(5)
        page.get_by_role("button", name="Reply").first.click(timeout=20000)
        time.sleep(2)
        dialog = page.get_by_role("dialog").first
        _type(page, dialog.get_by_role("textbox").first, text)
        if screenshot:
            page.screenshot(path=screenshot)
        if dry_run:
            _discard(page)
            return {"status": "dry_run"}
        dialog.get_by_role("button", name="Post", exact=True).click()
        page.get_by_role("dialog").first.wait_for(state="detached", timeout=60000)
        return {"status": "replied"}


def main(argv=None):
    import argparse
    import json

    parser = argparse.ArgumentParser(prog="threads_web")
    sub = parser.add_subparsers(dest="cmd", required=True)
    pub = sub.add_parser("publish")
    pub.add_argument("--profile", type=int, required=True)
    pub.add_argument("--username", required=True)
    pub.add_argument("--text-file", required=True)
    pub.add_argument("--image")
    pub.add_argument("--live", action="store_true")
    pub.add_argument("--screenshot")
    rep = sub.add_parser("reply")
    rep.add_argument("--profile", type=int, required=True)
    rep.add_argument("--url", required=True)
    rep.add_argument("--text-file", required=True)
    rep.add_argument("--live", action="store_true")
    rep.add_argument("--screenshot")
    args = parser.parse_args(argv)
    text = Path(args.text_file).read_text(encoding="utf-8")
    if args.cmd == "publish":
        result = publish(args.profile, args.username, text, args.image, not args.live, args.screenshot)
    else:
        result = reply(args.profile, args.url, text, not args.live, args.screenshot)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()