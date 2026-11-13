import json
from contextlib import contextmanager
from types import SimpleNamespace


class FakeLLM:
    def __init__(self, handlers):
        self.handlers = handlers
        self.calls = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))

    def create(self, model, messages, **kwargs):
        system = messages[0]["content"]
        self.calls.append((model, system[:40]))
        for key, handler in self.handlers.items():
            if key in system:
                content = handler(model, messages[1]["content"])
                if isinstance(content, Exception):
                    raise content
                if not isinstance(content, str):
                    content = json.dumps(content, ensure_ascii=False)
                return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content))])
        raise AssertionError(f"unexpected prompt {system[:60]}")


class FakeSession:
    def __init__(self, post_url="https://www.threads.com/@kimqtech/post/ABC123", replies=None):
        self.post_url = post_url
        self.published = []
        self.replied = []
        self.replies = replies or []

    def publish(self, username, text, image=None, dry_run=True, screenshot=None):
        self.published.append((username, text, image, dry_run))
        return {"status": "dry_run", "url": None} if dry_run else {"status": "posted", "url": self.post_url}

    def reply(self, url, text, dry_run=True, screenshot=None):
        self.replied.append((url, text, dry_run))
        return {"status": "replied"}

    def read_replies(self, url):
        return self.replies


def factory(session):
    @contextmanager
    def make(profile_id):
        yield session
    return make


TEMPLATE = {
    "url": "https://studio.kimq.tech/mau/chan-dung-hoodie-hong-8b53db",
    "title": "Chân dung hoodie hồng",
    "description": "Chân dung trong cửa hàng tiện lợi về đêm",
    "prompt": "Ảnh chân dung siêu chân thực trong cửa hàng tiện lợi",
    "image_url": "https://studio.kimq.tech/kq/api/x.webp",
    "video_url": None,
    "category": "Chân dung, ảnh cá nhân",
    "kind": "image",
    "author": None,
    "author_url": None,
}