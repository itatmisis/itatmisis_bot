#!/usr/bin/env python3
"""Smoke-test Telegram initData auth without printing tokens or session secrets."""

from __future__ import annotations

import argparse
import hashlib
import hmac
import json
from pathlib import Path
import time
from urllib.parse import urlencode
from urllib.request import Request, urlopen


def dotenv_value(path: Path, key: str) -> str:
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        name, separator, value = raw_line.partition("=")
        if separator and name == key:
            return value.strip().strip("'\"")
    raise ValueError(f"{key} is not configured")


def init_data(
    bot_token: str,
    user_id: int,
    first_name: str,
    last_name: str,
    username: str,
    language_code: str,
    is_premium: bool,
) -> str:
    values = {
        "auth_date": str(int(time.time())),
        "query_id": "production-smoke",
        "user": json.dumps(
            {
                "id": user_id,
                "first_name": first_name,
                "last_name": last_name,
                "username": username,
                "language_code": language_code,
                "is_premium": is_premium,
            },
            separators=(",", ":"),
        ),
    }
    check_string = "\n".join(f"{key}={value}" for key, value in sorted(values.items()))
    secret = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
    values["hash"] = hmac.new(
        secret,
        check_string.encode(),
        hashlib.sha256,
    ).hexdigest()
    return urlencode(values)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--env-file", type=Path, default=Path(".env"))
    parser.add_argument("--endpoint", default="http://127.0.0.1:8008")
    parser.add_argument("--user-id", type=int, required=True)
    parser.add_argument("--first-name", required=True)
    parser.add_argument("--last-name", default="")
    parser.add_argument("--username", default="")
    parser.add_argument("--language-code", default="ru")
    parser.add_argument("--is-premium", action="store_true")
    arguments = parser.parse_args()
    payload = json.dumps(
        {
            "init_data": init_data(
                dotenv_value(arguments.env_file, "BOT_TOKEN"),
                arguments.user_id,
                arguments.first_name,
                arguments.last_name,
                arguments.username,
                arguments.language_code,
                arguments.is_premium,
            )
        }
    ).encode()
    request = Request(
        f"{arguments.endpoint.rstrip('/')}/api/v1/auth/telegram",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urlopen(request, timeout=10) as response:
        result = json.load(response)
    roles = [item["role"] for item in result["user"]["roles"]]
    if result["user"]["id"] != arguments.user_id or "owner" not in roles:
        raise RuntimeError("authenticated user did not receive expected owner role")
    checked: list[str] = []
    for path in (
        "/api/v1/admin/events",
        "/api/v1/admin/knowledge/articles",
        "/api/v1/admin/mentors",
        "/api/v1/admin/mentorship/requests",
        "/api/v1/admin/analytics/summary",
        "/api/v1/admin/attribution/catalog",
        "/api/v1/admin/broadcasts/test-groups",
        "/api/v1/admin/privacy-requests",
        "/api/v1/admin/roles/reviews/status",
        "/api/v1/admin/roles/users",
        "/api/v1/knowledge/sections",
        "/api/v1/knowledge/articles?section=opportunities",
        "/api/v1/mentors",
        "/api/v1/me/activity",
        "/api/v1/me/mentorship/requests",
    ):
        api_request = Request(
            f"{arguments.endpoint.rstrip('/')}{path}",
            headers={"Authorization": f"Bearer {result['token']}"},
        )
        try:
            with urlopen(api_request, timeout=10) as response:
                json.load(response)
        except Exception as error:
            raise RuntimeError(f"API smoke failed for {path}") from error
        checked.append(path)
    print(
        f"telegram auth smoke passed: user={arguments.user_id}, "
        f"roles={','.join(roles)}, api_checks={len(checked)}"
    )


if __name__ == "__main__":
    main()
