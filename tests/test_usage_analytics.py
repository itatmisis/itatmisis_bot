from __future__ import annotations

import re
import sqlite3
import unittest
from contextlib import asynccontextmanager, closing

from aiogram.types import Update
from pydantic import ValidationError

from bot.middlewares.analytics import classify_bot_update, normalize_bot_action
from community.tracking import AnalyticsEventCreate
from repositories.community.analytics import (
    _PRODUCT_EVENTS_CTE,
    PostgresAnalyticsRepository,
)


class UsageEventTests(unittest.TestCase):
    def test_command_names_are_exact_and_mentions_must_target_this_bot(self) -> None:
        def classify(text: str, *, group: bool = False, active: bool = False, edited: bool = False, caption: bool = False):
            update = Update.model_validate({
                "update_id": 1,
                "edited_message" if edited else "message": {
                    "message_id": 1, "date": 1_700_000_000,
                    **({"caption": text, "photo": [{"file_id": "p", "file_unique_id": "p", "width": 1, "height": 1}]}
                       if caption else {"text": text}),
                    "chat": {"id": 42, "type": "group" if group else "private"},
                },
            })
            return classify_bot_update(update, bot_username="@itam_bot", has_active_state=active)

        for text in ("/new", "/model", "/vlados7529", "/contentplan_edit", "/help@other_bot",
                     "/help@", "//start", "/help:", "/start@itam_bot@someone"):
            with self.subTest(text=text):
                self.assertIsNone(classify(text))
                self.assertIsNone(classify(text, edited=True))
                self.assertIsNone(classify(text, caption=True))
        self.assertEqual(classify("/start@ITAM_BOT payload"), ("bot_started", "start", None))
        for name in ("help", "cancel", "chatid", "shorten", "mediachat", "set_mentorship_thread"):
            self.assertEqual(classify("/" + name + " args"), ("bot_command_used", name, None))
        self.assertIsNone(classify("/cancel", group=True))
        self.assertEqual(classify("/cancel@itam_bot", group=True), ("bot_command_used", "cancel", None))
        self.assertEqual(classify("/cancel", group=True, active=True), ("bot_command_used", "cancel", None))

    def test_callback_id_and_profile_state_do_not_become_dimensions(self) -> None:
        for raw, expected in (
            ("regconf:o192:yes", "regconf:id:yes"), ("REGCONF:o987:NO", "regconf:id:no"),
            ("regconf:" + "ab" * 16 + ":no", "regconf:id:no"),
            ("regconf:id:yes", "regconf:id:yes"), ("other:o192:yes", "other:o192:yes"),
            ("pf_mj:add_bd:", "pf_mj"), ("pf_mj:add_pm:bd,do", "pf_mj"), ("pf_mj:save:bd_do_pm", "pf_mj"),
        ):
            with self.subTest(raw=raw):
                self.assertEqual(normalize_bot_action(raw), expected)
                event = AnalyticsEventCreate(event_name="bot_button_clicked", action=raw)
                self.assertEqual(event.action, expected)

    def test_feedback_action_contract_and_command_ingestion(self) -> None:
        for action in ("feedback", "bug_report"):
            event = AnalyticsEventCreate(event_name="feedback_submitted", entity_type="user_feedback", action=action)
            self.assertEqual(event.action, action)
        legacy = AnalyticsEventCreate(event_name="feedback_submitted", entity_type="event", action=None)
        self.assertEqual(legacy.action, "feedback")
        for payload in (
            {"event_name": "feedback_submitted"}, {"event_name": "feedback_submitted", "entity_type": "user_feedback", "action": None},
            {"event_name": "feedback_submitted", "action": "something_else"},
            {"event_name": "bot_command_used", "action": "new"},
        ):
            with self.subTest(payload=payload), self.assertRaises(ValidationError):
                AnalyticsEventCreate(**payload)
        self.assertIsNone(AnalyticsEventCreate(event_name="mini_app_opened").action)


    def test_aclogin_redaction_is_idempotent_for_bot_and_api(self) -> None:
        for action in (
            "aclogin:Mock-X_1",
            " ACLOGIN:@fixture ",
            "aclogin:",
            "aclogin:<redacted>",
        ):
            with self.subTest(action=action):
                self.assertEqual(normalize_bot_action(action), "aclogin:<redacted>")
                event = AnalyticsEventCreate(
                    event_name="bot_button_clicked", action=action
                )
                self.assertEqual(event.action, "aclogin:<redacted>")
        self.assertEqual(normalize_bot_action("event:open:42"), "event:open:id")
        for field in ({"action": "open:<x>"}, {"source": "aclogin:<redacted>"}):
            with self.assertRaises(ValidationError):
                AnalyticsEventCreate(event_name="event_opened", **field)

    def test_product_counts_exclude_telemetry_by_event_name_not_action(self) -> None:
        # Exercise the production SQL projection with no external service.
        with closing(sqlite3.connect(":memory:")) as db:
            db.create_function("regexp_replace", 3, lambda value, pattern, repl: re.sub(pattern, repl, value))
            db.executescript(
                """
                CREATE TABLE analytics_events
                    (community_id, user_id, occurred_at, surface, event_name, action, entity_type);
                INSERT INTO analytics_events (surface, event_name, action) VALUES
                    ('mini_app', 'mini_app_web_vital', NULL),
                    ('mini_app', 'mini_app_performance', NULL),
                    ('mini_app', 'mini_app_opened', NULL),
                    ('bot', 'bot_button_clicked', 'mini_app_performance');
            """
            )
            counts = db.execute(
                f"""
                WITH {_PRODUCT_EVENTS_CTE}
                SELECT count(*), count(*) FILTER (WHERE surface = 'mini_app')
                FROM product_events
            """
            ).fetchone()
        self.assertEqual(counts, (2, 1))


class FakeAnalyticsPool:
    def __init__(self) -> None:
        self.fetchrow_queries: list[str] = []
        self.fetch_queries: list[str] = []

    @asynccontextmanager
    async def acquire(self):
        yield self

    @asynccontextmanager
    async def transaction(self, *, isolation, readonly):
        assert isolation == "repeatable_read" and readonly
        yield

    async def fetchrow(self, query: str, *_args: object) -> dict[str, object]:
        self.fetchrow_queries.append(query)
        if len(self.fetchrow_queries) == 1:
            return {
                "known_users": 10,
                "opened": 5,
                "intent": 2,
                "active_users": 5,
                "total_actions": 12,
                "bot_actions": 7,
                "mini_app_actions": 5,
                "new_users": 3,
                "planned": 1,
                "applications": 1,
                "attended": 1,
                "mentorship_requests": 0,
                "subscriptions": 2,
                "previous_active_users": 4,
                "previous_total_actions": 8,
                "previous_new_users": 2,
                "freshness_at": None,
                "bot_tracking_started_at": None,
            }
        raise AssertionError("Unexpected second totals query")

    async def fetch(self, query: str, *_args: object) -> list[dict[str, object]]:
        self.fetch_queries.append(query)
        return []


class UsageAnalyticsTests(unittest.IsolatedAsyncioTestCase):
    async def test_new_users_are_based_on_first_product_action(self) -> None:
        pool = FakeAnalyticsPool()

        dashboard = await PostgresAnalyticsRepository(pool).usage_dashboard(  # type: ignore[arg-type]
            community_id=1,
            days=30,
        )

        self.assertEqual(dashboard.totals.new_users, 3)
        totals_query = pool.fetchrow_queries[0]
        daily_query = pool.fetch_queries[0]
        self.assertIn("first_actions AS", totals_query)
        self.assertIn("min(occurred_at) AS first_seen_at", totals_query)
        self.assertNotIn("timestamp >= $2", totals_query)
        self.assertIn("user_first_actions AS", daily_query)
        self.assertIn("first_seen_at AT TIME ZONE", daily_query)


if __name__ == "__main__":
    unittest.main()
