import random
from datetime import datetime, timedelta, timezone

import pytest

from kimq import analyst, bandit, learnings, optimizer, researcher
from kimq.db import connect, get_state
from kimq.threads_web import card_metrics, parse_count
from tests.fakes import FakeLLM, factory


@pytest.fixture
def conn():
    return connect(":memory:")


def add_post(conn, key, hours_ago, arm="ket_qua", holdout=0):
    posted = (datetime.now(timezone.utc) - timedelta(hours=hours_ago)).isoformat(timespec="seconds")
    cur = conn.execute("""INSERT INTO posts(post_key, account, arm, text, url, status, posted_at, created_at, is_holdout)
                          VALUES(?,?,?,?,?,?,?,?,?)""",
                       (key, "kimqtech", arm, f"bài {key}", f"https://www.threads.com/@kimqtech/post/{key}", "posted",
                        posted, posted, holdout))
    conn.commit()
    return cur.lastrowid


def add_metric(conn, post_id, views, er, checkpoint="48h", reward=None):
    conn.execute("""INSERT INTO metrics(post_id, checkpoint, views, likes, replies, reposts, shares, external_replies,
                    engagement_rate, reward, collected_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                 (post_id, checkpoint, views, 0, 0, 0, 0, 0, er, reward, datetime.now(timezone.utc).isoformat()))
    conn.commit()


def test_parse_count():
    assert parse_count("70.6K") == 70600 and parse_count("1.2M") == 1200000
    assert parse_count("730") == 730 and parse_count("") == 0
    assert card_metrics(["730", "60", "", "394"]) == {"likes": 730, "replies": 60, "reposts": 0, "shares": 394}


def test_bandit_learns_winner():
    db = connect(":memory:")
    for _ in range(10):
        bandit.update(db, "meo", True)
        bandit.update(db, "cau_hoi", False)
    rng = random.Random(1)
    picks = [bandit.choose(db, rng)["name"] for _ in range(300)]
    assert picks.count("meo") > picks.count("cau_hoi") * 5
    assert sum(1 for _ in picks) == 300


def test_candidate_promotion_and_retire(conn):
    assert bandit.add_candidate(conn, "so_sanh", "so sánh trước/sau", "[]")
    assert not bandit.add_candidate(conn, "so_sanh", "x", "[]")
    for _ in range(3):
        bandit.update(conn, "so_sanh", True)
    assert conn.execute("SELECT status FROM arms WHERE name='so_sanh'").fetchone()[0] == "active"
    for _ in range(12):
        bandit.update(conn, "cau_hoi", False)
    assert conn.execute("SELECT status FROM arms WHERE name='cau_hoi'").fetchone()[0] == "retired"
    for _ in range(12):
        bandit.update(conn, "ket_qua", False)
    assert conn.execute("SELECT status FROM arms WHERE name='ket_qua'").fetchone()[0] == "active"


def test_reward_needs_history_then_scores(conn):
    ids = [add_post(conn, f"k{i}", 100 - i) for i in range(5)]
    for i, pid in enumerate(ids[:-1]):
        add_metric(conn, pid, 100 + i, 0.05)
    add_metric(conn, ids[-1], 400, 0.2)
    assert analyst.compute_reward(conn, ids[-1], "48h") > 0
    lonely = connect(":memory:")
    pid = add_post(lonely, "x", 50)
    add_metric(lonely, pid, 10, 0.1)
    assert analyst.compute_reward(lonely, pid, "48h") is None


def test_due_checkpoints(conn):
    add_post(conn, "a", 30)
    add_post(conn, "b", 5)
    due = [(p["post_key"], c) for p, c in analyst.due_checkpoints(conn)]
    assert due == [("a", "24h")]


def test_analyst_collects_with_external_replies(conn):
    pid = add_post(conn, "a", 50)
    conn.execute("INSERT INTO seeding_actions(post_id, step, account, status) VALUES(?,?,?,?)", (pid, "S2", "mew", "done"))
    conn.commit()

    class Metrics:
        def post_metrics(self, url):
            return {"views": 200, "likes": 10, "replies": 5, "reposts": 1, "shares": 2}
    rows = analyst.run(conn, session_factory=factory(Metrics()))
    assert {r["checkpoint"] for r in rows} == {"24h", "48h"}
    assert rows[0]["external_replies"] == 3


def test_optimizer_applies_rewards_skipping_holdout(conn):
    a = add_post(conn, "a", 60, arm="meo")
    b = add_post(conn, "b", 60, arm="cau_hoi", holdout=1)
    add_metric(conn, a, 100, 0.1, reward=1.0)
    add_metric(conn, b, 100, 0.1, reward=1.0)
    bandit.ensure_arms(conn)
    applied = optimizer.apply_rewards(conn)
    assert len(applied) == 2
    assert conn.execute("SELECT n FROM arms WHERE name='meo'").fetchone()[0] == 1
    assert conn.execute("SELECT n FROM arms WHERE name='cau_hoi'").fetchone()[0] == 0
    assert optimizer.apply_rewards(conn) == []


def test_rollback_and_s2_pause(conn, tmp_path, monkeypatch):
    brain = tmp_path / "brain.md"
    brain.write_text("# B\n\n## 7. Learnings\n\n", encoding="utf-8")
    monkeypatch.setattr(learnings, "BRAIN_PATH", brain)
    learnings.add_version(conn, [{"rule": "Hook dạng câu hỏi ngắn chạy tốt hơn", "evidence": "x"}], brain)
    assert "Hook dạng câu hỏi" in brain.read_text(encoding="utf-8")
    for i in range(14):
        pid = add_post(conn, f"p{i}", 24 * (14 - i) + 50)
        good = i < 7
        add_metric(conn, pid, 1000 if good else 100, 0.1 if good else 0.02)
    assert optimizer.check_rollback(conn) == 1
    assert "Hook dạng câu hỏi" not in brain.read_text(encoding="utf-8")
    assert optimizer.check_rollback(conn) is None
    assert optimizer.check_s2_pause(conn) is True
    assert get_state(conn, "s2_paused_until")


def test_researcher_outlier_and_analyze(conn):
    cfg = researcher.config()
    fresh = datetime.now(timezone.utc).isoformat()
    assert researcher.is_outlier({"likes": 800, "posted_at": fresh}, cfg)
    assert not researcher.is_outlier({"likes": 10, "reposts": 5, "posted_at": fresh}, cfg)
    old = (datetime.now(timezone.utc) - timedelta(days=200)).isoformat()
    assert not researcher.is_outlier({"likes": 9999, "posted_at": old}, cfg)

    class Search:
        def search(self, query, limit=25):
            return [{"url": f"https://www.threads.com/@x/post/{abs(hash(query))}", "author": "x", "posted_at": fresh,
                     "text": "Bí kíp 3 bước", "likes": 900, "replies": 10, "reposts": 50, "shares": 20}]
    assert researcher.collect(conn, Search(), cfg) == len(cfg["queries"])
    llm = FakeLLM({"nghiên cứu": lambda m, p: {"arms": [{"name": "Bí kíp 3 bước!", "description": "Hook dạng 3 bước",
                                                       "inspired_by": [0]}]}})
    added = researcher.analyze(conn, cfg, client=llm)
    assert added == ["bkp3bc"] or added and added[0].isascii()
    assert conn.execute("SELECT status FROM arms WHERE name=?", (added[0],)).fetchone()[0] == "candidate"