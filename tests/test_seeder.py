from datetime import datetime, timedelta, timezone

import pytest

from kimq import seeder
from kimq.db import connect, now
from kimq.brain import guardrails
from tests.fakes import TEMPLATE, FakeLLM, FakeSession, factory

RULES = guardrails()


@pytest.fixture
def conn():
    db = connect(":memory:")
    db.execute("INSERT INTO templates(url,title,description) VALUES(?,?,?)",
               (TEMPLATE["url"], TEMPLATE["title"], TEMPLATE["description"]))
    db.execute("""INSERT INTO posts(post_key,account,template_url,text,url,status,posted_at)
                  VALUES('k','kimqtech',?,?,?,'posted',?)""",
               (TEMPLATE["url"], "Ảnh hoodie hồng làm bằng câu lệnh tiếng Việt",
                "https://www.threads.com/@kimqtech/post/ABC123", now()))
    past = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat(timespec="seconds")
    db.execute("INSERT INTO seeding_actions(post_id,step,account,run_after,status) VALUES(1,'S2','mewfukdoing',?,'pending')",
               (past,))
    db.commit()
    return db


def test_check_reply_rules():
    assert seeder.check_reply("Thử đổi sang ánh hoàng hôn chắc hợp làm ảnh đại diện lắm", [], "bài", RULES) == []
    assert seeder.check_reply("xem https://x.com nha mọi người ơi", [], "bài", RULES)
    assert seeder.check_reply("ngắn", [], "bài", RULES)


def test_run_due_replies_once(conn):
    llm = FakeLLM({"acc cá nhân": lambda m, p: {"reply": "Đổi bối cảnh sang ga tàu điện đêm chắc cũng xịn, ai thử chưa?"}})
    session = FakeSession()
    result = seeder.run_due(conn, live=True, client=llm, session_factory=factory(session))
    assert result[0]["status"] == "done"
    assert session.replied[0][0].endswith("ABC123") and session.replied[0][2] is False
    assert seeder.run_due(conn, live=True, client=llm, session_factory=factory(session)) == []


def test_run_due_skips_when_s2_paused(conn):
    from kimq.db import set_state
    set_state(conn, "s2_paused_until", (datetime.now(timezone.utc) + timedelta(days=7)).isoformat())
    session = FakeSession()
    result = seeder.run_due(conn, live=True, client=FakeLLM({}), session_factory=factory(session))
    assert result[0]["reason"] == "s2_paused" and session.replied == []


def test_daily_limit(conn):
    for i in range(RULES["seeding"]["per_account_per_day"]):
        conn.execute("INSERT INTO seeding_actions(post_id,step,account,status,done_at) VALUES(?,?,?,?,?)",
                     (100 + i, "S2", "mewfukdoing", "done", now()))
    conn.commit()
    result = seeder.run_due(conn, live=True, client=FakeLLM({}), session_factory=factory(FakeSession()))
    assert result[0]["reason"] == "daily_limit"
    assert seeder.eligible_seeders(conn, RULES) == []