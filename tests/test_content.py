import random
from datetime import datetime, timezone

import pytest

from kimq import catalog, content, producer
from kimq.db import connect
from kimq.guards import can_post, set_kill_switch
from kimq.brain import accounts, guardrails
from tests.fakes import TEMPLATE, FakeLLM, FakeSession, factory

GOOD = """<variant><text>Ảnh này làm bằng 1 câu tiếng Việt
Chân dung "hoodie hồng" trong cửa hàng tiện lợi.
Câu lệnh đầy đủ ở reply nha</text>
<first_reply>Mẫu đây, bấm vào là có câu lệnh điền sẵn, đăng nhập Google là thử được: {LINK}</first_reply></variant>
<variant><text>Đây là app tốt nhất</text><first_reply>{LINK}</first_reply></variant>"""


def qc_pass(model, prompt):
    return {"results": [{"variant": 0, "claims_ok": True, "score": 8, "reasons": []}]}


@pytest.fixture
def conn(monkeypatch, tmp_path):
    db = connect(":memory:")
    db.execute("INSERT INTO templates(url) VALUES(?)", (TEMPLATE["url"],))
    db.commit()
    monkeypatch.setattr(catalog, "pick", lambda *a, **k: TEMPLATE)
    monkeypatch.setattr(producer, "produce", lambda t, h, out: out)
    monkeypatch.setattr(content, "MEDIA_DIR", tmp_path)
    return db


def test_dry_run_does_not_count_toward_cap(conn):
    llm = FakeLLM({"copywriter": lambda m, p: GOOD, "kiểm duyệt": qc_pass})
    session = FakeSession()
    result = content.run_daily(conn, live=False, client=llm, session_factory=factory(session))
    assert result["status"] == "dry_run"
    assert session.published[0][3] is True
    assert "utm_content=" in result["first_reply"]
    assert can_post(conn, accounts("main")[0], guardrails())[0]


def test_live_posts_once_then_cap(conn):
    llm = FakeLLM({"copywriter": lambda m, p: GOOD, "kiểm duyệt": qc_pass})
    session = FakeSession()
    first = content.run_daily(conn, live=True, client=llm, session_factory=factory(session), rng=random.Random(5))
    assert first["status"] == "posted"
    assert session.replied and "utm_content=" + first["post_key"] in session.replied[0][1]
    second = content.run_daily(conn, live=True, client=llm, session_factory=factory(session))
    assert second == {"status": "skipped", "reason": "đã đủ số bài hôm nay"}
    assert len(session.published) == 1


def test_qc_fail_rewrites_then_gives_up(conn):
    llm = FakeLLM({"copywriter": lambda m, p: GOOD,
                   "kiểm duyệt": lambda m, p: {"results": [{"variant": 0, "claims_ok": False, "score": 9,
                                                            "unsupported_claims": ["bịa"]}]}})
    session = FakeSession()
    result = content.run_daily(conn, live=True, client=llm, session_factory=factory(session))
    assert result["status"] == "qc_failed"
    assert session.published == []
    writer_calls = [c for c in llm.calls if "copywriter" in c[1]]
    assert len(writer_calls) == guardrails()["max_rewrites"] + 1


def test_qc_falls_back_to_next_gemini_model(conn):
    def flaky(model, prompt):
        return RuntimeError("429") if model == "gemini-3.8-flash-high" else qc_pass(model, prompt)
    llm = FakeLLM({"copywriter": lambda m, p: GOOD, "kiểm duyệt": flaky})
    result = content.run_daily(conn, live=False, client=llm, session_factory=factory(FakeSession()))
    assert result["status"] == "dry_run"
    assert "gemini-4-argon-high" in [m for m, _ in llm.calls]


def test_kill_switch_blocks(conn):
    set_kill_switch(conn, True)
    result = content.run_daily(conn, live=True, client=FakeLLM({}), session_factory=factory(FakeSession()))
    assert result["status"] == "skipped"


def test_schedule_seeding_respects_window_and_gap(conn):
    conn.execute("INSERT INTO posts(post_key,status) VALUES('k','posted')")
    posted = datetime(2026, 11, 13, 12, tzinfo=timezone.utc)
    rules = guardrails()
    for seed in range(40):
        conn.execute("DELETE FROM seeding_actions")
        planned = content.schedule_seeding(conn, 1, posted, rules, random.Random(seed))
        for item in planned:
            minutes = (datetime.fromisoformat(item["run_after"]) - posted).total_seconds() / 60
            assert 10 <= minutes <= 90

def test_headline_strips_emoji():
    assert content.headline_of("Con heo hồng chạy 🐷🐔\nthân bài") == "Con heo hồng chạy"
