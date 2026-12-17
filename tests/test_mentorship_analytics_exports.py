from __future__ import annotations

import csv
import json
from datetime import datetime, timezone
from io import StringIO
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock

from fastapi import HTTPException
from fastapi.responses import Response
from pydantic import ValidationError

from community.consents import PersonalDataConsentStatus
from community.models import AuthenticatedUser, RoleAssignment
from community.showcase import AdminMentorshipRequest, MentorshipRequest
from community.tracking import AnalyticsEventCreate
from web.routes.admin_showcase import (
    export_mentorship_events,
    export_requests,
    mentorship_csv,
)
from web.routes.mentorship_exports import (
    MentorshipExportRequest,
    download_mentorship_export,
    prepare_mentorship_export,
)


def manager() -> AuthenticatedUser:
    return AuthenticatedUser(
        id=100,
        first_name="Manager",
        roles=[RoleAssignment(role="mentorship_manager", scope_type="community", scope_id=1)],
    )


def outsider() -> AuthenticatedUser:
    return AuthenticatedUser(id=200, first_name="Student")


class MentorshipExportTests(unittest.IsolatedAsyncioTestCase):
    async def test_exports_are_restricted_to_mentorship_managers(self) -> None:
        repository = SimpleNamespace(
            export_requests=AsyncMock(return_value=[]),
            export_mentorship_events=AsyncMock(return_value=[]),
        )
        service = SimpleNamespace(repository=repository)
        with self.assertRaises(HTTPException) as denied:
            await export_requests(outsider(), service)
        self.assertEqual(denied.exception.status_code, 403)
        repository.export_requests.assert_not_awaited()

        response = await export_requests(manager(), service)
        self.assertIn("created_at", response.body.decode("utf-8-sig"))
        await export_mentorship_events(manager(), service)
        repository.export_mentorship_events.assert_awaited_once()

    async def test_csv_preserves_multiline_data_and_escapes_formulas(self) -> None:
        response = mentorship_csv(
            [{
                "id": 1,
                "goal": "=HYPERLINK(\"https://bad.example\")\nВторая строка",
                "specialties": ["Data", "AI"],
                "created_at": datetime(2026, 10, 3, 12, 0, tzinfo=timezone.utc),
            }],
            columns=["id", "goal", "specialties", "created_at"],
            filename="test.csv",
        )
        self.assertTrue(response.body.startswith("\ufeff".encode()))
        rows = list(csv.DictReader(StringIO(response.body.decode("utf-8-sig"))))
        self.assertEqual(rows[0]["goal"], "'=HYPERLINK(\"https://bad.example\")\nВторая строка")
        self.assertEqual(rows[0]["specialties"], '["Data", "AI"]')
        self.assertEqual(rows[0]["created_at"], "2026-10-03T12:00:00+00:00")
        self.assertEqual(response.headers["cache-control"], "private, no-store")

    async def test_mobile_export_uses_expiring_link_and_rechecks_access(self) -> None:
        redis = SimpleNamespace(set=AsyncMock(), get=AsyncMock())
        request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(redis=redis)))
        service = SimpleNamespace(repository=SimpleNamespace(export_requests=AsyncMock(return_value=[{"id": 1}])))
        user = manager().model_copy(update={"personal_data_consent": PersonalDataConsentStatus(accepted=True)})
        response = Response()
        prepared = await prepare_mentorship_export(
            MentorshipExportRequest(kind="requests"), request, response, user, service,
            SimpleNamespace(mini_app_url="https://example.org/app/"),
        )
        self.assertEqual(prepared.filename, "itam-mentorship-requests.csv")
        self.assertEqual(prepared.expires_in, 300)
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertTrue(prepared.url.startswith("https://example.org/api/v1/public/mentorship-exports/"))
        self.assertEqual(redis.set.await_args.kwargs["ex"], 300)
        cached = json.loads(redis.set.await_args.args[1])
        self.assertEqual(cached["kind"], "requests")
        self.assertNotIn("admin_note", cached)

        redis.get.return_value = redis.set.await_args.args[1]
        auth = SimpleNamespace(resolve_user=AsyncMock(return_value=user))
        token = prepared.url.rsplit("/", 1)[1]
        downloaded = await download_mentorship_export(token, request, auth)
        self.assertTrue(downloaded.body.startswith("\ufeff".encode()))
        self.assertIn(b"id", downloaded.body)
        self.assertEqual(downloaded.headers["access-control-allow-origin"], "https://web.telegram.org")
        self.assertIn("attachment", downloaded.headers["content-disposition"])
        auth.resolve_user.return_value = outsider().model_copy(update={"personal_data_consent": PersonalDataConsentStatus(accepted=True)})
        with self.assertRaises(HTTPException) as denied:
            await download_mentorship_export(token, request, auth)
        self.assertEqual(denied.exception.status_code, 403)

        redis.get.return_value = None
        with self.assertRaises(HTTPException) as expired:
            await download_mentorship_export(token, request, auth)
        self.assertEqual(expired.exception.status_code, 410)

    async def test_mobile_export_rejects_unauthorized_preparation(self) -> None:
        redis = SimpleNamespace(set=AsyncMock())
        request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(redis=redis)))
        service = SimpleNamespace(repository=SimpleNamespace(export_requests=AsyncMock()))
        with self.assertRaises(HTTPException) as denied:
            await prepare_mentorship_export(
                MentorshipExportRequest(kind="requests"), request, Response(), outsider(), service,
                SimpleNamespace(mini_app_url="https://example.org/app/"),
            )
        self.assertEqual(denied.exception.status_code, 403)
        service.repository.export_requests.assert_not_awaited()
        redis.set.assert_not_awaited()


class MentorshipTrackingTests(unittest.TestCase):
    def test_manager_note_is_absent_from_public_request(self) -> None:
        values = {
            "id": 1,
            "user_id": 200,
            "goal": "Разобраться с карьерной траекторией",
            "context": "Учусь на втором курсе",
            "preferred_format": "Созвон",
            "status": "submitted",
            "admin_note": "Внутренний комментарий",
            "created_at": datetime.now(timezone.utc),
            "updated_at": datetime.now(timezone.utc),
        }
        self.assertNotIn("admin_note", MentorshipRequest.model_validate(values).model_dump())
        self.assertEqual(
            AdminMentorshipRequest.model_validate(values).admin_note,
            "Внутренний комментарий",
        )

    def test_form_tracking_accepts_identifiers_but_not_answer_text(self) -> None:
        event = AnalyticsEventCreate(
            event_name="mentorship_form_interacted",
            entity_type="mentor",
            entity_id="12",
            properties={
                "mentor_slug": "aleksandr-surikov",
                "form_element": "experience",
                "matching": False,
                "visit_id": "m123-abc",
            },
        )
        event.ensure_known_event()
        with self.assertRaises(ValidationError):
            AnalyticsEventCreate(
                event_name="mentorship_form_interacted",
                properties={"goal": "Личный текст ответа"},
            )
