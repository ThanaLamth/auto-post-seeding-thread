import random
import re
import time
from contextlib import contextmanager
from pathlib import Path

from kimq import chrome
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


def parse_count(text: str) -> int:
    match = re.search(r"([\d.,]+)\s*([KkMm]?)", text or "")
    if not match:
        return 0
    number = float(match.group(1).replace(",", ""))
    return int(round(number * {"k": 1_000, "m": 1_000_000}.get(match.group(2).lower(), 1)))


ACTIONS_JS = """(container) => {
  const repost = container.querySelector('[role=button][aria-haspopup=dialog]');
  if (!repost) return null;
  let bar = repost.parentElement;
  while (bar && bar.querySelectorAll(':scope [role=button]').length < 4) bar = bar.parentElement;
  const buttons = [...bar.querySelectorAll('[role=button]')];
  const at = buttons.indexOf(repost);
  return buttons.slice(at - 2, at + 2).map(b => b.innerText.trim());
}"""

CARDS_JS = """(limit) => [...document.querySelectorAll('[data-pressable-container]')].slice(0, limit).map(c => {
  const link = [...c.querySelectorAll('a[href*="/post/"]')].map(a => a.href.split('?')[0]).find(h => !h.endsWith('/media'));
  const time = c.querySelector('time');
  const actions = (""" + ACTIONS_JS + """)(c);
  return {url: link || null, time: time ? time.dateTime : null, actions, lines: c.innerText.split('\\n')};
})"""


def card_metrics(actions) -> dict:
    values = [parse_count(a) for a in (actions or [])] + [0, 0, 0, 0]
    return dict(zip(("likes", "replies", "reposts", "shares"), values[:4]))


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

    def post_metrics(self, post_url: str) -> dict:
        _goto(self.page, post_url)
        body = self.page.locator("body").inner_text()
        views = re.search(r"([\d.,]+\s*[KkMm]?)\s+views?", body)
        cards = self.page.evaluate(CARDS_JS, 1)
        metrics = card_metrics(cards[0]["actions"] if cards else None)
        metrics["views"] = parse_count(views.group(1)) if views else 0
        return metrics

    def search(self, query: str, limit: int = 30, scrolls: int = 4) -> list[dict]:
        from urllib.parse import quote

        _goto(self.page, f"{HOME}search?q={quote(query)}&serp_type=default")
        for _ in range(scrolls):
            self.page.mouse.wheel(0, 2500)
            _pause(2, 3.5)
        results = []
        for card in self.page.evaluate(CARDS_JS, limit * 2):
            if not card["url"] or not POST_URL_RE.match(card["url"]):
                continue
            author, _ = parse_post_url(card["url"])
            results.append({"url": card["url"], "author": author, "posted_at": card["time"],
                            "text": clean_reply_lines(card["lines"]), **card_metrics(card["actions"])})
        unique = {r["url"]: r for r in results}
        return list(unique.values())[:limit]

    def profile_posts(self, username: str, limit: int = 25, scrolls: int = 3) -> list[dict]:
        _goto(self.page, f"{HOME}@{username}")
        for _ in range(scrolls):
            self.page.mouse.wheel(0, 2500)
            _pause(2, 3.5)
        results = {}
        for card in self.page.evaluate(CARDS_JS, limit * 2):
            if not card["url"] or not POST_URL_RE.match(card["url"]):
                continue
            author, _ = parse_post_url(card["url"])
            if author.lower() != username.lower():
                continue
            results[card["url"]] = {"url": card["url"], "author": author, "posted_at": card["time"],
                                    "text": clean_reply_lines(card["lines"]), **card_metrics(card["actions"])}
        return list(results.values())[:limit]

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
def session_for(profile_id):
    if chrome.is_chrome(profile_id):
        with file_lock(f"chrome-{chrome.profile_name(profile_id)}"):
            with chrome.browser_for(profile_id) as ctx:
                yield Session(ctx)
        return
    with file_lock(f"genlogin-{profile_id}"):
        with browser_for(profile_id) as ctx:
            yield Session(ctx)


def _profile(value: str):
    return value if chrome.is_chrome(value) else int(value)


def main(argv=None):
    import argparse
    import json

    parser = argparse.ArgumentParser(prog="threads_web")
    sub = parser.add_subparsers(dest="cmd", required=True)
    pub = sub.add_parser("publish")
    pub.add_argument("--profile", type=_profile, required=True)
    pub.add_argument("--username", required=True)
    pub.add_argument("--text-file", required=True)
    pub.add_argument("--image")
    pub.add_argument("--live", action="store_true")
    pub.add_argument("--screenshot")
    rep = sub.add_parser("reply")
    rep.add_argument("--profile", type=_profile, required=True)
    rep.add_argument("--url", required=True)
    rep.add_argument("--text-file", required=True)
    rep.add_argument("--live", action="store_true")
    rep.add_argument("--screenshot")
    read = sub.add_parser("replies")
    read.add_argument("--profile", type=_profile, required=True)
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