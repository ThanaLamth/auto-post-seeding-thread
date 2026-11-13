import random
import re
import time
from contextlib import contextmanager
from pathlib import Path

from kimq.genlogin import browser_for
from kimq.lock import file_lock

HOME = "https://www.threads.com/"
COMPOSE_LABEL = "Empty text field. Type to compose a new post."
MAX_CHARS = 500
POST_URL_RE = re.compile(r"https://www\.threads\.(?:com|net)/@([\w.]+)/post/([\w-]+)")
BLOCK_MARKERS = ("/login", "checkpoint", "suspended", "/challenge", "accounts/disabled")


class AccountBlocked(RuntimeError):
    pass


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


def clean_reply_lines(lines: list[str]) -> str:
    body = [l for l in lines[2:] if l.strip() and not re.fullmatch(r"[\d.,KkMm]+|Translate|Author|·", l.strip())]
    return "\n".join(body).strip()


def _pause(low=1.0, high=2.5):
    time.sleep(random.uniform(low, high))


def _check_blocked(page):
    url = page.url.lower()
    if any(marker in url for marker in BLOCK_MARKERS):
        raise AccountBlocked(page.url)


def _goto(page, url, attempts=3):
    for attempt in range(attempts):
        try:
            page.goto(url, wait_until="load", timeout=60000)
            _pause(4, 6)
            _check_blocked(page)
            return
        except AccountBlocked:
            raise
        except Exception:
            if attempt == attempts - 1:
                raise
            time.sleep(5)


def _type(page, locator, text):
    locator.click()
    _pause(0.5, 1.2)
    for index, line in enumerate(text.split("\n")):
        if index:
            page.keyboard.press("Shift+Enter")
        if line:
            page.keyboard.insert_text(line)
        _pause(0.2, 0.6)


def _discard(page):
    page.keyboard.press("Escape")
    time.sleep(1)
    discard = page.get_by_role("button", name="Discard")
    if discard.count():
        discard.first.click()


def _submit(page, dialog):
    dialog.get_by_role("button", name="Post", exact=True).click()
    page.get_by_role("dialog").first.wait_for(state="detached", timeout=90000)
    _pause(3, 5)


class Session:
    def __init__(self, ctx):
        self.page = ctx.new_page()

    def latest_post_url(self, username: str) -> str | None:
        _goto(self.page, f"{HOME}@{username}")
        for href in self.page.locator(f'a[href*="/@{username}/post/"]').evaluate_all("els=>els.map(e=>e.href)"):
            try:
                parse_post_url(href)
                return href.split("?")[0]
            except ValueError:
                continue
        return None

    def publish(self, username: str, text: str, image: str | None = None, dry_run: bool = True,
                screenshot: str | None = None) -> dict:
        text = validate_text(text)
        if image and not Path(image).is_file():
            raise FileNotFoundError(image)
        page = self.page
        before = None if dry_run else self.latest_post_url(username)
        _goto(page, HOME)
        page.get_by_role("button", name=COMPOSE_LABEL).click(timeout=20000)
        _pause()
        dialog = page.get_by_role("dialog").first
        _type(page, dialog.get_by_role("textbox").first, text)
        if image:
            dialog.locator("input[type=file]").first.set_input_files(image)
            _pause(4, 6)
        if screenshot:
            page.screenshot(path=screenshot)
        if dry_run:
            _discard(page)
            return {"status": "dry_run", "url": None}
        _submit(page, dialog)
        url = self.latest_post_url(username)
        if not url or url == before:
            return {"status": "unconfirmed", "url": url}
        return {"status": "posted", "url": url}

    def reply(self, post_url: str, text: str, dry_run: bool = True, screenshot: str | None = None) -> dict:
        parse_post_url(post_url)
        text = validate_text(text)
        page = self.page
        _goto(page, post_url)
        page.get_by_role("button", name="Reply").first.click(timeout=20000)
        _pause(1.5, 2.5)
        dialog = page.get_by_role("dialog").first
        _type(page, dialog.get_by_role("textbox").first, text)
        if screenshot:
            page.screenshot(path=screenshot)
        if dry_run:
            _discard(page)
            return {"status": "dry_run"}
        _submit(page, dialog)
        return {"status": "replied"}

    def read_replies(self, post_url: str) -> list[dict]:
        _goto(self.page, post_url)
        own = post_url.split("?")[0]
        items = self.page.evaluate("""() => [...document.querySelectorAll('[data-pressable-container]')].map(c => ({
            links: [...c.querySelectorAll('a[href*="/post/"]')].map(a => a.href.split('?')[0]),
            lines: c.innerText.split('\\n')
        }))""")
        replies = []
        for item in items:
            links = [l for l in item["links"] if POST_URL_RE.match(l) and l != own]
            if not links:
                continue
            author, _ = parse_post_url(links[0])
            replies.append({"url": links[0], "author": author, "text": clean_reply_lines(item["lines"])})
        return replies


@contextmanager
def session_for(profile_id: int):
    with file_lock(f"genlogin-{profile_id}"):
        with browser_for(profile_id) as ctx:
            yield Session(ctx)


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
    read = sub.add_parser("replies")
    read.add_argument("--profile", type=int, required=True)
    read.add_argument("--url", required=True)
    args = parser.parse_args(argv)
    with session_for(args.profile) as session:
        if args.cmd == "publish":
            text = Path(args.text_file).read_text(encoding="utf-8")
            result = session.publish(args.username, text, args.image, not args.live, args.screenshot)
        elif args.cmd == "reply":
            text = Path(args.text_file).read_text(encoding="utf-8")
            result = session.reply(args.url, text, not args.live, args.screenshot)
        else:
            result = session.read_replies(args.url)
    print(json.dumps(result, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()