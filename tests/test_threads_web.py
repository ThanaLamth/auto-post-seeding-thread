import pytest

from kimq.threads_web import parse_post_url, validate_text


def test_validate_text_strips_and_accepts():
    assert validate_text("  hello\n") == "hello"


def test_validate_text_rejects_empty_and_long():
    with pytest.raises(ValueError):
        validate_text("   ")
    with pytest.raises(ValueError):
        validate_text("x" * 501)


def test_parse_post_url():
    assert parse_post_url("https://www.threads.com/@kimqtech/post/DAbc-12?x=1") == ("kimqtech", "DAbc-12")


def test_parse_post_url_rejects_other():
    with pytest.raises(ValueError):
        parse_post_url("https://www.threads.com/@kimqtech")