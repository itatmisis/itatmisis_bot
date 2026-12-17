from __future__ import annotations

import unittest

from repositories.community.events import PostgresEventRepository


class CommunityEventActivityQueryTests(unittest.TestCase):
    def test_plans_hide_cancelled_past_and_already_attended_occurrences(self) -> None:
        sql = PostgresEventRepository._activity_sql("event_plans", "planned")

        self.assertIn("e.status = 'published'", sql)
        self.assertIn("NOT e.hidden_from_public", sql)
        self.assertIn("occurrence.status <> 'cancelled'", sql)
        self.assertIn("occurrence.ends_at >= CURRENT_TIMESTAMP", sql)
        self.assertIn("NOT EXISTS", sql)
        self.assertIn("attendance.status = 'confirmed'", sql)
        self.assertIn("e.registration_open", sql)
        self.assertIn("ORDER BY occurrence.starts_at ASC", sql)

    def test_attendance_history_keeps_hidden_events_and_excludes_cancelled_occurrences(self) -> None:
        sql = PostgresEventRepository._activity_sql(
            "attendance_records", "attended"
        )

        self.assertIn("selected.status = 'confirmed'", sql)
        self.assertNotIn("NOT e.hidden_from_public", sql)
        self.assertNotIn("e.status = 'published'", sql)
        self.assertIn("e.status <> 'cancelled'", sql)
        self.assertIn("occurrence.status <> 'cancelled'", sql)
        self.assertIn("e.registration_open", sql)
        self.assertIn("ORDER BY occurrence.starts_at DESC", sql)


if __name__ == "__main__":
    unittest.main()
