from __future__ import annotations

import unittest

from community.tracking import AnalyticsEventCreate, UnknownAnalyticsEventError


class AnalyticsTrackingExtensionsTests(unittest.TestCase):
    def test_new_p1_04_events_and_properties_are_accepted(self) -> None:
        valid_events = [
            AnalyticsEventCreate(
                event_name="academic_credit_opened",
                entity_type="academic_credit",
                properties={"section": "today", "target_type": "list"},
            ),
            AnalyticsEventCreate(
                event_name="academic_credit_submitted",
                entity_type="academic_credit",
                entity_id="rec-1",
                properties={"target_type": "victory"},
            ),
            AnalyticsEventCreate(
                event_name="academic_credit_selection_submitted",
                entity_type="academic_credit",
                entity_id="sel-1",
                properties={"target_type": "subject"},
            ),
            AnalyticsEventCreate(
                event_name="consent_accepted",
                entity_type="privacy_consent",
                properties={"result": "accepted"},
            ),
            AnalyticsEventCreate(
                event_name="checkin_attempted",
                entity_type="occurrence",
                occurrence_id=42,
                properties={"result": "success", "channel": "qr"},
            ),
            AnalyticsEventCreate(
                event_name="admin_error",
                entity_type="admin_section",
                entity_id="events",
                properties={
                    "section": "events",
                    "reason_code": "http_500",
                    "status_code": 500,
                },
            ),
        ]
        for event in valid_events:
            event.ensure_known_event()

    def test_unknown_event_still_rejected(self) -> None:
        event = AnalyticsEventCreate(event_name="unregistered_event")
        with self.assertRaises(UnknownAnalyticsEventError):
            event.ensure_known_event()


if __name__ == "__main__":
    unittest.main()
