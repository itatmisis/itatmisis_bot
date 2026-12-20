"""No Telegram requests and no writes to the production database."""
import os
import unittest
from unittest.mock import AsyncMock, MagicMock, patch
from datetime import datetime, UTC
from types import SimpleNamespace

import asyncpg
from fastapi import HTTPException
from pydantic import ValidationError
from community.consents import PERSONAL_DATA_CONSENT_VERSION
from repositories.broadcasts.postgres import BroadcastRepositoryPostgres
from web.routes.admin_broadcasts import BroadcastCreate, BroadcastPreflightCreate, create_broadcast, require_audience_permission

class TargetFilters(unittest.TestCase):
    def test_intersection_and_legacy_source(self):
        p = BroadcastPreflightCreate(audience="student_segment", legacy_club="hack_club", event_id=7, occurrence_id=8)
        self.assertEqual((p.legacy_club, p.event_id, p.occurrence_id), ("hack_club", 7, 8))
        for payload in ({}, {"event_id": 7}, {"legacy_club": "coworking"}, {"club_id": 2, "legacy_club": "hack_club"}, {"club_id": 1, "alumni_relevant": True}):
            with self.subTest(payload=payload), self.assertRaises(ValidationError):
                BroadcastPreflightCreate(audience="student_segment", **payload)

    def test_personal_exact_username(self):
        self.assertEqual(BroadcastPreflightCreate(audience="personal_username", username="@Some_Name").username, "some_name")
        for username in ("", "12345678", "t.me/name", "@@name", "some name"):
            with self.subTest(username=username), self.assertRaises(ValidationError):
                BroadcastPreflightCreate(audience="personal_username", username=username)

class TargetAuthorization(unittest.IsolatedAsyncioTestCase):
    async def test_other_roles_cannot_send_personal_or_student_broadcasts(self):
        for audience in ("personal_username", "student_segment"):
            with patch("web.routes.admin_broadcasts.has_permission", return_value=False):
                with self.assertRaises(HTTPException) as e:
                    await require_audience_permission(user=SimpleNamespace(id=1), audience=audience, filters={}, event_service=AsyncMock(), series_service=AsyncMock())
                self.assertEqual(e.exception.status_code, 403)

    async def call_personal(self, chat_username, immediate=True):
        repository = AsyncMock()
        repository.get_preview_scope.return_value = ("personal_username", {"username": "recipient"}, None)
        repository.get_personal_recipient.return_value = 42
        repository.enqueue_from_preview.return_value = (True, "admin:personal_username:1:abc")
        repository.get_summary.return_value = SimpleNamespace(recipient_count=1)
        client = MagicMock()
        bot = AsyncMock()
        bot.get_chat.return_value = SimpleNamespace(username=chat_username, type="private")
        client.context.return_value.__aenter__.return_value = bot
        payload = BroadcastCreate(audience="personal_username", message="offline fixture", preview_id="preview:1:dummy",
            send_immediately=immediate, scheduled_at=None if immediate else datetime(2099, 1, 1, tzinfo=UTC))
        kwargs = dict(payload=payload, user=SimpleNamespace(id=1), repository=repository, audit=AsyncMock(),
                      idempotency_key="dummy-key", event_service=AsyncMock(), series_service=AsyncMock(),
                      settings=MagicMock())
        with patch("web.routes.admin_broadcasts.has_permission", return_value=True), patch(
            "web.routes.admin_broadcasts.telegram_session", return_value=MagicMock()
        ), patch("web.routes.admin_broadcasts.Bot", return_value=client):
            if chat_username != "recipient" or not immediate:
                with self.assertRaises(HTTPException):
                    await create_broadcast(**kwargs)
                repository.enqueue_from_preview.assert_not_awaited()
            else:
                await create_broadcast(**kwargs)
                bot.get_chat.assert_awaited_once_with(42, request_timeout=8)
                self.assertEqual(repository.enqueue_from_preview.await_args.kwargs["verified_user_id"], 42)

    async def test_reassigned_username_rejected_without_queue_write(self):
        await self.call_personal("another_name")

    async def test_personal_message_cannot_be_scheduled(self):
        await self.call_personal("recipient", immediate=False)

    async def test_verified_identity_pinned_on_queue_write(self):
        await self.call_personal("recipient")

@unittest.skipUnless(os.getenv("TARGET_TEST_SOCKET"), "disposable PostgreSQL required")
class TargetSQL(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.db = await asyncpg.connect(host=os.environ["TARGET_TEST_SOCKET"], user="postgres", database="postgres")
        await self.db.execute("""
            CREATE TEMP TABLE telegram_users (id bigint, username text);
            CREATE TEMP TABLE personal_data_consents (user_id bigint, consent_version text, revoked_at timestamptz);
            CREATE TEMP TABLE profiles (user_id bigint, is_alumni boolean, educational_group text);
            CREATE TEMP TABLE clubs (id bigint, community_id bigint);
            CREATE TEMP TABLE content_subscriptions (user_id bigint, target_type text, target_id bigint, notifications_enabled boolean);
            CREATE TEMP TABLE subscriptions (id bigint, hack_club boolean);
            CREATE TEMP TABLE events (id bigint, community_id bigint, participation_policy text, status text);
            CREATE TEMP TABLE event_occurrences (id bigint, event_id bigint, status text);
            CREATE TEMP TABLE event_plans (user_id bigint, occurrence_id bigint);
            CREATE TEMP TABLE event_applications (user_id bigint, event_id bigint, team_id bigint, status text);
            CREATE TEMP TABLE event_team_members (user_id bigint, team_id bigint);
            INSERT INTO telegram_users VALUES (1,'Recipient'),(2,'other');
            INSERT INTO clubs VALUES (5,1);
            INSERT INTO profiles VALUES (1,false,'A-1'),(2,false,'A-2'),(3,true,'A-3'),
              (4,false,'A-4'),(5,false,'  '),(6,false,'A-6'),(7,false,'A-7'),(8,false,'A-8');
            INSERT INTO content_subscriptions VALUES (1,'club',5,true),(2,'club',5,true),
              (3,'club',5,true),(4,'club',5,true),(5,'club',5,true),(6,'club',5,false),(8,'club',5,true);
            INSERT INTO subscriptions VALUES (1,true),(4,true),(6,true);
            INSERT INTO events VALUES (7,1,'limited','published'),(9,1,'open','published');
            INSERT INTO event_occurrences VALUES (8,7,'scheduled'),(10,9,'scheduled'),(11,7,'cancelled');
            INSERT INTO event_plans VALUES (6,8),(1,10),(3,10);
            INSERT INTO event_applications VALUES (1,7,100,'approved'),(2,7,NULL,'waitlisted'),
              (4,7,NULL,'approved'),(5,7,NULL,'approved'),(8,7,NULL,'approved');
            INSERT INTO event_team_members VALUES (1,100),(7,100);
        """)
        await self.db.executemany("INSERT INTO personal_data_consents VALUES ($1,$2,NULL)",
                                  [(n, PERSONAL_DATA_CONSENT_VERSION) for n in (1,2,3,4,5,6,7,8)])
        await self.db.execute("UPDATE personal_data_consents SET revoked_at=now() WHERE user_id=8")

    async def asyncTearDown(self):
        await self.db.close()

    async def test_real_sql_intersection_and_exclusions(self):
        fn = BroadcastRepositoryPostgres._recipient_ids
        self.assertEqual(await fn(self.db, "student_segment", {"club_id": 5}), [1,2,4])
        self.assertEqual(await fn(self.db, "student_segment", {"event_id": 7,"occurrence_id": 8}), [1,4,7])
        self.assertEqual(await fn(self.db, "student_segment", {"club_id": 5,"event_id": 7,"occurrence_id": 8}), [1,4])
        self.assertEqual(await fn(self.db, "student_segment", {"legacy_club": "hack_club"}), [1,4,6])
        self.assertEqual(await fn(self.db, "student_segment", {"event_id": 9,"occurrence_id": 10}), [1])
        for invalid_occurrence in (10,11):
            self.assertEqual(await fn(self.db, "student_segment", {"event_id": 7,"occurrence_id": invalid_occurrence}), [])

    async def test_duplicate_username_fails_closed(self):
        fn = BroadcastRepositoryPostgres._recipient_ids
        self.assertEqual(await fn(self.db, "personal_username", {"username":"recipient"}), [1])
        await self.db.execute("UPDATE telegram_users SET username='recipient' WHERE id=2")
        self.assertEqual(await fn(self.db, "personal_username", {"username":"recipient"}), [])
