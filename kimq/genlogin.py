import os
from contextlib import contextmanager

import requests


def api_base() -> str:
    return os.environ.get("GENLOGIN_API", "http://127.0.0.1:55550/backend/profiles").rstrip("/")


def start_profile(profile_id: int) -> str:
    response = requests.put(f"{api_base()}/{profile_id}/start", timeout=180)
    response.raise_for_status()
    return response.json()["data"]["wsEndpoint"]


def stop_profile(profile_id: int) -> None:
    requests.get(f"{api_base()}/{profile_id}/stop", timeout=30)


@contextmanager
def browser_for(profile_id: int):
    from playwright.sync_api import sync_playwright

    ws_endpoint = start_profile(profile_id)
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.connect_over_cdp(ws_endpoint)
            try:
                yield browser.contexts[0]
            finally:
                browser.close()
    finally:
        stop_profile(profile_id)