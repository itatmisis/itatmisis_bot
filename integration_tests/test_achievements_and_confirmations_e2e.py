from __future__ import annotations

import hashlib
import hmac
import io
import json
import os
import secrets
import unittest
from datetime import UTC, datetime, timedelta
from urllib.parse import urlencode, urlsplit
from uuid import uuid4

from fastapi.testclient import TestClient
from openpyxl import load_workbook

from bot.settings import Settings
from community.registration_confirmations import confirmation_broadcast_id
from repositories.community.registration_confirmations import (
    PostgresRegistrationConfirmations,
)
from web.app import create_app


BOT_TOKEN = "123456:INTEGRATION_TOKEN"


def telegram_init_data(
    user_id: int,
    *,
    first_name: str = "Community User",
    username: str | None = None,
) -> str:
    values = {
        "auth_date": str(int(datetime.now(UTC).timestamp())),
        "query_id": "achievements-confirmations-integration",
        "user": json.dumps(
            {
                "id": user_id,
                "first_name": first_name,
                "username": username or f"user_{user_id}",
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
class AchievementsAndConfirmationsE2EIntegrationTests(unittest.TestCase):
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

    def _login(
        self,
        client: TestClient,
        user_id: int,
        *,
        first_name: str = "Community User",
    ) -> dict[str, str]:
        response = client.post(
            "/api/v1/auth/telegram",
            json={
                "init_data": telegram_init_data(user_id, first_name=first_name),
                "personal_data_consent": True,
            },
        )
        self.assertEqual(response.status_code, 200, response.text)
        return {"Authorization": f"Bearer {response.json()['token']}"}

    def _create_published_limited_event(
        self,
        client: TestClient,
        owner_headers: dict[str, str],
        *,
        suffix: str,
        team_registration_enabled: bool = True,
    ) -> int:
        starts_at = datetime.now(UTC) + timedelta(days=2)
        catalog = client.get(
            "/api/v1/admin/attribution/catalog", headers=owner_headers
        )
        self.assertEqual(catalog.status_code, 200, catalog.text)
        unit_id = catalog.json()["units"][0]["id"]
        activity_type_id = catalog.json()["activity_types"][0]["id"]
        semester_id = catalog.json()["semesters"][0]["id"]
        created = client.post(
            "/api/v1/admin/events",
            headers=owner_headers,
            json={
                "community_id": 1,
                "activity_origin": "own",
                "activity_type_id": activity_type_id,
                "semester_id": semester_id,
                "lead_club_id": unit_id,
                "slug": f"confirm-event-{suffix}",
                "title": f"Confirmation Event {suffix}",
                "participation_policy": "limited",
                "capacity": 10,
                "capacity_unit": "people",
                "approval_required": True,
                "team_registration_enabled": team_registration_enabled,
                "occurrences": [
                    {
                        "starts_at": starts_at.isoformat(),
                        "ends_at": (starts_at + timedelta(hours=2)).isoformat(),
                        "place_name": "Аудитория Б-636",
                    }
                ],
            },
        )
        self.assertEqual(created.status_code, 201, created.text)
        event_id = created.json()["id"]
        published = client.patch(
            f"/api/v1/admin/events/{event_id}",
            headers=owner_headers,
            json={"status": "published"},
        )
        self.assertEqual(published.status_code, 200, published.text)
        return event_id

    def test_event_registration_confirmations_lifecycle_individual_and_team(self) -> None:
        base_id = 1_500_000_000 + secrets.randbelow(50_000_000)
        owner_id = base_id
        alice_id = base_id + 1
        bob_id = base_id + 2
        captain_id = base_id + 3
        member_id = base_id + 4
        suffix = secrets.token_hex(4)
        created_users = [owner_id, alice_id, bob_id, captain_id, member_id]
        created_event_id: int | None = None
        request_id = uuid4()
        broadcast_id = confirmation_broadcast_id(request_id)

        app = create_app(settings=self._build_settings(owner_id=owner_id))
        with TestClient(app) as client:
            assert client.portal is not None

            async def cleanup() -> None:
                await app.state.pool.execute(
                    "DELETE FROM broadcasts WHERE id = $1 OR created_by = ANY($2::bigint[])",
                    broadcast_id,
                    created_users,
                )
                if created_event_id is not None:
                    await app.state.pool.execute(
                        "DELETE FROM events WHERE id = $1", created_event_id
                    )
                await app.state.pool.execute(
                    "DELETE FROM admin_audit_log WHERE actor_id = ANY($1::bigint[])",
                    created_users,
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
                owner = self._login(client, owner_id, first_name="Owner")
                alice = self._login(client, alice_id, first_name="Alice")
                bob = self._login(client, bob_id, first_name="Bob")
                captain = self._login(client, captain_id, first_name="Captain")
                self._login(client, member_id, first_name="Member")

                created_event_id = self._create_published_limited_event(
                    client, owner, suffix=suffix, team_registration_enabled=True
                )

                # Individual and team applications submitted and approved.
                alice_app = client.post(
                    f"/api/v1/events/{created_event_id}/applications",
                    headers=alice,
                    json={"note": "Alice individual"},
                )
                self.assertEqual(alice_app.status_code, 201, alice_app.text)
                bob_app = client.post(
                    f"/api/v1/events/{created_event_id}/applications",
                    headers=bob,
                    json={"note": "Bob individual"},
                )
                self.assertEqual(bob_app.status_code, 201, bob_app.text)
                team_resp = client.post(
                    f"/api/v1/events/{created_event_id}/teams",
                    headers=captain,
                    json={"name": f"Alpha {suffix}", "note": "Team registration"},
                )
                self.assertEqual(team_resp.status_code, 201, team_resp.text)
                team_id = team_resp.json()["id"]
                team_app_id = team_resp.json()["application"]["id"]

                for app_id in (
                    alice_app.json()["id"],
                    bob_app.json()["id"],
                    team_app_id,
                ):
                    approved = client.patch(
                        f"/api/v1/admin/applications/{app_id}",
                        headers=owner,
                        json={"status": "approved"},
                    )
                    self.assertEqual(approved.status_code, 200, approved.text)

                added_member = client.post(
                    f"/api/v1/admin/teams/{team_id}/members",
                    headers=owner,
                    json={"user_id": member_id},
                )
                self.assertEqual(added_member.status_code, 200, added_member.text)
                self.assertEqual(
                    set(added_member.json()["member_user_ids"]),
                    {captain_id, member_id},
                )

                # Regular participant cannot access confirmation admin endpoints.
                self.assertEqual(
                    client.get(
                        f"/api/v1/admin/events/{created_event_id}/registration-confirmation",
                        headers=alice,
                    ).status_code,
                    403,
                )

                # Overview reports 4 eligible recipients (alice, bob, captain, member).
                overview_before = client.get(
                    f"/api/v1/admin/events/{created_event_id}/registration-confirmation",
                    headers=owner,
                )
                self.assertEqual(
                    overview_before.status_code, 200, overview_before.text
                )
                self.assertEqual(overview_before.headers["cache-control"], "no-store")
                self.assertEqual(overview_before.json()["eligible_recipients"], 4)
                self.assertIsNone(overview_before.json()["latest"])

                # Mismatched expected_recipients returns 409.
                mismatch = client.post(
                    f"/api/v1/admin/events/{created_event_id}/registration-confirmation",
                    headers=owner,
                    json={"request_id": str(request_id), "expected_recipients": 3},
                )
                self.assertEqual(mismatch.status_code, 409, mismatch.text)

                # Enqueue confirmation batch (202), verify idempotent replay and concurrent lock.
                enqueued = client.post(
                    f"/api/v1/admin/events/{created_event_id}/registration-confirmation",
                    headers=owner,
                    json={"request_id": str(request_id), "expected_recipients": 4},
                )
                self.assertEqual(enqueued.status_code, 202, enqueued.text)
                self.assertEqual(enqueued.json()["eligible_recipients"], 4)
                self.assertEqual(enqueued.json()["latest"]["recipient_count"], 4)
                self.assertEqual(enqueued.json()["latest"]["status"], "queued")

                replayed = client.post(
                    f"/api/v1/admin/events/{created_event_id}/registration-confirmation",
                    headers=owner,
                    json={"request_id": str(request_id), "expected_recipients": 4},
                )
                self.assertEqual(replayed.status_code, 202, replayed.text)

                overlapping = client.post(
                    f"/api/v1/admin/events/{created_event_id}/registration-confirmation",
                    headers=owner,
                    json={"request_id": str(uuid4()), "expected_recipients": 4},
                )
                self.assertEqual(overlapping.status_code, 409, overlapping.text)

                # Verify delivery kinds and simulate broadcast delivery completion.
                async def check_delivery_and_mark_sent() -> dict[int, str | None]:
                    repo = PostgresRegistrationConfirmations(app.state.pool)
                    kinds = {
                        uid: await repo.delivery_kind(broadcast_id, uid)
                        for uid in (alice_id, bob_id, captain_id, member_id)
                    }
                    await app.state.pool.execute(
                        """
                        UPDATE broadcast_deliveries
                        SET status = 'sent', sent_at = CURRENT_TIMESTAMP
                        WHERE broadcast_id = $1
                        """,
                        broadcast_id,
                    )
                    await app.state.pool.execute(
                        """
                        UPDATE broadcasts
                        SET status = 'completed', sent_count = 4, updated_at = CURRENT_TIMESTAMP
                        WHERE id = $1
                        """,
                        broadcast_id,
                    )
                    return kinds

                kinds = client.portal.call(check_delivery_and_mark_sent)
                self.assertEqual(
                    kinds,
                    {
                        alice_id: "individual",
                        bob_id: "individual",
                        captain_id: "captain",
                        member_id: "member",
                    },
                )

                # Admin views show all recipients awaiting confirmation response.
                apps_awaiting = client.get(
                    f"/api/v1/admin/events/{created_event_id}/applications",
                    headers=owner,
                )
                self.assertEqual(apps_awaiting.status_code, 200, apps_awaiting.text)
                self.assertTrue(
                    all(
                        item["awaiting_confirmation_response"]
                        for item in apps_awaiting.json()
                    )
                )
                teams_awaiting = client.get(
                    f"/api/v1/admin/events/{created_event_id}/teams", headers=owner
                )
                self.assertEqual(teams_awaiting.status_code, 200, teams_awaiting.text)
                self.assertEqual(
                    teams_awaiting.json()[0]["awaiting_confirmation_count"], 2
                )

                # Alice confirms, Bob declines (withdrawn), team member declines (removed from team only).
                async def apply_responses() -> tuple:
                    repo = PostgresRegistrationConfirmations(app.state.pool)
                    alice_ok = await repo.respond(
                        broadcast_id=broadcast_id,
                        user_id=alice_id,
                        answer="confirmed",
                    )
                    alice_repeat = await repo.respond(
                        broadcast_id=broadcast_id,
                        user_id=alice_id,
                        answer="confirmed",
                    )
                    bob_decline = await repo.respond(
                        broadcast_id=broadcast_id,
                        user_id=bob_id,
                        answer="declined",
                    )
                    member_decline = await repo.respond(
                        broadcast_id=broadcast_id,
                        user_id=member_id,
                        answer="declined",
                    )
                    return alice_ok, alice_repeat, bob_decline, member_decline

                alice_ok, alice_repeat, bob_decline, member_decline = (
                    client.portal.call(apply_responses)
                )
                assert alice_ok is not None
                assert alice_repeat is not None
                assert bob_decline is not None
                assert member_decline is not None
                self.assertEqual(alice_ok.answer, "confirmed")
                self.assertEqual(alice_repeat.answer, "confirmed")
                self.assertEqual(bob_decline.answer, "declined")
                self.assertEqual(bob_decline.withdrawal_recipients, [bob_id])
                self.assertFalse(bob_decline.whole_team)
                self.assertEqual(member_decline.answer, "declined")
                self.assertEqual(member_decline.withdrawal_recipients, [member_id])
                self.assertFalse(member_decline.whole_team)

                # Updated overview and registrations summary reflect 1 confirmed, 2 declined, 2 remaining eligible.
                overview_after = client.get(
                    f"/api/v1/admin/events/{created_event_id}/registration-confirmation",
                    headers=owner,
                )
                self.assertEqual(overview_after.status_code, 200, overview_after.text)
                self.assertEqual(overview_after.json()["eligible_recipients"], 2)
                self.assertEqual(overview_after.json()["latest"]["confirmed"], 1)
                self.assertEqual(overview_after.json()["latest"]["declined"], 2)

                summary = client.get(
                    f"/api/v1/admin/events/{created_event_id}/registrations",
                    headers=owner,
                )
                self.assertEqual(summary.status_code, 200, summary.text)
                self.assertEqual(summary.headers["cache-control"], "no-store")
                self.assertEqual(summary.json()["approved"], 2)
                self.assertEqual(summary.json()["confirmed_participation"], 1)
                self.assertEqual(summary.json()["declined_participation"], 2)

                apps_after = client.get(
                    f"/api/v1/admin/events/{created_event_id}/applications",
                    headers=owner,
                )
                by_user = {item["user_id"]: item for item in apps_after.json()}
                self.assertFalse(by_user[alice_id]["awaiting_confirmation_response"])
                self.assertEqual(by_user[bob_id]["status"], "withdrawn")
                self.assertTrue(by_user[bob_id]["declined_by_participant"])
                self.assertTrue(by_user[captain_id]["awaiting_confirmation_response"])

                teams_after = client.get(
                    f"/api/v1/admin/events/{created_event_id}/teams", headers=owner
                )
                self.assertEqual(
                    teams_after.json()[0]["member_user_ids"], [captain_id]
                )
                self.assertEqual(
                    teams_after.json()[0]["awaiting_confirmation_count"], 1
                )

                # Prepare and download registration export XLSX via public token.
                prepared = client.post(
                    f"/api/v1/admin/events/{created_event_id}/registration-export",
                    headers=owner,
                )
                self.assertEqual(prepared.status_code, 200, prepared.text)
                export_path = urlsplit(prepared.json()["url"]).path
                export_dl = client.get(export_path)
                self.assertEqual(export_dl.status_code, 200, export_dl.text)
                wb = load_workbook(io.BytesIO(export_dl.content), data_only=True)
                self.assertGreaterEqual(wb.active.max_row, 3)
                wb.close()
            finally:
                client.portal.call(cleanup)

    def test_achievements_levels_visibility_grant_promote_bulk_and_revoke(self) -> None:
        base_id = 1_550_000_000 + secrets.randbelow(50_000_000)
        owner_id = base_id
        member_id = base_id + 1
        viewer_id = base_id + 2
        regular_id = base_id + 3
        suffix = secrets.token_hex(4)
        created_users = [owner_id, member_id, viewer_id, regular_id]
        created_achievement_ids: list[int] = []
        created_event_id: int | None = None

        app = create_app(settings=self._build_settings(owner_id=owner_id))
        with TestClient(app) as client:
            assert client.portal is not None

            async def cleanup() -> None:
                await app.state.pool.execute(
                    "DELETE FROM broadcasts WHERE created_by = ANY($1::bigint[])",
                    created_users,
                )
                if created_achievement_ids:
                    await app.state.pool.execute(
                        "DELETE FROM achievement_definitions WHERE id = ANY($1::bigint[])",
                        created_achievement_ids,
                    )
                if created_event_id is not None:
                    await app.state.pool.execute(
                        "DELETE FROM events WHERE id = $1", created_event_id
                    )
                await app.state.pool.execute(
                    "DELETE FROM admin_audit_log WHERE actor_id = ANY($1::bigint[])",
                    created_users,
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
                owner = self._login(client, owner_id, first_name="Owner")
                member = self._login(client, member_id, first_name="Recipient")
                viewer = self._login(client, viewer_id, first_name="Viewer")
                regular = self._login(client, regular_id, first_name="Regular")

                # Enable public profile and public achievements for recipient.
                profile = client.patch(
                    "/api/v1/me/profile",
                    headers=member,
                    json={
                        "public_profile": True,
                        "public_achievements": True,
                        "public_name": f"Achiever {suffix}",
                    },
                )
                self.assertEqual(profile.status_code, 200, profile.text)

                # Regular user cannot create or award achievements.
                self.assertEqual(
                    client.post(
                        "/api/v1/admin/achievements",
                        headers=regular,
                        json={
                            "community_id": 1,
                            "slug": f"forbid-{suffix}",
                            "title": "Forbidden",
                        },
                    ).status_code,
                    403,
                )

                # Create multi-level public achievement as draft.
                public_slug = f"mentor-star-{suffix}"
                created_pub = client.post(
                    "/api/v1/admin/achievements",
                    headers=owner,
                    json={
                        "community_id": 1,
                        "slug": public_slug,
                        "title": "Звезда сообщества",
                        "description": "Многоуровневая публичная ачивка",
                        "visibility": "public",
                        "status": "draft",
                        "has_levels": True,
                        "levels": [
                            {"level": 1, "label": "Бронза"},
                            {"level": 2, "label": "Серебро"},
                        ],
                    },
                )
                self.assertEqual(created_pub.status_code, 201, created_pub.text)
                public_ach_id = created_pub.json()["id"]
                created_achievement_ids.append(public_ach_id)
                self.assertEqual(len(created_pub.json()["levels"]), 2)

                # Cannot award while draft (409).
                draft_award = client.post(
                    f"/api/v1/admin/achievements/{public_ach_id}/awards",
                    headers=owner,
                    json={"user_id": member_id, "reason": "Ранняя выдача"},
                )
                self.assertEqual(draft_award.status_code, 409, draft_award.text)

                # Publish multi-level public achievement.
                published_pub = client.patch(
                    f"/api/v1/admin/achievements/{public_ach_id}",
                    headers=owner,
                    json={"status": "published"},
                )
                self.assertEqual(published_pub.status_code, 200, published_pub.text)

                # Create level-free private achievement (published).
                private_slug = f"internal-helper-{suffix}"
                created_priv = client.post(
                    "/api/v1/admin/achievements",
                    headers=owner,
                    json={
                        "community_id": 1,
                        "slug": private_slug,
                        "title": "Скрытый помощник",
                        "description": "Приватная ачивка без уровней",
                        "visibility": "private",
                        "status": "published",
                        "has_levels": False,
                    },
                )
                self.assertEqual(created_priv.status_code, 201, created_priv.text)
                private_ach_id = created_priv.json()["id"]
                created_achievement_ids.append(private_ach_id)
                self.assertFalse(created_priv.json()["has_levels"])
                self.assertEqual(created_priv.json()["levels"], [])

                # Grant level 1 -> promote to level 2 -> reject level 3 (max level).
                grant_l1 = client.post(
                    f"/api/v1/admin/achievements/{public_ach_id}/awards",
                    headers=owner,
                    json={"user_id": member_id, "reason": "Первый вклад"},
                )
                self.assertEqual(grant_l1.status_code, 200, grant_l1.text)
                public_award_id = grant_l1.json()["id"]
                self.assertEqual(grant_l1.json()["action"], "granted")
                self.assertEqual(grant_l1.json()["current_level"], 1)
                self.assertEqual(grant_l1.json()["max_level"], 2)
                self.assertEqual(grant_l1.json()["current_level_label"], "Бронза")

                promote_l2 = client.post(
                    f"/api/v1/admin/achievements/{public_ach_id}/awards",
                    headers=owner,
                    json={"user_id": member_id, "reason": "Второй крупный вклад"},
                )
                self.assertEqual(promote_l2.status_code, 200, promote_l2.text)
                self.assertEqual(promote_l2.json()["action"], "promoted")
                self.assertEqual(promote_l2.json()["current_level"], 2)
                self.assertEqual(promote_l2.json()["current_level_label"], "Серебро")

                exceed_max = client.post(
                    f"/api/v1/admin/achievements/{public_ach_id}/awards",
                    headers=owner,
                    json={"user_id": member_id, "reason": "Сверх максимума"},
                )
                self.assertEqual(exceed_max.status_code, 409, exceed_max.text)

                # Guardrails: cannot remove already-awarded level 2 or disable levels.
                remove_awarded_level = client.patch(
                    f"/api/v1/admin/achievements/{public_ach_id}",
                    headers=owner,
                    json={"levels": [{"level": 1, "label": "Бронза"}]},
                )
                self.assertEqual(
                    remove_awarded_level.status_code, 409, remove_awarded_level.text
                )
                disable_levels = client.patch(
                    f"/api/v1/admin/achievements/{public_ach_id}",
                    headers=owner,
                    json={"has_levels": False},
                )
                self.assertEqual(disable_levels.status_code, 409, disable_levels.text)

                # Award level-free private achievement once; second award returns 409.
                grant_priv = client.post(
                    f"/api/v1/admin/achievements/{private_ach_id}/awards",
                    headers=owner,
                    json={"user_id": member_id, "reason": "Внутреннее участие"},
                )
                self.assertEqual(grant_priv.status_code, 200, grant_priv.text)
                self.assertFalse(grant_priv.json()["has_levels"])
                dup_priv = client.post(
                    f"/api/v1/admin/achievements/{private_ach_id}/awards",
                    headers=owner,
                    json={"user_id": member_id, "reason": "Дубликат"},
                )
                self.assertEqual(dup_priv.status_code, 409, dup_priv.text)

                # Visibility: owner sees both public & private; viewer sees only public.
                my_achievements = client.get("/api/v1/me/achievements", headers=member)
                self.assertEqual(
                    my_achievements.status_code, 200, my_achievements.text
                )
                self.assertEqual(
                    {item["slug"] for item in my_achievements.json()},
                    {public_slug, private_slug},
                )
                public_item = next(
                    item
                    for item in my_achievements.json()
                    if item["slug"] == public_slug
                )
                self.assertEqual(public_item["level"], 2)
                self.assertEqual(public_item["level_label"], "Серебро")

                viewer_profile = client.get(
                    f"/api/v1/members/{member_id}", headers=viewer
                )
                self.assertEqual(viewer_profile.status_code, 200, viewer_profile.text)
                self.assertEqual(
                    [item["slug"] for item in viewer_profile.json()["achievements"]],
                    [public_slug],
                )

                # Toggling public_achievements=False hides achievements from directory while keeping /me/achievements.
                self.assertEqual(
                    client.patch(
                        "/api/v1/me/profile",
                        headers=member,
                        json={"public_achievements": False},
                    ).status_code,
                    200,
                )
                hidden_view = client.get(
                    f"/api/v1/members/{member_id}", headers=viewer
                )
                self.assertEqual(hidden_view.json()["achievements"], [])
                self.assertEqual(
                    len(client.get("/api/v1/me/achievements", headers=member).json()),
                    2,
                )
                self.assertEqual(
                    client.patch(
                        "/api/v1/me/profile",
                        headers=member,
                        json={"public_achievements": True},
                    ).status_code,
                    200,
                )

                # Admin user lookup and award history check.
                user_search = client.get(
                    f"/api/v1/admin/achievements/users?query={member_id}",
                    headers=owner,
                )
                self.assertEqual(user_search.status_code, 200, user_search.text)
                self.assertEqual(user_search.json()[0]["id"], member_id)

                admin_awards = client.get(
                    f"/api/v1/admin/achievements/users/{member_id}/awards",
                    headers=owner,
                )
                self.assertEqual(admin_awards.status_code, 200, admin_awards.text)
                pub_award_detail = next(
                    item for item in admin_awards.json() if item["id"] == public_award_id
                )
                self.assertEqual(
                    [entry["action"] for entry in pub_award_detail["history"]],
                    ["promoted", "granted"],
                )

                # Revoke public award -> disappears from /me/achievements & /members/{id}; history logs revoke.
                revoked = client.delete(
                    f"/api/v1/admin/achievements/awards/{public_award_id}",
                    headers=owner,
                )
                self.assertEqual(revoked.status_code, 204, revoked.text)
                self.assertEqual(
                    client.delete(
                        f"/api/v1/admin/achievements/awards/{public_award_id}",
                        headers=owner,
                    ).status_code,
                    404,
                )
                self.assertEqual(
                    [
                        item["slug"]
                        for item in client.get(
                            "/api/v1/me/achievements", headers=member
                        ).json()
                    ],
                    [private_slug],
                )
                self.assertEqual(
                    client.get(
                        f"/api/v1/members/{member_id}", headers=viewer
                    ).json()["achievements"],
                    [],
                )

                async def check_revoked_history() -> list[str]:
                    rows = await app.state.pool.fetch(
                        """
                        SELECT action FROM achievement_award_history
                        WHERE award_id = $1 ORDER BY id
                        """,
                        public_award_id,
                    )
                    return [row["action"] for row in rows]

                self.assertEqual(
                    client.portal.call(check_revoked_history),
                    ["granted", "promoted", "revoked"],
                )

                # Bulk event achievement preview & confirm flow.
                created_event_id = self._create_published_limited_event(
                    client, owner, suffix=f"ach-{suffix}", team_registration_enabled=False
                )
                app_resp = client.post(
                    f"/api/v1/events/{created_event_id}/applications",
                    headers=member,
                    json={"note": "Event attendee"},
                )
                self.assertEqual(app_resp.status_code, 201, app_resp.text)
                self.assertEqual(
                    client.patch(
                        f"/api/v1/admin/applications/{app_resp.json()['id']}",
                        headers=owner,
                        json={"status": "approved"},
                    ).status_code,
                    200,
                )

                event_badge_slug = f"event-badge-{suffix}"
                event_badge = client.post(
                    "/api/v1/admin/achievements",
                    headers=owner,
                    json={
                        "community_id": 1,
                        "slug": event_badge_slug,
                        "title": "Участник хакатона",
                        "visibility": "public",
                        "status": "published",
                        "has_levels": False,
                    },
                )
                self.assertEqual(event_badge.status_code, 201, event_badge.text)
                event_badge_id = event_badge.json()["id"]
                created_achievement_ids.append(event_badge_id)

                preview = client.post(
                    f"/api/v1/admin/events/{created_event_id}/achievement-preview",
                    headers=owner,
                    json={
                        "achievement_id": event_badge_id,
                        "audience": "registered",
                        "reason": "Участие в мероприятии",
                    },
                )
                self.assertEqual(preview.status_code, 200, preview.text)
                self.assertEqual(preview.json()["recipient_count"], 1)
                self.assertEqual(preview.json()["already_awarded"], 0)
                self.assertEqual(preview.json()["to_award"], 1)

                confirmed = client.post(
                    f"/api/v1/admin/events/{created_event_id}/achievement-awards",
                    headers=owner,
                    json={"preview_id": preview.json()["preview_id"]},
                )
                self.assertEqual(confirmed.status_code, 200, confirmed.text)
                self.assertEqual(confirmed.json()["awarded"], 1)
                self.assertEqual(confirmed.json()["skipped"], 0)

                self.assertIn(
                    event_badge_slug,
                    {
                        item["slug"]
                        for item in client.get(
                            "/api/v1/me/achievements", headers=member
                        ).json()
                    },
                )
                public_after_bulk = client.get(
                    f"/api/v1/members/{member_id}", headers=viewer
                )
                self.assertEqual(
                    public_after_bulk.status_code, 200, public_after_bulk.text
                )
                self.assertEqual(
                    [item["slug"] for item in public_after_bulk.json()["achievements"]],
                    [event_badge_slug],
                )
                second_preview = client.post(
                    f"/api/v1/admin/events/{created_event_id}/achievement-preview",
                    headers=owner,
                    json={
                        "achievement_id": event_badge_id,
                        "audience": "registered",
                        "reason": "Повторная проверка",
                    },
                )
                self.assertEqual(second_preview.status_code, 200, second_preview.text)
                self.assertEqual(second_preview.json()["already_awarded"], 1)
                self.assertEqual(second_preview.json()["to_award"], 0)
            finally:
                client.portal.call(cleanup)


if __name__ == "__main__":
    unittest.main()
