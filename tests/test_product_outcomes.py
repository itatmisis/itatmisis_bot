import unittest
from unittest.mock import AsyncMock

from pydantic import ValidationError

from community.tracking import AnalyticsEventCreate
from repositories.community.tracking import PostgresTrackingRepository


class ProductEventSchemaTests(unittest.TestCase):
    def test_rejects_missing_extra_and_coerced_fields(self):
        for name, props in [
            ("perezachet_submitted", {"message": "no"}),
            ("checkin_succeeded", {"channel": "qr", "has_active_application": True}),
            ("checkin_succeeded", {"channel": "manual", "has_active_application": "false"}),
            ("consent_completed", {"accepted": True}),
            ("consent_completed", {"accepted": 1, "profile_visible": False}),
            ("application_withdrawn", {"event_id": True, "is_team": False}),
            ("application_withdrawn", {"event_id": 1, "is_team": "false"}),
        ]:
            with self.subTest(name=name, props=props), self.assertRaises(ValidationError):
                AnalyticsEventCreate(event_name=name, properties=props)

    def test_admin_error_refuses_raw_attribution_and_extra_keys(self):
        props = {"section": "events", "endpoint": "/api/v1/admin/events", "http_status": 403}
        with self.assertRaises(ValidationError):
            AnalyticsEventCreate(event_name="admin_action_error", properties=props, entity_id="private")


class ProductEventDeliveryTests(unittest.IsolatedAsyncioTestCase):
    async def test_recorder_is_fail_open_and_does_not_log_private_error(self):
        repo = PostgresTrackingRepository(AsyncMock())
        repo.record = AsyncMock(side_effect=RuntimeError("test-private-detail"))
        with self.assertLogs("repositories.community.tracking", level="WARNING") as logs:
            await repo.record_outcome(1, AnalyticsEventCreate(event_name="perezachet_opened"))
        self.assertNotIn("test-private-detail", str(logs.output))
