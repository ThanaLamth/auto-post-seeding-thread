import random
from datetime import datetime, timezone

from kimq.db import now
from kimq.writer import HOOK_TYPES

BASELINE = "ket_qua"
MAX_ACTIVE = 6
CANDIDATE_SHARE = 0.2
HOLDOUT_SHARE = 0.1
DECAY = 0.97
PROMOTE_AFTER = 3
RETIRE_AFTER = 8
RETIRE_BELOW = 0.2


def ensure_arms(conn) -> None:
    for name, description in HOOK_TYPES.items():
        conn.execute("""INSERT OR IGNORE INTO arms(name, description, status, source, created_at, updated_at)
                        VALUES(?,?,?,?,?,?)""", (name, description, "active", "seed", now(), now()))
    conn.commit()


def arms(conn, status: str | None = None) -> list:
    ensure_arms(conn)
    if status:
        return conn.execute("SELECT * FROM arms WHERE status=? ORDER BY name", (status,)).fetchall()
    return conn.execute("SELECT * FROM arms ORDER BY name").fetchall()


def choose(conn, rng=random) -> dict:
    active = arms(conn, "active")
    candidates = arms(conn, "candidate")
    roll = rng.random()
    if roll < HOLDOUT_SHARE:
        row = conn.execute("SELECT * FROM arms WHERE name=?", (BASELINE,)).fetchone()
        return {"name": row["name"], "description": row["description"], "holdout": True}
    if candidates and roll < HOLDOUT_SHARE + CANDIDATE_SHARE:
        row = rng.choice(candidates)
        return {"name": row["name"], "description": row["description"], "holdout": False}
    best = max(active, key=lambda r: rng.betavariate(r["alpha"], r["beta"]))
    return {"name": best["name"], "description": best["description"], "holdout": False}


def _decayed(value: float, days: float) -> float:
    return 1 + (value - 1) * (DECAY ** max(days, 0))


def update(conn, name: str, win: bool) -> None:
    ensure_arms(conn)
    row = conn.execute("SELECT * FROM arms WHERE name=?", (name,)).fetchone()
    if not row:
        return
    days = 0.0
    if row["updated_at"]:
        days = (datetime.now(timezone.utc) - datetime.fromisoformat(row["updated_at"])).total_seconds() / 86400
    alpha = _decayed(row["alpha"], days) + (1 if win else 0)
    beta = _decayed(row["beta"], days) + (0 if win else 1)
    n = row["n"] + 1
    status = row["status"]
    active_count = conn.execute("SELECT COUNT(*) FROM arms WHERE status='active'").fetchone()[0]
    if status == "candidate" and n >= PROMOTE_AFTER and active_count < MAX_ACTIVE:
        status = "active"
    if status == "active" and name != BASELINE and n >= RETIRE_AFTER and alpha / (alpha + beta) < RETIRE_BELOW:
        status = "retired"
    conn.execute("UPDATE arms SET alpha=?, beta=?, n=?, status=?, updated_at=? WHERE name=?",
                 (alpha, beta, n, status, now(), name))
    conn.commit()


def add_candidate(conn, name: str, description: str, source: str) -> bool:
    ensure_arms(conn)
    cursor = conn.execute("""INSERT OR IGNORE INTO arms(name, description, status, source, created_at, updated_at)
                             VALUES(?,?,?,?,?,?)""", (name, description, "candidate", source, now(), now()))
    conn.commit()
    return cursor.rowcount == 1


def leaderboard(conn) -> list[dict]:
    return [{"name": r["name"], "status": r["status"], "n": r["n"],
             "p_win": round(r["alpha"] / (r["alpha"] + r["beta"]), 2)}
            for r in sorted(arms(conn), key=lambda r: -r["alpha"] / (r["alpha"] + r["beta"]))]