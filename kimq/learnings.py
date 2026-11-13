import json
import re

from kimq.brain import BRAIN_PATH
from kimq.db import now

HEADER = "| version | ngày | quy luật | bằng chứng | trạng thái |\n|---|---|---|---|---|"


def current_version(conn) -> int:
    return conn.execute("SELECT COALESCE(MAX(version), 0) FROM learnings").fetchone()[0]


def active(conn) -> list:
    return conn.execute("SELECT * FROM learnings WHERE status='active' ORDER BY version, id").fetchall()


def render(conn) -> str:
    rows = []
    for row in active(conn):
        evidence = json.loads(row["evidence"] or "{}").get("summary", "")
        cells = [str(row["version"]), row["created_at"][:10], row["rule"], evidence, row["status"]]
        rows.append("| " + " | ".join(c.replace("|", "/").replace("\n", " ") for c in cells) + " |")
    return HEADER + ("\n" + "\n".join(rows) if rows else "")


def write_brain(conn, path=None) -> None:
    path = path or BRAIN_PATH
    text = path.read_text(encoding="utf-8")
    head, _, _ = text.partition("## 7. Learnings")
    path.write_text(head + "## 7. Learnings\n\n" + render(conn) + "\n", encoding="utf-8")


def add_version(conn, rules: list[dict], path=None) -> int:
    version = current_version(conn) + 1
    for rule in rules:
        conn.execute("INSERT INTO learnings(version, rule, evidence, status, created_at) VALUES(?,?,?,?,?)",
                     (version, rule["rule"].strip(), json.dumps({"summary": rule.get("evidence", "")}, ensure_ascii=False),
                      "active", now()))
    conn.commit()
    write_brain(conn, path)
    return version


def rollback(conn, path=None) -> int | None:
    version = conn.execute("SELECT MAX(version) FROM learnings WHERE status='active'").fetchone()[0]
    if not version:
        return None
    conn.execute("UPDATE learnings SET status='rolled_back' WHERE version=?", (version,))
    conn.commit()
    write_brain(conn, path)
    return version


def valid_rule(text: str) -> bool:
    return 10 <= len(text) <= 240 and not re.search(r"https?://", text)