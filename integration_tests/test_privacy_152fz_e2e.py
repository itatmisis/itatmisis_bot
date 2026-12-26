from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import unittest
from datetime import UTC, datetime
from urllib.parse import urlencode

from fastapi.testclient import TestClient

from bot.settings import Settings
from community.auth import hash_session_token
from community.consents import PERSONAL_DATA_CONSENT_VERSION
from web.app import create_app


BOT_TOKEN = "123456:INTEGRATION_TOKEN"


def telegram_init_data(
    user_id: int,
    *,
    first_name: str = "Privacy User",
    username: str | None = None,
) -> str:
    values = {
        "auth_date": str(int(datetime.now(UTC).timestamp())),
        "query_id": "privacy-integration",
        "user": json.dumps(
            {
                "id": user_id,
                "first_name": first_name,
                "username": username or f"privacy_{user_id}",
            },
            separators=(",", ":"),
        ),
    }
    check_string = "\n".join(f"{key}={value}" for key, value in sorted(values.items()))
    secret = hmac.new(b"WebAppData", BOT_TOKEN.encode(), hashlib.sha256).digest()
    values["hash"] = hmac.new(secret, check_string.encode(), hashlib.sha256).hexdigest()
    return urlencode(values)


@unittest.skipUnless(
    os.getenv("ITAM_WEB_TEST") == "1",
    "web integration dependencies are not explicitly enabled",
)
class Privacy152FzE2EIntegrationTests(unittest.TestCase):
    def _build_settings(self, *, owner_id: int) -> Settings:
        return Settings(
            _env_file=None,
            bot_token=BOT_TOKEN,
            bot_name="itam_test_bot",
            postgres_host=os.environ["POSTGRES_HOST"],
            postgres_port=int(os.environ["POSTGRES_PORT"]),
            postgres_db=os.environ["POSTGRES_DB"],
            postgres_user=os.environ["POSTGRES_USER"],
            postgres_password=os.environ["POSTGRES_PASSWORD"],
            redis_host=os.environ["REDIS_HOST"],
            redis_port=int(os.environ["REDIS_PORT"]),
            secret="integration-web-secret-32-bytes-long",
            community_owner_ids=str(owner_id),
            mini_app_url="https://community.example/app/",
        )

    def test_152fz_consent_accept_revoke_privacy_requests_and_reaccept(self) -> None:
        base_id = 1_400_000_000 + secrets.randbelow(50_000_000)
        owner_id = base_id
        subject_id = base_id + 1
        viewer_id = base_id + 2
        suffix = secrets.token_hex(4)
        created_users = [owner_id, subject_id, viewer_id]

        app = create_app(settings=self._build_settings(owner_id=owner_id))
        with TestClient(app) as client:
            assert client.portal is not None

            async def cleanup() -> None:
                await app.state.pool.execute(
                    """
                    DELETE FROM admin_audit_log
                    WHERE actor_id = ANY($1::bigint[])
                       OR (entity_type = 'personal_data_consent' AND entity_id = $2)
                    """,
                    created_users,
                    str(subject_id),
                )
                await app.state.pool.execute(
                    "DELETE FROM personal_data_consents WHERE user_id = ANY($1::bigint[])",
                    created_users,
                )
                await app.state.pool.execute(
                    "DELETE FROM telegram_users WHERE id = ANY($1::bigint[])",
                    created_users,
                )

            try:
                # Owner & viewer authenticate with consent.
                owner_auth = client.post(
                    "/api/v1/auth/telegram",
                    json={
                        "init_data": telegram_init_data(owner_id, first_name="Owner"),
                        "personal_data_consent": True,
                    },
                )
                self.assertEqual(owner_auth.status_code, 200, owner_auth.text)
                owner_headers = {"Authorization": f"Bearer {owner_auth.json()['token']}"}

                viewer_auth = client.post(
                    "/api/v1/auth/telegram",
                    json={
                        "init_data": telegram_init_data(viewer_id, first_name="Viewer"),
                        "personal_data_consent": True,
                    },
                )
                self.assertEqual(viewer_auth.status_code, 200, viewer_auth.text)
                viewer_headers = {
                    "Authorization": f"Bearer {viewer_auth.json()['token']}"
                }

                # Subject authenticates initially WITHOUT consent: SessionUser works, CurrentUser is 403.
                initial_auth = client.post(
                    "/api/v1/auth/telegram",
                    json={
                        "init_data": telegram_init_data(
                            subject_id, first_name="Subject"
                        )
                    },
                )
                self.assertEqual(initial_auth.status_code, 200, initial_auth.text)
                self.assertFalse(
                    initial_auth.json()["user"]["personal_data_consent"]["accepted"]
                )
                self.assertEqual(initial_auth.json()["events"], [])
                primary_token = initial_auth.json()["token"]
                primary_headers = {"Authorization": f"Bearer {primary_token}"}

                self.assertEqual(
                    client.get("/api/v1/auth/me", headers=primary_headers).status_code,
                    403,
                )
                status_before = client.get(
                    "/api/v1/me/personal-data-consent", headers=primary_headers
                )
                self.assertEqual(status_before.status_code, 200, status_before.text)
                self.assertFalse(status_before.json()["accepted"])

                # Accept consent via POST /api/v1/me/personal-data-consent.
                accepted = client.post(
                    "/api/v1/me/personal-data-consent",
                    headers=primary_headers,
                    json={"accepted": True},
                )
                self.assertEqual(accepted.status_code, 200, accepted.text)
                self.assertTrue(accepted.json()["accepted"])
                self.assertEqual(
                    accepted.json()["accepted_version"], PERSONAL_DATA_CONSENT_VERSION
                )
                self.assertIsNotNone(accepted.json()["accepted_at"])
                self.assertEqual(accepted.json()["source"], "mini_app_onboarding")

                # Second active session for the same subject.
                second_auth = client.post(
                    "/api/v1/auth/telegram",
                    json={
                        "init_data": telegram_init_data(
                            subject_id, first_name="Subject"
                        )
                    },
                )
                self.assertEqual(second_auth.status_code, 200, second_auth.text)
                second_token = second_auth.json()["token"]
                second_headers = {"Authorization": f"Bearer {second_token}"}
                self.assertEqual(
                    client.get("/api/v1/auth/me", headers=primary_headers).status_code,
                    200,
                )
                self.assertEqual(
                    client.get("/api/v1/auth/me", headers=second_headers).status_code,
                    200,
                )

                # Enable public profile and confirm directory visibility to viewer.
                public_name = f"Consent Subject {suffix}"
                profile_patch = client.patch(
                    "/api/v1/me/profile",
                    headers=primary_headers,
                    json={
                        "public_profile": True,
                        "public_name": public_name,
                        "bio": "Visible before 152-FZ revoke",
                    },
                )
                self.assertEqual(profile_patch.status_code, 200, profile_patch.text)
                self.assertTrue(profile_patch.json()["public_profile"])

                member_before = client.get(
                    f"/api/v1/members/{subject_id}", headers=viewer_headers
                )
                self.assertEqual(member_before.status_code, 200, member_before.text)
                self.assertEqual(member_before.json()["display_name"], public_name)
                self.assertEqual(
                    client.get(
                        f"/api/v1/profiles/{subject_id}", headers=viewer_headers
                    ).status_code,
                    200,
                )
                search_before = client.get(
                    f"/api/v1/members?query={suffix}", headers=viewer_headers
                )
                self.assertEqual(search_before.status_code, 200, search_before.text)
                self.assertEqual(
                    [item["user_id"] for item in search_before.json()], [subject_id]
                )

                # Revoke consent using primary session.
                revoked = client.delete(
                    "/api/v1/me/personal-data-consent", headers=primary_headers
                )
                self.assertEqual(revoked.status_code, 200, revoked.text)
                self.assertFalse(revoked.json()["accepted"])
                self.assertIsNone(revoked.json()["accepted_version"])
                self.assertIsNone(revoked.json()["accepted_at"])

                # 1) Public profile is immediately hidden in DB and HTTP directory/profiles endpoints.
                self.assertEqual(
                    client.get(
                        f"/api/v1/members/{subject_id}", headers=viewer_headers
                    ).status_code,
                    404,
                )
                self.assertEqual(
                    client.get(
                        f"/api/v1/profiles/{subject_id}", headers=viewer_headers
                    ).status_code,
                    404,
                )
                self.assertEqual(
                    client.get(
                        f"/api/v1/members?query={suffix}", headers=viewer_headers
                    ).json(),
                    [],
                )

                # 2) Other sessions are revoked (401), while current session survives.
                self.assertEqual(
                    client.get(
                        "/api/v1/me/personal-data-consent", headers=second_headers
                    ).status_code,
                    401,
                )
                self.assertEqual(
                    client.get(
                        "/api/v1/me/privacy-requests", headers=second_headers
                    ).status_code,
                    401,
                )
                status_after = client.get(
                    "/api/v1/me/personal-data-consent", headers=primary_headers
                )
                self.assertEqual(status_after.status_code, 200, status_after.text)
                self.assertFalse(status_after.json()["accepted"])

                # 3) Verify exact PostgreSQL state: profiles, personal_data_consents, web_sessions, admin_audit_log.
                async def inspect_db_after_revoke() -> dict:
                    public_profile = await app.state.pool.fetchval(
                        "SELECT public_profile FROM profiles WHERE user_id = $1",
                        subject_id,
                    )
                    active_consents = await app.state.pool.fetchval(
                        "SELECT count(*) FROM personal_data_consents WHERE user_id = $1 AND revoked_at IS NULL",
                        subject_id,
                    )
                    revoked_consents = await app.state.pool.fetchval(
                        "SELECT count(*) FROM personal_data_consents WHERE user_id = $1 AND revoked_at IS NOT NULL",
                        subject_id,
                    )
                    sessions = await app.state.pool.fetch(
                        "SELECT token_hash, revoked_at IS NULL AS active FROM web_sessions WHERE user_id = $1",
                        subject_id,
                    )
                    audit_rows = await app.state.pool.fetch(
                        """
                        SELECT action, entity_type, entity_id, details
                        FROM admin_audit_log
                        WHERE actor_id = $1 AND action = 'personal_data_consent.revoked'
                        """,
                        subject_id,
                    )
                    return {
                        "public_profile": public_profile,
                        "active_consents": active_consents,
                        "revoked_consents": revoked_consents,
                        "sessions": {
                            row["token_hash"]: row["active"] for row in sessions
                        },
                        "audit_rows": [dict(row) for row in audit_rows],
                    }

                db_state = client.portal.call(inspect_db_after_revoke)
                self.assertFalse(db_state["public_profile"])
                self.assertEqual(db_state["active_consents"], 0)
                self.assertEqual(db_state["revoked_consents"], 1)
                self.assertTrue(
                    db_state["sessions"][hash_session_token(primary_token)]
                )
                self.assertFalse(
                    db_state["sessions"][hash_session_token(second_token)]
                )
                self.assertEqual(len(db_state["audit_rows"]), 1)
                audit_row = db_state["audit_rows"][0]
                self.assertEqual(audit_row["entity_type"], "personal_data_consent")
                self.assertEqual(audit_row["entity_id"], str(subject_id))
                audit_details = (
                    json.loads(audit_row["details"])
                    if isinstance(audit_row["details"], str)
                    else audit_row["details"]
                )
                self.assertEqual(
                    audit_details["consent_version"], PERSONAL_DATA_CONSENT_VERSION
                )

                # 4) CurrentUser routes are blocked (403); 152-FZ privacy requests work EXCEPT attendance_appeal (403).
                self.assertEqual(
                    client.get("/api/v1/auth/me", headers=primary_headers).status_code,
                    403,
                )
                self.assertEqual(
                    client.patch(
                        "/api/v1/me/profile",
                        headers=primary_headers,
                        json={"bio": "Must fail without consent"},
                    ).status_code,
                    403,
                )

                created_request_ids: dict[str, int] = {}
                for req_type, msg in (
                    ("access", "Прошу предоставить копию моих данных"),
                    ("correction", "Прошу уточнить учебную группу"),
                    ("deletion", "Прошу удалить мои персональные данные"),
                ):
                    req = client.post(
                        "/api/v1/me/privacy-requests",
                        headers=primary_headers,
                        json={"request_type": req_type, "request_message": msg},
                    )
                    self.assertEqual(req.status_code, 201, (req_type, req.text))
                    self.assertEqual(req.json()["request_type"], req_type)
                    self.assertEqual(req.json()["status"], "submitted")
                    created_request_ids[req_type] = req.json()["id"]

                # Duplicate active request of the same type is rejected with 409.
                dup_access = client.post(
                    "/api/v1/me/privacy-requests",
                    headers=primary_headers,
                    json={
                        "request_type": "access",
                        "request_message": "Повторный запрос",
                    },
                )
                self.assertEqual(dup_access.status_code, 409, dup_access.text)

                # attendance_appeal requires active consent even though /me/privacy-requests uses SessionUser.
                blocked_appeal = client.post(
                    "/api/v1/me/privacy-requests",
                    headers=primary_headers,
                    json={
                        "request_type": "attendance_appeal",
                        "subject_id": 777,
                        "request_message": "Был на паре, но QR не отсканировался",
                    },
                )
                self.assertEqual(
                    blocked_appeal.status_code, 403, blocked_appeal.text
                )

                my_requests = client.get(
                    "/api/v1/me/privacy-requests", headers=primary_headers
                )
                self.assertEqual(my_requests.status_code, 200, my_requests.text)
                self.assertEqual(
                    {item["request_type"] for item in my_requests.json()},
                    {"access", "correction", "deletion"},
                )

                # Admin can list and complete a privacy request.
                admin_list = client.get(
                    "/api/v1/admin/privacy-requests", headers=owner_headers
                )
                self.assertEqual(admin_list.status_code, 200, admin_list.text)
                self.assertIn(
                    created_request_ids["access"],
                    {item["id"] for item in admin_list.json()},
                )
                reviewed = client.patch(
                    f"/api/v1/admin/privacy-requests/{created_request_ids['access']}",
                    headers=owner_headers,
                    json={
                        "status": "completed",
                        "resolution_note": "Копия данных направлена пользователю",
                    },
                )
                self.assertEqual(reviewed.status_code, 200, reviewed.text)
                self.assertEqual(reviewed.json()["status"], "completed")
                self.assertIsNotNone(reviewed.json()["completed_at"])

                # 5) Re-accept consent restores access, keeps public_profile=False until explicitly re-enabled.
                reaccepted = client.post(
                    "/api/v1/me/personal-data-consent",
                    headers=primary_headers,
                    json={"accepted": True},
                )
                self.assertEqual(reaccepted.status_code, 200, reaccepted.text)
                self.assertTrue(reaccepted.json()["accepted"])

                me_restored = client.get("/api/v1/auth/me", headers=primary_headers)
                self.assertEqual(me_restored.status_code, 200, me_restored.text)
                self.assertTrue(
                    me_restored.json()["personal_data_consent"]["accepted"]
                )
                self.assertFalse(me_restored.json()["profile"]["public_profile"])

                # attendance_appeal now succeeds with restored consent.
                appeal_ok = client.post(
                    "/api/v1/me/privacy-requests",
                    headers=primary_headers,
                    json={
                        "request_type": "attendance_appeal",
                        "subject_id": 777,
                        "request_message": "Был на паре, но QR не отсканировался",
                    },
                )
                self.assertEqual(appeal_ok.status_code, 201, appeal_ok.text)
                self.assertEqual(appeal_ok.json()["request_type"], "attendance_appeal")

                # Re-enabling public profile restores visibility to viewer.
                re_public = client.patch(
                    "/api/v1/me/profile",
                    headers=primary_headers,
                    json={"public_profile": True},
                )
                self.assertEqual(re_public.status_code, 200, re_public.text)
                self.assertEqual(
                    client.get(
                        f"/api/v1/members/{subject_id}", headers=viewer_headers
                    ).status_code,
                    200,
                )
            finally:
                client.portal.call(cleanup)


if __name__ == "__main__":
    unittest.main()
