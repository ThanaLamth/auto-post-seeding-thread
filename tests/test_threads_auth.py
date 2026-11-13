from urllib.parse import parse_qs, urlparse

import pytest

from kimq import threads_auth as ta


def test_authorize_url_has_all_scopes_and_state():
    url = ta.build_authorize_url("123", "https://studio.kimq.tech/", "abc")
    params = parse_qs(urlparse(url).query)
    assert params["client_id"] == ["123"]
    assert params["redirect_uri"] == ["https://studio.kimq.tech/"]
    assert params["state"] == ["abc"]
    assert params["scope"][0].split(",") == ta.SCOPES


def test_extract_code_strips_hash_suffix():
    assert ta.extract_code("https://studio.kimq.tech/?code=XYZ&state=abc#_", "abc") == "XYZ"
    assert ta.extract_code("https://studio.kimq.tech/?code=XYZ%23_&state=abc", "abc") == "XYZ"


def test_extract_code_rejects_wrong_state():
    with pytest.raises(ValueError, match="State"):
        ta.extract_code("https://studio.kimq.tech/?code=XYZ&state=evil", "abc")


def test_extract_code_reports_denial():
    with pytest.raises(ValueError, match="denied"):
        ta.extract_code("https://studio.kimq.tech/?error=access_denied&error_description=no&state=abc", "abc")


def test_needs_refresh_only_when_old_and_near_expiry():
    day = 86400
    fresh = ta.make_record("1", "t", 60 * day, now=0)
    assert not ta.needs_refresh(fresh, now=10 * day)
    assert ta.needs_refresh(fresh, now=54 * day)
    young = ta.make_record("1", "t", 3 * day, now=0)
    assert not ta.needs_refresh(young, now=0.5 * day)


def test_save_token_merges_accounts(tmp_path):
    path = tmp_path / "tokens.json"
    ta.save_token("kimqtech", ta.make_record("1", "a", 100, 0), path)
    ta.save_token("other", ta.make_record("2", "b", 100, 0), path)
    assert set(ta.load_tokens(path)) == {"kimqtech", "other"}