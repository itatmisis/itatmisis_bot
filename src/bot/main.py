import asyncio
import logging
import time
from collections.abc import Awaitable
from typing import Any

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.types import MenuButtonWebApp, WebAppInfo
from aiogram.enums import ParseMode
from aiogram.fsm.storage.redis import RedisStorage

from aiogram.utils.i18n import I18n


import asyncpg


from .middlewares import (
    UserMiddleware,
    ClubMiddleware,
    Localization,
    SettingsMiddleware,
    BotMiddleware,
    ServicesMiddleware,
    ProfileVisibilityGateMiddleware,
    BotAnalyticsMiddleware,
    BotObservabilityMiddleware,
    PersonalDataConsentGateMiddleware,
    mark_update_error_handled,
)


from .handlers import (
    common,
    coworking,
    profile,
    club,
    itam,
    broadcast,
    mentorship,
    photo_checkin,
    short_links,
)

from repositories.coworking import CoworkingRepositoryPostgres
from repositories.club import ClubRepositoryPostgres
from repositories.users import UserRepositoryPostgres
from repositories.jobs import ScheduledJobRepositoryPostgres
from repositories.audit import AdminAuditRepositoryPostgres
from repositories.broadcasts import BroadcastRepositoryPostgres
from repositories.community import (
    PostgresEventRepository,
    PostgresNotificationRepository,
    PostgresParticipationRepository,
    PostgresProfileRepository,
    PostgresShowcaseRepository,
    PostgresTrackingRepository,
    PostgresPersonalDataConsentRepository,
    PostgresCmsAuthRepository,
    PostgresOnboardingRepository,
    PostgresAttendanceRepository,
)
from community.attendance import (
    AttendanceService,
    QrChallengeSigner,
    AttendanceDisplayLinkSigner,
)
from community.event_registration import EventRegistrationService
from community.events import EventService
from community.notifications import (
    CommunityNotificationService,
    PostgresNotificationQueue,
)
from community.participation import ParticipationService
from bot.handlers import registration_confirmation
from repositories.community.registration_confirmations import PostgresRegistrationConfirmations
from controllers.coworking import CoworkingController
from services.audit import AdminAuditService
from services.broadcasts import AsyncRateLimiter, BroadcastService
from services.coworking import CoworkingService
from services.profile import ProfileService
from services.photo_checkin import PhotoCheckinService
from services.short_links import ShlinkClient
from repositories.community.auth import PostgresAuthRepository
from repositories.short_links import PostgresShortLinkChatRepository
from services.scheduler import PersistentScheduler
from services.mentorship import MentorshipNotificationWorker
from academic_credit.service import CreditService
from academic_credit.worker import CreditWorker
from academic_credit.bot import router as credit_router
from pathlib import Path
from .settings import Settings
from .telegram_session import telegram_session
from utils.observability import error_fields, safe_label


log = logging.getLogger(__name__)


async def _shutdown_step(name: str, operation: Awaitable[Any]) -> bool:
    started_at = time.monotonic()
    try:
        await operation
    except Exception as error:
        error_type, location = error_fields(error)
        log.error(
            "event=bot_shutdown stage=%s outcome=failure duration_ms=%s "
            "error_type=%s error_location=%s",
            safe_label(name),
            max(0, round((time.monotonic() - started_at) * 1000)),
            error_type,
            location,
        )
        return False
    log.info(
        "event=bot_shutdown stage=%s outcome=success duration_ms=%s",
        safe_label(name),
        max(0, round((time.monotonic() - started_at) * 1000)),
    )
    return True


def _log_dependency_failure(
    dependency: str,
    stage: str,
    started_at: float,
    error: BaseException,
) -> None:
    error_type, location = error_fields(error)
    log.error(
        "event=bot_dependency stage=%s outcome=failure dependency=%s "
        "duration_ms=%s error_type=%s error_location=%s",
        safe_label(stage),
        safe_label(dependency),
        max(0, round((time.monotonic() - started_at) * 1000)),
        error_type,
        location,
    )


async def _run_bot_runtime(settings: Settings, pg_pool: Any, bot: Bot) -> None:
    """Configure and run handlers/workers while keeping dependency cleanup bounded."""
    storage: RedisStorage | None = None
    scheduler: PersistentScheduler | None = None
    mentorship_worker: MentorshipNotificationWorker | None = None
    credit_worker: CreditWorker | None = None
    short_link_client: ShlinkClient | None = None
    runtime_stage = "configure"
    try:
        user_repo = UserRepositoryPostgres(pg_pool)
        coworking_repo = CoworkingRepositoryPostgres(pg_pool)
        club_repo = ClubRepositoryPostgres(pg_pool)
        job_repo = ScheduledJobRepositoryPostgres(pg_pool)
        audit_repo = AdminAuditRepositoryPostgres(pg_pool)
        broadcast_repo = BroadcastRepositoryPostgres(pg_pool)
        registration_confirmations = PostgresRegistrationConfirmations(pg_pool)
        mentorship_repo = PostgresShowcaseRepository(pg_pool)
        community_profile_repo = PostgresProfileRepository(pg_pool)
        tracking_repo = PostgresTrackingRepository(pg_pool)
        personal_data_consent_repo = PostgresPersonalDataConsentRepository(pg_pool)
        cms_auth_repo = PostgresCmsAuthRepository(pg_pool)
        onboarding_repo = PostgresOnboardingRepository(pg_pool)
        i18n = I18n(path="translations", default_locale="ru", domain="messages")

        audit_service = AdminAuditService(audit_repo)
        telegram_rate_limiter = AsyncRateLimiter(settings.broadcast_rate_limit)
        broadcast_service = BroadcastService(
            broadcast_repo,
            user_repo,
            audit_service,
            bot,
            timezone_name=settings.app_timezone,
            concurrency=settings.broadcast_concurrency,
            rate_limit=settings.broadcast_rate_limit,
            max_delivery_attempts=settings.broadcast_delivery_max_attempts,
            confirmation_delivery=registration_confirmations.delivery_kind,
            mini_app_url=settings.mini_app_url,
            rate_limiter=telegram_rate_limiter,
        )
        storage = RedisStorage.from_url(
            settings.redis_dsn(),
            connection_kwargs={
                "socket_connect_timeout": 1.0,
                "socket_timeout": 2.0,
                "health_check_interval": 30,
            },
            state_ttl=settings.fsm_state_ttl_seconds,
            data_ttl=settings.fsm_data_ttl_seconds,
        )
        dp = Dispatcher(storage=storage)
        if settings.short_links_enabled:
            short_link_client = ShlinkClient(
                settings.shlink_base_url,
                settings.shlink_api_key.get_secret_value(),
                timeout_seconds=settings.short_link_timeout_seconds,
            )
        dp["short_link_client"] = short_link_client
        dp["short_link_auth_repository"] = PostgresAuthRepository(pg_pool)
        dp["short_link_chat_repository"] = PostgresShortLinkChatRepository(pg_pool)
        dp["short_link_redis"] = storage.redis
        dp["photo_checkin_service"] = PhotoCheckinService(
            AttendanceService(
                PostgresAttendanceRepository(pg_pool, track_outcomes=settings.feature_analytics_enabled),
                audit_service,
                QrChallengeSigner(settings.secret, settings.qr_challenge_ttl_seconds,
                                  settings.qr_challenge_grace_seconds),
                AttendanceDisplayLinkSigner(settings.secret),
                settings.qr_session_max_seconds,
            ),
            storage.redis,
        )
        scheduler = PersistentScheduler(
            job_repo,
            user_repo,
            coworking_repo,
            bot,
            timezone_name=settings.app_timezone,
            poll_interval=settings.scheduler_poll_interval,
            max_attempts=settings.scheduler_max_attempts,
            concurrency=settings.scheduler_concurrency,
            stale_after_seconds=settings.scheduler_stale_after_seconds,
            broadcasts=broadcast_service,
        )
        coworking_service = CoworkingService(
            CoworkingController(coworking_repo, user_repo),
            scheduler,
            broadcast_service,
            audit_service,
        )
        profile_service = ProfileService(user_repo, audit_service)
        community_notification_service = CommunityNotificationService(
            PostgresNotificationRepository(pg_pool),
            PostgresNotificationQueue(broadcast_repo, audit_service),
            settings.mini_app_url,
            settings.app_timezone,
        )
        dp["registration_confirmations"] = registration_confirmations
        dp["registration_confirmation_notifications"] = community_notification_service
        event_registration_service = EventRegistrationService(
            EventService(PostgresEventRepository(pg_pool), audit_service),
            ParticipationService(
                PostgresParticipationRepository(pg_pool), audit_service
            ),
            community_notification_service,
        )
        mentorship_worker = MentorshipNotificationWorker(
            mentorship_repo,
            bot,
            rate_limiter=telegram_rate_limiter,
        )
        locale = Localization(i18n)

        dp.update.outer_middleware(BotObservabilityMiddleware())
        dp.update.outer_middleware(SettingsMiddleware(settings))
        dp.update.outer_middleware(BotMiddleware(bot))
        dp.update.outer_middleware(
            PersonalDataConsentGateMiddleware(personal_data_consent_repo)
        )
        dp.update.outer_middleware(UserMiddleware(user_repo))
        # Update-level gates render translated prompts before event dispatch.
        dp.update.outer_middleware(locale)
        dp.update.outer_middleware(
            BotAnalyticsMiddleware(
                tracking_repo,
                bot_username=settings.bot_name,
                track_outcomes=settings.feature_analytics_enabled,
            )
        )
        dp.update.outer_middleware(
            ProfileVisibilityGateMiddleware(community_profile_repo)
        )
        dp.errors.register(mark_update_error_handled)
        locale.setup(dp)

        dp.update.middleware(ClubMiddleware(user_repo, club_repo))
        dp.update.middleware(
            ServicesMiddleware(
                broadcasts=broadcast_service,
                coworking=coworking_service,
                profiles=profile_service,
                mentorship=mentorship_repo,
                community_profiles=community_profile_repo,
                event_registration=event_registration_service,
                audit=audit_service,
                cms_auth=cms_auth_repo,
                onboarding=onboarding_repo,
            )
        )
        dp.include_routers(
            credit_router,
            registration_confirmation.router,
            short_links.router,
            common.router,
            photo_checkin.router,
            coworking.router,
            profile.router,
            club.router,
            itam.router,
            broadcast.router,
            mentorship.router,
        )

        runtime_stage = "connect_redis"
        redis_started_at = time.monotonic()
        try:
            await storage.redis.ping()
        except Exception as error:
            _log_dependency_failure("redis", "connect", redis_started_at, error)
            raise
        log.info(
            "event=bot_dependency stage=connect outcome=success dependency=redis "
            "duration_ms=%s",
            max(0, round((time.monotonic() - redis_started_at) * 1000)),
        )

        runtime_stage = "start_workers"
        credit_service = CreditService(pg_pool, settings.owner_ids())
        dp['credit_service'] = credit_service
        credit_worker = CreditWorker(
            credit_service,
            bot,
            Path(settings.academic_credit_dir),
            settings.mini_app_url,
            rate_limiter=telegram_rate_limiter,
        )
        await credit_worker.start()
        await scheduler.start()
        await mentorship_worker.start()
        log.info("event=bot_runtime stage=ready outcome=success")

        runtime_stage = "poll"
        await dp.start_polling(
            bot,
            close_bot_session=False,
            tasks_concurrency_limit=64,
        )
    except Exception as error:
        error_type, location = error_fields(error)
        log.error(
            "event=bot_runtime stage=%s outcome=failure "
            "error_type=%s error_location=%s",
            runtime_stage,
            error_type,
            location,
        )
        raise
    finally:
        log.info("event=bot_shutdown stage=workers outcome=starting")
        outcomes: list[bool] = []
        if credit_worker is not None:
            outcomes.append(await _shutdown_step('academic-credit', credit_worker.stop()))
        if mentorship_worker is not None:
            outcomes.append(
                await _shutdown_step("mentorship", mentorship_worker.stop())
            )
        if scheduler is not None:
            outcomes.append(await _shutdown_step("scheduler", scheduler.stop()))
        if storage is not None:
            outcomes.append(await _shutdown_step("redis", storage.close()))
        if short_link_client is not None:
            outcomes.append(await _shutdown_step("shlink", short_link_client.close()))
        log.info(
            "event=bot_shutdown stage=workers outcome=%s failed_steps=%s",
            "success" if all(outcomes) else "partial_failure",
            outcomes.count(False),
        )


async def main() -> None:
    """
    Основная функция запуска бота.

    Инициализирует и настраивает:
    - Подключение к базе данных PostgreSQL
    - Redis-хранилище FSM
    - PostgreSQL worker отложенных задач
    - Репозитории для работы с данными
    - Систему локализации i18n
    - Middleware компоненты
    - Обработчики команд

    Middleware компоненты:
    - SettingsMiddleware: Управление настройками бота
    - BotMiddleware: Основной функционал бота
    - UserMiddleware: Управление пользователями
    - ServicesMiddleware: Сервисы бизнес-сценариев
    - ClubMiddleware: Управление клубом

    Returns:
        None
    """
    settings = Settings()  # type: ignore
    log.info(
        "event=bot_runtime stage=start outcome=starting environment=%s "
        "mini_app_enabled=%s telegram_proxy_enabled=%s",
        safe_label(settings.app_environment),
        str(settings.mini_app_enabled).lower(),
        str(bool(settings.telegram_api_proxy_url)).lower(),
    )
    dependency_started_at = time.monotonic()
    try:
        pg_pool = await asyncpg.create_pool(
            host=settings.postgres_host,
            port=settings.postgres_port,
            database=settings.postgres_db,
            user=settings.database_user(),
            password=settings.database_password(),
            min_size=settings.postgres_pool_min_size,
            max_size=settings.postgres_pool_max_size,
            command_timeout=settings.postgres_command_timeout,
            server_settings={
                "application_name": "itam-bot",
                "lock_timeout": "5000",
                "statement_timeout": "30000",
                "idle_in_transaction_session_timeout": "15000",
                "jit": "off",
            },
        )
    except Exception as error:
        _log_dependency_failure("postgres", "connect", dependency_started_at, error)
        raise
    log.info(
        "event=bot_dependency stage=connect outcome=success dependency=postgres "
        "duration_ms=%s pool_min=%s pool_max=%s",
        max(0, round((time.monotonic() - dependency_started_at) * 1000)),
        settings.postgres_pool_min_size,
        settings.postgres_pool_max_size,
    )

    session_started_at = time.monotonic()
    session: Any = None
    try:
        session = telegram_session(settings)
        bot = Bot(
            settings.bot_token.get_secret_value(),
            session=session,
            default=DefaultBotProperties(parse_mode=ParseMode.HTML),
        )
    except Exception as error:
        _log_dependency_failure(
            "telegram", "configure_session", session_started_at, error
        )
        if session is not None:
            await _shutdown_step("telegram", session.close())
        await _shutdown_step("postgres", asyncio.wait_for(pg_pool.close(), timeout=10))
        raise
    try:
        if settings.mini_app_enabled:
            menu_started_at = time.monotonic()
            try:
                await bot.set_chat_menu_button(
                    menu_button=MenuButtonWebApp(
                        text="ITAM Community",
                        web_app=WebAppInfo(url=settings.mini_app_url),
                    )
                )
            except Exception as error:
                _log_dependency_failure(
                    "telegram", "configure_menu", menu_started_at, error
                )
                raise
            log.info(
                "event=bot_dependency stage=configure_menu outcome=success "
                "dependency=telegram duration_ms=%s",
                max(0, round((time.monotonic() - menu_started_at) * 1000)),
            )
        await _run_bot_runtime(settings, pg_pool, bot)
    finally:
        log.info("event=bot_shutdown stage=dependencies outcome=starting")
        outcomes = [
            await _shutdown_step("telegram", bot.session.close()),
            await _shutdown_step(
                "postgres",
                asyncio.wait_for(pg_pool.close(), timeout=10),
            ),
        ]
        log.info(
            "event=bot_shutdown stage=finish outcome=%s failed_steps=%s",
            "success" if all(outcomes) else "partial_failure",
            outcomes.count(False),
        )
