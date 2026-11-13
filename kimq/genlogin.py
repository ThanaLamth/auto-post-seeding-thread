import os
import subprocess
import time
from contextlib import contextmanager
from pathlib import Path

import requests

EXE = Path(os.environ.get("GENLOGIN_EXE", Path.home() / "AppData/Local/Programs/GenLogin/GenLogin.exe"))


class GenLoginDown(RuntimeError):
    pass


def is_up() -> bool:
    try:
        requests.get(f"{api_base()}?limit=1", timeout=5)
        return True
    except requests.ConnectionError:
        return False


def ensure_running(wait_seconds: int = 90) -> None:
    if is_up():
        return
    if EXE.exists():
        subprocess.Popen([str(EXE)], cwd=str(EXE.parent))
        deadline = time.time() + wait_seconds
        while time.time() < deadline:
            time.sleep(3)
            if is_up():
                time.sleep(10)
                return
    raise GenLoginDown("GENLOGIN_DOWN: GenLogin không chạy và không tự mở được")


def api_base() -> str:
    return os.environ.get("GENLOGIN_API", "http://127.0.0.1:55550/backend/profiles").rstrip("/")


def start_profile(profile_id: int) -> str:
    ensure_running()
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