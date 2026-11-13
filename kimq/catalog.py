import json
import random
import re

import requests

from kimq.db import now

SITE = "https://studio.kimq.tech"
TEMPLATE_RE = re.compile(r"^https://studio\.kimq\.tech/mau/[a-z0-9-]+-[0-9a-f]{6}$")


def sitemap_urls(session=requests) -> list[str]:
    xml = session.get(f"{SITE}/sitemap.xml", timeout=30).text
    return [u for u in re.findall(r"<loc>(.*?)</loc>", xml) if TEMPLATE_RE.match(u)]


def parse_template(html: str, url: str) -> dict:
    match = re.search(r'<script type="application/ld\+json">(.*?)</script>', html, re.S)
    if not match:
        raise ValueError(f"no ld+json at {url}")
    graph = json.loads(match.group(1))["@graph"]
    work = next(item for item in graph if item.get("@type") == "CreativeWork")
    video = next((item for item in graph if item.get("@type") == "VideoObject"), None)
    crumbs = next((item for item in graph if item.get("@type") == "BreadcrumbList"), {"itemListElement": []})
    category = next((c["name"] for c in crumbs["itemListElement"] if c.get("position") == 3), "")
    author = work.get("author") or {}
    return {
        "url": url,
        "title": work.get("name", ""),
        "description": work.get("description", ""),
        "prompt": work.get("text", ""),
        "image_url": work.get("image", ""),
        "video_url": video.get("contentUrl") if video else None,
        "category": category,
        "kind": "video" if video else "image",
        "author": author.get("name"),
        "author_url": author.get("url"),
    }


def sync(conn, session=requests) -> int:
    urls = sitemap_urls(session)
    conn.executemany("INSERT OR IGNORE INTO templates(url) VALUES(?)", [(u,) for u in urls])
    conn.commit()
    return len(urls)


def fetch(conn, url: str, session=requests) -> dict:
    data = parse_template(session.get(url, timeout=30).text, url)
    conn.execute(
        """UPDATE templates SET title=:title, description=:description, prompt=:prompt, image_url=:image_url,
           video_url=:video_url, category=:category, kind=:kind, author=:author, author_url=:author_url,
           fetched_at=:fetched_at WHERE url=:url""",
        {**data, "fetched_at": now()},
    )
    conn.commit()
    return data


def pick(conn, kind: str | None = None, avoid_categories: list[str] | None = None,
         session=requests, rng=random, tries: int = 25) -> dict:
    rows = [r["url"] for r in conn.execute("SELECT url FROM templates WHERE used_at IS NULL")]
    if not rows:
        raise RuntimeError("no unused templates; run catalog sync")
    rng.shuffle(rows)
    fallback = None
    for url in rows[:tries]:
        try:
            data = fetch(conn, url, session)
        except Exception:
            continue
        if not data["prompt"] or not data["image_url"]:
            continue
        if kind and data["kind"] != kind:
            continue
        if avoid_categories and data["category"] in avoid_categories:
            fallback = fallback or data
            continue
        return data
    if fallback:
        return fallback
    raise RuntimeError("could not pick a template")


def mark_used(conn, url: str) -> None:
    conn.execute("UPDATE templates SET used_at=? WHERE url=?", (now(), url))
    conn.commit()