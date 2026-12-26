from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import unittest
from contextlib import ExitStack
from datetime import UTC, datetime, timedelta
from urllib.parse import urlencode

from aiogram import Bot, Dispatcher
from aiogram.types import CallbackQuery, Message
from fastapi.testclient import TestClient

from bot.middlewares.analytics import BotAnalyticsMiddleware
from bot.settings import Settings
from repositories.community.tracking import PostgresTrackingRepository
from web.app import create_app


BOT_TOKEN = "123456:INTEGRATION_TOKEN"


def telegram_init_data(user_id: int) -> str:
    values = {
        "auth_date": str(int(datetime.now(UTC).timestamp())),
        "query_id": "integration",
        "user": json.dumps(
            {"id": user_id, "first_name": "Web Test", "username": "web_test"},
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
class WebApiIntegrationTests(unittest.TestCase):
    def _build_settings(
        self,
        *,
        owner_id: int,
        cms_service_token: str = "",
    ) -> Settings:
        return Settings(
            _env_file=None,
            bot_token=BOT_TOKEN,
            bot_name="itam-test",
            postgres_host=os.environ["POSTGRES_HOST"],
            postgres_port=int(os.environ["POSTGRES_PORT"]),
            postgres_db=os.environ["POSTGRES_DB"],
            postgres_user=os.environ["POSTGRES_USER"],
            postgres_password=os.environ["POSTGRES_PASSWORD"],
            redis_host=os.environ["REDIS_HOST"],
            redis_port=int(os.environ["REDIS_PORT"]),
            secret="integration-web-secret-32-bytes-long",
            community_owner_ids=str(owner_id),
            cms_service_token=cms_service_token,
            mini_app_url="https://community.example/app/",
        )

    def _login(
        self,
        client: TestClient,
        user_id: int,
    ) -> tuple[dict[str, str], dict]:
        response = client.post(
            "/api/v1/auth/telegram",
            json={
                "init_data": telegram_init_data(user_id),
                "personal_data_consent": True,
            },
        )
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        return {"Authorization": f"Bearer {body['token']}"}, body

    def _create_campaign_and_event(
        self,
        client: TestClient,
        headers: dict[str, str],
        *,
        suffix: str,
        starts_at: datetime,
    ) -> tuple[int, int, int]:
        campaign = client.post(
            "/api/v1/admin/campaigns",
            headers=headers,
            json={
                "community_id": 1,
                "slug": f"web-campaign-{suffix}",
                "title": "Web campaign",
                "starts_at": starts_at.isoformat(),
                "ends_at": (starts_at + timedelta(days=14)).isoformat(),
                "status": "active",
                "leaderboard_enabled": True,
            },
        )
        self.assertEqual(campaign.status_code, 201, campaign.text)
        catalog = client.get(
            "/api/v1/admin/attribution/catalog", headers=headers
        )
        self.assertEqual(catalog.status_code, 200, catalog.text)
        self.assertTrue(catalog.json()["units"])
        self.assertTrue(catalog.json()["activity_types"])
        unit_id = catalog.json()["units"][0]["id"]
        activity_type_id = catalog.json()["activity_types"][0]["id"]
        event = client.post(
            "/api/v1/admin/events",
            headers=headers,
            json={
                "community_id": 1,
                "campaign_id": campaign.json()["id"],
                "activity_origin": "own",
                "activity_type_id": activity_type_id,
                "lead_club_id": unit_id,
                "slug": f"web-event-{suffix}",
                "title": "Web event",
                "participation_policy": "open",
                "base_points": 2,
                "bonus_points_limit": 3,
                "occurrences": [
                    {
                        "starts_at": starts_at.isoformat(),
                        "ends_at": (starts_at + timedelta(hours=2)).isoformat(),
                        "place_name": "Test room",
                    }
                ],
            },
        )
        self.assertEqual(event.status_code, 201, event.text)
        event_id = event.json()["id"]
        occurrence_id = event.json()["occurrences"][0]["id"]
        published = client.patch(
            f"/api/v1/admin/events/{event_id}",
            headers=headers,
            json={"status": "published"},
        )
        self.assertEqual(published.status_code, 200, published.text)
        return campaign.json()["id"], event_id, occurrence_id

    def test_cms_usage_hides_historical_login_actions(self) -> None:
        uid = 1_450_000_000 + secrets.randbelow(10_000_000)
        service_token = secrets.token_urlsafe(32)
        app = create_app(settings=self._build_settings(owner_id=uid, cms_service_token=service_token))
        with TestClient(app) as client:
            owner, _ = self._login(client, uid)
            assert client.portal is not None
            call, pool = client.portal.call, app.state.pool
            headers = {"X-ITAM-CMS-Token": service_token, "X-ITAM-CMS-Actor-Id": str(uid)}
            try:
                call(pool.executemany, """
                    INSERT INTO analytics_events (community_id,user_id,surface,event_name,action)
                    VALUES (1,$1,'bot','bot_button_clicked',$2)
                """, [(uid, "CMSLOGIN:fixture-private"), (uid, "aclogin:fixture-private")])
                for path, auth in (("cms", headers), ("admin", owner)):
                    result = client.get(f"/api/v1/{path}/analytics/usage", headers=auth)
                    self.assertEqual(result.status_code, 200, result.text)
                    self.assertNotIn("fixture-private", result.text)
                    actions = {r["action"] for r in result.json()["actions"]}
                    self.assertTrue({"aclogin:<redacted>", "cmslogin:<redacted>"} <= actions)
            finally:
                call(pool.execute, "DELETE FROM analytics_events WHERE user_id=$1", uid)

    def test_analyst_usage_masks_legacy_actions_and_counts_only_product_events(self) -> None:
        for prefix in ("aclogin:", "cmslogin:"):
            with self.subTest(prefix=prefix):
                self._check_login_redaction(prefix)

    def _check_login_redaction(self, prefix: str) -> None:
        owner_id = 1_400_000_000 + secrets.randbelow(100_000_000)
        analyst_id = owner_id + 1
        app = create_app(settings=self._build_settings(owner_id=owner_id))
        with TestClient(app) as client:
            owner, _ = self._login(client, owner_id)
            analyst, _ = self._login(client, analyst_id)
            assert client.portal is not None
            call = client.portal.call
            pool = app.state.pool
            community = call(
                pool.fetchval,
                "INSERT INTO communities (slug, name) VALUES ($1, 'Usage test') RETURNING id",
                f"usage-test-{owner_id}",
            )
            try:
                grant = client.post("/api/v1/admin/roles", headers=owner, json={
                    "user_id": analyst_id, "role": "analyst",
                    "scope_type": "community", "scope_id": community,
                })
                self.assertEqual(grant.status_code, 201, grant.text)
                now = datetime.now(UTC)
                previous, current = now - timedelta(days=8), now - timedelta(days=1)
                call(pool.executemany, """
                    INSERT INTO analytics_events
                        (community_id, user_id, occurred_at, surface, event_name, action)
                    VALUES ($1, $2, $3, $4, $5, $6)
                """, [
                    (community, owner_id, previous, "bot", "bot_button_clicked", f"{prefix}fixture-old"),
                    (community, owner_id, current, "bot", "bot_button_clicked", f" {prefix.upper()}fixture-other"),
                    (community, owner_id, current, "bot", "bot_command_used", "untracked"),
                    (community, analyst_id, current, "mini_app", "mini_app_opened", None),
                    *((community, analyst_id, when, "mini_app", name, None)
                      for when in (previous, current)
                      for name in ("mini_app_web_vital", "mini_app_performance")),
                ])
                write = client.post("/api/v1/analytics/events", headers=owner, json={
                    "community_id": community, "surface": "bot", "event_name": "bot_button_clicked",
                    "action": f"{prefix}fixture-new",
                })
                self.assertEqual(write.status_code, 204, write.text)
                stored = call(pool.fetchval, """
                    SELECT action FROM analytics_events WHERE community_id = $1
                    ORDER BY occurred_at DESC LIMIT 1
                """, community)
                self.assertEqual(stored, f"{prefix}<redacted>")

                path = "/api/v1/admin/analytics/usage"
                params = {"community_id": community, "days": 7}
                response = client.get(path, headers=analyst, params=params)
                self.assertEqual(response.status_code, 200, response.text)
                self.assertNotIn("fixture-", response.text)
                usage = response.json()
                totals = usage["totals"]
                self.assertEqual((totals["total_actions"], totals["bot_actions"],
                                  totals["mini_app_actions"]), (3, 2, 1))
                self.assertEqual((totals["active_users"], totals["new_users"]), (2, 1))
                self.assertEqual(usage["deltas"]["total_actions_percent"], 200)
                self.assertEqual(usage["deltas"]["active_users_percent"], 100)
                self.assertEqual(usage["deltas"]["new_users_percent"], 0)
                for key, expected in (("actions", 3), ("mini_app_actions", 1), ("new_users", 1)):
                    self.assertEqual(sum(row[key] for row in usage["daily"]), expected)
                self.assertEqual(
                    [(row["action"], row["actions"], row["unique_users"], row["previous_actions"],
                      row["change_percent"]) for row in usage["actions"]],
                    [(f"{prefix}<redacted>", 2, 1, 1, 100), (None, 1, 1, 0, None)],
                )
                mini = client.get(path, headers=analyst, params={**params, "surface": "mini_app"})
                self.assertEqual(mini.status_code, 200, mini.text)
                self.assertEqual(mini.json()["totals"]["total_actions"], 1)
                self.assertIsNone(mini.json()["deltas"]["total_actions_percent"])
            finally:
                call(pool.execute, "DELETE FROM analytics_events WHERE community_id = $1", community)
                call(pool.execute, """
                    DELETE FROM community_role_assignments
                    WHERE user_id = $1 AND scope_type = 'community' AND scope_id = $2
                """, analyst_id, community)
                call(pool.execute, "DELETE FROM communities WHERE id = $1", community)

    def test_bot_updates_and_feedback_reach_usage_without_payload_noise(self) -> None:
        uid = 1_800_000_000 + secrets.randbelow(10_000_000)
        app = create_app(settings=self._build_settings(owner_id=uid))
        with TestClient(app) as client, ExitStack() as cleanup:
            owner, _ = self._login(client, uid)
            assert client.portal is not None
            call, pool = client.portal.call, app.state.pool
            cleanup.callback(call, pool.execute, "DELETE FROM analytics_events WHERE user_id = $1", uid)
            path = "/api/v1/admin/analytics/usage?days=7"

            def metrics():
                response = client.get(path, headers=owner)
                self.assertEqual(response.status_code, 200, response.text)
                return {(r["event_name"], r["action"]): (r["actions"], r["previous_actions"])
                        for r in response.json()["actions"]}

            async def feed_telegram():
                dp = Dispatcher()
                dp.update.outer_middleware(BotAnalyticsMiddleware(
                    PostgresTrackingRepository(pool), bot_username="itam_bot"
                ))
                # Echo updates locally: skipping analytics must not swallow a command
                # or pass a normalized (and hence unusable) payload to the handler.
                @dp.message()
                async def on_message(message: Message):
                    return message.text

                @dp.callback_query()
                async def on_callback(callback: CallbackQuery):
                    return callback.data

                sender = {"id": uid, "is_bot": False, "first_name": "Fixture"}
                async with Bot(BOT_TOKEN) as bot:
                    for idx, raw in enumerate(("/new", "/model", "/vlados7529", "/help@other_bot",
                                               "/help@ITAM_BOT", "/start source", "regconf:o192:yes",
                                               "regconf:o777:no", "pf_mj:add_pm:bd,do")):
                        payload = ({"message": {"message_id": idx + 1, "date": 1700000000, "from": sender,
                                                "chat": {"id": uid, "type": "private"}, "text": raw}}
                                   if raw.startswith("/") else
                                   {"callback_query": {"id": str(idx), "chat_instance": "test", "from": sender,
                                                       "data": raw}})
                        self.assertEqual(await dp.feed_raw_update(bot, {
                            "update_id": uid * 100 + idx, **payload,
                        }), raw)
                await dp.storage.close()

            before = metrics()
            call(feed_telegram)
            stored = call(pool.fetch, """
                SELECT event_name, action FROM analytics_events
                WHERE user_id = $1 AND surface = 'bot' ORDER BY telegram_update_id
            """, uid)
            self.assertEqual([tuple(r) for r in stored], [
                ("bot_command_used", "help"), ("bot_started", "start"),
                ("bot_button_clicked", "regconf:id:yes"), ("bot_button_clicked", "regconf:id:no"),
                ("bot_button_clicked", "pf_mj"),
            ])
            for extra, expected in (
                ({"entity_type": "event", "source": "event_card"}, 204),
                ({"entity_type": "event", "source": "event_card", "action": "feedback"}, 204),
                ({"entity_type": "user_feedback", "action": "bug_report"}, 204),
                ({"entity_type": "user_feedback", "action": None}, 422),
                ({"entity_type": "event", "action": "typo"}, 422),
            ):
                response = client.post("/api/v1/analytics/events", headers=owner,
                                       json={"event_name": "feedback_submitted", **extra})
                self.assertEqual(response.status_code, expected, response.text)
            self.assertEqual(call(pool.fetchval, """
                SELECT count(*) FROM analytics_events WHERE user_id = $1
                AND event_name = 'feedback_submitted' AND action IS NULL
            """, uid), 0)

            # Existing rows (including the comparison period) are projected, not overwritten.
            call(pool.executemany, """
                INSERT INTO analytics_events (community_id, user_id, surface, event_name, action, entity_type, occurred_at)
                VALUES (1, $1, $2, $3, $4, $5, CURRENT_TIMESTAMP - $6::integer * INTERVAL '1 day')
            """, [(uid, "bot", "bot_button_clicked", "regconf:o41:yes", None, 8),
                  (uid, "bot", "bot_button_clicked", "pf_mj:save:bd_do", None, 0),
                  (uid, "bot", "bot_command_used", "model", None, 0),
                  (uid, "mini_app", "feedback_submitted", None, "event", 0)])
            after = metrics()
            for key, current, previous in [
                (("bot_button_clicked", "regconf:id:yes"), 1, 1),
                (("bot_button_clicked", "regconf:id:no"), 1, 0),
                (("bot_button_clicked", "pf_mj"), 2, 0),
                (("feedback_submitted", "feedback"), 3, 0),
                (("feedback_submitted", "bug_report"), 1, 0),
            ]:
                old_count, old_prev = before.get(key, (0, 0))
                self.assertEqual(after[key], (old_count + current, old_prev + previous))
            self.assertNotIn(("bot_command_used", "model"), after)
            self.assertNotIn(("bot_button_clicked", "pf_mj:save:bd_do"), after)

    def test_analyst_scoped_read_only_audit(self) -> None:
        owner_id = 1_500_000_000 + secrets.randbelow(10_000_000)
        analyst_id, event_analyst_id = owner_id + 1, owner_id + 2
        suffix = secrets.token_hex(5)
        private = f"private-{suffix}@example.test"
        cms_token = "analyst-ci-integration-service-token"
        app = create_app(settings=self._build_settings(owner_id=owner_id, cms_service_token=cms_token))
        base = "/api/v1/admin"
        with TestClient(app, client=("192.0.2.41", 41000)) as client:
            owner, _ = self._login(client, owner_id)
            analyst, _ = self._login(client, analyst_id)
            restricted, _ = self._login(client, event_analyst_id)
            cms = {"X-ITAM-CMS-Token": cms_token, "X-ITAM-CMS-Actor-Id": str(analyst_id)}

            def get(path: str, headers: dict[str, str], expected: int = 200):
                response = client.get(base + path, headers=headers)
                self.assertEqual(response.status_code, expected, (path, response.text))
                return response.json()

            def grant(user_id: int, role: str, scope: str, scope_id: int) -> int:
                response = client.post(base + "/roles", headers=owner, json={
                    "user_id": user_id, "role": role, "scope_type": scope, "scope_id": scope_id,
                })
                self.assertEqual(response.status_code, 201, response.text)
                return response.json()["id"]

            get("/feedback", {}, 401)
            get("/feedback", analyst, 403)
            _, event, occurrence = self._create_campaign_and_event(
                client, owner, suffix=suffix, starts_at=datetime.now(UTC) + timedelta(days=2),
            )
            _, other_event, _ = self._create_campaign_and_event(
                client, owner, suffix=f"{suffix}-other", starts_at=datetime.now(UTC) + timedelta(days=3),
            )
            assignment = grant(analyst_id, "analyst", "community", 1)
            grant(event_analyst_id, "analyst", "event", event)

            async def seed() -> tuple[int, int, int]:
                async with app.state.pool.acquire() as db, db.transaction():
                    section = await db.fetchval(
                        "SELECT id FROM knowledge_sections WHERE community_id = 1 AND status = 'published' ORDER BY id LIMIT 1"
                    )
                    draft = await db.fetchval("""
                        INSERT INTO knowledge_articles (section_id, slug, title, summary, body, status)
                        VALUES ($1, $2, $3, $3, $3, 'draft') RETURNING id
                    """, section, f"draft-{suffix}", private)
                    published = await db.fetchval("""
                        INSERT INTO knowledge_articles (section_id, slug, title, summary, body, status)
                        VALUES ($1, $2, 'Public title', 'Public summary', 'Public body', 'published') RETURNING id
                    """, section, f"published-{suffix}")
                    mentor = await db.fetchval("""
                        INSERT INTO mentors (community_id, slug, display_name, telegram_user_id, status)
                        VALUES (1, $1, $2, $3, 'draft') RETURNING id
                    """, f"mentor-{suffix}", private, owner_id)
                    await db.execute("""
                        INSERT INTO mentorship_requests (mentor_id, user_id, goal, context, admin_note, manager_comment)
                        VALUES ($1, $2, $3, $3, $3, $3)
                    """, mentor, owner_id, private)
                    fb = await db.fetchval("""
                        INSERT INTO user_feedback (user_id, feedback_type, event_id, message, resolution_note)
                        VALUES ($1, 'feedback', $2, $3, $3) RETURNING id
                    """, owner_id, event, private)
                    await db.execute("""
                        INSERT INTO telegram_users (id, first_name)
                        SELECT $1::bigint + n, 'Synthetic requester' FROM generate_series(3, 7) n
                    """, owner_id)
                    await db.execute("""
                        INSERT INTO privacy_requests (user_id, request_type, subject_id, request_message)
                        SELECT $1::bigint + n, 'attendance_appeal', $2, $3 FROM generate_series(3, 7) n
                    """, owner_id, occurrence, private)
                    await db.execute("INSERT INTO event_plans (occurrence_id, user_id) VALUES ($1, $2)", occurrence, owner_id)
                    await db.execute("""
                        INSERT INTO event_applications (event_id, user_id, note, form_answers)
                        VALUES ($1, $2, $3, jsonb_build_object('email', $3::text))
                    """, event, owner_id, private)
                    await db.execute("""
                        INSERT INTO event_teams (event_id, name, captain_user_id) VALUES ($1, $2, $3)
                    """, event, private, owner_id)
                    return draft, published, fb

            assert client.portal is not None
            draft, published, fb = client.portal.call(seed)
            reviewed = client.post(base + "/roles/reviews", headers=owner, json={"note": private})
            self.assertEqual(reviewed.status_code, 200, reviewed.text)
            self.assertEqual(get("/roles/reviews/status", owner)["last_review_note"], private)
            # Old operational response is intact; the contact exists in the stored fixture.
            self.assertTrue(any(f["message"] == private for f in get("/feedback", owner)))

            for session in (analyst, cms):
                event_base = f"/events/{event}"
                for path, expected in {
                    "/feedback": {"event_id": event, "status": "new", "feedback_type": "feedback"},
                    "/mentors": {"status": "draft", "availability_status": "open"},
                    "/mentorship/requests?status=submitted": {"status": "submitted"},
                    "/privacy-requests": {"request_type": "attendance_appeal", "status": "submitted"},
                    event_base + "/plans": {"occurrence_id": occurrence},
                    event_base + "/applications": {"status": "submitted", "application_type": "individual"},
                    event_base + "/teams": {"status": "forming"},
                }.items():
                    with self.subTest(path=path):
                        data = get(path, session)
                        self.assertEqual(set(data), {"groups"})
                        self.assertTrue(any(all(r[k] == v for k, v in expected.items()) and r["count"] > 0
                                            for r in data["groups"]), data)
                        for row in data["groups"]:
                            self.assertEqual(set(row), set(expected) | {"count"})
                        if path == "/privacy-requests":
                            self.assertTrue(all(r["count"] >= 5 for r in data["groups"]))
                        self.assertNotIn(private, json.dumps(data))
                sections = get("/knowledge/sections", session)
                self.assertTrue(sections)
                articles = get("/knowledge/articles", session)
                draft_summary = next(a for a in articles if a["id"] == draft)
                self.assertTrue(draft_summary["has_title"])
                self.assertNotIn(private, json.dumps(draft_summary))
                draft_details = get(f"/knowledge/articles/{draft}", session)
                self.assertTrue(draft_details["has_body"])
                self.assertNotIn("links", draft_details)
                self.assertNotIn(private, json.dumps(draft_details))
                self.assertEqual(get(f"/knowledge/articles/{published}", session)["body"], "Public body")
                self.assertIn("usage", get("/analytics/consultant", session))
                status = get("/roles/reviews/status", session)
                self.assertGreater(status["active_assignment_count"], 0)
                self.assertTrue(status["last_reviewed_at"])
                self.assertIsNone(status["last_reviewed_by"])
                self.assertEqual(status["last_review_note"], "")
                targets = get("/broadcasts/targets", session)
                self.assertEqual(set(targets), {"clubs", "events"})
                self.assertTrue(any(item["id"] == event for item in targets["events"]))
                for entry in targets["events"]:
                    self.assertEqual(set(entry), {"id", "title", "occurrences"})
                    self.assertTrue(all(set(o) == {"id", "starts_at"} for o in entry["occurrences"]))
                self.assertTrue(all(set(c) == {"id", "title"} for c in targets["clubs"]))

            # Resource grants do not imply community access, or access to another event.
            for resource in ("plans", "applications", "teams"):
                get(f"/events/{event}/{resource}", restricted)
                get(f"/events/{other_event}/{resource}", restricted, 403)
            for path in ("/feedback", "/mentors", "/privacy-requests", "/analytics/consultant"):
                get(path, restricted, 403)
            for path in ("/roles/reviews/status?community_id=2147483647",
                         "/knowledge/sections?community_id=2147483647",
                         "/knowledge/articles?community_id=2147483647",
                         "/mentors/users?query=web", "/mentorship/requests.csv",
                         f"/events/{event}/plans.csv", f"/events/{event}/applications.xlsx",
                         "/roles/users", "/broadcasts"):
                get(path, analyst, 403)
            # Deny precedence also for a mixed role. A failed operation must not change data.
            for mixed in (False, True):
                if mixed:
                    grant(analyst_id, "community_manager", "community", 1)
                for session in (analyst, cms):
                    for method, path, body in (
                        ("POST", "/roles/reviews", {"note": "not saved"}),
                        ("PUT", "/mentorship/settings", {"notification_chat_id": -123}),
                        ("PATCH", f"/feedback/{fb}", {"status": "closed"}),
                        ("DELETE", f"/roles/{assignment}", None),
                    ):
                        response = client.request(method, base + path, headers=session, json=body)
                        self.assertEqual(response.status_code, 403, (path, response.text))
            self.assertEqual(next(r for r in get("/feedback", owner) if r["id"] == fb)["status"], "new")
            self.assertEqual(get("/roles/reviews/status", owner)["last_review_note"], private)

    def test_external_consultant_can_only_read_scrubbed_admin_dashboard(self) -> None:
        owner_id = 1_200_000_000 + secrets.randbelow(100_000_000)
        consultant_id = owner_id + 1
        cms_token = "integration-cms-service-token"
        app = create_app(
            settings=self._build_settings(
                owner_id=owner_id,
                cms_service_token=cms_token,
            )
        )
        dashboard_path = "/api/v1/admin/analytics/consultant"
        with TestClient(app) as client:
            owner, _ = self._login(client, owner_id)
            consultant, _ = self._login(client, consultant_id)
            self.assertEqual(
                client.get(dashboard_path, headers=consultant).status_code, 403
            )
            grant = {
                "user_id": consultant_id,
                "role": "external_consultant",
                "scope_type": "community",
                "scope_id": 1,
            }
            result = client.post("/api/v1/admin/roles", headers=owner, json=grant)
            self.assertEqual(result.status_code, 201, result.text)
            mixed = client.post(
                "/api/v1/admin/roles",
                headers=owner,
                json={**grant, "role": "analyst"},
            )
            self.assertEqual(mixed.status_code, 400, mixed.text)

            async def seed() -> None:
                await app.state.pool.execute(
                    """
                    INSERT INTO telegram_users (id, first_name)
                    SELECT $1::bigint + i, 'QA' FROM generate_series(10, 19) AS i
                    """,
                    owner_id,
                )
                for surface, last_user in (
                    ("bot", owner_id + 19),
                    ("mini_app", owner_id + 18),
                ):
                    await app.state.pool.execute(
                        """
                        INSERT INTO analytics_events (
                            event_name, user_id, community_id, entity_id, properties, occurred_at, surface
                        )
                        SELECT 'QA', id, 1, 'private-entity', '{"email":"private@example.test"}',
                               date_trunc('week', now() AT TIME ZONE 'Europe/Moscow')
                                 AT TIME ZONE 'Europe/Moscow' - interval '5 days', $3
                        FROM telegram_users WHERE id BETWEEN $1 AND $2
                        """,
                        owner_id + 10,
                        last_user,
                        surface,
                    )
                await app.state.pool.execute(
                    """
                    INSERT INTO broadcasts (id, audience, message, scheduled_at, status, updated_at)
                    SELECT $1 || ':' || i, 'all', 'private notification', now(), 'failed',
                           date_trunc('week', now() AT TIME ZONE 'Europe/Moscow')
                             AT TIME ZONE 'Europe/Moscow' - interval '5 days'
                    FROM generate_series(1, 5) AS i
                    """,
                    str(owner_id),
                )

            async def cleanup() -> None:
                await app.state.pool.execute(
                    "DELETE FROM analytics_events WHERE user_id BETWEEN $1 AND $2",
                    owner_id + 10,
                    owner_id + 19,
                )
                await app.state.pool.execute(
                    "DELETE FROM broadcasts WHERE id LIKE $1",
                    f"{owner_id}:%",
                )
                await app.state.pool.execute(
                    "DELETE FROM telegram_users WHERE id BETWEEN $1 AND $2",
                    owner_id + 10,
                    owner_id + 19,
                )

            assert client.portal is not None
            client.portal.call(seed)
            try:
                cms = {
                    "X-ITAM-CMS-Token": cms_token,
                    "X-ITAM-CMS-Actor-Id": str(consultant_id),
                }
                for session in (consultant, cms):
                    dashboard = client.get(dashboard_path, headers=session)
                    self.assertEqual(dashboard.status_code, 200, dashboard.text)
                    self.assertEqual(dashboard.headers["cache-control"], "no-store")
                    body = dashboard.json()
                    self.assertEqual(set(body), {"usage", "incidents"})
                    self.assertEqual(len(body["usage"]), 1)
                    self.assertEqual(
                        set(body["usage"][0]),
                        {"week", "surface", "active_users", "actions"},
                    )
                    self.assertEqual(body["usage"][0]["surface"], "bot")
                    self.assertEqual(body["usage"][0]["active_users"], 10)
                    self.assertEqual(len(body["incidents"]), 1)
                    self.assertEqual(
                        set(body["incidents"][0]),
                        {"week", "category", "failures"},
                    )
                    self.assertEqual(body["incidents"][0]["failures"], 5)
                    for path in (
                        "/api/v1/admin/events",
                        "/api/v1/admin/series",
                        "/api/v1/admin/knowledge/articles",
                        "/api/v1/admin/coworking",
                        "/api/v1/admin/roles/users",
                        "/api/v1/admin/privacy-requests",
                        "/api/v1/admin/analytics/usage",
                        "/api/v1/admin/analytics/events.csv",
                    ):
                        blocked = client.get(path, headers=session)
                        self.assertEqual(
                            blocked.status_code, 403, (path, blocked.text)
                        )
                    blocked = client.patch(
                        "/api/v1/admin/events/1",
                        headers=session,
                        json={"status": "draft"},
                    )
                    self.assertEqual(blocked.status_code, 403, blocked.text)
                student_boot = client.get("/api/v1/credit/bootstrap", headers=consultant)
                self.assertEqual(student_boot.status_code, 200, student_boot.text)
                boot_body = student_boot.json()
                self.assertIsNone(boot_body["access"])
                for campaign in boot_body["campaigns"]:
                    self.assertNotIn("members", campaign["config"])
                self.assertEqual(
                    client.get(
                        "/api/v1/credit/selection-summary", headers=consultant
                    ).status_code,
                    200,
                )
                self.assertEqual(
                    client.get("/api/v1/credit/records", headers=consultant).status_code,
                    200,
                )
                sample_uuid = "00000000-0000-0000-0000-000000000001"
                for credit_method, credit_path in (
                    ("GET", "/api/v1/credit/records?staff=true"),
                    ("GET", "/api/v1/credit/records?staff=false&staff=true"),
                    ("GET", f"/api/v1/credit/records?student_id={sample_uuid}"),
                    ("GET", "/api/v1/credit/access"),
                    ("GET", "/api/v1/credit/staff-users"),
                    ("GET", "/api/v1/credit/students"),
                    ("GET", "/api/v1/credit/exports?campaign_id=1"),
                    ("GET", "/api/v1/credit/notifications"),
                    ("POST", "/api/v1/credit/subjects?imported=true"),
                    ("POST", "/api/v1/credit/catalog/course?campaign_id=1&verified=true"),
                    ("POST", f"/api/v1/credit/records/{sample_uuid}/review"),
                    ("POST", "/api/v1/credit/campaigns"),
                ):
                    blocked_credit = client.request(
                        credit_method, credit_path, headers=consultant
                    )
                    self.assertEqual(
                        blocked_credit.status_code,
                        403,
                        (credit_method, credit_path, blocked_credit.text),
                    )
                self.assertEqual(
                    client.get("/api/v1/credit/bootstrap", headers=cms).status_code,
                    401,
                )
                self.assertEqual(
                    client.get("/api/v1/cms/analytics/usage", headers=cms).status_code,
                    403,
                )
                self.assertEqual(
                    client.get("/api/v1/public/showcase", headers=consultant).status_code,
                    200,
                )
            finally:
                client.portal.call(cleanup)

    def test_auth_bootstrap_public_showcase_and_knowledge_articles(self) -> None:
        user_id = 800_000_000 + secrets.randbelow(100_000_000)
        with TestClient(
            create_app(settings=self._build_settings(owner_id=user_id))
        ) as client:
            headers, auth_body = self._login(client, user_id)
            self.assertIn("events", auth_body)
            self.assertIn("applications", auth_body)
            self.assertEqual(auth_body["bootstrap_errors"], [])

            showcase = client.get("/api/v1/public/showcase")
            self.assertEqual(showcase.status_code, 200, showcase.text)
            self.assertGreaterEqual(len(showcase.json()["opportunities"]), 10)
            self.assertGreaterEqual(len(showcase.json()["mentors"]), 20)
            self.assertNotIn(
                "trebovaniya-k-readme",
                {item["slug"] for item in showcase.json()["opportunities"]},
            )
            self.assertGreaterEqual(
                sum(
                    item["cover_image_url"] is not None
                    for item in showcase.json()["opportunities"]
                ),
                10,
            )
            showcase_page = client.get(
                "/api/v1/public/showcase/pages/kovorking-itam"
            )
            self.assertEqual(showcase_page.status_code, 200, showcase_page.text)
            self.assertEqual(showcase_page.json()["slug"], "kovorking-itam")
            self.assertGreater(len(showcase_page.json()["body"]), 1_000)
            self.assertTrue(
                showcase_page.json()["cover_image_url"].endswith(".webp")
            )
            nested_page = client.get(
                "/api/v1/public/showcase/pages/trebovaniya-k-readme"
            )
            self.assertEqual(nested_page.status_code, 200, nested_page.text)
            self.assertFalse(nested_page.json()["catalog_visible"])
            admin_articles = client.get(
                "/api/v1/admin/knowledge/articles", headers=headers
            )
            self.assertEqual(admin_articles.status_code, 200, admin_articles.text)
            nested_summary = next(
                item
                for item in admin_articles.json()
                if item["slug"] == "trebovaniya-k-readme"
            )
            admin_article = client.get(
                f"/api/v1/admin/knowledge/articles/{nested_summary['id']}",
                headers=headers,
            )
            self.assertEqual(admin_article.status_code, 200, admin_article.text)
            self.assertGreater(len(admin_article.json()["body"]), 2_000)

    def test_knowledge_catalog_skips_empty_sections_and_returns_edit_time(self) -> None:
        owner_id = 1_210_000_000 + secrets.randbelow(10_000_000)
        app = create_app(settings=self._build_settings(owner_id=owner_id))
        with TestClient(app) as client:
            owner, _ = self._login(client, owner_id)
            student, _ = self._login(client, owner_id + 1)
            assert client.portal is not None
            db = app.state.pool
            call = client.portal.call
            community_id = call(
                db.fetchval,
                "INSERT INTO communities (slug, name) VALUES ($1, 'KB') RETURNING id",
                f"kb-{owner_id}",
            )
            params = {"community_id": community_id}
            path = "/api/v1/knowledge"
            admin = "/api/v1/admin/knowledge"
            try:
                ids = {
                    slug: call(
                        db.fetchval,
                        """
                    INSERT INTO knowledge_sections (community_id, slug, title)
                    VALUES ($1, $2, $2) RETURNING id
                    """,
                        community_id,
                        slug,
                    )
                    for slug in ("clubs", "about", "courses", "help")
                }
                call(
                    db.executemany,
                    """
                    INSERT INTO knowledge_articles (section_id, slug, title, status, catalog_visible)
                    VALUES ($1, $2, $2, $3, $4)
                    """,
                    [
                        (ids["clubs"], "draft", "draft", True),
                        (ids["clubs"], "unlisted", "published", False),
                    ],
                )
                unpublished = call(
                    db.fetchval,
                    """
                    INSERT INTO knowledge_sections (community_id, slug, title, status)
                    VALUES ($1, 'private', 'Private', 'draft') RETURNING id
                    """,
                    community_id,
                )
                call(
                    db.execute,
                    """
                    INSERT INTO knowledge_articles (section_id, slug, title, status)
                    VALUES ($1, 'unreleased', 'Unreleased', 'published')
                    """,
                    unpublished,
                )
                call(
                    db.execute,
                    """
                    INSERT INTO event_series (community_id, slug, title, series_type, status)
                    VALUES ($1, 'idea', 'Draft course', 'course', 'draft')
                    """,
                    community_id,
                )
                # Draft-only, unlisted-only and genuinely empty are not catalog content.
                self.assertEqual(
                    client.get(
                        f"{path}/sections", params=params, headers=student
                    ).json(),
                    [],
                )
                editor_sections = client.get(
                    f"{admin}/sections", params=params, headers=owner
                )
                self.assertEqual(
                    {row["slug"] for row in editor_sections.json()}, set(ids)
                )

                summary = "Клуб рассказывает о технологиях. " * 20
                created = client.post(
                    f"{admin}/articles",
                    headers=owner,
                    json={
                        "section_id": ids["help"],
                        "slug": "material",
                        "title": "Материал",
                        "article_type": "help",
                        "summary": summary,
                        "status": "published",
                    },
                )
                self.assertEqual(created.status_code, 201, created.text)
                data = created.json()
                self.assertEqual(data["summary"], summary)

                call(
                    db.execute,
                    """
                    INSERT INTO event_series (community_id, slug, title, series_type, status)
                    VALUES ($1, 'regular', 'Regular', 'course', 'published')
                    """,
                    community_id,
                )
                shown = client.get(f"{path}/sections", params=params, headers=student)
                self.assertEqual(
                    [row["slug"] for row in shown.json()], ["courses", "help"]
                )

                # Link edits are reflected even if there were no scalar fields to update.
                changed = client.patch(
                    f"{admin}/articles/{data['id']}",
                    headers=owner,
                    json={
                        "links": [
                            {
                                "label": "Материалы",
                                "url": "https://example.org/material",
                            }
                        ],
                    },
                )
                self.assertEqual(changed.status_code, 200, changed.text)
                edited_at = changed.json()["updated_at"]
                self.assertGreater(
                    datetime.fromisoformat(edited_at),
                    datetime.fromisoformat(data["updated_at"]),
                )
                listed = client.get(
                    f"{path}/articles", params=params, headers=student
                ).json()
                self.assertEqual([row["id"] for row in listed], [data["id"]])
                by_id = client.get(
                    f"{path}/articles/{data['id']}", headers=student
                ).json()
                by_slug = client.get(
                    f"{path}/article-by-slug/material", params=params, headers=student
                ).json()
                for row in (listed[0], by_id, by_slug):
                    self.assertEqual(row["updated_at"], edited_at)
                    self.assertEqual(row["summary"], summary)
            finally:
                call(db.execute, "DELETE FROM communities WHERE id=$1", community_id)

    def test_mentorship_request_and_admin_review_flow(self) -> None:
        user_id = 810_000_000 + secrets.randbelow(10_000_000)
        with TestClient(
            create_app(settings=self._build_settings(owner_id=user_id))
        ) as client:
            headers, _ = self._login(client, user_id)
            mentors = client.get("/api/v1/mentors", headers=headers)
            self.assertEqual(mentors.status_code, 200, mentors.text)
            mentor_id = mentors.json()[0]["id"]
            mentorship = client.post(
                "/api/v1/mentorship/requests",
                headers=headers,
                json={
                    "mentor_id": mentor_id,
                    "goal": "Хочу выбрать профессиональный трек и составить план развития",
                    "context": "Учусь и уже сделал несколько учебных проектов",
                    "preferred_format": "Разовая встреча",
                },
            )
            self.assertEqual(mentorship.status_code, 201, mentorship.text)
            my_mentorship = client.get(
                "/api/v1/me/mentorship/requests", headers=headers
            )
            self.assertEqual(my_mentorship.status_code, 200, my_mentorship.text)
            self.assertEqual(my_mentorship.json()[0]["status"], "submitted")
            self.assertNotIn(
                "mentor_telegram_user_id", my_mentorship.json()[0]
            )
            admin_mentorship = client.get(
                "/api/v1/admin/mentorship/requests", headers=headers
            )
            self.assertEqual(
                admin_mentorship.status_code, 200, admin_mentorship.text
            )
            admin_request = next(
                item
                for item in admin_mentorship.json()
                if item["id"] == mentorship.json()["id"]
            )
            self.assertIn("mentor_telegram_user_id", admin_request)
            self.assertIn("mentor_telegram_username", admin_request)
            accepted_mentorship = client.patch(
                f"/api/v1/admin/mentorship/requests/{mentorship.json()['id']}",
                headers=headers,
                json={"status": "accepted"},
            )
            self.assertEqual(
                accepted_mentorship.status_code, 200, accepted_mentorship.text
            )
            self.assertEqual(accepted_mentorship.json()["status"], "accepted")

    def test_campaign_event_qr_checkin_profile_and_analytics_flow(self) -> None:
        user_id = 820_000_000 + secrets.randbelow(10_000_000)
        suffix = secrets.token_hex(4)
        with TestClient(
            create_app(settings=self._build_settings(owner_id=user_id))
        ) as client:
            headers, _ = self._login(client, user_id)
            starts_at = datetime.now(UTC) + timedelta(days=2)
            campaign_id, _, occurrence_id = self._create_campaign_and_event(
                client, headers, suffix=suffix, starts_at=starts_at
            )
            self.assertEqual(
                client.put(
                    f"/api/v1/occurrences/{occurrence_id}/plan", headers=headers
                ).status_code,
                204,
            )
            session = client.post(
                f"/api/v1/admin/occurrences/{occurrence_id}/attendance-sessions",
                headers=headers,
                json={"duration_seconds": 600},
            )
            self.assertEqual(session.status_code, 201, session.text)
            challenge = client.get(
                f"/api/v1/admin/attendance-sessions/{session.json()['id']}/challenge",
                headers=headers,
            )
            self.assertEqual(challenge.status_code, 200, challenge.text)
            checkin = client.post(
                "/api/v1/attendance/check-in",
                headers=headers,
                json={"token": challenge.json()["token"]},
            )
            self.assertEqual(checkin.status_code, 200, checkin.text)
            self.assertEqual(checkin.json()["awarded_points"], 2)
            profile = client.patch(
                "/api/v1/me/profile",
                headers=headers,
                json={"public_profile": True, "bio": "Integration profile"},
            )
            self.assertEqual(profile.status_code, 200, profile.text)
            analytics = client.get(
                f"/api/v1/admin/analytics/summary?campaign_id={campaign_id}",
                headers=headers,
            )
            self.assertEqual(analytics.status_code, 200, analytics.text)
            self.assertEqual(analytics.json()["attended"], 1)

    def test_analytics_conversions_match_people_on_the_same_event(self) -> None:
        owner = 2_000_000_000 + secrets.randbelow(100_000_000)
        suffix = secrets.token_hex(5)
        app = create_app(settings=self._build_settings(owner_id=owner))
        with TestClient(app) as client:
            headers, _ = self._login(client, owner)
            campaign, event, first = self._create_campaign_and_event(
                client, headers, suffix=suffix, starts_at=datetime.now(UTC) + timedelta(days=2),
            )
            path = f"/api/v1/admin/analytics/summary?campaign_id={campaign}"
            empty = client.get(path, headers=headers)
            self.assertEqual(empty.status_code, 200, empty.text)
            self.assertIsNone(empty.json()["application_to_attendance_percent"])
            self.assertIsNone(empty.json()["confirmed_to_attendance_percent"])

            async def seed() -> None:
                async with app.state.pool.acquire() as db, db.transaction():
                    second_event = await db.fetchval(
                        """INSERT INTO events (community_id, campaign_id, slug, title)
                           VALUES (1, $1, $2, 'Other workshop') RETURNING id""",
                        campaign, "other-" + suffix,
                    )

                    async def slot(event_id):
                        return await db.fetchval(
                            """INSERT INTO event_occurrences (event_id, starts_at, ends_at)
                               VALUES ($1, now(), now() + interval '1 hour') RETURNING id""", event_id,
                        )

                    again, other = await slot(event), await slot(second_event)
                    await db.executemany(
                        "INSERT INTO telegram_users (id, first_name) VALUES ($1, 'QA')",
                        [(owner + i,) for i in range(1, 7)],
                    )
                    await db.executemany(
                        "INSERT INTO event_applications (user_id,event_id,status) VALUES ($1,$2,$3)",
                        [(owner + i, event_id, status) for i, event_id, status in (
                            (1, event, "approved"), (1, second_event, "approved"),
                            (2, event, "submitted"), (2, second_event, "approved"),
                            (3, event, "approved"), (4, event, "waitlisted"), (5, event, "withdrawn"),
                        )],
                    )
                    await db.executemany(
                        """INSERT INTO attendance_records (user_id, occurrence_id, status, source)
                           VALUES ($1, $2, $3, 'manual')""",
                        [(owner + i, occurrence, status) for i, occurrence, status in (
                            (1, first, "confirmed"), (1, again, "confirmed"), (2, first, "confirmed"),
                            (3, other, "confirmed"), (4, first, "revoked"),
                            (5, first, "confirmed"), (6, first, "confirmed"),
                        )],
                    )

            client.portal.call(seed)
            response = client.get(path, headers=headers)
            self.assertEqual(response.status_code, 200, response.text)
            data = response.json()
            self.assertEqual((data["applications"], data["approved"], data["attended"]), (4, 3, 5))
            self.assertEqual(data["application_to_attendance_percent"], 50.0)  # 2 of 4
            self.assertEqual(data["confirmed_to_attendance_percent"], 33.3)  # 1 of 3

    def test_broadcast_preflight_test_groups_idempotency_and_cancellation(self) -> None:
        user_id = 830_000_000 + secrets.randbelow(10_000_000)
        second_user_id = user_id + 1
        suffix = secrets.token_hex(4)
        with TestClient(
            create_app(settings=self._build_settings(owner_id=user_id))
        ) as client:
            headers, _ = self._login(client, user_id)
            self._login(client, second_user_id)

            unsafe_broadcast = client.post(
                "/api/v1/admin/broadcasts",
                headers=headers,
                json={"audience": "admins", "message": "Missing schedule"},
            )
            self.assertEqual(
                unsafe_broadcast.status_code, 422, unsafe_broadcast.text
            )
            broadcasts_before_preview = client.get(
                "/api/v1/admin/broadcasts", headers=headers
            )
            self.assertEqual(broadcasts_before_preview.status_code, 200)
            preflight = client.post(
                "/api/v1/admin/broadcasts/preflight",
                headers=headers,
                json={"audience": "admins"},
            )
            self.assertEqual(preflight.status_code, 200, preflight.text)
            self.assertGreaterEqual(preflight.json()["recipient_count"], 1)
            broadcasts_after_preview = client.get(
                "/api/v1/admin/broadcasts", headers=headers
            )
            self.assertEqual(
                broadcasts_after_preview.json(),
                broadcasts_before_preview.json(),
            )
            test_group = client.post(
                "/api/v1/admin/broadcasts/test-groups",
                headers=headers,
                json={
                    "title": f"Integration group {suffix}",
                    "user_ids": [user_id, second_user_id],
                },
            )
            self.assertEqual(test_group.status_code, 201, test_group.text)
            self.assertEqual(
                test_group.json()["member_user_ids"], [user_id, second_user_id]
            )
            scheduled_payload = {
                "audience": "admins",
                "message": "Safe scheduled integration message",
                "scheduled_at": (
                    datetime.now(UTC) + timedelta(days=1)
                ).isoformat(),
                "preview_id": preflight.json()["id"],
            }
            broadcast_headers = {
                **headers,
                "Idempotency-Key": f"integration-{suffix}",
            }
            scheduled_broadcast = client.post(
                "/api/v1/admin/broadcasts",
                headers=broadcast_headers,
                json=scheduled_payload,
            )
            self.assertEqual(
                scheduled_broadcast.status_code,
                201,
                scheduled_broadcast.text,
            )
            repeated_broadcast = client.post(
                "/api/v1/admin/broadcasts",
                headers=broadcast_headers,
                json=scheduled_payload,
            )
            self.assertEqual(repeated_broadcast.status_code, 201)
            self.assertEqual(
                repeated_broadcast.json()["id"],
                scheduled_broadcast.json()["id"],
            )
            consumed_preview = client.post(
                "/api/v1/admin/broadcasts",
                headers={**headers, "Idempotency-Key": f"fresh-key-{suffix}"},
                json=scheduled_payload,
            )
            self.assertEqual(
                consumed_preview.status_code, 409, consumed_preview.text
            )
            cancelled_broadcast = client.delete(
                f"/api/v1/admin/broadcasts/{scheduled_broadcast.json()['id']}",
                headers=headers,
            )
            self.assertEqual(cancelled_broadcast.status_code, 204)

    def test_role_management_access_review_csv_and_event_scope_enforcement(self) -> None:
        user_id = 840_000_000 + secrets.randbelow(10_000_000)
        second_user_id = user_id + 1
        suffix = secrets.token_hex(4)
        with TestClient(
            create_app(settings=self._build_settings(owner_id=user_id))
        ) as client:
            headers, _ = self._login(client, user_id)
            second_headers, _ = self._login(client, second_user_id)
            starts_at = datetime.now(UTC) + timedelta(days=2)
            _, event_id, _ = self._create_campaign_and_event(
                client, headers, suffix=suffix, starts_at=starts_at
            )

            users = client.get(
                f"/api/v1/admin/roles/users?query={second_user_id}",
                headers=headers,
            )
            self.assertEqual(users.status_code, 200, users.text)
            self.assertEqual(users.json()[0]["id"], second_user_id)
            empty_users = client.get(
                "/api/v1/admin/roles/users?query=",
                headers=headers,
            )
            self.assertEqual(empty_users.status_code, 200, empty_users.text)
            current_admin = next(
                item for item in empty_users.json() if item["id"] == user_id
            )
            self.assertTrue(
                any(role["role"] == "owner" for role in current_admin["roles"])
            )
            review_status = client.get(
                "/api/v1/admin/roles/reviews/status", headers=headers
            )
            self.assertEqual(review_status.status_code, 200, review_status.text)
            reviewed = client.post(
                "/api/v1/admin/roles/reviews",
                headers=headers,
                json={"note": "Integration access review"},
            )
            self.assertEqual(reviewed.status_code, 200, reviewed.text)
            self.assertIsNotNone(reviewed.json()["last_reviewed_at"])
            roles_csv = client.get(
                "/api/v1/admin/roles/export.csv?scope_type=platform",
                headers=headers,
            )
            self.assertEqual(roles_csv.status_code, 200, roles_csv.text)
            self.assertIn("owner", roles_csv.text)
            granted = client.post(
                "/api/v1/admin/roles",
                headers=headers,
                json={
                    "user_id": second_user_id,
                    "role": "event_organizer",
                    "scope_type": "event",
                    "scope_id": event_id,
                },
            )
            self.assertEqual(granted.status_code, 201, granted.text)
            scoped_events = client.get(
                "/api/v1/admin/events",
                headers=second_headers,
            )
            self.assertEqual(scoped_events.status_code, 200, scoped_events.text)
            self.assertEqual(
                [item["id"] for item in scoped_events.json()], [event_id]
            )
            forbidden_edit = client.patch(
                f"/api/v1/admin/events/{event_id}",
                headers=second_headers,
                json={"title": "Must not change"},
            )
            self.assertEqual(forbidden_edit.status_code, 403)
            revoked = client.delete(
                f"/api/v1/admin/roles/{granted.json()['id']}",
                headers=headers,
            )
            self.assertEqual(revoked.status_code, 204, revoked.text)


if __name__ == "__main__":
    unittest.main()
