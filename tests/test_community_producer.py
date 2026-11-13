import pytest
from PIL import Image

from kimq import community
from kimq.db import connect, now
from kimq.producer import SIZE, make_card
from tests.fakes import TEMPLATE, FakeLLM, FakeSession, factory


def test_make_card_size():
    card = make_card(Image.new("RGB", (360, 480), (200, 50, 50)), "Ảnh này làm bằng 1 câu tiếng Việt, thử ngay")
    assert card.size == SIZE


@pytest.fixture
def conn():
    db = connect(":memory:")
    db.execute("""INSERT INTO posts(post_key,account,template_url,text,url,status,posted_at)
                  VALUES('k','kimqtech',?,?,?,'posted',?)""",
               (TEMPLATE["url"], "bài", "https://www.threads.com/@kimqtech/post/ABC123", now()))
    db.commit()
    return db


def test_community_replies_and_skips_ecosystem(conn):
    replies = [
        {"url": "https://www.threads.com/@khach/post/R1", "author": "khach", "text": "cho mình xin link với"},
        {"url": "https://www.threads.com/@mewfukdoing/post/R2", "author": "mewfukdoing", "text": "hay quá"},
        {"url": "https://www.threads.com/@spam/post/R3", "author": "spam", "text": "kiếm tiền online"},
    ]

    def triage(model, prompt):
        return {"category": "toxic_spam", "confidence": 0.9} if "kiếm tiền" in prompt else {"category": "hoi_dung", "confidence": 0.95}

    def reply(model, prompt):
        link = prompt.split("Kết thúc bằng link này: ")[1].split("\n")[0]
        return {"reply": f"Link mẫu đây nha {link}"}

    llm = FakeLLM({"phân loại": triage, "trả lời bình luận": reply})
    session = FakeSession(replies=replies)
    handled = community.run(conn, live=True, client=llm, session_factory=factory(session))
    assert [h["action"] for h in handled] == ["replied", "flagged"]
    assert session.replied[0][0].endswith("R1") and "utm_content=k" in session.replied[0][1]
    assert community.run(conn, live=True, client=llm, session_factory=factory(session)) == []