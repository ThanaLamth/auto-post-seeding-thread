import json
import math
import random
import re
import statistics
import unicodedata
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone

import yaml

from kimq import bandit, llm
from kimq import brain as brand
from kimq.config import ROOT
from kimq.db import get_state, now, set_state
from kimq.guards import VN, account_paused, kill_switch_on, pause_account
from kimq.notify import logger, notify

VIETNAMESE = re.compile(r"[ăâđêôơưạảấầẩẫậắằẳẵặẹẻẽếềểễệỉịọỏốồổỗộớờởỡợụủứừửữựỳỵỷỹ]", re.I)
WATCHLIST = ROOT / "config" / "watchlist.yaml"


def config() -> dict:
    return brand.load_yaml("research.yaml")


def watchlist() -> list[str]:
    if not WATCHLIST.exists():
        return []
    data = yaml.safe_load(WATCHLIST.read_text(encoding="utf-8")) or {}
    return [str(c).lstrip("@").lower() for c in data.get("creators") or []]


def save_watchlist(handles: list[str]) -> None:
    merged = sorted(set(watchlist()) | {h.lower() for h in handles})
    WATCHLIST.write_text(yaml.safe_dump({"creators": merged}, allow_unicode=True), encoding="utf-8")


def slug(text: str, limit: int = 20) -> str:
    ascii_text = unicodedata.normalize("NFKD", (text or "").replace("đ", "d").replace("Đ", "D"))
    ascii_text = ascii_text.encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9_]", "", re.sub(r"\s+", "_", ascii_text.strip()))[:limit].strip("_")


def _parse(iso: str | None) -> datetime | None:
    return datetime.fromisoformat(iso.replace("Z", "+00:00")) if iso else None


def _days_since(iso: str | None, at: datetime | None = None) -> float:
    moment = _parse(iso)
    if not moment:
        return 9999.0
    return ((at or datetime.now(timezone.utc)) - moment).total_seconds() / 86400


def vietnamese(text: str) -> bool:
    return bool(VIETNAMESE.search(text or ""))


def in_niche(text: str, cfg: dict) -> bool:
    low = (text or "").lower()
    return any(term in low for term in cfg["niche_terms"])


def score(post: dict) -> float:
    return post.get("likes", 0) + 2 * post.get("replies", 0) + 3 * (post.get("reposts", 0) + post.get("shares", 0))


def is_outlier(post: dict, cfg: dict, at: datetime | None = None) -> bool:
    if _days_since(post.get("posted_at"), at) > cfg["max_age_days"] and post.get("posted_at"):
        return False
    spread = post.get("reposts", 0) + post.get("shares", 0)
    return post.get("likes", 0) >= cfg["min_likes"] or spread >= cfg["min_spread"]


def creator_median(conn, author: str, cfg: dict) -> float | None:
    likes = [r[0] for r in conn.execute("SELECT likes FROM creator_posts WHERE author=? ORDER BY posted_at DESC LIMIT 30",
                                        (author.lower(),))]
    if len(likes) < cfg["min_creator_posts"]:
        return None
    return max(statistics.median(likes), 1)


def outlier_ratio(conn, post: dict, cfg: dict, at: datetime | None = None) -> float | None:
    if post.get("posted_at") and _days_since(post["posted_at"], at) > cfg["max_age_days"]:
        return None
    median = creator_median(conn, post["author"], cfg)
    if median is None:
        return 0.0 if is_outlier(post, cfg, at) else None
    ratio = post.get("likes", 0) / median
    if ratio >= cfg["ratio_min"] and post.get("likes", 0) >= cfg["ratio_min_likes"]:
        return round(ratio, 1)
    return None


def add_source(conn, kind: str, value: str, origin: str, status: str = "active") -> bool:
    value = value.strip().lstrip("@")
    value = value.lower() if kind == "creator" else value
    if not value:
        return False
    cursor = conn.execute("""INSERT OR IGNORE INTO research_sources(kind, value, status, origin, added_at)
                             VALUES(?,?,?,?,?)""", (kind, value, status, origin, now()))
    conn.commit()
    return cursor.rowcount == 1


def count_sources(conn, kind: str, statuses=("active", "cooldown")) -> int:
    marks = ",".join("?" * len(statuses))
    return conn.execute(f"SELECT COUNT(*) FROM research_sources WHERE kind=? AND status IN ({marks})",
                        (kind, *statuses)).fetchone()[0]


def sync_sources(conn, cfg: dict) -> None:
    for keyword in cfg["keywords"]:
        add_source(conn, "keyword", keyword, "config")
    for handle in watchlist():
        add_source(conn, "creator", handle, "watchlist")


def _priority(row, rng) -> float:
    return rng.betavariate(1 + row["outliers"] + 2 * row["wins"], 1 + max(row["runs"] - row["outliers"], 0))


def pick_sources(conn, cfg: dict, rng=random, at: datetime | None = None) -> list:
    picked = []
    for kind, count in (("keyword", cfg["keywords_per_day"]), ("creator", cfg["creators_per_day"])):
        rows = conn.execute("SELECT * FROM research_sources WHERE kind=? AND status IN ('active','cooldown')",
                            (kind,)).fetchall()
        eligible = [r for r in rows if _days_since(r["last_run_at"], at) >= 0.8 and
                    (r["status"] == "active" or _days_since(r["last_run_at"], at) >= cfg["cooldown_every_days"])]
        picked += sorted(eligible, key=lambda r: -_priority(r, rng))[:count]
    return picked


def usage_key(at: datetime | None = None) -> str:
    return "research_fetched_" + (at or datetime.now(timezone.utc)).astimezone(VN).strftime("%Y-%m")


def budget_left(conn, cfg: dict) -> int:
    return cfg["monthly_post_budget"] - int(get_state(conn, usage_key(), "0"))


def _store_posts(conn, posts: list[dict]) -> None:
    for post in posts:
        conn.execute("""INSERT INTO creator_posts(url, author, likes, replies, reposts, shares, posted_at, seen_at)
                        VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(url) DO UPDATE SET likes=excluded.likes,
                        replies=excluded.replies, reposts=excluded.reposts, shares=excluded.shares,
                        seen_at=excluded.seen_at""",
                     (post["url"], post["author"].lower(), post.get("likes", 0), post.get("replies", 0),
                      post.get("reposts", 0), post.get("shares", 0), post.get("posted_at"), now()))


def collect(conn, session, cfg: dict, sources, at: datetime | None = None) -> dict:
    from kimq.threads_web import AccountBlocked

    ecosystem = {a["handle"].lower() for a in brand.accounts()}
    found = fetched = discovered = 0
    for source in sources:
        try:
            if source["kind"] == "creator":
                posts = session.profile_posts(source["value"], limit=cfg["per_creator"])
            else:
                posts = session.search(source["value"], limit=cfg["per_query"])
        except AccountBlocked:
            raise
        except Exception as error:
            logger().warning("research source %s failed: %s", source["value"], error)
            continue
        fetched += len(posts)
        _store_posts(conn, posts)
        hits = 0
        for post in posts:
            author = post["author"].lower()
            if author in ecosystem:
                continue
            if source["kind"] == "creator" and not in_niche(post.get("text"), cfg):
                continue
            ratio = outlier_ratio(conn, post, cfg, at)
            if ratio is None:
                continue
            cursor = conn.execute("""INSERT OR IGNORE INTO outliers(url, author, query, text, posted_at, likes, replies,
                                     reposts, shares, score, found_at, source_id, ratio) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                                  (post["url"], author, source["value"], (post.get("text") or "")[:1500],
                                   post.get("posted_at"), post.get("likes", 0), post.get("replies", 0),
                                   post.get("reposts", 0), post.get("shares", 0), score(post), now(), source["id"], ratio))
            hits += cursor.rowcount
            if (source["kind"] == "keyword" and vietnamese(post.get("text"))
                    and count_sources(conn, "creator") < cfg["max_creators"]):
                discovered += int(add_source(conn, "creator", author, "discovered"))
        conn.execute("""UPDATE research_sources SET runs=runs+1, outliers=outliers+?, last_run_at=?,
                        last_outlier_at=CASE WHEN ?>0 THEN ? ELSE last_outlier_at END WHERE id=?""",
                     (hits, now(), hits, now(), source["id"]))
        conn.commit()
        found += hits
    set_state(conn, usage_key(at), str(int(get_state(conn, usage_key(at), "0")) + fetched))
    return {"outliers": found, "fetched": fetched, "discovered": discovered}


def refresh_statuses(conn, cfg: dict, at: datetime | None = None) -> None:
    rows = conn.execute("SELECT * FROM research_sources WHERE status IN ('active','cooldown') AND runs>=?",
                        (cfg["min_runs_before_judge"],)).fetchall()
    for row in rows:
        idle = _days_since(row["last_outlier_at"] or row["added_at"], at)
        status = "active"
        if idle >= cfg["retire_after_days"]:
            status = "retired"
        elif idle >= cfg["cooldown_after_days"]:
            status = "cooldown"
        if status == "retired" and row["kind"] == "keyword" and count_sources(conn, "keyword") <= cfg["min_keywords"]:
            status = "cooldown"
        if status != row["status"]:
            conn.execute("UPDATE research_sources SET status=? WHERE id=?", (status, row["id"]))
    conn.commit()


def credit_wins(conn) -> None:
    conn.execute("""UPDATE research_sources SET wins=(SELECT COUNT(DISTINCT o.arm) FROM outliers o
                    JOIN arms a ON a.name=o.arm WHERE o.source_id=research_sources.id AND a.status='active'
                    AND a.source!='seed')""")
    conn.commit()


TAG_SYSTEM = """Bạn phân loại bài Threads viral. Chỉ phân tích CẤU TRÚC (hook, format, góc tiếp cận), không chép lời.
Chỉ trả về JSON hợp lệ."""
TAG_USER = """Bài ({likes} like, {replies} reply, {spread} repost/share, gấp {ratio}x mức thường của tác giả, 0 = chưa rõ):
{text}

Trả về: {{"hook_type": "snake_case không dấu", "format": "anh|carousel|video|text", "topic": "chủ đề ngắn",
"cta": "lời kêu gọi hoặc none", "length": "ngan|vua|dai", "emotion": "cảm xúc chính",
"formula": "công thức 1 câu tổng quát, không nhắc tên người hay thương hiệu"}}"""


def tag(conn, cfg: dict, client=None) -> int:
    rows = conn.execute("""SELECT * FROM outliers WHERE tags IS NULL ORDER BY COALESCE(ratio,0) DESC, score DESC
                           LIMIT ?""", (cfg["tag_per_day"],)).fetchall()
    tagged = 0
    for row in rows:
        try:
            result, _ = llm.chat("tagger", TAG_SYSTEM, TAG_USER.format(
                likes=row["likes"], replies=row["replies"], spread=row["reposts"] + row["shares"],
                ratio=row["ratio"] or 0, text=row["text"][:800]), as_json=True, temperature=0.2, max_tokens=400,
                client=client)
        except Exception as error:
            logger().warning("research tag failed: %s", error)
            break
        if not isinstance(result, dict) or not result.get("formula"):
            result = {"formula": "", "invalid": True}
        conn.execute("UPDATE outliers SET tags=? WHERE url=?", (json.dumps(result, ensure_ascii=False), row["url"]))
        conn.commit()
        tagged += 1
    return tagged


def _tagged(conn, days: int) -> list:
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat(timespec="seconds")
    rows = conn.execute("""SELECT * FROM outliers WHERE tags IS NOT NULL AND found_at>=?
                           ORDER BY COALESCE(ratio,0) DESC, score DESC""", (since,)).fetchall()
    return [(row, json.loads(row["tags"])) for row in rows if not json.loads(row["tags"]).get("invalid")]


def inspiration(conn, limit: int = 3, days: int = 21) -> str:
    formulas = [tags["formula"] for _, tags in _tagged(conn, days)[:limit] if tags.get("formula")]
    if not formulas:
        return ""
    return "\nCông thức đang viral trong ngách (chỉ tham khảo cấu trúc, không chép):\n" + "\n".join(f"- {f}" for f in formulas)


SYNTH_SYSTEM = """Bạn là trưởng nhóm nghiên cứu content Threads cho KimQ Studio (tạo ảnh/video AI bằng câu lệnh tiếng Việt).
Chỉ rút ra CẤU TRÚC, không chép lời, không bịa số liệu. Chỉ trả về JSON hợp lệ."""
SYNTH_USER = """Thống kê nhãn các bài viral {days} ngày qua:
{stats}

Top công thức (i = chỉ số):
{top}

Bảng xếp hạng hook hiện tại của KimQ:
{leaderboard}

Keyword đang theo dõi: {keywords}

Đề xuất:
- tối đa {limit} kiểu hook MỚI không trùng hook đã có. name: snake_case không dấu ≤20 ký tự. description: hướng dẫn viết hook ≤160 ký tự,
  hợp Brand Brain (không giật tít sai sự thật, không hứa hẹn). Bài KimQ luôn kèm ảnh kết quả + trích câu lệnh tiếng Việt.
- 3-5 chủ đề nên khai thác tuần này.
- tối đa 3 keyword tìm kiếm mới (tiếng Việt).
- tối đa 5 handle creator nên theo dõi, CHỈ chọn trong danh sách tác giả: {authors}
Trả về: {{"arms": [{{"name": "...", "description": "...", "inspired_by": [0]}}], "topics": ["..."], "keywords": ["..."], "creators": ["..."]}}"""


def synth_due(conn, cfg: dict) -> bool:
    return _days_since(get_state(conn, "research_synth_at")) >= cfg["synth_every_days"]


def synthesize(conn, cfg: dict, client=None) -> dict | None:
    items = _tagged(conn, cfg["synth_window_days"])
    if len(items) < cfg["synth_min_tagged"]:
        return None
    stats = {field: Counter(tags.get(field, "?") for _, tags in items).most_common(6)
             for field in ("hook_type", "format", "topic", "emotion", "length")}
    top = items[:10]
    candidates = conn.execute("SELECT COUNT(*) FROM arms WHERE status='candidate'").fetchone()[0]
    room = max(0, min(cfg["max_new_arms"], cfg["max_candidates"] - candidates))
    authors = sorted({row["author"] for row, _ in items})
    keywords = [r["value"] for r in conn.execute(
        "SELECT value FROM research_sources WHERE kind='keyword' AND status!='retired'")]
    result, _ = llm.chat("research", SYNTH_SYSTEM, SYNTH_USER.format(
        days=cfg["synth_window_days"], stats=json.dumps(stats, ensure_ascii=False),
        top=json.dumps([{"i": i, "formula": t.get("formula"), "hook_type": t.get("hook_type"), "format": t.get("format"),
                         "likes": r["likes"], "ratio": r["ratio"]} for i, (r, t) in enumerate(top)], ensure_ascii=False),
        leaderboard=json.dumps(bandit.leaderboard(conn), ensure_ascii=False), keywords=", ".join(keywords),
        limit=room, authors=", ".join(authors[:60])), as_json=True, temperature=0.5, max_tokens=2500, client=client)
    added = []
    for arm in (result.get("arms") or [])[:room]:
        name = slug(arm.get("name") or "")
        description = (arm.get("description") or "").strip()[:200]
        if not name or not description:
            continue
        urls = [top[i][0]["url"] for i in arm.get("inspired_by") or [] if isinstance(i, int) and 0 <= i < len(top)]
        if bandit.add_candidate(conn, name, description, json.dumps(urls)):
            added.append(name)
            for url in urls:
                conn.execute("UPDATE outliers SET arm=? WHERE url=? AND arm IS NULL", (name, url))
    week = datetime.now(timezone.utc).astimezone(VN).strftime("%G-W%V")
    topics = [str(t).strip()[:200] for t in (result.get("topics") or [])[:5] if str(t).strip()]
    for topic in topics:
        conn.execute("INSERT INTO research_ideas(week, kind, text, created_at) VALUES(?,?,?,?)", (week, "topic", topic, now()))
    new_keywords = [k for k in (result.get("keywords") or [])[:3]
                    if isinstance(k, str) and count_sources(conn, "keyword") < cfg["max_keywords"]
                    and add_source(conn, "keyword", k, "llm")]
    new_creators = [c for c in (result.get("creators") or [])[:5]
                    if isinstance(c, str) and c.lstrip("@").lower() in authors
                    and count_sources(conn, "creator") < cfg["max_creators"] and add_source(conn, "creator", c, "llm")]
    conn.execute(f"UPDATE outliers SET analyzed=1 WHERE url IN ({','.join('?' * len(items))})", [r["url"] for r, _ in items])
    conn.commit()
    set_state(conn, "research_synth_at", now())
    return {"new_arms": added, "topics": topics, "new_keywords": new_keywords, "new_creators": new_creators}


def discover(conn, session, cfg: dict, top: int = 30) -> list[dict]:
    ecosystem = {a["handle"].lower() for a in brand.accounts()}
    stats = defaultdict(lambda: {"queries": set(), "posts": 0, "max_likes": 0, "likes": 0, "vn": 0, "niche": 0})
    fetched = 0
    for keyword in cfg["keywords"] + cfg.get("discover_extra", []):
        try:
            posts = session.search(keyword, limit=30)
        except Exception as error:
            logger().warning("discover %s failed: %s", keyword, error)
            continue
        fetched += len(posts)
        _store_posts(conn, posts)
        for post in posts:
            author = post["author"].lower()
            if author in ecosystem:
                continue
            item = stats[author]
            item["queries"].add(keyword)
            item["posts"] += 1
            item["likes"] += post.get("likes", 0)
            item["max_likes"] = max(item["max_likes"], post.get("likes", 0))
            item["vn"] += int(vietnamese(post.get("text")))
            item["niche"] += int(in_niche(post.get("text"), cfg))
        conn.commit()
    set_state(conn, usage_key(), str(int(get_state(conn, usage_key(), "0")) + fetched))
    ranked = []
    for author, item in stats.items():
        if not item["vn"] or not item["niche"]:
            continue
        rank = 2 * len(item["queries"]) + item["posts"] + math.log10(1 + item["max_likes"])
        ranked.append({"handle": author, "rank": round(rank, 1), "queries": len(item["queries"]),
                       "posts": item["posts"], "max_likes": item["max_likes"]})
    ranked.sort(key=lambda r: -r["rank"])
    chosen = ranked[:top]
    for item in chosen:
        add_source(conn, "creator", item["handle"], "discover")
    save_watchlist([item["handle"] for item in chosen])
    return chosen


def _reader(conn, cfg: dict) -> tuple[str, int]:
    if cfg.get("reader_profile"):
        return cfg.get("reader_handle", "reader"), cfg["reader_profile"]
    seeders = [a for a in brand.accounts("seeder") if not account_paused(conn, a["handle"])]
    account = seeders[0] if seeders else brand.accounts("main")[0]
    return account["handle"], account["genlogin_profile"]


def run(conn, client=None, session_factory=None, rng=random, force_synth: bool = False,
        discover_top: int = 0) -> dict:
    from kimq.threads_web import AccountBlocked, session_for

    session_factory = session_factory or session_for
    if kill_switch_on(conn):
        return {}
    cfg = config()
    sync_sources(conn, cfg)
    result = {"fetched": 0, "outliers": 0, "discovered": 0}
    handle, profile = _reader(conn, cfg)
    sources = pick_sources(conn, cfg, rng) if budget_left(conn, cfg) > 0 else []
    if sources or discover_top:
        try:
            with session_factory(profile) as session:
                if discover_top:
                    result["creators"] = discover(conn, session, cfg, discover_top)
                if sources:
                    result.update(collect(conn, session, cfg, sources))
        except AccountBlocked as error:
            pause_account(conn, handle, brand.guardrails()["pause_hours"], f"blocked: {error}")
            notify(f"[KimQ] @{handle} bị checkpoint khi research - đã tạm dừng acc.")
        except Exception as error:
            logger().warning("research collect failed: %s", error)
    refresh_statuses(conn, cfg)
    credit_wins(conn)
    result["tagged"] = tag(conn, cfg, client)
    synth = None
    if force_synth or synth_due(conn, cfg):
        try:
            synth = synthesize(conn, cfg, client)
        except Exception as error:
            logger().warning("research synth failed: %s", error)
    if synth:
        result.update(synth)
    if result["outliers"] or synth:
        lines = [f"[KimQ] Research: {result['outliers']} bài viral mới, {result['fetched']} bài đã quét, "
                 f"{result.get('discovered', 0)} creator mới."]
        if synth:
            lines.append(f"Hook thử nghiệm: {', '.join(synth['new_arms']) or 'không'}")
            lines.append("Chủ đề tuần: " + "; ".join(synth["topics"]))
        notify("\n".join(lines))
    return result


def sources_table(conn) -> list[dict]:
    return [dict(r) for r in conn.execute("""SELECT kind, value, status, origin, runs, outliers, wins, last_outlier_at
                                             FROM research_sources ORDER BY kind, status, outliers DESC, value""")]