#!/usr/bin/env python3
"""Production-safe member directory smoke test.

Creates three isolated synthetic Telegram users, exercises visibility, search and
club-page administration without sending Telegram messages, then removes all
synthetic rows in a finally block.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import os
import secrets
import time
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import asyncpg


API_ROOT = os.getenv("ITAM_SMOKE_API_ROOT", "http://127.0.0.1:8008").rstrip("/")


def telegram_init_data(bot_token: str, user_id: int, username: str) -> str:
    values = {
        "auth_date": str(int(time.time())),
        "query_id": f"directory-smoke-{user_id}",
        "user": json.dumps(
            {
                "id": user_id,
                "first_name": "Directory",
                "last_name": "Smoke",
                "username": username,
                "language_code": "ru",
            },
            separators=(",", ":"),
        ),
    }
    check_string = "\n".join(f"{key}={value}" for key, value in sorted(values.items()))
    secret = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
    values["hash"] = hmac.new(secret, check_string.encode(), hashlib.sha256).hexdigest()
    return urlencode(values)


def api(
    method: str,
    path: str,
    *,
    token: str | None = None,
    payload: dict[str, object] | None = None,
) -> object:
    headers: dict[str, str] = {}
    body = None
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if payload is not None:
        headers["Content-Type"] = "application/json"
        body = json.dumps(payload).encode()
    request = Request(f"{API_ROOT}{path}", headers=headers, data=body, method=method)
    try:
        with urlopen(request, timeout=10) as response:
            if response.status == 204:
                return None
            return json.load(response)
    except HTTPError as error:
        detail = error.read().decode(errors="replace")[:500]
        raise RuntimeError(f"{method} {path} failed: {error.code} {detail}") from error


async def main() -> None:
    bot_token = os.environ["BOT_TOKEN"]
    pool = await asyncpg.create_pool(
        host=os.environ["POSTGRES_HOST"],
        port=int(os.environ["POSTGRES_PORT"]),
        database=os.environ["POSTGRES_DB"],
        user=os.environ["POSTGRES_USER"],
        password=os.environ["POSTGRES_PASSWORD"],
        min_size=1,
        max_size=1,
    )
    suffix = secrets.token_hex(4)
    base = 9_900_000_000 + secrets.randbelow(50_000_000)
    admin_id, member_id, viewer_id = base, base + 1, base + 2
    user_ids = [admin_id, member_id, viewer_id]
    try:
        sessions: dict[str, dict[str, object]] = {}
        for key, user_id in (
            ("admin", admin_id),
            ("member", member_id),
            ("viewer", viewer_id),
        ):
            result = api(
                "POST",
                "/api/v1/auth/telegram",
                payload={
                    "init_data": telegram_init_data(
                        bot_token, user_id, f"directory_{key}_{suffix}"
                    )
                },
            )
            assert isinstance(result, dict)
            sessions[key] = result
            assert result["user"]["profile"]["public_profile_decided"] is False

        await pool.execute(
            """
            INSERT INTO community_role_assignments (
                user_id, role, scope_type, scope_id, granted_by
            ) VALUES ($1, 'owner', 'platform', NULL, $1)
            """,
            admin_id,
        )
        club_id = await pool.fetchval(
            """
            SELECT id FROM clubs
            WHERE unit_type = 'club' AND lifecycle_status <> 'archived'
            ORDER BY id LIMIT 1
            """
        )
        if club_id is None:
            raise RuntimeError("no active club available for smoke test")

        admin_token = str(sessions["admin"]["token"])
        member_token = str(sessions["member"]["token"])
        viewer_token = str(sessions["viewer"]["token"])
        candidate_result = api(
            "GET",
            f"/api/v1/admin/clubs/users?query={member_id}",
            token=admin_token,
        )
        assert isinstance(candidate_result, list)
        assert any(item["user_id"] == member_id for item in candidate_result)

        saved = api(
            "PUT",
            f"/api/v1/admin/clubs/{club_id}/members/{member_id}",
            token=admin_token,
            payload={
                "user_id": member_id,
                "title": "Тестовый координатор",
                "sort_order": 50,
            },
        )
        assert isinstance(saved, dict)
        assert saved["public_profile"] is False

        hidden = api("GET", f"/api/v1/clubs/{club_id}/members", token=viewer_token)
        assert isinstance(hidden, list)
        assert all(item["user_id"] != member_id for item in hidden)

        decision = api(
            "POST",
            "/api/v1/me/profile/visibility",
            token=member_token,
            payload={"public_profile": True},
        )
        assert isinstance(decision, dict)
        assert decision["public_profile"] is True
        assert decision["public_profile_decided"] is True
        topic = f"directory-smoke-{suffix}"
        api(
            "PATCH",
            "/api/v1/me/profile",
            token=member_token,
            payload={
                "fio": "Тестовый участник",
                "educational_group": "SMOKE-01",
                "bio": "Изолированный smoke-профиль",
                "communication_topics": [topic],
            },
        )

        directory = api("GET", f"/api/v1/members?query={topic}", token=viewer_token)
        assert isinstance(directory, list)
        assert [item["user_id"] for item in directory] == [member_id]
        public_club = api("GET", f"/api/v1/clubs/{club_id}/members", token=viewer_token)
        assert isinstance(public_club, list)
        assert any(
            item["user_id"] == member_id and item["title"] == "Тестовый координатор"
            for item in public_club
        )
        public_profile = api("GET", f"/api/v1/members/{member_id}", token=viewer_token)
        assert isinstance(public_profile, dict)
        assert topic in public_profile["communication_topics"]
        assert any(
            item["title"] == "Тестовый координатор"
            for item in public_profile["club_positions"]
        )

        api(
            "PATCH",
            "/api/v1/me/profile",
            token=member_token,
            payload={"public_profile": False},
        )
        hidden_again = api("GET", f"/api/v1/members?query={topic}", token=viewer_token)
        assert isinstance(hidden_again, list)
        assert all(item["user_id"] != member_id for item in hidden_again)
        api(
            "DELETE",
            f"/api/v1/admin/clubs/{club_id}/members/{member_id}",
            token=admin_token,
        )
        print(
            "member directory smoke passed: "
            "gate, private exclusion, public search, club role, hide, admin removal"
        )
    finally:
        await pool.execute(
            "DELETE FROM admin_audit_log WHERE actor_id = ANY($1::bigint[])",
            user_ids,
        )
        await pool.execute(
            "DELETE FROM telegram_users WHERE id = ANY($1::bigint[])", user_ids
        )
        await pool.close()


if __name__ == "__main__":
    asyncio.run(main())
