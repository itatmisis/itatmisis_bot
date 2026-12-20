from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator
import datetime as dt
import importlib.util
from pathlib import Path
import tempfile
import time
from types import SimpleNamespace
from typing import Any
import unittest
from unittest.mock import AsyncMock, patch

from aiogram import Bot, Dispatcher
from aiogram.client.session.base import BaseSession
from aiogram.methods import EditMessageText, SendMessage, TelegramMethod
from aiogram.utils.i18n import I18n

from academic_credit.worker import CreditWorker
from bot.handlers import broadcast, common, profile
from bot.handlers.broadcast_state import BroadcastStates
from bot.handlers.profile_states import ProfileAdminForm, ProfileForm
from bot.keyboards.broadcast import BroadcastCallback
from bot.keyboards.menu import MainMenuCallback
from bot.keyboards.profile import ProfileAdminMenuCallback, ProfileMenuCallback
from bot.middlewares.locale import Localization
from bot.settings import Settings
from repositories.broadcasts.models import ClaimedDelivery
from repositories.jobs.models import ScheduledJob
from repositories.jobs.postgres import ScheduledJobRepositoryPostgres
from repositories.users.models import AdminRights, TelegramUser
from services.broadcasts import BroadcastAlreadyRunningError, BroadcastService
from services.scheduler import BROADCAST_JOB, COWORKING_STATUS_JOB, PersistentScheduler
from utils.worker_heartbeat import WorkerHeartbeat, healthy as workers_healthy


ROOT = Path(__file__).resolve().parents[1]
TRANSLATIONS = ROOT / "translations"
VALID_CMS_TOKEN = "0nyMZb0kI7JUKvwwzQp7309MWtCgd2oNWXFNIyf6Ee4"


class _RecordingSession(BaseSession):
    def __init__(self) -> None:
        super().__init__()
        self.methods: list[TelegramMethod[Any]] = []

    async def close(self) -> None:
        return None

    async def make_request(
        self,
        bot: Bot,
        method: TelegramMethod[Any],
        timeout: int | None = None,
    ) -> Any:
        self.methods.append(method)
        return True

    async def stream_content(
        self,
        url: str,
        headers: dict[str, Any] | None = None,
        timeout: int = 30,
        chunk_size: int = 65536,
        raise_for_status: bool = True,
    ) -> AsyncGenerator[bytes, None]:
        if False:
            yield b""


def _tg_user(user_id: int = 1001, *rights: str) -> TelegramUser:
    return TelegramUser(
        tg_id=user_id,
        first_name="Ada",
        last_name="Lovelace",
        username="ada",
        is_premium=False,
        language_code="ru",
        is_admin=bool(rights),
        admin_rights=AdminRights(
            right_model={index: right for index, right in enumerate(rights, 1)}
        ),
    )


def _message_update(update_id: int, user_id: int, text: str) -> dict[str, Any]:
    return {
        "update_id": update_id,
        "message": {
            "message_id": update_id,
            "date": int(time.time()),
            "text": text,
            "chat": {"id": user_id, "type": "private"},
            "from": {
                "id": user_id,
                "is_bot": False,
                "first_name": "Ada",
                "language_code": "ru",
            },
        },
    }


def _callback_update(update_id: int, user_id: int, data: str) -> dict[str, Any]:
    return {
        "update_id": update_id,
        "callback_query": {
            "id": f"cb-{update_id}",
            "from": {
                "id": user_id,
                "is_bot": False,
                "first_name": "Ada",
                "language_code": "ru",
            },
            "chat_instance": "pr4-test",
            "data": data,
            "message": {
                "message_id": update_id,
                "date": int(time.time()),
                "text": "prompt",
                "chat": {"id": user_id, "type": "private"},
                "from": {"id": 42, "is_bot": True, "first_name": "ITAM.Bot"},
            },
        },
    }


def _settings_stub() -> SimpleNamespace:
    return SimpleNamespace(
        mini_app_enabled=False,
        mini_app_url="https://itatmisis.ru/community/app/",
        bot_name="itam_bot",
    )


def _dispatcher(*routers: Any) -> Dispatcher:
    dp = Dispatcher()
    Localization(
        I18n(path=str(TRANSLATIONS), default_locale="ru", domain="messages")
    ).setup(dp)
    for router in routers:
        router._parent_router = None
    dp.include_routers(*routers)
    return dp


def _detach_routers(*routers: Any) -> None:
    for router in routers:
        router._parent_router = None


class CmsLoginTwoStepTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.session = _RecordingSession()
        self.bot = Bot("42:TEST_TOKEN", session=self.session)

    async def asyncTearDown(self) -> None:
        await self.bot.session.close()

    async def test_start_cms_deep_link_prompts_without_auto_approving(self) -> None:
        dp = _dispatcher(common.router)
        user = _tg_user(1001)
        cms_repo = SimpleNamespace(approve_challenge=AsyncMock(return_value=True))
        deps = dict(
            tg_user=user,
            settings=_settings_stub(),
            profile_service=AsyncMock(),
            community_profile_repository=SimpleNamespace(
                visibility_decided=AsyncMock(return_value=True)
            ),
            event_registration_service=AsyncMock(),
            cms_login_repository=cms_repo,
            onboarding_repository=SimpleNamespace(
                active_slug_for_user=AsyncMock(return_value=None)
            ),
        )
        try:
            await dp.feed_raw_update(
                self.bot,
                _message_update(1, user.tg_id, f"/start cms_{VALID_CMS_TOKEN}"),
                **deps,
            )
            cms_repo.approve_challenge.assert_not_awaited()
            send_calls = [m for m in self.session.methods if isinstance(m, SendMessage)]
            self.assertEqual(len(send_calls), 1)
            markup = send_calls[0].reply_markup
            assert markup is not None
            callbacks = [
                btn.callback_data
                for row in markup.inline_keyboard  # type: ignore[union-attr]
                for btn in row
            ]
            self.assertIn(f"cmslogin:{VALID_CMS_TOKEN}", callbacks)
            self.assertIn("cmslogin:cancel", callbacks)

            await dp.feed_raw_update(
                self.bot,
                _callback_update(2, user.tg_id, f"cmslogin:{VALID_CMS_TOKEN}"),
                **deps,
            )
            cms_repo.approve_challenge.assert_awaited_once_with(
                token=VALID_CMS_TOKEN,
                user_id=user.tg_id,
            )
        finally:
            await dp.storage.close()
            _detach_routers(common.router)

    async def test_cms_login_cancel_callback_does_not_approve(self) -> None:
        dp = _dispatcher(common.router)
        user = _tg_user(1002)
        cms_repo = SimpleNamespace(approve_challenge=AsyncMock(return_value=True))
        try:
            await dp.feed_raw_update(
                self.bot,
                _callback_update(3, user.tg_id, "cmslogin:cancel"),
                tg_user=user,
                cms_login_repository=cms_repo,
            )
            cms_repo.approve_challenge.assert_not_awaited()
            edit_calls = [
                m for m in self.session.methods if isinstance(m, EditMessageText)
            ]
            self.assertEqual(len(edit_calls), 1)
            self.assertIn("отмен", edit_calls[0].text.lower())
        finally:
            await dp.storage.close()
            _detach_routers(common.router)


class BotFsmEscapeAndProfanityTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.session = _RecordingSession()
        self.bot = Bot("42:TEST_TOKEN", session=self.session)

    async def asyncTearDown(self) -> None:
        await self.bot.session.close()

    async def test_start_cancel_and_main_menu_clear_stuck_fsm_state(self) -> None:
        dp = _dispatcher(common.router, profile.router, broadcast.router)
        user = _tg_user(2001, "itam_broadcast")
        deps = dict(
            tg_user=user,
            settings=_settings_stub(),
            profile_service=AsyncMock(),
            community_profile_repository=SimpleNamespace(
                visibility_decided=AsyncMock(return_value=True)
            ),
            event_registration_service=AsyncMock(),
            cms_login_repository=AsyncMock(),
            onboarding_repository=SimpleNamespace(
                active_slug_for_user=AsyncMock(return_value=None)
            ),
        )
        context = dp.fsm.get_context(bot=self.bot, chat_id=user.tg_id, user_id=user.tg_id)
        try:
            await context.set_state(ProfileForm.editing)
            await dp.feed_raw_update(
                self.bot, _message_update(10, user.tg_id, "/start"), **deps
            )
            self.assertIsNone(await context.get_state())

            await context.set_state(BroadcastStates.get_text)
            await dp.feed_raw_update(
                self.bot, _message_update(11, user.tg_id, "/cancel"), **deps
            )
            self.assertIsNone(await context.get_state())

            await context.set_state(ProfileForm.editing)
            await dp.feed_raw_update(
                self.bot, _message_update(12, user.tg_id, "🏠 Главное меню"), **deps
            )
            self.assertIsNone(await context.get_state())

            await context.set_state(ProfileForm.editing)
            await dp.feed_raw_update(
                self.bot,
                _callback_update(
                    13,
                    user.tg_id,
                    MainMenuCallback(next_menu_prefix="menu").pack(),
                ),
                **deps,
            )
            self.assertIsNone(await context.get_state())
        finally:
            await dp.storage.close()
            _detach_routers(common.router, profile.router, broadcast.router)

    async def test_broadcast_rejects_slash_command_text_and_exposes_cancel(self) -> None:
        dp = _dispatcher(broadcast.router)
        user = _tg_user(2002, "itam_broadcast")
        broadcast_service = AsyncMock()
        context = dp.fsm.get_context(bot=self.bot, chat_id=user.tg_id, user_id=user.tg_id)
        try:
            await dp.feed_raw_update(
                self.bot,
                _callback_update(
                    20,
                    user.tg_id,
                    BroadcastCallback(action="send", auditory="all").pack(),
                ),
                tg_user=user,
                broadcast_service=broadcast_service,
            )
            edit_calls = [
                m for m in self.session.methods if isinstance(m, EditMessageText)
            ]
            self.assertTrue(edit_calls)
            self.assertIsNotNone(edit_calls[-1].reply_markup)

            await dp.feed_raw_update(
                self.bot,
                _message_update(21, user.tg_id, "/cancel"),
                tg_user=user,
                broadcast_service=broadcast_service,
            )
            self.assertEqual(await context.get_state(), BroadcastStates.get_text.state)
            broadcast_service.enqueue.assert_not_awaited()
        finally:
            await dp.storage.close()
            _detach_routers(broadcast.router)

    async def test_profile_admin_export_has_cancel_button_and_clears_state(self) -> None:
        dp = _dispatcher(profile.router)
        user = _tg_user(2003, "profiles")
        context = dp.fsm.get_context(bot=self.bot, chat_id=user.tg_id, user_id=user.tg_id)
        try:
            await dp.feed_raw_update(
                self.bot,
                _callback_update(
                    30,
                    user.tg_id,
                    ProfileAdminMenuCallback(action="export").pack(),
                ),
                tg_user=user,
            )
            self.assertEqual(await context.get_state(), ProfileAdminForm.timestamp.state)
            edit_calls = [
                m for m in self.session.methods if isinstance(m, EditMessageText)
            ]
            self.assertIsNotNone(edit_calls[-1].reply_markup)

            await dp.feed_raw_update(
                self.bot,
                _callback_update(
                    31,
                    user.tg_id,
                    ProfileMenuCallback(action="admin_menu").pack(),
                ),
                tg_user=user,
            )
            self.assertIsNone(await context.get_state())
        finally:
            await dp.storage.close()
            _detach_routers(profile.router)

    async def test_profile_user_blocks_profanity_in_group_skills_and_company(self) -> None:
        dp = _dispatcher(profile.router)
        user = _tg_user(2004)
        context = dp.fsm.get_context(bot=self.bot, chat_id=user.tg_id, user_id=user.tg_id)
        try:
            for idx, (state, bad_text) in enumerate(
                (
                    (ProfileForm.educational_group, "БИВТ-24-пиздец"),
                    (ProfileForm.skills, "Python, блять"),
                    (ProfileForm.company, "ООО Хуйня"),
                ),
                start=40,
            ):
                await context.set_state(state)
                before = len(self.session.methods)
                await dp.feed_raw_update(
                    self.bot,
                    _message_update(idx, user.tg_id, bad_text),
                    tg_user=user,
                )
                self.assertEqual(await context.get_state(), state.state)
                replies = [
                    m
                    for m in self.session.methods[before:]
                    if isinstance(m, SendMessage)
                ]
                self.assertTrue(
                    any("недопустимую лексику" in reply.text for reply in replies),
                    (state, [reply.text for reply in replies]),
                )
        finally:
            await dp.storage.close()
            _detach_routers(profile.router)


class DistributedLeaseAndBroadcastSafetyTests(unittest.IsolatedAsyncioTestCase):
    def test_settings_default_stale_after_seconds_is_300(self) -> None:
        settings = Settings(
            _env_file=None,
            bot_token="token",
            bot_name="bot",
            postgres_host="localhost",
            postgres_db="itam",
            redis_host="localhost",
            secret="secret",
        )
        self.assertEqual(settings.scheduler_stale_after_seconds, 300.0)

    async def test_touch_lease_updates_running_job_locked_at(self) -> None:
        pool = SimpleNamespace(execute=AsyncMock(return_value="UPDATE 1"))
        repo = ScheduledJobRepositoryPostgres(pool)  # type: ignore[arg-type]
        touched = await repo.touch_lease("job-42")
        self.assertTrue(touched)
        sql, job_id = pool.execute.await_args.args
        self.assertIn("locked_at = CURRENT_TIMESTAMP", sql)
        self.assertIn("status = 'running'", sql)
        self.assertEqual(job_id, "job-42")

    async def test_scheduler_heartbeats_lease_and_blocks_duplicate_complete(self) -> None:
        jobs = AsyncMock()
        jobs.touch_lease = AsyncMock(return_value=True)
        scheduler = PersistentScheduler(
            jobs,
            AsyncMock(),
            AsyncMock(),
            AsyncMock(),
            lease_heartbeat_interval=0.02,
            stale_after_seconds=300.0,
        )
        job = ScheduledJob(
            id="bc-long",
            kind=COWORKING_STATUS_JOB,
            run_at=dt.datetime.now(dt.UTC),
            payload={"user_id": 1, "status": "open", "duration": None},
            attempts=1,
        )
        started = asyncio.Event()
        release = asyncio.Event()

        async def slow_execute(_job: ScheduledJob) -> None:
            started.set()
            await release.wait()

        with patch.object(scheduler, "_execute", side_effect=slow_execute):
            live_task = asyncio.create_task(scheduler._execute_safely(job))
            await asyncio.wait_for(started.wait(), timeout=1.0)
            await asyncio.sleep(0.07)
            # Duplicate claim of the same active job must NOT call complete().
            await scheduler._execute_safely(job)
            jobs.complete.assert_not_awaited()
            self.assertGreaterEqual(jobs.touch_lease.await_count, 1)
            release.set()
            await live_task

        jobs.complete.assert_awaited_once_with("bc-long")
        self.assertNotIn("bc-long", scheduler._active_job_ids)

    async def test_already_running_broadcast_does_not_delete_live_job(self) -> None:
        jobs = AsyncMock()
        broadcasts = SimpleNamespace(
            execute=AsyncMock(side_effect=BroadcastAlreadyRunningError("running")),
            fail=AsyncMock(),
        )
        scheduler = PersistentScheduler(
            jobs,
            AsyncMock(),
            AsyncMock(),
            AsyncMock(),
            broadcasts=broadcasts,  # type: ignore[arg-type]
        )
        job = ScheduledJob(
            id="bc-live",
            kind=BROADCAST_JOB,
            run_at=dt.datetime.now(dt.UTC),
            payload={"broadcast_id": "bc-live"},
            attempts=1,
        )
        await scheduler._execute_safely(job)
        jobs.complete.assert_not_awaited()
        jobs.retry_or_fail.assert_not_awaited()
        broadcasts.fail.assert_not_awaited()

    async def test_broadcast_gather_reraises_cancelled_and_marks_failed_items(self) -> None:
        repo = SimpleNamespace(
            get=AsyncMock(
                return_value=SimpleNamespace(
                    id="bc-2",
                    status="running",
                    audience="explicit",
                    message="Hi",
                    disable_notification=False,
                    created_by=1,
                    alumni_relevant=False,
                )
            ),
            start=AsyncMock(return_value=True),
            claim_deliveries=AsyncMock(
                side_effect=[
                    [ClaimedDelivery(broadcast_id="bc-2", user_id=77, attempts=1)],
                    [],
                ]
            ),
            mark_failed=AsyncMock(),
            finish=AsyncMock(return_value=(0, 1)),
            recipient_unavailable_count=AsyncMock(return_value=0),
        )
        service = BroadcastService(
            repository=repo,  # type: ignore[arg-type]
            users=AsyncMock(),
            audit=SimpleNamespace(record=AsyncMock()),  # type: ignore[arg-type]
            bot=AsyncMock(),
        )
        service._deliver = AsyncMock(side_effect=RuntimeError("db write failed"))  # type: ignore[method-assign]
        await service._execute("bc-2")
        repo.mark_failed.assert_awaited_once_with(
            "bc-2", 77, "unexpected:RuntimeError"
        )

        # Verify CancelledError from a batch task is re-raised instead of swallowed.
        repo.claim_deliveries = AsyncMock(
            return_value=[ClaimedDelivery(broadcast_id="bc-2", user_id=78, attempts=1)]
        )
        service._deliver = AsyncMock(side_effect=asyncio.CancelledError())  # type: ignore[method-assign]
        with self.assertRaises(asyncio.CancelledError):
            await service._execute("bc-2")


class CreditWorkerConsentAndHeartbeatTests(unittest.IsolatedAsyncioTestCase):
    async def test_credit_worker_skips_send_without_active_consent(self) -> None:
        pool = SimpleNamespace(
            fetchval=AsyncMock(return_value=False),
            execute=AsyncMock(),
        )
        service = SimpleNamespace(pool=pool, record=AsyncMock(return_value=None))
        bot = SimpleNamespace(send_message=AsyncMock())
        worker = CreditWorker(service, bot, Path("."), "https://itatmisis.ru/community/app")
        await worker.deliver(
            {
                "id": 9,
                "user_id": 500,
                "record_id": None,
                "expected_status": "",
                "event_key": "manual:1",
                "target": "student",
                "message": "Hello",
                "attempts": 1,
            }
        )
        bot.send_message.assert_not_awaited()
        pool.execute.assert_awaited_once()
        self.assertIn("state='cancelled'", pool.execute.await_args.args[0])

    def test_worker_heartbeat_requires_credit_worker(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            with patch.dict("os.environ", {"WORKER_HEARTBEAT_DIR": str(directory)}):
                for name in ("polling", "scheduler", "mentorship"):
                    WorkerHeartbeat(name).beat()
                self.assertFalse(workers_healthy(directory))
                WorkerHeartbeat("credit").beat()
                self.assertTrue(workers_healthy(directory))

    def test_register_kuma_health_includes_tls_certificate(self) -> None:
        spec = importlib.util.spec_from_file_location(
            "register_kuma_health_test", ROOT / "deploy" / "register-kuma-health.py"
        )
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        self.assertIn("tls_certificate", module.TARGET_CHECKS)


if __name__ == "__main__":
    unittest.main()
