from __future__ import annotations

import asyncio
import datetime as dt
import io
import logging
from pathlib import Path
import tempfile
import threading
from types import SimpleNamespace
from typing import Any
import unittest
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import asyncpg
from aiogram.exceptions import (
    TelegramBadRequest,
    TelegramForbiddenError,
    TelegramRetryAfter,
)
from aiogram.methods import SendMessage
from fastapi import HTTPException, Response
from fastapi.testclient import TestClient
from PIL import Image
from pydantic import SecretStr
from redis.exceptions import ConnectionError as RedisConnectionError

from academic_credit import files as credit_files
from academic_credit.worker import CreditWorker
from bot.settings import Settings
from community.consents import PersonalDataConsentStatus
from community.events import (
    ActivityAttribution,
    EventDetails,
    EventPlanView,
    OccurrenceView,
)
from community.models import AuthenticatedUser, RoleAssignment
from community.notifications import (
    CommunityNotificationService,
    NotificationOccurrence,
    PostgresNotificationQueue,
)
from community.showcase import MentorshipNotification
from repositories.broadcasts.models import BroadcastRecord, ClaimedDelivery
from repositories.broadcasts.postgres import BroadcastRepositoryPostgres
from repositories.community.notifications import PostgresNotificationRepository
from repositories.jobs.models import ScheduledJob
from services.broadcasts import (
    AsyncRateLimiter,
    BroadcastInterruptedError,
    BroadcastService,
)
from services.mentorship import MentorshipNotificationWorker
from services.photo_checkin import PhotoCheckinService
from services.scheduler import BROADCAST_JOB, COWORKING_STATUS_JOB, PersistentScheduler
from web.app import create_app
from web.mentorship_exports import MentorshipExportRequest as ShowcaseExportRequest
from web.routes import (
    admin_events,
    admin_showcase,
    attendance_exports,
    mentorship_exports,
)


def _send_method() -> SendMessage:
    return SendMessage(chat_id=100, text="hi")


def _settings() -> Settings:
    return Settings(  # type: ignore[call-arg]
        _env_file=None,
        bot_token=SecretStr("123456:TEST_TOKEN"),
        bot_name="itam_bot",
        postgres_host="localhost",
        postgres_db="itam",
        redis_host="localhost",
        secret="test-secret-0123456789",
        mini_app_url="https://example.org/community/app/",
        app_environment="test",
    )


def _owner_user(user_id: int = 100) -> AuthenticatedUser:
    return AuthenticatedUser(
        id=user_id,
        first_name="Owner",
        roles=[RoleAssignment(role="owner", scope_type="platform")],
        personal_data_consent=PersonalDataConsentStatus(accepted=True),
    )


def _png_bytes() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (8, 8), "blue").save(buf, format="PNG")
    return buf.getvalue()


class _FakeTx:
    def __init__(self, conn: _TrackingConn) -> None:
        self.conn = conn

    async def __aenter__(self) -> _FakeTx:
        self.conn.in_transaction = True
        self.conn.tx_count += 1
        return self

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> bool:
        self.conn.in_transaction = False
        return False


class _TrackingConn:
    def __init__(
        self,
        *,
        fetch_handler: Any = None,
        fetchrow_handler: Any = None,
        fetchval_handler: Any = None,
        execute_handler: Any = None,
    ) -> None:
        self._fetch_handler = fetch_handler
        self._fetchrow_handler = fetchrow_handler
        self._fetchval_handler = fetchval_handler
        self._execute_handler = execute_handler
        self.in_transaction = False
        self.tx_count = 0
        self.queries: list[tuple[str, str, tuple[Any, ...]]] = []

    def transaction(self) -> _FakeTx:
        return _FakeTx(self)

    async def fetch(self, sql: str, *args: Any) -> list[Any]:
        self.queries.append(("fetch", sql, args))
        if self._fetch_handler is not None:
            return self._fetch_handler(sql, args)
        return []

    async def fetchrow(self, sql: str, *args: Any) -> Any:
        self.queries.append(("fetchrow", sql, args))
        if self._fetchrow_handler is not None:
            return self._fetchrow_handler(sql, args)
        return None

    async def fetchval(self, sql: str, *args: Any) -> Any:
        self.queries.append(("fetchval", sql, args))
        if self._fetchval_handler is not None:
            return self._fetchval_handler(sql, args)
        return None

    async def execute(self, sql: str, *args: Any) -> str:
        self.queries.append(("execute", sql, args))
        if self._execute_handler is not None:
            return self._execute_handler(sql, args)
        return "UPDATE 1"


class _AcquireCtx:
    def __init__(self, conn: _TrackingConn) -> None:
        self.conn = conn

    async def __aenter__(self) -> _TrackingConn:
        return self.conn

    async def __aexit__(self, *_args: Any) -> bool:
        return False


class _TrackingPool:
    def __init__(self, conn: _TrackingConn) -> None:
        self.conn = conn

    def acquire(self) -> _AcquireCtx:
        return _AcquireCtx(self.conn)

    async def fetch(self, sql: str, *args: Any) -> list[Any]:
        return await self.conn.fetch(sql, *args)

    async def fetchrow(self, sql: str, *args: Any) -> Any:
        return await self.conn.fetchrow(sql, *args)

    async def fetchval(self, sql: str, *args: Any) -> Any:
        return await self.conn.fetchval(sql, *args)

    async def execute(self, sql: str, *args: Any) -> str:
        return await self.conn.execute(sql, *args)


class GracefulDrainTests(unittest.IsolatedAsyncioTestCase):
    async def test_broadcast_stops_between_batches_and_releases_job_without_burning_attempts(
        self,
    ) -> None:
        conn = _TrackingConn()
        pool = _TrackingPool(conn)
        repo = BroadcastRepositoryPostgres(pool)  # type: ignore[arg-type]
        stop_event = asyncio.Event()
        sent_users: list[int] = []

        record = BroadcastRecord(
            id="bc-drain",
            created_by=1,
            audience="explicit",
            message="Hello",
            disable_notification=False,
            scheduled_at=dt.datetime.now(dt.UTC),
            status="running",
        )
        batches = [
            [ClaimedDelivery(broadcast_id="bc-drain", user_id=10, attempts=1)],
            [ClaimedDelivery(broadcast_id="bc-drain", user_id=20, attempts=1)],
            [],
        ]
        bot = SimpleNamespace(send_message=AsyncMock())

        async def send_and_stop(user_id: int, *_args: Any, **_kwargs: Any) -> None:
            sent_users.append(user_id)
            stop_event.set()

        bot.send_message.side_effect = send_and_stop
        service = BroadcastService(
            repo,
            AsyncMock(),
            SimpleNamespace(record=AsyncMock()),  # type: ignore[arg-type]
            bot,  # type: ignore[arg-type]
            rate_limit=1000.0,
        )
        with (
            patch.object(repo, "get", new=AsyncMock(return_value=record)),
            patch.object(repo, "start", new=AsyncMock(return_value=True)),
            patch.object(repo, "claim_deliveries", new=AsyncMock(side_effect=batches)) as claim_mock,
            patch.object(repo, "mark_sent", new=AsyncMock()),
            patch.object(repo, "finish", new=AsyncMock()) as finish_mock,
        ):
            with self.assertRaises(BroadcastInterruptedError):
                await service.execute("bc-drain", stop_event=stop_event)

        self.assertEqual(sent_users, [10])
        self.assertEqual(claim_mock.await_count, 1)
        finish_mock.assert_not_awaited()
        release_queries = [
            sql for _, sql, _ in conn.queries if "UPDATE scheduled_jobs" in sql
        ]
        self.assertEqual(len(release_queries), 1)
        self.assertIn("status = 'pending'", release_queries[0])
        self.assertIn("GREATEST(attempts - 1, 0)", release_queries[0])

    async def test_scheduler_passes_stop_event_and_releases_interrupted_broadcast_cleanly(
        self,
    ) -> None:
        conn = _TrackingConn()
        jobs = SimpleNamespace(
            pool=_TrackingPool(conn),
            complete=AsyncMock(),
            retry_or_fail=AsyncMock(),
        )
        observed_stop_events: list[asyncio.Event | None] = []

        async def fake_execute(
            broadcast_id: str,
            *,
            stop_event: asyncio.Event | None = None,
        ) -> None:
            observed_stop_events.append(stop_event)
            raise BroadcastInterruptedError(broadcast_id)

        broadcasts = SimpleNamespace(
            execute=AsyncMock(side_effect=fake_execute),
            fail=AsyncMock(),
        )
        scheduler = PersistentScheduler(
            jobs,  # type: ignore[arg-type]
            AsyncMock(),
            AsyncMock(),
            AsyncMock(),
            broadcasts=broadcasts,  # type: ignore[arg-type]
        )
        job = ScheduledJob(
            id="bc-sigterm",
            kind=BROADCAST_JOB,
            run_at=dt.datetime.now(dt.UTC),
            payload={"broadcast_id": "bc-sigterm"},
            attempts=2,
        )

        await scheduler._execute_safely(job)

        self.assertEqual(observed_stop_events, [scheduler._stop_event])
        jobs.complete.assert_not_awaited()
        jobs.retry_or_fail.assert_not_awaited()
        broadcasts.fail.assert_not_awaited()
        self.assertTrue(
            any(
                "UPDATE scheduled_jobs" in sql and "GREATEST(attempts - 1, 0)" in sql
                for _, sql, _ in conn.queries
            )
        )

    async def test_scheduler_stop_bounds_drain_and_releases_cancelled_job(self) -> None:
        conn = _TrackingConn()
        jobs = SimpleNamespace(
            pool=_TrackingPool(conn),
            claim_due=AsyncMock(),
            complete=AsyncMock(),
            retry_or_fail=AsyncMock(),
        )
        stuck_job = ScheduledJob(
            id="stuck-job",
            kind=COWORKING_STATUS_JOB,
            run_at=dt.datetime.now(dt.UTC),
            payload={"user_id": 1, "status": "open", "duration": None},
            attempts=1,
        )
        claimed = False

        async def claim_once(**_kwargs: Any) -> list[ScheduledJob]:
            nonlocal claimed
            if not claimed:
                claimed = True
                return [stuck_job]
            return []

        jobs.claim_due.side_effect = claim_once
        started = asyncio.Event()
        never_done = asyncio.Event()

        async def hang_forever(_job: ScheduledJob) -> None:
            started.set()
            await never_done.wait()

        scheduler = PersistentScheduler(
            jobs,  # type: ignore[arg-type]
            AsyncMock(),
            AsyncMock(),
            AsyncMock(),
            poll_interval=0.02,
            stop_timeout=0.05,
        )
        with patch.object(scheduler, "_execute", side_effect=hang_forever):
            await scheduler.start()
            await asyncio.wait_for(started.wait(), timeout=1.0)
            await asyncio.wait_for(scheduler.stop(), timeout=1.5)

        jobs.complete.assert_not_awaited()
        jobs.retry_or_fail.assert_not_awaited()
        self.assertTrue(
            any(
                "UPDATE scheduled_jobs" in sql
                and "status = 'pending'" in sql
                and "GREATEST(attempts - 1, 0)" in sql
                for _, sql, _ in conn.queries
            )
        )

    async def test_credit_worker_export_cancellation_rolls_back_to_pending(self) -> None:
        export_id = uuid4()
        conn = _TrackingConn(
            fetchrow_handler=lambda sql, args: {
                "id": export_id,
                "campaign_id": 1,
                "actor_id": 10,
                "format": "xlsx",
                "state": "running",
                "snapshot": {},
            }
            if "UPDATE ac_exports SET state='running'" in sql
            else None
        )
        service = SimpleNamespace(pool=_TrackingPool(conn))
        worker = CreditWorker(
            service,
            AsyncMock(),
            Path("."),
            "https://example.org/app",
        )
        started = asyncio.Event()

        async def fake_to_thread(*_args: Any, **_kwargs: Any) -> None:
            started.set()
            await asyncio.Future()

        with patch("academic_credit.worker.asyncio.to_thread", side_effect=fake_to_thread):
            task = asyncio.create_task(worker.process_export())
            await asyncio.wait_for(started.wait(), timeout=1.0)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task

        rollback_queries = [
            (sql, args)
            for _, sql, args in conn.queries
            if "SET state='pending',locked_at=NULL" in sql
        ]
        self.assertEqual(len(rollback_queries), 1)
        self.assertEqual(rollback_queries[0][1], (export_id,))

    async def test_credit_worker_lease_heartbeat_logs_and_survives_db_error(self) -> None:
        export_id = uuid4()
        lease_called = asyncio.Event()

        def execute_handler(sql: str, _args: tuple[Any, ...]) -> str:
            if "SET locked_at=now()" in sql:
                lease_called.set()
                raise RuntimeError("transient db blip")
            return "UPDATE 1"

        conn = _TrackingConn(
            fetchrow_handler=lambda sql, _args: {
                "id": export_id,
                "campaign_id": 1,
                "actor_id": 10,
                "format": "xlsx",
                "state": "running",
                "snapshot": {},
            }
            if "UPDATE ac_exports SET state='running'" in sql
            else None,
            execute_handler=execute_handler,
        )
        service = SimpleNamespace(pool=_TrackingPool(conn))
        worker = CreditWorker(
            service,
            AsyncMock(),
            Path("."),
            "https://example.org/app",
        )
        real_sleep = asyncio.sleep

        async def fast_sleep(delay: float) -> None:
            await real_sleep(0.01 if delay >= 60 else delay)

        async def wait_for_lease(*_args: Any, **_kwargs: Any) -> None:
            await asyncio.wait_for(lease_called.wait(), timeout=1.0)
            await real_sleep(0.02)

        with (
            patch("academic_credit.worker.asyncio.sleep", side_effect=fast_sleep),
            patch("academic_credit.worker.asyncio.to_thread", side_effect=wait_for_lease),
            self.assertLogs("academic_credit.worker", level=logging.WARNING) as logs,
        ):
            await worker.process_export()

        self.assertTrue(
            any("lease heartbeat failed" in message for message in logs.output)
        )
        self.assertTrue(
            any("SET state='ready'" in sql for _, sql, _ in conn.queries)
        )

    async def test_mentorship_worker_stops_promptly_during_shared_floodwait_and_releases_claimed_items(
        self,
    ) -> None:
        conn = _TrackingConn()
        claimed_event = asyncio.Event()
        items = [
            MentorshipNotification(
                notification_id=101,
                request_id=12,
                attempts=1,
                recipient_kind="mentor",
                recipient_chat_id=100,
                mentor_name="Ada",
                user_id=200,
                user_name="Mentee",
                goal="Goal",
                context="Context",
                preferred_format="Call",
            ),
            MentorshipNotification(
                notification_id=102,
                request_id=13,
                attempts=1,
                recipient_kind="manager",
                recipient_chat_id=101,
                mentor_name="Ada",
                user_id=201,
                user_name="Mentee 2",
                goal="Goal 2",
                context="Context 2",
                preferred_format="Call",
            ),
        ]
        claimed_once = False

        async def claim_notifications(**_kwargs: Any) -> list[MentorshipNotification]:
            nonlocal claimed_once
            if not claimed_once:
                claimed_once = True
                claimed_event.set()
                return list(items)
            return []

        repo = SimpleNamespace(
            pool=_TrackingPool(conn),
            claim_notifications=AsyncMock(side_effect=claim_notifications),
            mark_notification_sent=AsyncMock(),
            mark_notification_failed=AsyncMock(),
        )
        bot = SimpleNamespace(send_message=AsyncMock())
        limiter = AsyncRateLimiter(20.0)
        await limiter.pause(60.0)

        worker = MentorshipNotificationWorker(
            repo,  # type: ignore[arg-type]
            bot,  # type: ignore[arg-type]
            poll_interval=0.05,
            stop_timeout=1.0,
            rate_limiter=limiter,
        )
        await worker.start()
        await asyncio.wait_for(claimed_event.wait(), timeout=1.0)
        await asyncio.sleep(0.02)
        await asyncio.wait_for(worker.stop(), timeout=0.5)

        bot.send_message.assert_not_awaited()
        repo.mark_notification_sent.assert_not_awaited()
        repo.mark_notification_failed.assert_not_awaited()
        released_ids = [
            args[0]
            for _, sql, args in conn.queries
            if "UPDATE mentorship_notification_outbox" in sql
            and "status = 'pending'" in sql
            and "GREATEST(attempts - 1, 0)" in sql
        ]
        self.assertEqual(released_ids, [101, 102])

    async def test_mentorship_worker_stop_bounds_stuck_send_with_timeout(self) -> None:
        conn = _TrackingConn()
        send_started = asyncio.Event()
        never_done = asyncio.Event()
        item = MentorshipNotification(
            notification_id=201,
            request_id=14,
            attempts=1,
            recipient_kind="mentor",
            recipient_chat_id=100,
            mentor_name="Ada",
            user_id=200,
            user_name="Mentee",
            goal="Goal",
            context="Context",
            preferred_format="Call",
        )
        claimed_once = False

        async def claim_notifications(**_kwargs: Any) -> list[MentorshipNotification]:
            nonlocal claimed_once
            if not claimed_once:
                claimed_once = True
                return [item]
            return []

        async def hang_send(*_args: Any, **_kwargs: Any) -> None:
            send_started.set()
            await never_done.wait()

        repo = SimpleNamespace(
            pool=_TrackingPool(conn),
            claim_notifications=AsyncMock(side_effect=claim_notifications),
            mark_notification_sent=AsyncMock(),
            mark_notification_failed=AsyncMock(),
        )
        bot = SimpleNamespace(send_message=AsyncMock(side_effect=hang_send))
        worker = MentorshipNotificationWorker(
            repo,  # type: ignore[arg-type]
            bot,  # type: ignore[arg-type]
            poll_interval=0.05,
            stop_timeout=0.05,
            rate_limiter=AsyncRateLimiter(1000.0),
        )
        await worker.start()
        await asyncio.wait_for(send_started.wait(), timeout=1.0)
        await asyncio.wait_for(worker.stop(), timeout=1.0)
        self.assertIsNone(worker._task)


class RateLimiterAndClassificationTests(unittest.IsolatedAsyncioTestCase):
    async def test_broadcast_retry_after_pauses_limiter_and_requeues_without_burning_attempts(
        self,
    ) -> None:
        conn = _TrackingConn()
        repo = BroadcastRepositoryPostgres(_TrackingPool(conn))  # type: ignore[arg-type]
        limiter = AsyncRateLimiter(1000.0)
        limiter.pause = AsyncMock()  # type: ignore[method-assign]
        bot = SimpleNamespace(
            send_message=AsyncMock(
                side_effect=TelegramRetryAfter(
                    method=_send_method(),
                    message="Too Many Requests: retry after 7",
                    retry_after=7,
                )
            )
        )
        service = BroadcastService(
            repo,
            AsyncMock(),
            SimpleNamespace(record=AsyncMock()),  # type: ignore[arg-type]
            bot,  # type: ignore[arg-type]
            max_delivery_attempts=3,
            rate_limiter=limiter,
        )
        delivery = ClaimedDelivery(broadcast_id="bc-rl", user_id=77, attempts=3)
        await service._deliver_attempt(
            "bc-rl",
            delivery,
            "Hello",
            False,
            None,
            asyncio.Semaphore(1),
        )

        limiter.pause.assert_awaited_once_with(7.0)
        requeue_queries = [
            (sql, args)
            for _, sql, args in conn.queries
            if "UPDATE broadcast_deliveries" in sql
        ]
        self.assertEqual(len(requeue_queries), 1)
        sql, args = requeue_queries[0]
        self.assertIn("status = 'pending'", sql)
        self.assertIn("GREATEST(attempts - 1, 0)", sql)
        self.assertEqual(args, ("bc-rl", 77, "TelegramRetryAfter"))

    async def test_rate_limiter_wait_unblocks_immediately_when_stop_event_is_set(
        self,
    ) -> None:
        limiter = AsyncRateLimiter(20.0)
        await limiter.pause(60.0)
        stop_event = asyncio.Event()
        wait_task = asyncio.create_task(limiter.wait(stop_event=stop_event))
        await asyncio.sleep(0.02)
        stop_event.set()
        proceed = await asyncio.wait_for(wait_task, timeout=0.5)
        self.assertFalse(proceed)

    async def test_credit_worker_classifies_forbidden_bad_request_and_retry_after(
        self,
    ) -> None:
        base_job = {
            "id": 15,
            "user_id": 500,
            "record_id": None,
            "expected_status": "",
            "event_key": "manual:1",
            "target": "student",
            "message": "Hello",
            "attempts": 1,
        }
        for error in (
            TelegramForbiddenError(
                method=_send_method(),
                message="Forbidden: bot was blocked by the user",
            ),
            TelegramBadRequest(
                method=_send_method(),
                message="Bad Request: chat not found",
            ),
        ):
            with self.subTest(error=type(error).__name__):
                conn = _TrackingConn(fetchval_handler=lambda *_args: True)
                limiter = AsyncRateLimiter(1000.0)
                bot = SimpleNamespace(send_message=AsyncMock(side_effect=error))
                worker = CreditWorker(
                    SimpleNamespace(pool=_TrackingPool(conn), record=AsyncMock(return_value=None)),
                    bot,
                    Path("."),
                    "https://example.org/app",
                    rate_limiter=limiter,
                )
                await worker.deliver(dict(base_job))
                exec_calls = [
                    (sql, args)
                    for kind, sql, args in conn.queries
                    if kind == "execute"
                ]
                self.assertEqual(len(exec_calls), 1)
                self.assertEqual(exec_calls[0][1][1], "failed")
                self.assertTrue(str(exec_calls[0][1][2]).startswith("terminal:"))

        # TelegramRetryAfter pauses shared limiter and does not burn attempts.
        conn = _TrackingConn(fetchval_handler=lambda *_args: True)
        limiter = AsyncRateLimiter(1000.0)
        limiter.pause = AsyncMock()  # type: ignore[method-assign]
        bot = SimpleNamespace(
            send_message=AsyncMock(
                side_effect=TelegramRetryAfter(
                    method=_send_method(),
                    message="Too Many Requests",
                    retry_after=9,
                )
            )
        )
        worker = CreditWorker(
            SimpleNamespace(pool=_TrackingPool(conn), record=AsyncMock(return_value=None)),
            bot,
            Path("."),
            "https://example.org/app",
            rate_limiter=limiter,
        )
        await worker.deliver(dict(base_job))
        limiter.pause.assert_awaited_once_with(9.0)
        sql, args = [(s, a) for kind, s, a in conn.queries if kind == "execute"][0]
        self.assertIn("state='pending'", sql)
        self.assertIn("GREATEST(attempts-1,0)", sql)
        self.assertEqual(args, (15, "TelegramRetryAfter", 9.0))

    async def test_mentorship_worker_terminal_classification_and_retry_after(self) -> None:
        item = MentorshipNotification(
            notification_id=7,
            request_id=12,
            attempts=1,
            recipient_kind="mentor",
            recipient_chat_id=100,
            mentor_name="Ada",
            user_id=200,
            user_name="Mentee",
            goal="Goal",
            context="Context",
            preferred_format="Call",
        )
        for error in (
            TelegramForbiddenError(
                method=_send_method(),
                message="Forbidden: bot was blocked by the user",
            ),
            TelegramBadRequest(
                method=_send_method(),
                message="Bad Request: chat not found",
            ),
        ):
            with self.subTest(error=type(error).__name__):
                repo = AsyncMock()
                bot = SimpleNamespace(send_message=AsyncMock(side_effect=error))
                limiter = AsyncRateLimiter(1000.0)
                worker = MentorshipNotificationWorker(
                    repo,
                    bot,  # type: ignore[arg-type]
                    max_attempts=5,
                    rate_limiter=limiter,
                )
                await worker._deliver(item)
                repo.mark_notification_failed.assert_awaited_once()
                args = repo.mark_notification_failed.await_args.args
                kwargs = repo.mark_notification_failed.await_args.kwargs
                self.assertEqual(args[0], 7)
                self.assertTrue(str(args[1]).startswith("terminal:"))
                self.assertEqual(kwargs["max_attempts"], 1)

        # TelegramRetryAfter pauses shared limiter and requeues without burning attempts.
        conn = _TrackingConn()
        repo_with_pool = SimpleNamespace(
            pool=_TrackingPool(conn),
            mark_notification_sent=AsyncMock(),
            mark_notification_failed=AsyncMock(),
        )
        limiter = AsyncRateLimiter(1000.0)
        limiter.pause = AsyncMock()  # type: ignore[method-assign]
        bot = SimpleNamespace(
            send_message=AsyncMock(
                side_effect=TelegramRetryAfter(
                    method=_send_method(),
                    message="Too Many Requests",
                    retry_after=12,
                )
            )
        )
        worker = MentorshipNotificationWorker(
            repo_with_pool,  # type: ignore[arg-type]
            bot,  # type: ignore[arg-type]
            max_attempts=5,
            rate_limiter=limiter,
        )
        await worker._deliver(item)
        limiter.pause.assert_awaited_once_with(12.0)
        repo_with_pool.mark_notification_failed.assert_not_awaited()
        sql, args = [(s, a) for kind, s, a in conn.queries if kind == "execute"][0]
        self.assertIn("status = 'pending'", sql)
        self.assertIn("GREATEST(attempts - 1, 0)", sql)
        self.assertEqual(args, (7, "TelegramRetryAfter", 12.0))

    async def test_bot_runtime_injects_single_shared_rate_limiter_across_all_three_workers(
        self,
    ) -> None:
        from bot import main as bot_main

        captured: dict[str, Any] = {}
        orig_bc = bot_main.BroadcastService
        orig_m = bot_main.MentorshipNotificationWorker
        orig_c = bot_main.CreditWorker

        def spy_bc(*args: Any, **kwargs: Any) -> Any:
            inst = orig_bc(*args, **kwargs)
            captured["broadcast"] = inst.rate_limiter
            return inst

        def spy_m(*args: Any, **kwargs: Any) -> Any:
            inst = orig_m(*args, **kwargs)
            captured["mentorship"] = inst.rate_limiter
            inst.start = AsyncMock()  # type: ignore[method-assign]
            inst.stop = AsyncMock()  # type: ignore[method-assign]
            return inst

        def spy_c(*args: Any, **kwargs: Any) -> Any:
            inst = orig_c(*args, **kwargs)
            captured["credit"] = inst.rate_limiter
            inst.start = AsyncMock()  # type: ignore[method-assign]
            inst.stop = AsyncMock()  # type: ignore[method-assign]
            return inst

        fake_storage = SimpleNamespace(
            redis=SimpleNamespace(ping=AsyncMock()),
            close=AsyncMock(),
        )
        class _FakeDispatcher:
            def __init__(self) -> None:
                self.store: dict[str, Any] = {}
                self.update = SimpleNamespace(
                    outer_middleware=lambda *_a, **_kw: None,
                    middleware=lambda *_a, **_kw: None,
                )
                self.errors = SimpleNamespace(register=lambda *_a, **_kw: None)
                self.start_polling = AsyncMock()

            def __setitem__(self, key: str, value: Any) -> None:
                self.store[key] = value

            def include_routers(self, *_args: Any, **_kwargs: Any) -> None:
                return None

        fake_dp = _FakeDispatcher()
        fake_sched = SimpleNamespace(start=AsyncMock(), stop=AsyncMock())

        with (
            patch.object(bot_main, "BroadcastService", side_effect=spy_bc),
            patch.object(bot_main, "MentorshipNotificationWorker", side_effect=spy_m),
            patch.object(bot_main, "CreditWorker", side_effect=spy_c),
            patch.object(bot_main, "PersistentScheduler", return_value=fake_sched),
            patch.object(bot_main.RedisStorage, "from_url", return_value=fake_storage),
            patch.object(bot_main, "Dispatcher", return_value=fake_dp),
            patch.object(bot_main, "Localization", return_value=SimpleNamespace(setup=lambda _dp: None)),
            patch.object(bot_main, "I18n", return_value=SimpleNamespace()),
        ):
            await bot_main._run_bot_runtime(_settings(), SimpleNamespace(), AsyncMock())  # type: ignore[arg-type]

        self.assertIsInstance(captured["broadcast"], AsyncRateLimiter)
        self.assertIs(captured["broadcast"], captured["mentorship"])
        self.assertIs(captured["broadcast"], captured["credit"])


class NonBlockingIoAndBatchingTests(unittest.IsolatedAsyncioTestCase):
    async def test_admin_event_exports_offload_to_threadpool(self) -> None:
        now = dt.datetime(2026, 9, 1, 10, 0, tzinfo=dt.UTC)
        event = EventDetails(
            id=5,
            community_id=1,
            slug="hackathon",
            title="Hackathon",
            summary="Summary",
            description="Description",
            event_type="meetup",
            participation_policy="open",
            status="published",
            base_points=1,
            bonus_points_limit=0,
            team_registration_enabled=False,
            occurrences=[
                OccurrenceView(
                    id=11,
                    starts_at=now,
                    ends_at=now + dt.timedelta(hours=2),
                    place_name="Room 1",
                    place_details="",
                    status="scheduled",
                )
            ],
            attribution=ActivityAttribution(),
        )
        plan = EventPlanView(
            occurrence_id=11,
            starts_at=now,
            user_id=42,
            display_name="Ada",
            planned_at=now,
        )
        event_service = SimpleNamespace(
            repository=SimpleNamespace(
                get_event=AsyncMock(return_value=event),
                list_event_plans=AsyncMock(return_value=[plan]),
            )
        )
        participation_service = SimpleNamespace(
            repository=SimpleNamespace(
                list_event_applications=AsyncMock(return_value=[]),
                list_event_teams=AsyncMock(return_value=[]),
            )
        )
        attendance_service = SimpleNamespace(
            repository=SimpleNamespace(
                list_attendance_for_export=AsyncMock(return_value=[]),
            )
        )
        feedback_repo = SimpleNamespace(list_event=AsyncMock(return_value=[]))
        loop_thread = threading.get_ident()
        observed_threads: list[int] = []

        orig_plans = admin_events.event_plans_export
        orig_report = admin_events.event_report_export

        def wrapped_plans(*args: Any, **kwargs: Any) -> Response:
            observed_threads.append(threading.get_ident())
            return orig_plans(*args, **kwargs)

        def wrapped_report(*args: Any, **kwargs: Any) -> Response:
            observed_threads.append(threading.get_ident())
            return orig_report(*args, **kwargs)

        user = _owner_user()
        with (
            patch.object(admin_events, "event_plans_export", side_effect=wrapped_plans),
            patch.object(admin_events, "event_report_export", side_effect=wrapped_report),
        ):
            r_csv = await admin_events.event_plans_csv(
                5, user, event_service  # type: ignore[arg-type]
            )
            r_xlsx = await admin_events.event_plans_xlsx(
                5, user, event_service  # type: ignore[arg-type]
            )
            r_report = await admin_events.event_report_xlsx(
                5,
                user,
                event_service,  # type: ignore[arg-type]
                participation_service,  # type: ignore[arg-type]
                attendance_service,  # type: ignore[arg-type]
                feedback_repo,  # type: ignore[arg-type]
            )

        self.assertEqual(len(observed_threads), 3)
        for thread_id in observed_threads:
            self.assertNotEqual(thread_id, loop_thread)
        self.assertIn("csv", r_csv.media_type or "")
        self.assertIn("spreadsheetml", r_xlsx.media_type or "")
        self.assertIn("spreadsheetml", r_report.media_type or "")

    async def test_credit_files_writes_outside_transaction_and_cleans_up_on_cancelled_error(
        self,
    ) -> None:
        png = _png_bytes()
        ext, content_type, digest = credit_files.inspect_file(png)
        self.assertEqual((ext, content_type), ("png", "image/png"))
        self.assertEqual(len(digest), 64)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            record = {
                "id": uuid4(),
                "user_id": 700,
                "kind": "achievement",
                "status": "draft",
                "data": {"file_ids": []},
            }
            write_tx_states: list[bool] = []
            write_threads: list[int] = []
            loop_thread = threading.get_ident()
            orig_write = credit_files._write_file_bytes

            def fetchrow_handler(sql: str, args: tuple[Any, ...]) -> Any:
                if "INSERT INTO ac_files" in sql:
                    return {
                        "id": args[0],
                        "name": args[3],
                        "category": args[4],
                        "content_type": args[5],
                        "size_bytes": args[6],
                    }
                return None

            conn = _TrackingConn(
                fetchrow_handler=fetchrow_handler,
                fetchval_handler=lambda *_args: 0,
            )

            def spy_write(path: Path, data: bytes) -> None:
                write_tx_states.append(conn.in_transaction)
                write_threads.append(threading.get_ident())
                orig_write(path, data)

            service = SimpleNamespace(
                pool=_TrackingPool(conn),
                record=AsyncMock(return_value=record),
                audit=AsyncMock(),
            )
            user = SimpleNamespace(id=700)

            with patch.object(credit_files, "_write_file_bytes", side_effect=spy_write):
                created = await credit_files.upload(
                    service, user, record["id"], png, "diploma.png", "diploma", root
                )

            self.assertEqual(write_tx_states, [False])
            self.assertEqual(len(write_threads), 1)
            self.assertNotEqual(write_threads[0], loop_thread)
            stored_file = root / "files" / f"{created['id']}.png"
            self.assertTrue(stored_file.is_file())

            # CancelledError (BaseException) during DB insert must remove orphan file.
            def cancel_on_insert(sql: str, _args: tuple[Any, ...]) -> Any:
                if "INSERT INTO ac_files" in sql:
                    raise asyncio.CancelledError()
                return None

            conn_cancel = _TrackingConn(
                fetchrow_handler=cancel_on_insert,
                fetchval_handler=lambda *_args: 0,
            )
            cancel_service = SimpleNamespace(
                pool=_TrackingPool(conn_cancel),
                record=AsyncMock(return_value=record),
                audit=AsyncMock(),
            )
            before_files = set((root / "files").iterdir())
            with self.assertRaises(asyncio.CancelledError):
                await credit_files.upload(
                    cancel_service,
                    user,
                    record["id"],
                    png,
                    "diploma2.png",
                    "diploma",
                    root,
                )
            after_files = set((root / "files").iterdir())
            self.assertEqual(after_files, before_files)

            # Concurrent dedup race under FOR UPDATE returns existing and cleans up orphan.
            existing_row = {
                "id": created["id"],
                "name": "diploma.png",
                "category": "diploma",
                "content_type": "image/png",
                "size_bytes": len(png),
                "extension": "png",
            }
            dedup_checks = 0

            def race_fetchrow(sql: str, _args: tuple[Any, ...]) -> Any:
                nonlocal dedup_checks
                if "FROM ac_files" in sql:
                    dedup_checks += 1
                    return None if dedup_checks == 1 else existing_row
                return None

            conn_race = _TrackingConn(fetchrow_handler=race_fetchrow)
            race_service = SimpleNamespace(
                pool=_TrackingPool(conn_race),
                record=AsyncMock(return_value=record),
                audit=AsyncMock(),
            )
            deduped = await credit_files.upload(
                race_service, user, record["id"], png, "diploma.png", "diploma", root
            )
            self.assertEqual(deduped["id"], created["id"])
            self.assertEqual(set((root / "files").iterdir()), before_files)

    async def test_refresh_occurrence_reminders_batches_queries_for_many_participants(
        self,
    ) -> None:
        now = dt.datetime(2026, 9, 1, 10, 0, tzinfo=dt.UTC)
        occurrence = NotificationOccurrence(
            id=55,
            event_id=7,
            series_id=3,
            title="Big Workshop",
            starts_at=now + dt.timedelta(days=2),
            place_name="Hall A",
            status="moved",
            updated_at=now,
        )
        recipients = list(range(1, 51))

        def fetch_handler(sql: str, args: tuple[Any, ...]) -> list[dict[str, Any]]:
            if "UPDATE broadcasts" in sql and "RETURNING id" in sql:
                return [{"id": bid} for bid in args[0]]
            if "FROM unnest($1::bigint[])" in sql:
                return [{"user_id": uid} for uid in args[0]]
            if "INSERT INTO broadcasts" in sql and "RETURNING id" in sql:
                return [{"id": bid} for bid in args[0]]
            return []

        conn = _TrackingConn(fetch_handler=fetch_handler)
        broadcast_repo = BroadcastRepositoryPostgres(_TrackingPool(conn))  # type: ignore[arg-type]
        audit = SimpleNamespace(record=AsyncMock())
        queue = PostgresNotificationQueue(broadcast_repo, audit)  # type: ignore[arg-type]
        notif_repo = SimpleNamespace(
            get_occurrence=AsyncMock(return_value=occurrence),
            get_occurrence_recipients=AsyncMock(return_value=recipients),
        )
        service = CommunityNotificationService(
            notif_repo,  # type: ignore[arg-type]
            queue,
            "https://example.org/app",
        )

        await service.reschedule_occurrence_reminders(55, actor_id=99, now=now)

        # 50 participants x 2 offsets = 100 reminders replaced in 1 transaction & 6 queries total!
        self.assertEqual(conn.tx_count, 1)
        self.assertEqual(len(conn.queries), 6)
        audit.record.assert_awaited_once()

    async def test_notification_repository_fetches_occurrences_in_batch(self) -> None:
        now = dt.datetime(2026, 9, 1, 10, 0, tzinfo=dt.UTC)
        conn = _TrackingConn(
            fetch_handler=lambda sql, args: [
                {
                    "id": occ_id,
                    "event_id": 7,
                    "series_id": 3,
                    "title": f"Occ {occ_id}",
                    "starts_at": now + dt.timedelta(days=2),
                    "place_name": "Hall",
                    "status": "scheduled",
                    "change_note": None,
                    "updated_at": now,
                }
                for occ_id in args[0]
            ]
        )
        repo = PostgresNotificationRepository(_TrackingPool(conn))  # type: ignore[arg-type]
        result = await repo.get_occurrences_by_ids([10, 11, 10])
        self.assertEqual(sorted(result.keys()), [10, 11])
        self.assertEqual(len(conn.queries), 1)
        self.assertIn("occurrence.id = ANY($1::bigint[])", conn.queries[0][1])


class RedisDegradationAndWebLifespanTests(unittest.IsolatedAsyncioTestCase):
    def test_health_ready_returns_degraded_200_on_redis_outage_and_503_on_postgres_outage(
        self,
    ) -> None:
        pool = SimpleNamespace(
            fetchval=AsyncMock(return_value=1),
            close=AsyncMock(),
        )
        redis_client = SimpleNamespace(
            ping=AsyncMock(side_effect=RedisConnectionError("redis down")),
            aclose=AsyncMock(),
        )
        with patch("web.app.redis.from_url", return_value=redis_client):
            app = create_app(settings=_settings(), pool=pool)
            with TestClient(app) as client:
                res = client.get("/health/ready")
                self.assertEqual(res.status_code, 200)
                self.assertEqual(
                    res.json(),
                    {"status": "degraded", "warnings": ["redis_unavailable"]},
                )

                pool.fetchval.side_effect = RuntimeError("pg down")
                res_pg = client.get("/health/ready")
                self.assertEqual(res_pg.status_code, 503)
                self.assertEqual(res_pg.json(), {"status": "not_ready"})

    def test_deadlock_detected_error_returns_retryable_503(self) -> None:
        pool = SimpleNamespace(fetchval=AsyncMock(return_value=1), close=AsyncMock())
        redis_client = SimpleNamespace(ping=AsyncMock(), aclose=AsyncMock())
        with patch("web.app.redis.from_url", return_value=redis_client):
            app = create_app(settings=_settings(), pool=pool)

            @app.get("/_test/deadlock")
            async def trigger_deadlock() -> None:
                raise asyncpg.DeadlockDetectedError("deadlock detected")

            with TestClient(app) as client:
                res = client.get("/_test/deadlock")
                self.assertEqual(res.status_code, 503)
                self.assertEqual(res.headers.get("retry-after"), "2")

    async def test_lifespan_closes_pg_pool_on_readiness_pool_startup_failure_and_isolates_shutdown_errors(
        self,
    ) -> None:
        # 1) Startup failure when creating readiness_pool must still close pg_pool.
        pg_pool = SimpleNamespace(close=AsyncMock())
        create_pool_mock = AsyncMock(
            side_effect=[pg_pool, RuntimeError("readiness pool failed")]
        )
        with patch("web.app.asyncpg.create_pool", new=create_pool_mock):
            app = create_app(settings=_settings())
            with self.assertRaisesRegex(RuntimeError, "readiness pool failed"):
                async with app.router.lifespan_context(app):
                    pass
        pg_pool.close.assert_awaited_once()

        # 2) Shutdown error on first redis client must not skip closing remaining resources.
        pg_pool2 = SimpleNamespace(close=AsyncMock())
        readiness_pool2 = SimpleNamespace(close=AsyncMock())
        r1 = SimpleNamespace(aclose=AsyncMock(side_effect=RuntimeError("r1 fail")))
        r2 = SimpleNamespace(aclose=AsyncMock())
        r3 = SimpleNamespace(aclose=AsyncMock())
        with (
            patch(
                "web.app.asyncpg.create_pool",
                new=AsyncMock(side_effect=[pg_pool2, readiness_pool2]),
            ),
            patch("web.app.redis.from_url", side_effect=[r1, r2, r3]),
        ):
            app2 = create_app(settings=_settings())
            async with app2.router.lifespan_context(app2):
                self.assertIs(app2.state.export_redis, r3)

        r1.aclose.assert_awaited_once()
        r2.aclose.assert_awaited_once()
        r3.aclose.assert_awaited_once()
        readiness_pool2.close.assert_awaited_once()
        pg_pool2.close.assert_awaited_once()

    async def test_exports_return_503_on_redis_error_instead_of_500(self) -> None:
        broken_redis = SimpleNamespace(
            set=AsyncMock(side_effect=RedisConnectionError("down")),
            get=AsyncMock(side_effect=RedisConnectionError("down")),
        )
        request = SimpleNamespace(
            app=SimpleNamespace(state=SimpleNamespace(redis=broken_redis, export_redis=broken_redis))
        )
        user = _owner_user()
        valid_token = "A" * 43

        # 1) attendance_exports prepare + download
        attendance_service = SimpleNamespace(
            repository=SimpleNamespace(
                list_attendance_for_export=AsyncMock(return_value=[])
            )
        )
        event_service = SimpleNamespace(
            repository=SimpleNamespace(
                get_event=AsyncMock(
                    return_value=EventDetails(
                        id=1,
                        community_id=1,
                        slug="e",
                        title="E",
                        summary="",
                        description="",
                        event_type="meetup",
                        participation_policy="open",
                        status="published",
                        base_points=1,
                        bonus_points_limit=0,
                        team_registration_enabled=False,
                        occurrences=[],
                        attribution=ActivityAttribution(),
                    )
                )
            )
        )
        with self.assertRaises(HTTPException) as ctx:
            await attendance_exports.prepare_attendance_export(
                attendance_exports.AttendanceExportRequest(
                    scope="event", resource_id=1, file_format="csv"
                ),
                request,  # type: ignore[arg-type]
                Response(),
                user,
                attendance_service,  # type: ignore[arg-type]
                event_service,  # type: ignore[arg-type]
                AsyncMock(),  # type: ignore[arg-type]
                _settings(),
            )
        self.assertEqual(ctx.exception.status_code, 503)

        with self.assertRaises(HTTPException) as ctx:
            await attendance_exports.download_attendance_export(
                valid_token,
                request,  # type: ignore[arg-type]
                AsyncMock(),  # type: ignore[arg-type]
                attendance_service,  # type: ignore[arg-type]
                event_service,  # type: ignore[arg-type]
                AsyncMock(),  # type: ignore[arg-type]
            )
        self.assertEqual(ctx.exception.status_code, 503)

        # 2) mentorship_exports prepare + download
        showcase_service = SimpleNamespace(
            repository=SimpleNamespace(
                export_requests=AsyncMock(return_value=[]),
                list_requests=AsyncMock(return_value=[]),
            )
        )
        with self.assertRaises(HTTPException) as ctx:
            await mentorship_exports.prepare_mentorship_export(
                mentorship_exports.MentorshipExportRequest(kind="requests"),
                request,  # type: ignore[arg-type]
                Response(),
                user,
                showcase_service,  # type: ignore[arg-type]
                _settings(),
            )
        self.assertEqual(ctx.exception.status_code, 503)

        with self.assertRaises(HTTPException) as ctx:
            await mentorship_exports.download_mentorship_export(
                valid_token,
                request,  # type: ignore[arg-type]
                AsyncMock(),  # type: ignore[arg-type]
            )
        self.assertEqual(ctx.exception.status_code, 503)

        # 3) admin_showcase prepare_mentorship_export
        with self.assertRaises(HTTPException) as ctx:
            await admin_showcase.prepare_mentorship_export(
                ShowcaseExportRequest(kind="requests"),
                request,  # type: ignore[arg-type]
                Response(),
                user,
                showcase_service,  # type: ignore[arg-type]
                _settings(),
            )
        self.assertEqual(ctx.exception.status_code, 503)

    async def test_photo_checkin_fails_open_with_warning_on_redis_error(self) -> None:
        attendance_result = SimpleNamespace(attendance_id=1)
        attendance = SimpleNamespace(
            self_check_in=AsyncMock(return_value=attendance_result)
        )
        redis_client = SimpleNamespace(
            set=AsyncMock(side_effect=RedisConnectionError("redis down"))
        )
        service = PhotoCheckinService(attendance, redis_client)  # type: ignore[arg-type]

        async def download(_path: str, *, destination: Any, timeout: int) -> None:
            destination.write(b"fake")

        bot = SimpleNamespace(
            get_file=AsyncMock(
                return_value=SimpleNamespace(file_path="photos/1.jpg", file_size=None)
            ),
            download_file=AsyncMock(side_effect=download),
        )
        media = SimpleNamespace(file_id="f1", file_size=100)
        with (
            patch(
                "services.photo_checkin.decode_photo_isolated",
                new=AsyncMock(return_value=["itam-checkin:abc.def"]),
            ),
            self.assertLogs("services.photo_checkin", level=logging.WARNING) as logs,
        ):
            out = await service.check_in(
                bot,  # type: ignore[arg-type]
                media,  # type: ignore[arg-type]
                user_id=42,
            )

        self.assertIs(out, attendance_result)
        attendance.self_check_in.assert_awaited_once_with("abc.def", user_id=42)
        self.assertEqual(service._active, 0)
        self.assertTrue(
            any("outcome=degraded" in line for line in logs.output)
        )


if __name__ == "__main__":
    unittest.main()
