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


def test_researcher_absolute_fallback(conn):
    cfg = researcher.config()
    fresh = datetime.now(timezone.utc).isoformat()
    assert researcher.is_outlier({"likes": 800, "posted_at": fresh}, cfg)
    assert not researcher.is_outlier({"likes": 10, "reposts": 5, "posted_at": fresh}, cfg)
    old = (datetime.now(timezone.utc) - timedelta(days=200)).isoformat()
    assert researcher.outlier_ratio(conn, {"author": "x", "likes": 9999, "posted_at": old}, cfg) is None


def _profile(author, likes_list, fresh, text="Mẹo tạo ảnh AI bằng câu lệnh tiếng Việt"):
    return [{"url": f"https://www.threads.com/@{author}/post/P{i}{likes}", "author": author, "posted_at": fresh,
             "text": text, "likes": likes, "replies": 1, "reposts": 0, "shares": 0} for i, likes in enumerate(likes_list)]


class FakeReader:
    def __init__(self, fresh):
        self.fresh = fresh

    def profile_posts(self, username, limit=20):
        return _profile(username, [40] * 9 + [400], self.fresh)

    def search(self, query, limit=25):
        return _profile("newbie", [900], self.fresh, "Thử prompt ảnh AI này đi các bạn ơi")


def test_research_ratio_outlier_discovery_and_learning(conn, monkeypatch, tmp_path):
    monkeypatch.setattr(researcher, "WATCHLIST", tmp_path / "watchlist.yaml")
    researcher.save_watchlist(["smallcreator"])
    cfg = {**researcher.config(), "keywords": ["tạo ảnh AI"], "creators_per_day": 5, "keywords_per_day": 1}
    monkeypatch.setattr(researcher, "config", lambda: cfg)
    fresh = datetime.now(timezone.utc).isoformat()
    researcher.sync_sources(conn, cfg)
    sources = researcher.pick_sources(conn, cfg, random.Random(1))
    assert {s["kind"] for s in sources} == {"keyword", "creator"}
    result = researcher.collect(conn, FakeReader(fresh), cfg, sources)
    rows = {r["author"]: r for r in conn.execute("SELECT * FROM outliers")}
    assert rows["smallcreator"]["ratio"] == 10.0
    assert rows["newbie"]["ratio"] == 0.0
    assert result["discovered"] == 1
    assert conn.execute("SELECT status FROM research_sources WHERE value='newbie'").fetchone()[0] == "active"
    assert researcher.budget_left(conn, cfg) == cfg["monthly_post_budget"] - result["fetched"]

    tags = {"hook_type": "ket_qua", "format": "anh", "topic": "ảnh AI", "cta": "none", "length": "ngan",
            "emotion": "tò mò", "formula": "Khoe kết quả trước, câu lệnh sau"}
    llm = FakeLLM({"phân loại": lambda m, p: tags,
                   "trưởng nhóm": lambda m, p: {"arms": [{"name": "Khoe trước!", "description": "Mở bằng kết quả",
                                                         "inspired_by": [0]}],
                                                "topics": ["ảnh isometric"], "keywords": ["ảnh AI isometric"],
                                                "creators": ["smallcreator", "nguoila"]}})
    cfg["synth_min_tagged"] = 2
    assert researcher.tag(conn, cfg, client=llm) == 2
    assert "Khoe kết quả trước" in researcher.inspiration(conn)
    synth = researcher.synthesize(conn, cfg, client=llm)
    assert synth["new_arms"] == ["khoe_truoc"]
    assert synth["new_keywords"] == ["ảnh AI isometric"]
    assert synth["new_creators"] == []
    assert not researcher.synth_due(conn, cfg)

    conn.execute("UPDATE arms SET status='active' WHERE name='khoe_truoc'")
    researcher.credit_wins(conn)
    wins = conn.execute("SELECT SUM(wins) FROM research_sources").fetchone()[0]
    assert wins == 1


def test_research_sources_cooldown_and_retire(conn):
    cfg = researcher.config()
    old = (datetime.now(timezone.utc) - timedelta(days=20)).isoformat(timespec="seconds")
    older = (datetime.now(timezone.utc) - timedelta(days=40)).isoformat(timespec="seconds")
    researcher.add_source(conn, "creator", "a", "test")
    researcher.add_source(conn, "creator", "b", "test")
    conn.execute("UPDATE research_sources SET runs=5, added_at=?, last_outlier_at=? WHERE value='a'", (old, old))
    conn.execute("UPDATE research_sources SET runs=5, added_at=?, last_outlier_at=NULL WHERE value='b'", (older,))
    researcher.refresh_statuses(conn, cfg)
    status = dict(conn.execute("SELECT value, status FROM research_sources").fetchall())
    assert status == {"a": "cooldown", "b": "retired"}


def test_research_run_respects_kill_switch(conn):
    from kimq.guards import set_kill_switch
    set_kill_switch(conn, True, "test")
    assert researcher.run(conn, session_factory=factory(None)) == {}
