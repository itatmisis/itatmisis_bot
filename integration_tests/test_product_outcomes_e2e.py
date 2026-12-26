"""Public Mini App / bot entry points -> committed product events in disposable Postgres."""
from __future__ import annotations

import io
import json
import os
import secrets
import unittest
from contextlib import nullcontext
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from aiogram.types import Chat, Message, PhotoSize, Update, User
from fastapi.testclient import TestClient

from bot.handlers.photo_checkin import photo_checkin_handler
from bot.middlewares.analytics import BotAnalyticsMiddleware
from integration_tests import test_web_api as web
from services.photo_checkin import PhotoCheckinService
from web.app import create_app


@unittest.skipUnless(os.getenv("ITAM_WEB_TEST") == "1", "requires disposable Postgres and Redis")
class ProductOutcomeTests(unittest.TestCase):
    _build_settings = web.WebApiIntegrationTests._build_settings
    _create_campaign_and_event = web.WebApiIntegrationTests._create_campaign_and_event
    _login = web.WebApiIntegrationTests._login

    def test_registration_checkin_withdrawal_and_frontend_contracts(self) -> None:
        owner = 1_940_000_000 + secrets.randbelow(10_000_000)
        solo, captain, member, visitor = range(owner + 1, owner + 5)
        app = create_app(settings=self._build_settings(owner_id=owner))
        with TestClient(app) as client:
            owner_auth, _ = self._login(client, owner)
            auth = {u: self._login(client, u)[0] for u in (solo, captain, member, visitor)}
            _, event, occurrence = self._create_campaign_and_event(
                client, owner_auth, suffix=secrets.token_hex(4),
                starts_at=datetime.now(UTC) + timedelta(days=2),
            )
            assert client.portal is not None
            call, db = client.portal.call, app.state.pool
            call(db.execute, "UPDATE events SET participation_policy='application', team_registration_enabled=true WHERE id=$1", event)
            individual = call(db.fetchval, """INSERT INTO event_applications (event_id,user_id,status)
                             VALUES ($1,$2,'waitlisted') RETURNING id""", event, solo)
            team = call(db.fetchval, """INSERT INTO event_teams (event_id,captain_user_id,name,status)
                       VALUES ($1,$2,'integration-team','approved') RETURNING id""", event, captain)
            team_app = call(db.fetchval, """INSERT INTO event_applications (event_id,user_id,team_id,application_type,status)
                           VALUES ($1,$2,$3,'team','approved') RETURNING id""", event, captain, team)
            call(db.execute, "INSERT INTO event_team_members (team_id,user_id) VALUES ($1,$2)", team, member)
            session = client.post(f"/api/v1/admin/occurrences/{occurrence}/attendance-sessions",
                                  headers=owner_auth, json={"duration_seconds": 600})
            self.assertEqual(session.status_code, 201, session.text)
            challenge_url = f"/api/v1/admin/attendance-sessions/{session.json()['id']}/challenge"
            token = client.get(challenge_url, headers=owner_auth).json()["token"]
            for duplicate in (False, True):
                checked = client.post("/api/v1/attendance/check-in", headers=auth[member], json={"token": token})
                self.assertEqual(checked.status_code, 200, checked.text)
                self.assertEqual(checked.json()["already_checked_in"], duplicate)
                self.assertNotIn("has_active_application", checked.json())

            # Actual bot handler, rate limiter, validator, Postgres write and middleware.
            # Only Telegram transport is synthetic (CI can also run the real PNG decoder).
            sender = User(id=solo, is_bot=False, first_name="Fixture")
            message = Message(message_id=7, chat=Chat(id=solo, type="private"), from_user=sender,
                              date=datetime.now(UTC), photo=[PhotoSize(file_id="file", file_unique_id="u", height=600, width=600)])
            native = os.getenv("QR_NATIVE_TESTS") == "1"
            image = io.BytesIO()
            if native:
                import qrcode
                qrcode.make("itam-checkin:" + token).save(image, format="PNG")
            else:
                image.write(b"test bytes")
            async def download(path, *, destination, timeout):
                destination.write(image.getvalue())
            async def bot_photo():
                service = PhotoCheckinService(app.state.attendance_service, app.state.redis)
                telegram = SimpleNamespace(get_file=AsyncMock(return_value=SimpleNamespace(
                    file_path="test/file.png", file_size=None)), download_file=download)
                async def dispatch(update, data):
                    await photo_checkin_handler(update.message, telegram, service, data["track_outcome"])
                update = Update(update_id=solo, message=message)
                with (nullcontext() if native else patch("services.photo_checkin.decode_photo_isolated",
                        AsyncMock(return_value=["itam-checkin:" + token]))), patch.object(
                        Message, "answer", new_callable=AsyncMock) as answer, patch(
                        "bot.handlers.photo_checkin._", side_effect=lambda text: text):
                    await BotAnalyticsMiddleware(app.state.tracking_repository, track_outcomes=True)(
                        dispatch, update, {"event_from_user": sender})
                    self.assertIn("Чекин засчитан", answer.await_args.args[0])
            call(bot_photo)

            for duplicate in (False, True):
                manual = client.post(f"/api/v1/admin/occurrences/{occurrence}/manual-check-in",
                                     headers=owner_auth, json={"user_id": visitor})
                self.assertEqual(manual.status_code, 200, manual.text)
                self.assertEqual(manual.json()["already_checked_in"], duplicate)
            failed = client.post("/api/v1/attendance/check-in", headers=auth[visitor], json={"token": "not-a-real-qr-token" * 2})
            self.assertNotEqual(failed.status_code, 200)
            for applicant, application in [(solo, individual), (captain, team_app)]:
                for _ in range(2):
                    withdrawn = client.delete(f"/api/v1/applications/{application}", headers=auth[applicant])
                    self.assertEqual(withdrawn.status_code, 204, withdrawn.text)

            # A manual attendance action is valid even if the attendee declined
            # analytics consent. It must not produce an identity-linked event.
            no_consent = visitor + 1
            call(db.execute, "INSERT INTO telegram_users (id, first_name) VALUES ($1,'Anonymous fixture')", no_consent)
            manual = client.post(f"/api/v1/admin/occurrences/{occurrence}/manual-check-in",
                                 headers=owner_auth, json={"user_id": no_consent})
            self.assertEqual(manual.status_code, 200, manual.text)
            self.assertEqual(call(db.fetchval, "SELECT count(*) FROM analytics_events WHERE user_id=$1", no_consent), 0)

            def track(name, properties):
                return client.post("/api/v1/analytics/events", headers=auth[visitor],
                                   json={"event_name": name, "properties": properties})
            previous_event = call(db.fetchval, "SELECT coalesce(max(id), 0) FROM analytics_events")
            contracts = {
                "perezachet_opened": {}, "perezachet_draft_saved": {}, "perezachet_submitted": {},
                "perezachet_subject_submitted": {},
                "consent_completed": {"accepted": True, "profile_visible": False},
                "admin_action_error": {"section": "events", "endpoint": "/api/v1/admin/events/{event_id}", "http_status": 503},
            }
            for name, props in contracts.items():
                self.assertEqual(track(name, props).status_code, 204, name)
            raw = {**contracts["admin_action_error"], "endpoint": "/api/v1/admin/events/123?query=private"}
            self.assertEqual(track("admin_action_error", raw).status_code, 422)
            # Authenticated clients cannot spoof a committed server outcome.
            self.assertEqual(track("checkin_succeeded", {"channel": "manual", "has_active_application": True}).status_code, 204)
            self.assertEqual(track("application_withdrawn", {"event_id": 1, "is_team": True}).status_code, 204)
            rows = call(db.fetch, """SELECT user_id,event_name,surface,properties FROM analytics_events
                WHERE (user_id BETWEEN $1 AND $2 OR
                    (id > $4 AND user_id IS NULL AND event_name = 'admin_action_error'))
                  AND event_name = ANY($3::text[]) ORDER BY id""",
                        solo, visitor, [*contracts, "application_withdrawn", "checkin_succeeded"], previous_event)
            actual = [(r["user_id"], r["event_name"], r["surface"], json.loads(r["properties"])) for r in rows]
            expected = [
                (member, "checkin_succeeded", "mini_app", {"channel": "mini_app_qr", "has_active_application": True}),
                (solo, "checkin_succeeded", "bot", {"channel": "bot_photo", "has_active_application": True}),
                (visitor, "checkin_succeeded", "mini_app", {"channel": "manual", "has_active_application": False}),
                (solo, "application_withdrawn", "mini_app", {"event_id": event, "is_team": False}),
                (captain, "application_withdrawn", "mini_app", {"event_id": event, "is_team": True}),
                *((None if name == "admin_action_error" else visitor, name, "mini_app", props)
                  for name, props in contracts.items()),
            ]
            self.assertEqual(actual, expected)
