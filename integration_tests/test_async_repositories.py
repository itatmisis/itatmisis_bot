import asyncio
import datetime as dt
import os
import time
import unittest
from unittest.mock import AsyncMock

import asyncpg

from repositories.club import ClubRepositoryPostgres
from repositories.audit import AdminAuditRepositoryPostgres
from repositories.broadcasts import BroadcastRepositoryPostgres
from repositories.community import (
    PostgresAttendanceRepository,
    PostgresAuthRepository,
    PostgresCampaignRepository,
    PostgresEventRepository,
    PostgresKnowledgeRepository,
    PostgresParticipationRepository,
    PostgresPrivacyRepository,
)
from repositories.coworking import CoworkingRepositoryPostgres
from repositories.jobs import ScheduledJobRepositoryPostgres
from repositories.users import UserRepositoryPostgres
from services.audit import AdminAuditService
from services.broadcasts import BroadcastService
from community.attendance import AttendanceNotFound, QrChallengeSigner
from community.campaigns import CampaignCreate
from community.consents import PERSONAL_DATA_CONSENT_VERSION
from community.events import EventCreate, EventUpdate, OccurrenceCreate
from community.knowledge import KnowledgeArticleCreate, KnowledgeLink
from community.models import TelegramIdentity
from community.participation import ParticipationError


@unittest.skipUnless(
    os.getenv("ITAM_TEST_DATABASE") == "1",
    "integration database is not explicitly enabled",
)
class AsyncRepositoryIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.pool = await asyncpg.create_pool(
            host=os.environ["POSTGRES_HOST"],
            port=int(os.getenv("POSTGRES_PORT", "5432")),
            database=os.environ["POSTGRES_DB"],
            user=os.environ["POSTGRES_USER"],
            password=os.environ["POSTGRES_PASSWORD"],
            min_size=1,
            max_size=2,
        )
        await self.pool.execute(
            """
            TRUNCATE TABLE
                achievement_awards,
                achievement_definitions,
                analytics_events,
                analytics_rejections,
                web_sessions,
                user_attributions,
                points_ledger,
                attendance_records,
                attendance_sessions,
                event_applications,
                event_team_members,
                event_teams,
                content_subscriptions,
                event_plan_actions,
                event_plans,
                community_role_assignments,
                role_access_reviews,
                club_responsibles,
                event_occurrences,
                events,
                event_series,
                campaigns,
                broadcast_deliveries,
                broadcast_previews,
                broadcast_test_group_members,
                broadcast_test_groups,
                broadcasts,
                privacy_requests,
                personal_data_consents,
                retention_runs,
                admin_audit_log,
                scheduled_jobs,
                admin_rights_users,
                admin_invite_codes,
                admin_rights,
                coworking,
                profiles,
                subscriptions
            RESTART IDENTITY CASCADE
            """
        )
        # DELETE preserves seeded CMS rows whose author FK uses ON DELETE SET NULL;
        # TRUNCATE ... CASCADE would erase the native showcase for later API tests.
        await self.pool.execute("DELETE FROM telegram_users")
        self.users = UserRepositoryPostgres(self.pool)
        self.coworking = CoworkingRepositoryPostgres(self.pool)
        self.clubs = ClubRepositoryPostgres(self.pool)
        self.jobs = ScheduledJobRepositoryPostgres(self.pool)
        self.audit = AdminAuditRepositoryPostgres(self.pool)
        self.broadcasts = BroadcastRepositoryPostgres(self.pool)
        self.attendance = PostgresAttendanceRepository(self.pool)
        self.auth = PostgresAuthRepository(self.pool)
        self.campaigns = PostgresCampaignRepository(self.pool)
        self.events = PostgresEventRepository(self.pool)
        self.knowledge = PostgresKnowledgeRepository(self.pool)
        self.participation = PostgresParticipationRepository(self.pool)
        self.privacy = PostgresPrivacyRepository(self.pool)

    async def asyncTearDown(self) -> None:
        await self.pool.close()

    async def accept_consent(self, *user_ids: int) -> None:
        await self.pool.executemany(
            """
            INSERT INTO personal_data_consents
                (user_id, consent_version, consent_text, document_url, source)
            VALUES ($1, $2, 'Integration consent', 'https://example.test/consent', 'mini_app_onboarding')
            """,
            [(user_id, PERSONAL_DATA_CONSENT_VERSION) for user_id in user_ids],
        )

    async def test_user_profile_and_broadcast_flow(self) -> None:
        await self.users.save_user(
            42,
            "Ada",
            "Lovelace",
            "ada",
            is_premium=True,
            language_code="en",
        )
        await self.users.save_profile_data(
            42,
            fio="Ada Lovelace",
            email="ada@example.com",
            skills=["math", "python"],
            mentor_status=True,
        )

        user = await self.users.get_user(42, include_profile=True)

        self.assertIsNotNone(user)
        assert user is not None
        self.assertEqual(user.profile.email, "ada@example.com")
        self.assertEqual(user.profile.skills, ["math", "python"])
        self.assertEqual(await self.users.get_broadcast_users("all"), [])
        await self.accept_consent(42)
        self.assertEqual(await self.users.get_broadcast_users("all"), [42])
        recent = await self.users.get_users_after_timestamp(
            dt.datetime.now() - dt.timedelta(minutes=1)
        )
        self.assertEqual([item.tg_id for item in recent], [42])

    async def test_privacy_admin_listing_and_review_use_safe_user_alias(self) -> None:
        await self.users.save_user(1, "Admin", None, "admin")
        await self.users.save_user(42, "Ada", "Lovelace", "ada")
        created = await self.privacy.create(
            user_id=42,
            request_type="correction",
            request_message="Please correct the study group",
        )

        listed = await self.privacy.list_admin()
        self.assertEqual([item.id for item in listed], [created.id])
        self.assertEqual(listed[0].user_name, "Ada")

        reviewed = await self.privacy.review(
            request_id=created.id,
            status="completed",
            resolution_note="Corrected",
            actor_id=1,
        )
        self.assertIsNotNone(reviewed)
        assert reviewed is not None
        self.assertEqual(reviewed.status, "completed")
        self.assertEqual(reviewed.user_name, "Ada")

    async def test_invite_activation_is_atomic_and_assigns_rights(self) -> None:
        await self.users.save_user(1, "Admin", None, "admin")
        await self.users.save_user(2, "Member", None, "member")
        right_id = await self.pool.fetchval(
            "INSERT INTO admin_rights (name) VALUES ('coworking') RETURNING id"
        )
        await self.pool.execute(
            "UPDATE telegram_users SET is_admin = TRUE WHERE id = 1"
        )
        await self.pool.execute(
            """
            INSERT INTO admin_rights_users (user_id, right_id)
            VALUES (1, $1)
            """,
            right_id,
        )
        await self.users.create_invite_code("invite", 1, [right_id])

        creator_id = await self.users.use_invite_code("invite", 2)
        member = await self.users.get_user(2)

        self.assertEqual(creator_id, 1)
        self.assertIsNotNone(member)
        assert member is not None
        self.assertTrue(member.is_admin)
        self.assertEqual(member.admin_rights.right_model, {right_id: "coworking"})
        with self.assertRaises(ValueError):
            await self.users.use_invite_code("invite", 2)

    async def test_invite_expiration_and_right_delegation_are_enforced(self) -> None:
        await self.users.save_user(1, "Admin", None, "admin")
        await self.users.save_user(2, "Member", None, "member")
        allowed_right = await self.pool.fetchval(
            "INSERT INTO admin_rights (name) VALUES ('profiles') RETURNING id"
        )
        forbidden_right = await self.pool.fetchval(
            "INSERT INTO admin_rights (name) VALUES ('coworking') RETURNING id"
        )
        await self.pool.execute(
            "UPDATE telegram_users SET is_admin = TRUE WHERE id = 1"
        )
        await self.pool.execute(
            """
            INSERT INTO admin_rights_users (user_id, right_id)
            VALUES (1, $1)
            """,
            allowed_right,
        )

        with self.assertRaises(PermissionError):
            await self.users.create_invite_code("forbidden", 1, [forbidden_right])

        await self.users.create_invite_code("expired", 1, [allowed_right])
        await self.pool.execute(
            """
            UPDATE admin_invite_codes
            SET expires_at = CURRENT_TIMESTAMP - INTERVAL '1 second'
            WHERE code = 'expired'
            """
        )
        with self.assertRaises(ValueError):
            await self.users.use_invite_code("expired", 2)

    async def test_coworking_and_club_subscriptions(self) -> None:
        await self.users.save_user(42, "Ada", None, "ada")
        await self.coworking.set_status(42, "open")
        await self.coworking.set_coworking_notifications(42, True)
        status = await self.coworking.get_status()

        self.assertIsNotNone(status)
        assert status is not None
        self.assertEqual(status.status, "open")
        self.assertEqual(await self.coworking.get_coworking_subscribed(), [42])

        club_id = await self.pool.fetchval(
            "SELECT id FROM clubs WHERE name = 'ai_club'"
        )
        await self.pool.execute(
            """
            INSERT INTO clubs_additional_links (club_id, link, button_name)
            VALUES ($1, 'https://example.com/site', 'Site')
            """,
            club_id,
        )
        await self.clubs.set_club_notifications(42, True, "ai_club")
        club = await self.clubs.get_club_info("ai_club")

        self.assertIsNotNone(club)
        assert club is not None
        self.assertEqual(club.additional_links[0].button_text, "Site")
        self.assertEqual(await self.clubs.get_club_subscribed("ai_club"), [42])
        await self.clubs.set_club_notifications(42, True, "acm_club")
        self.assertEqual(await self.clubs.get_club_subscribed("acm_club"), [42])
        with self.assertRaises(ValueError):
            await self.clubs.get_club_subscribed("invalid_column")

    async def test_scheduled_jobs_are_claimed_once_and_completed(self) -> None:
        run_at = dt.datetime.now(dt.UTC) - dt.timedelta(seconds=1)
        await self.jobs.schedule(
            "broadcast-1",
            "broadcast",
            run_at,
            {"audience": "all", "message": "hello"},
        )

        first_claim, second_claim = await asyncio.gather(
            self.jobs.claim_due(limit=1), self.jobs.claim_due(limit=1)
        )
        claimed = first_claim + second_claim

        self.assertEqual([job.id for job in claimed], ["broadcast-1"])
        self.assertEqual(claimed[0].payload["message"], "hello")
        await self.jobs.complete("broadcast-1")
        self.assertEqual(await self.jobs.list_pending("broadcast"), {})

    async def test_blocked_coworking_delivery_preserves_subscription_until_private_contact(self) -> None:
        from aiogram.exceptions import TelegramForbiddenError
        from aiogram.methods import SendMessage

        await self.users.save_user(42, "Ada", None, "ada")
        await self.accept_consent(42)
        await self.coworking.set_coworking_notifications(42, True)
        bot = AsyncMock()
        bot.send_message.side_effect = TelegramForbiddenError(
            method=SendMessage(chat_id=42, text="test"), message="bot was blocked by the user",
        )
        service = BroadcastService(self.broadcasts, self.users, AdminAuditService(self.audit), bot)
        await service.enqueue(
            actor_id=42, audience="coworking", message="test",
            run_at=dt.datetime.now(dt.UTC) - dt.timedelta(seconds=1), broadcast_id="coworking_test",
        )
        await service.execute("coworking_test")
        bot.send_message.assert_awaited_once()
        state = await self.pool.fetchrow(
            "SELECT coworking,coworking_unavailable_reason FROM subscriptions WHERE id=42"
        )
        self.assertEqual(tuple(state), (True, "blocked"))
        await self.users.save_user(42, "Ada", None, "ada")
        self.assertEqual(await self.users.get_broadcast_users("coworking"), [])
        await self.users.save_user(42, "Ada", None, "ada", private_contact=True)
        self.assertEqual(await self.users.get_broadcast_users("coworking"), [42])

    async def test_broadcast_outbox_is_idempotent_and_audited(self) -> None:
        await self.users.save_user(42, "Ada", None, "ada")
        await self.accept_consent(42)
        bot = AsyncMock()
        service = BroadcastService(
            self.broadcasts,
            self.users,
            AdminAuditService(self.audit),
            bot,
            concurrency=4,
            rate_limit=30,
            max_delivery_attempts=2,
        )
        run_at = dt.datetime.now(dt.UTC) - dt.timedelta(seconds=1)

        first = await service.enqueue(
            actor_id=42,
            audience="all",
            message="hello",
            run_at=run_at,
            broadcast_id="all_e2e_idempotent",
        )
        second = await service.enqueue(
            actor_id=42,
            audience="all",
            message="hello",
            run_at=run_at,
            broadcast_id="all_e2e_idempotent",
        )

        self.assertEqual(first, ("all_e2e_idempotent", True))
        self.assertEqual(second, ("all_e2e_idempotent", False))
        self.assertEqual(
            await self.pool.fetchval(
                "SELECT count(*) FROM scheduled_jobs WHERE id = 'all_e2e_idempotent'"
            ),
            1,
        )

        await service.execute("all_e2e_idempotent")
        await service.execute("all_e2e_idempotent")
        bot.send_message.assert_awaited_once()
        record = await self.pool.fetchrow(
            """
            SELECT status, recipient_count, sent_count, failed_count
            FROM broadcasts
            WHERE id = 'all_e2e_idempotent'
            """
        )
        self.assertEqual(tuple(record), ("completed", 1, 1, 0))
        self.assertEqual(
            await self.pool.fetchval(
                """
                SELECT count(*)
                FROM admin_audit_log
                WHERE entity_id = 'all_e2e_idempotent'
                """
            ),
            2,
        )

    async def test_event_registrant_preview_snapshots_only_active_registrations(
        self,
    ) -> None:
        for user_id in range(1, 8):
            await self.users.save_user(
                user_id, f"User {user_id}", None, f"user{user_id}"
            )
        community_id = await self.pool.fetchval(
            "SELECT id FROM communities WHERE slug = 'itam'"
        )
        series_id = await self.pool.fetchval(
            """
            INSERT INTO event_series (
                community_id, slug, title, status
            ) VALUES ($1, 'broadcast-series', 'Broadcast series', 'published')
            RETURNING id
            """,
            community_id,
        )
        event_id = await self.pool.fetchval(
            """
            INSERT INTO events (
                community_id, series_id, slug, title, status, created_by
            ) VALUES (
                $1, $2, 'broadcast-event', 'Broadcast event', 'published', 1
            ) RETURNING id
            """,
            community_id,
            series_id,
        )
        starts_at = dt.datetime.now(dt.UTC) + dt.timedelta(days=1)
        occurrence_id = await self.pool.fetchval(
            """
            INSERT INTO event_occurrences (event_id, starts_at, ends_at)
            VALUES ($1, $2, $3) RETURNING id
            """,
            event_id,
            starts_at,
            starts_at + dt.timedelta(hours=2),
        )
        await self.pool.execute(
            "INSERT INTO event_plans (occurrence_id, user_id) VALUES ($1, 2)",
            occurrence_id,
        )
        await self.pool.execute(
            """
            INSERT INTO event_applications (
                event_id, user_id, application_type, status
            ) VALUES
                ($1, 3, 'individual', 'submitted'),
                ($1, 4, 'individual', 'withdrawn')
            """,
            event_id,
        )
        team_id = await self.pool.fetchval(
            """
            INSERT INTO event_teams (
                event_id, name, captain_user_id, status
            ) VALUES ($1, 'Snapshot team', 5, 'approved') RETURNING id
            """,
            event_id,
        )
        await self.pool.executemany(
            "INSERT INTO event_team_members (team_id, user_id) VALUES ($1, $2)",
            [(team_id, 5), (team_id, 6)],
        )
        await self.pool.execute(
            """
            INSERT INTO event_applications (
                event_id, user_id, team_id, application_type, status
            ) VALUES ($1, 5, $2, 'team', 'approved')
            """,
            event_id,
            team_id,
        )
        await self.pool.execute(
            """
            INSERT INTO content_subscriptions (
                user_id, target_type, target_id
            ) VALUES (7, 'series', $1)
            """,
            series_id,
        )

        await self.accept_consent(2, 3, 4, 5, 6, 7)
        preview = await self.broadcasts.create_preview(
            preview_id="event-registrants-preview",
            actor_id=1,
            audience="event_registrants",
            filters={"event_id": event_id, "occurrence_id": occurrence_id},
        )
        self.assertEqual(preview.recipient_count, 4)
        created, broadcast_id = await self.broadcasts.enqueue_from_preview(
            broadcast_id="event-registrants-broadcast",
            preview_id=preview.id,
            idempotency_key="event-registrants-idempotency",
            actor_id=1,
            audience="event_registrants",
            message="Event moved",
            run_at=dt.datetime.now(dt.UTC),
        )

        self.assertTrue(created)
        self.assertEqual(broadcast_id, "event-registrants-broadcast")
        self.assertEqual(
            await self.pool.fetchval(
                "SELECT audience FROM broadcasts WHERE id = $1", broadcast_id
            ),
            "explicit",
        )
        delivery_rows = await self.pool.fetch(
            """
                SELECT user_id FROM broadcast_deliveries
                WHERE broadcast_id = $1 ORDER BY user_id
                """,
            broadcast_id,
        )
        self.assertEqual([row["user_id"] for row in delivery_rows], [2, 3, 5, 6])

    async def test_concurrent_check_in_awards_attendance_points_once(self) -> None:
        await self.users.save_user(1, "Organizer", None, "organizer")
        await self.users.save_user(42, "Ada", None, "ada")
        community_id = await self.pool.fetchval(
            "SELECT id FROM communities WHERE slug = 'itam'"
        )
        starts_at = dt.datetime.now(dt.UTC) - dt.timedelta(minutes=10)
        event_id = await self.pool.fetchval(
            """
            INSERT INTO events (
                community_id, slug, title, status, base_points,
                bonus_points_limit, created_by
            )
            VALUES (
                $1, 'integration-event', 'Integration event', 'published', 3, 2, 1
            )
            RETURNING id
            """,
            community_id,
        )
        occurrence_id = await self.pool.fetchval(
            """
            INSERT INTO event_occurrences (event_id, starts_at, ends_at)
            VALUES ($1, $2, $3)
            RETURNING id
            """,
            event_id,
            starts_at,
            starts_at + dt.timedelta(hours=2),
        )
        session = await self.attendance.open_session(
            occurrence_id=occurrence_id,
            opened_by=1,
            challenge_nonce="integration-nonce",
            closes_at=starts_at + dt.timedelta(hours=2),
        )
        now = dt.datetime.now(dt.UTC)
        signer = QrChallengeSigner("integration-test-secret", ttl_seconds=15)
        payload = signer.verify(signer.issue(session, now=now).token, now=now)

        first, second = await asyncio.gather(
            self.attendance.self_check_in(payload=payload, user_id=42, now=now),
            self.attendance.self_check_in(payload=payload, user_id=42, now=now),
        )

        self.assertEqual(sorted([first.awarded_points, second.awarded_points]), [0, 3])
        self.assertEqual(
            await self.pool.fetchval(
                "SELECT count(*) FROM attendance_records WHERE user_id = 42"
            ),
            1,
        )
        self.assertEqual(
            await self.pool.fetchval(
                "SELECT count(*) FROM points_ledger WHERE user_id = 42"
            ),
            1,
        )
        bonus = await self.attendance.grant_bonus(
            occurrence_id=occurrence_id,
            user_id=42,
            points=1,
            reason="Great question",
            idempotency_key="integration-bonus",
            created_by=1,
            now=now,
        )
        self.assertEqual(bonus.delta, 1)
        with self.assertRaises(AttendanceNotFound):
            await self.attendance.grant_bonus(
                occurrence_id=occurrence_id,
                user_id=1,
                points=1,
                reason="Not present",
                idempotency_key="invalid-bonus",
                created_by=1,
                now=now,
            )

    async def test_burst_check_in_for_thirty_unique_participants(self) -> None:
        await self.users.save_user(1, "Organizer", None, "organizer")
        participant_ids = list(range(10_001, 10_031))
        for user_id in participant_ids:
            await self.users.save_user(user_id, f"Participant {user_id}", None, None)
        community_id = await self.pool.fetchval(
            "SELECT id FROM communities WHERE slug = 'itam'"
        )
        starts_at = dt.datetime.now(dt.UTC) - dt.timedelta(minutes=5)
        event_id = await self.pool.fetchval(
            """
            INSERT INTO events (
                community_id, slug, title, status, base_points, created_by
            ) VALUES ($1, 'burst-checkin', 'Burst check-in', 'published', 1, 1)
            RETURNING id
            """,
            community_id,
        )
        occurrence_id = await self.pool.fetchval(
            """
            INSERT INTO event_occurrences (event_id, starts_at, ends_at)
            VALUES ($1, $2, $3) RETURNING id
            """,
            event_id,
            starts_at,
            starts_at + dt.timedelta(hours=2),
        )
        session = await self.attendance.open_session(
            occurrence_id=occurrence_id,
            opened_by=1,
            challenge_nonce="burst-nonce",
            closes_at=starts_at + dt.timedelta(hours=2),
        )
        now = dt.datetime.now(dt.UTC)
        signer = QrChallengeSigner("integration-test-secret", ttl_seconds=15)
        payload = signer.verify(signer.issue(session, now=now).token, now=now)

        async def check_in(user_id: int) -> tuple[float, int]:
            started = time.perf_counter()
            result = await self.attendance.self_check_in(
                payload=payload, user_id=user_id, now=now
            )
            return time.perf_counter() - started, result.awarded_points

        results = await asyncio.gather(
            *(check_in(user_id) for user_id in participant_ids)
        )
        durations = sorted(duration for duration, _ in results)
        p95 = durations[max(0, int(len(durations) * 0.95) - 1)]
        if os.getenv("ITAM_REPORT_CHECKIN") == "1":
            p50 = durations[len(durations) // 2]
            print(f"burst_checkin participants=30 p50={p50:.4f}s p95={p95:.4f}s")
        self.assertLess(p95, 2.0, f"repository burst p95={p95:.3f}s")
        self.assertEqual([points for _, points in results], [1] * 30)
        self.assertEqual(
            await self.pool.fetchval(
                "SELECT count(*) FROM attendance_records WHERE occurrence_id = $1",
                occurrence_id,
            ),
            30,
        )
        self.assertEqual(
            await self.pool.fetchval(
                "SELECT count(*) FROM points_ledger WHERE event_id = $1",
                event_id,
            ),
            30,
        )

    async def test_signed_telegram_avatar_is_returned_and_privacy_removal_is_respected(
        self,
    ) -> None:
        await self.auth.upsert_identity(
            TelegramIdentity(
                id=42,
                first_name="Ada",
                photo_url="https://t.me/i/userpic/320/ada.svg",
            )
        )
        now = dt.datetime.now(dt.UTC)
        await self.auth.create_session(
            token_hash="integration-avatar-session",
            user_id=42,
            expires_at=now + dt.timedelta(hours=1),
        )

        user = await self.auth.get_session_user(
            token_hash="integration-avatar-session",
            now=now,
        )

        self.assertIsNotNone(user)
        assert user is not None
        self.assertEqual(user.photo_url, "https://t.me/i/userpic/320/ada.svg")

        await self.auth.upsert_identity(TelegramIdentity(id=42, first_name="Ada"))
        self.assertIsNone(
            await self.pool.fetchval(
                "SELECT photo_url FROM telegram_users WHERE id = 42"
            )
        )

    async def test_community_domain_flow_is_persisted_end_to_end(self) -> None:
        await self.users.save_user(1, "Organizer", None, "organizer")
        await self.users.save_user(42, "Ada", "Lovelace", "ada")
        await self.auth.ensure_platform_owner(user_id=1)
        community_id = await self.pool.fetchval(
            "SELECT id FROM communities WHERE slug = 'itam'"
        )
        now = dt.datetime.now(dt.UTC)
        campaign_id = await self.campaigns.create_campaign(
            CampaignCreate(
                community_id=community_id,
                slug="september-festival",
                title="September festival",
                starts_at=now,
                ends_at=now + dt.timedelta(days=14),
                status="active",
                leaderboard_enabled=True,
            )
        )
        event_id = await self.events.create_event(
            payload=EventCreate(
                community_id=community_id,
                campaign_id=campaign_id,
                slug="limited-hackathon",
                title="Limited hackathon",
                participation_policy="limited",
                capacity=20,
                approval_required=True,
                team_registration_enabled=True,
                waitlist_enabled=True,
                base_points=3,
                bonus_points_limit=5,
                occurrences=[
                    OccurrenceCreate(
                        starts_at=now + dt.timedelta(days=2),
                        ends_at=now + dt.timedelta(days=2, hours=4),
                        place_name="Campus",
                    )
                ],
            ),
            actor_id=1,
        )
        await self.events.update_event(
            event_id=event_id,
            payload=EventUpdate(status="published"),
        )
        details = await self.events.get_event(
            event_id=event_id,
            user_id=42,
        )
        assert details is not None
        occurrence_id = details.occurrences[0].id
        self.assertTrue(
            await self.events.set_plan(
                occurrence_id=occurrence_id,
                user_id=42,
                planned=True,
            )
        )
        self.assertTrue(
            await self.events.set_plan(
                occurrence_id=occurrence_id,
                user_id=42,
                planned=False,
            )
        )
        self.assertTrue(
            await self.events.set_plan(
                occurrence_id=occurrence_id,
                user_id=42,
                planned=True,
            )
        )
        self.assertEqual(
            await self.pool.fetchval(
                """
                SELECT count(*) FROM event_plan_actions
                WHERE occurrence_id = $1 AND user_id = 42
                """,
                occurrence_id,
            ),
            3,
        )
        activity = await self.events.get_my_activity(user_id=42)
        self.assertEqual([item.id for item in activity.planned], [event_id])
        self.assertEqual(activity.attended, [])
        application = await self.participation.apply_individual(
            event_id=event_id,
            user_id=42,
            note="I want to participate",
            answers={},
        )
        self.assertEqual(application.status, "submitted")

        section_id = await self.pool.fetchval(
            """
            INSERT INTO knowledge_sections (community_id, slug, title)
            VALUES ($1, $2, 'Integration opportunities') RETURNING id
            """,
            community_id,
            f"integration-{int(now.timestamp())}",
        )
        article_id = await self.knowledge.create_article(
            KnowledgeArticleCreate(
                section_id=section_id,
                slug="showcase",
                article_type="opportunity",
                title="ITAM showcase",
                status="published",
                links=[
                    KnowledgeLink(
                        label="Open",
                        url="https://info.itatmisis.ru/",
                        link_type="showcase",
                    )
                ],
            ),
            actor_id=1,
        )
        article = await self.knowledge.get_article(
            article_id=article_id,
            user_id=42,
        )
        assert article is not None
        self.assertEqual(article.links[0].url, "https://info.itatmisis.ru/")
        self.assertEqual(
            await self.pool.fetchval(
                "SELECT count(*) FROM knowledge_article_revisions WHERE article_id = $1",
                article_id,
            ),
            1,
        )

    async def test_capacity_is_serialized_for_people_and_teams(self) -> None:
        for user_id in (101, 102, 103, 104, 105):
            await self.users.save_user(user_id, f"User {user_id}", None, None)
        community_id = await self.pool.fetchval(
            "SELECT id FROM communities WHERE slug = 'itam'"
        )
        people_event = await self.pool.fetchval(
            """
            INSERT INTO events (
                community_id, slug, title, status, participation_policy,
                capacity, capacity_unit, approval_required, waitlist_enabled
            ) VALUES ($1, 'capacity-people', 'Capacity people', 'published',
                      'limited', 1, 'people', FALSE, FALSE)
            RETURNING id
            """,
            community_id,
        )
        await self.pool.execute(
            """
            INSERT INTO event_occurrences (event_id, starts_at, ends_at)
            VALUES ($1, CURRENT_TIMESTAMP + interval '1 day', CURRENT_TIMESTAMP + interval '25 hours')
            """,
            people_event,
        )
        results = await asyncio.gather(
            self.participation.apply_individual(
                event_id=people_event, user_id=101, note="", answers={}
            ),
            self.participation.apply_individual(
                event_id=people_event, user_id=102, note="", answers={}
            ),
            return_exceptions=True,
        )
        self.assertEqual(
            sum(getattr(result, "status", None) == "approved" for result in results),
            1,
        )
        self.assertEqual(
            sum(isinstance(result, ParticipationError) for result in results), 1
        )
        self.assertEqual(
            await self.pool.fetchval(
                "SELECT count(*) FROM event_applications WHERE event_id = $1",
                people_event,
            ),
            1,
        )
        approved_application = next(
            result
            for result in results
            if getattr(result, "status", None) == "approved"
        )
        self.assertTrue(
            await self.participation.withdraw(
                application_id=approved_application.id,
                user_id=approved_application.user_id,
            )
        )
        replacement = await self.participation.apply_individual(
            event_id=people_event,
            user_id=103,
            note="replacement after withdraw",
            answers={},
        )
        self.assertEqual(replacement.status, "approved")
        details_after_replacement = await self.events.get_event(
            event_id=people_event, user_id=103
        )
        assert details_after_replacement is not None
        self.assertEqual(details_after_replacement.remaining_capacity, 0)
        rejected = await self.participation.review_application(
            application_id=replacement.id,
            status="rejected",
            reviewed_by=104,
            message=None,
        )
        assert rejected is not None
        self.assertEqual(rejected.status, "rejected")
        with self.assertRaisesRegex(
            ParticipationError,
            "Заявка отклонена. Повторно подать её нельзя",
        ):
            await self.participation.apply_individual(
                event_id=people_event,
                user_id=replacement.user_id,
                note="retry after rejection",
                answers={},
            )
        final_replacement = await self.participation.apply_individual(
            event_id=people_event,
            user_id=105,
            note="replacement after rejection",
            answers={},
        )
        self.assertEqual(final_replacement.status, "approved")

        team_event = await self.pool.fetchval(
            """
            INSERT INTO events (
                community_id, slug, title, status, participation_policy,
                capacity, capacity_unit, approval_required,
                team_registration_enabled, waitlist_enabled
            ) VALUES ($1, 'capacity-teams', 'Capacity teams', 'published',
                      'limited', 1, 'teams', FALSE, TRUE, TRUE)
            RETURNING id
            """,
            community_id,
        )
        team_results = await asyncio.gather(
            self.participation.create_team(
                event_id=team_event, captain_user_id=103, name="One", note="", answers={}
            ),
            self.participation.create_team(
                event_id=team_event, captain_user_id=104, name="Two", note="", answers={}
            ),
        )
        self.assertEqual(
            sorted(application.status for _, application in team_results),
            ["approved", "waitlisted"],
        )

        team_by_people = await self.pool.fetchval(
            """
            INSERT INTO events (
                community_id, slug, title, status, participation_policy,
                capacity, capacity_unit, approval_required,
                team_registration_enabled, waitlist_enabled
            ) VALUES ($1, 'team-by-people', 'Team by people', 'published',
                      'limited', 2, 'people', FALSE, TRUE, FALSE)
            RETURNING id
            """,
            community_id,
        )
        team, application = await self.participation.create_team(
            event_id=team_by_people,
            captain_user_id=101,
            name="People team",
            note="",
            answers={},
        )
        self.assertEqual(application.status, "approved")
        await self.participation.add_team_member(
            team_id=team.id, user_id=102, actor_id=101
        )
        with self.assertRaises(ParticipationError):
            await self.participation.add_team_member(
                team_id=team.id, user_id=105, actor_id=101
            )

    async def test_explicit_notification_and_attendance_reversal_are_idempotent(
        self,
    ) -> None:
        await self.users.save_user(1, "Organizer", None, "organizer")
        await self.users.save_user(42, "Ada", None, "ada")
        await self.accept_consent(42)
        bot = AsyncMock()
        run_at = dt.datetime.now(dt.UTC) - dt.timedelta(seconds=1)
        service = BroadcastService(
            self.broadcasts,
            self.users,
            AdminAuditService(self.audit),
            bot,
            concurrency=2,
            rate_limit=30,
        )
        first = await service.enqueue_to_users(
            actor_id=1,
            user_ids=[42, 42],
            message="reminder",
            run_at=run_at,
            broadcast_id="community:explicit:test",
        )
        second = await service.enqueue_to_users(
            actor_id=1,
            user_ids=[42],
            message="reminder",
            run_at=run_at,
            broadcast_id="community:explicit:test",
        )
        self.assertEqual(first, ("community:explicit:test", True))
        self.assertEqual(second, ("community:explicit:test", False))
        await service.execute("community:explicit:test")
        bot.send_message.assert_awaited_once()

        community_id = await self.pool.fetchval(
            "SELECT id FROM communities WHERE slug = 'itam'"
        )
        event_id = await self.pool.fetchval(
            """
            INSERT INTO events (
                community_id, slug, title, status, base_points,
                bonus_points_limit, created_by
            ) VALUES ($1, 'reversal', 'Reversal', 'published', 4, 5, 1)
            RETURNING id
            """,
            community_id,
        )
        occurrence_id = await self.pool.fetchval(
            """
            INSERT INTO event_occurrences (event_id, starts_at, ends_at)
            VALUES ($1, $2, $3) RETURNING id
            """,
            event_id,
            run_at,
            run_at + dt.timedelta(hours=2),
        )
        attendance = await self.attendance.manual_check_in(
            occurrence_id=occurrence_id,
            user_id=42,
            checked_in_by=1,
            now=run_at,
        )
        await self.attendance.grant_bonus(
            occurrence_id=occurrence_id,
            user_id=42,
            points=2,
            reason="Great question",
            idempotency_key="reversal-bonus",
            created_by=1,
            now=run_at,
        )
        self.assertTrue(
            await self.attendance.revoke_attendance(
                attendance_id=attendance.attendance_id,
                revoked_by=1,
                reason="correction",
                now=dt.datetime.now(dt.UTC),
            )
        )
        self.assertTrue(
            await self.attendance.revoke_attendance(
                attendance_id=attendance.attendance_id,
                revoked_by=1,
                reason="correction again",
                now=dt.datetime.now(dt.UTC),
            )
        )
        achievement_id = await self.pool.fetchval(
            """
            INSERT INTO achievement_definitions (
                community_id, slug, title, status
            ) VALUES ($1, 'first-step', 'Первый шаг', 'published')
            RETURNING id
            """,
            community_id,
        )
        await self.pool.execute(
            """
            INSERT INTO achievement_awards (achievement_id, user_id, awarded_by)
            VALUES ($1, 42, 1)
            """,
            achievement_id,
        )
        account = await self.attendance.get_points(user_id=42, campaign_id=None)
        self.assertEqual(account.balance, 0)
        self.assertEqual(account.achievement_count, 1)
        self.assertEqual(len(account.entries), 4)

    async def test_concurrent_participation_lock_ordering_has_no_deadlocks(
        self,
    ) -> None:
        for user_id in range(200, 218):
            await self.users.save_user(user_id, f"LockUser {user_id}", None, None)
        community_id = await self.pool.fetchval(
            "SELECT id FROM communities WHERE slug = 'itam'"
        )
        event_id = await self.pool.fetchval(
            """
            INSERT INTO events (
                community_id, slug, title, status, participation_policy,
                capacity, capacity_unit, approval_required,
                team_registration_enabled, waitlist_enabled
            ) VALUES ($1, 'lock-ordering-stress', 'Lock ordering stress', 'published',
                      'limited', 20, 'people', TRUE, TRUE, TRUE)
            RETURNING id
            """,
            community_id,
        )
        await self.pool.execute(
            """
            INSERT INTO event_occurrences (event_id, starts_at, ends_at)
            VALUES ($1, CURRENT_TIMESTAMP + interval '2 days', CURRENT_TIMESTAMP + interval '50 hours')
            """,
            event_id,
        )
        concurrent_pool = await asyncpg.create_pool(
            host=os.environ["POSTGRES_HOST"],
            port=int(os.getenv("POSTGRES_PORT", "5432")),
            database=os.environ["POSTGRES_DB"],
            user=os.environ["POSTGRES_USER"],
            password=os.environ["POSTGRES_PASSWORD"],
            min_size=4,
            max_size=8,
        )
        try:
            repo = PostgresParticipationRepository(concurrent_pool)
            app_primary = await repo.apply_individual(
                event_id=event_id, user_id=201, note="initial", answers={}
            )
            team, team_app = await repo.create_team(
                event_id=event_id,
                captain_user_id=202,
                name="LockOrderTeam",
                note="team-initial",
                answers={},
            )
            withdraw_apps = [
                await repo.apply_individual(
                    event_id=event_id, user_id=203 + idx, note="to-withdraw", answers={}
                )
                for idx in range(5)
            ]

            for idx in range(5):
                results = await asyncio.gather(
                    repo.review_application(
                        application_id=app_primary.id,
                        status="approved" if idx % 2 == 0 else "waitlisted",
                        reviewed_by=200,
                        message=None,
                    ),
                    repo.update_application(
                        application_id=app_primary.id,
                        user_id=201,
                        note=f"edit-{idx}",
                        answers={},
                    ),
                    repo.review_application(
                        application_id=team_app.id,
                        status="approved",
                        reviewed_by=200,
                        message=None,
                    ),
                    repo.update_application(
                        application_id=team_app.id,
                        user_id=202,
                        note=f"team-edit-{idx}",
                        answers={},
                    ),
                    repo.add_team_member(
                        team_id=team.id,
                        user_id=208 + idx,
                        actor_id=200,
                    ),
                    repo.apply_individual(
                        event_id=event_id,
                        user_id=213 + idx,
                        note=f"apply-{idx}",
                        answers={},
                    ),
                    repo.withdraw(
                        application_id=withdraw_apps[idx].id,
                        user_id=203 + idx,
                    ),
                    repo.review_application(
                        application_id=withdraw_apps[idx].id,
                        status="approved",
                        reviewed_by=200,
                        message=None,
                    ),
                    return_exceptions=True,
                )
                for index, outcome in enumerate(results):
                    self.assertNotIsInstance(
                        outcome,
                        asyncpg.DeadlockDetectedError,
                        f"Deadlock detected in round {idx} task {index}: {outcome!r}",
                    )
                    if isinstance(outcome, BaseException):
                        # Only the racing review_application vs withdraw task may raise ParticipationError.
                        self.assertEqual(
                            index,
                            7,
                            f"Unexpected error in round {idx} task {index}: {outcome!r}",
                        )
                        self.assertIsInstance(outcome, ParticipationError)

            teams = await repo.list_event_teams(event_id=event_id)
            self.assertEqual(len(teams), 1)
            self.assertEqual(teams[0].status, "approved")
            self.assertEqual(
                set(teams[0].member_user_ids),
                {202, 208, 209, 210, 211, 212},
            )
            statuses = {
                row["user_id"]: (row["status"], row["note"])
                for row in await concurrent_pool.fetch(
                    "SELECT user_id, status, note FROM event_applications WHERE event_id = $1",
                    event_id,
                )
            }
            self.assertEqual(statuses[201], ("approved", "edit-4"))
            self.assertEqual(statuses[202], ("approved", "team-edit-4"))
            for withdrawn_user in range(203, 208):
                self.assertEqual(statuses[withdrawn_user][0], "withdrawn")
            for new_applicant in range(213, 218):
                self.assertEqual(statuses[new_applicant][0], "submitted")
        finally:
            await concurrent_pool.close()


if __name__ == "__main__":
    unittest.main()
