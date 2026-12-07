from contextlib import contextmanager

import pytest

from kimq import chrome, threads_web


def test_profile_name_and_detection():
    assert chrome.is_chrome("chrome:reader")
    assert not chrome.is_chrome(25889661)
    assert chrome.profile_name("chrome:kimq-tech_1") == "kimq-tech_1"
    with pytest.raises(ValueError):
        chrome.profile_name("chrome:../etc")


def test_launch_options_reads_proxy(tmp_path, monkeypatch):
    cfg = tmp_path / "browsers.yaml"
    cfg.write_text("defaults: {locale: vi-VN}\nprofiles:\n  seeder: {proxy: {server: 'http://1.2.3.4:8000'}}\n",
                   encoding="utf-8")
    monkeypatch.setattr(chrome, "CONFIG", cfg)
    monkeypatch.setattr(chrome, "PROFILE_DIR", tmp_path / "profiles")
    options = chrome.launch_options("seeder", headless=True)
    assert options["proxy"] == {"server": "http://1.2.3.4:8000"}
    assert options["user_data_dir"].endswith("seeder")
    assert options["timezone_id"] == "Asia/Ho_Chi_Minh"
    assert "proxy" not in chrome.launch_options("reader", headless=True)


def test_session_for_dispatches_chrome(monkeypatch):
    opened = []

    @contextmanager
    def fake_browser(profile):
        opened.append(profile)

        class Ctx:
            def new_page(self):
                return object()
        yield Ctx()

    monkeypatch.setattr(chrome, "browser_for", fake_browser)
    monkeypatch.setattr(threads_web, "browser_for", lambda _: pytest.fail("genlogin used"))
    with threads_web.session_for("chrome:reader") as session:
        assert isinstance(session, threads_web.Session)
    assert opened == ["chrome:reader"]