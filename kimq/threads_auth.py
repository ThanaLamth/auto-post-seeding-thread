import argparse
import json
import secrets
import time
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlparse

import requests

from kimq.config import SECRETS_DIR, load_env, require

AUTHORIZE_URL = "https://threads.net/oauth/authorize"
GRAPH = "https://graph.threads.net"
SCOPES = [
    "threads_basic",
    "threads_content_publish",
    "threads_manage_replies",
    "threads_read_replies",
    "threads_manage_insights",
    "threads_keyword_search",
]
TOKENS_FILE = SECRETS_DIR / "threads_tokens.json"
REFRESH_BEFORE_SECONDS = 7 * 24 * 3600
MIN_AGE_FOR_REFRESH_SECONDS = 24 * 3600


def build_authorize_url(app_id: str, redirect_uri: str, state: str) -> str:
    query = {
        "client_id": app_id,
        "redirect_uri": redirect_uri,
        "scope": ",".join(SCOPES),
        "response_type": "code",
        "state": state,
    }
    return f"{AUTHORIZE_URL}?{urlencode(query)}"


def extract_code(url: str, expected_state: str) -> str:
    params = parse_qs(urlparse(url).query)
    if params.get("error"):
        raise ValueError(f"Authorization denied: {params.get('error_description', params['error'])[0]}")
    if params.get("state", [""])[0] != expected_state:
        raise ValueError("State mismatch")
    code = params.get("code", [""])[0]
    if not code:
        raise ValueError("No code in redirect URL")
    return code.removesuffix("#_")


def load_tokens(path: Path = TOKENS_FILE) -> dict:
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def save_token(username: str, record: dict, path: Path = TOKENS_FILE) -> None:
    tokens = load_tokens(path)
    tokens[username] = record
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(tokens, indent=2), encoding="utf-8")


def needs_refresh(record: dict, now: float) -> bool:
    old_enough = now - record["issued_at"] >= MIN_AGE_FOR_REFRESH_SECONDS
    near_expiry = record["expires_at"] - now <= REFRESH_BEFORE_SECONDS
    return old_enough and near_expiry


def exchange_code(app_id: str, app_secret: str, redirect_uri: str, code: str) -> dict:
    response = requests.post(
        f"{GRAPH}/oauth/access_token",
        data={
            "client_id": app_id,
            "client_secret": app_secret,
            "grant_type": "authorization_code",
            "redirect_uri": redirect_uri,
            "code": code,
        },
        timeout=30,
    )
    response.raise_for_status()
    return response.json()


def to_long_lived(app_secret: str, short_token: str) -> dict:
    response = requests.get(
        f"{GRAPH}/access_token",
        params={"grant_type": "th_exchange_token", "client_secret": app_secret, "access_token": short_token},
        timeout=30,
    )
    response.raise_for_status()
    return response.json()


def refresh_long_lived(token: str) -> dict:
    response = requests.get(
        f"{GRAPH}/refresh_access_token",
        params={"grant_type": "th_refresh_token", "access_token": token},
        timeout=30,
    )
    response.raise_for_status()
    return response.json()


def fetch_me(token: str) -> dict:
    response = requests.get(f"{GRAPH}/v1.0/me", params={"fields": "id,username", "access_token": token}, timeout=30)
    response.raise_for_status()
    return response.json()


def make_record(user_id: str, token: str, expires_in: int, now: float) -> dict:
    return {"user_id": user_id, "access_token": token, "issued_at": now, "expires_at": now + expires_in}


def authorize_in_genlogin(profile_id: int, authorize_url: str, redirect_uri: str, timeout_s: int) -> str:
    from kimq.genlogin import browser_for

    with browser_for(profile_id) as context:
        page = context.new_page()
        page.goto(authorize_url, wait_until="domcontentloaded", timeout=60000)
        deadline = time.time() + timeout_s
        while time.time() < deadline:
            if page.url.startswith(redirect_uri) and ("code=" in page.url or "error=" in page.url):
                return page.url
            allow = page.get_by_role("button", name="Allow")
            if allow.count() == 0:
                allow = page.get_by_role("button", name="Cho phép")
            if allow.count() > 0 and allow.first.is_visible():
                allow.first.click()
            page.wait_for_timeout(2000)
        raise TimeoutError("Did not reach redirect URI; finish the consent screen in the GenLogin window and rerun")


def cmd_login(args) -> None:
    app_id = require("THREADS_APP_ID")
    app_secret = require("THREADS_APP_SECRET")
    redirect_uri = require("THREADS_REDIRECT_URI")
    state = secrets.token_urlsafe(16)
    url = authorize_in_genlogin(args.profile, build_authorize_url(app_id, redirect_uri, state), redirect_uri, args.timeout)
    code = extract_code(url, state)
    short = exchange_code(app_id, app_secret, redirect_uri, code)
    long_lived = to_long_lived(app_secret, short["access_token"])
    me = fetch_me(long_lived["access_token"])
    save_token(me["username"], make_record(me["id"], long_lived["access_token"], long_lived["expires_in"], time.time()))
    print(f"Saved long-lived token for @{me['username']} (id {me['id']}), valid {long_lived['expires_in'] // 86400} days")


def cmd_refresh(args) -> None:
    now = time.time()
    for username, record in load_tokens().items():
        if args.force or needs_refresh(record, now):
            data = refresh_long_lived(record["access_token"])
            save_token(username, make_record(record["user_id"], data["access_token"], data["expires_in"], now))
            print(f"Refreshed @{username}")
        else:
            print(f"@{username}: {int((record['expires_at'] - now) // 86400)} days left, skip")


def cmd_status(args) -> None:
    now = time.time()
    for username, record in load_tokens().items():
        me = fetch_me(record["access_token"])
        print(f"@{username}: token OK as @{me['username']}, {int((record['expires_at'] - now) // 86400)} days left")


def main() -> None:
    load_env()
    parser = argparse.ArgumentParser(prog="threads_auth")
    sub = parser.add_subparsers(required=True)
    login = sub.add_parser("login")
    login.add_argument("--profile", type=int, required=True)
    login.add_argument("--timeout", type=int, default=300)
    login.set_defaults(func=cmd_login)
    refresh = sub.add_parser("refresh")
    refresh.add_argument("--force", action="store_true")
    refresh.set_defaults(func=cmd_refresh)
    sub.add_parser("status").set_defaults(func=cmd_status)
    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()