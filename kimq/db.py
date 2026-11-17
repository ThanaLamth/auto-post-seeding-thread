import sqlite3
from datetime import datetime, timezone

from kimq.config import ROOT

DB_PATH = ROOT / "data" / "kimq.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS templates (
    url TEXT PRIMARY KEY,
    title TEXT, description TEXT, prompt TEXT, image_url TEXT, video_url TEXT,
    category TEXT, kind TEXT, author TEXT, author_url TEXT,
    fetched_at TEXT, used_at TEXT
);
CREATE TABLE IF NOT EXISTS posts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    post_key TEXT UNIQUE,
    account TEXT, template_url TEXT, arm TEXT,
    text TEXT, first_reply TEXT, media_path TEXT,
    url TEXT, status TEXT, model TEXT, error TEXT,
    created_at TEXT, posted_at TEXT
);
CREATE TABLE IF NOT EXISTS qc_results (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    post_key TEXT, attempt INTEGER, variant INTEGER, step TEXT, passed INTEGER,
    score REAL, reasons TEXT, created_at TEXT
);
CREATE TABLE IF NOT EXISTS seeding_actions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    post_id INTEGER, step TEXT, account TEXT, run_after TEXT,
    status TEXT, text TEXT, error TEXT, created_at TEXT, done_at TEXT,
    UNIQUE(post_id, step, account)
);
CREATE TABLE IF NOT EXISTS comments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    comment_url TEXT UNIQUE, post_id INTEGER, author_hash TEXT, text_hash TEXT,
    category TEXT, confidence REAL, action TEXT, reply_text TEXT, handled_at TEXT
);
CREATE TABLE IF NOT EXISTS account_state (
    handle TEXT PRIMARY KEY, paused_until TEXT, consecutive_errors INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS metrics (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    post_id INTEGER, checkpoint TEXT, views INTEGER, likes INTEGER, replies INTEGER, reposts INTEGER,
    shares INTEGER, external_replies INTEGER, clicks INTEGER, engagement_rate REAL, reward REAL,
    collected_at TEXT, UNIQUE(post_id, checkpoint)
);
CREATE TABLE IF NOT EXISTS arms (
    name TEXT PRIMARY KEY, description TEXT, status TEXT, source TEXT,
    alpha REAL DEFAULT 1, beta REAL DEFAULT 1, n INTEGER DEFAULT 0,
    created_at TEXT, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS outliers (
    url TEXT PRIMARY KEY, author TEXT, query TEXT, text TEXT, posted_at TEXT,
    likes INTEGER, replies INTEGER, reposts INTEGER, shares INTEGER, score REAL,
    analyzed INTEGER DEFAULT 0, arm TEXT, found_at TEXT
);
CREATE TABLE IF NOT EXISTS learnings (
    id INTEGER PRIMARY KEY AUTOINCREMENT, version INTEGER, rule TEXT, evidence TEXT,
    status TEXT, created_at TEXT
);
CREATE TABLE IF NOT EXISTS research_sources (
    id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT, value TEXT, status TEXT DEFAULT 'active', origin TEXT,
    runs INTEGER DEFAULT 0, outliers INTEGER DEFAULT 0, wins INTEGER DEFAULT 0,
    last_run_at TEXT, last_outlier_at TEXT, added_at TEXT, UNIQUE(kind, value)
);
CREATE TABLE IF NOT EXISTS creator_posts (
    url TEXT PRIMARY KEY, author TEXT, likes INTEGER, replies INTEGER, reposts INTEGER, shares INTEGER,
    posted_at TEXT, seen_at TEXT
);
CREATE TABLE IF NOT EXISTS research_ideas (
    id INTEGER PRIMARY KEY AUTOINCREMENT, week TEXT, kind TEXT, text TEXT, created_at TEXT
);
CREATE TABLE IF NOT EXISTS system_state (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS guardrail_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT, rule TEXT, account TEXT, detail TEXT, created_at TEXT
);
"""


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect(path=None) -> sqlite3.Connection:
    path = path or DB_PATH
    if str(path) != ":memory:":
        DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=30)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(posts)")}
    for column in ("is_holdout", "s2_holdout", "bandit_applied"):
        if column not in columns:
            conn.execute(f"ALTER TABLE posts ADD COLUMN {column} INTEGER DEFAULT 0")
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(outliers)")}
    for column, kind in (("source_id", "INTEGER"), ("ratio", "REAL"), ("tags", "TEXT")):
        if column not in columns:
            conn.execute(f"ALTER TABLE outliers ADD COLUMN {column} {kind}")
    conn.commit()
    return conn


def get_state(conn, key: str, default=None):
    row = conn.execute("SELECT value FROM system_state WHERE key=?", (key,)).fetchone()
    return row["value"] if row else default


def set_state(conn, key: str, value: str) -> None:
    conn.execute("INSERT INTO system_state(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                 (key, value))
    conn.commit()


def log_event(conn, rule: str, account: str | None, detail: str) -> None:
    conn.execute("INSERT INTO guardrail_events(rule,account,detail,created_at) VALUES(?,?,?,?)",
                 (rule, account, detail, now()))
    conn.commit()