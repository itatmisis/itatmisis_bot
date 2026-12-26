from __future__ import annotations

from collections.abc import AsyncIterator
import asyncio
from contextlib import asynccontextmanager, suppress
from pathlib import Path
import logging
import os
import re
import secrets
from time import monotonic
from typing import Any

import asyncpg
import redis.asyncio as redis
from fastapi import FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from bot.settings import Settings
from academic_credit.service import CreditService
from community.auth import TelegramInitDataValidator, WebAuthService
from community.attendance import (
    AttendanceDisplayLinkSigner,
    AttendanceService,
    QrChallengeSigner,
)
from community.campaigns import CampaignService
from community.events import EventService
from community.knowledge import KnowledgeService
from community.notifications import (
    CommunityNotificationService,
    PostgresNotificationQueue,
)
from community.participation import ParticipationService
from community.series import SeriesService
from community.showcase import ShowcaseService
from repositories.audit import AdminAuditRepositoryPostgres
from repositories.broadcasts import BroadcastRepositoryPostgres
from repositories.coworking import (
    CoworkingOperationRepositoryPostgres,
    CoworkingRepositoryPostgres,
)
from repositories.jobs import ScheduledJobRepositoryPostgres
from repositories.users import UserRepositoryPostgres
from repositories.community import (
    PostgresAttendanceRepository,
    PostgresAnalyticsRepository,
    PostgresAchievementRepository,
    PostgresAuthRepository,
    PostgresCampaignRepository,
    PostgresEventRepository,
    PostgresKnowledgeRepository,
    PostgresNotificationRepository,
    PostgresParticipationRepository,
    PostgresProfileRepository,
    PostgresRoleRepository,
    PostgresSeriesRepository,
    PostgresShowcaseRepository,
    PostgresTrackingRepository,
    PostgresAttributionRepository,
    PostgresPrivacyRepository,
    PostgresFeedbackRepository,
    PostgresDirectoryRepository,
    PostgresPersonalDataConsentRepository,
    PostgresCmsAuthRepository,
    PostgresOnboardingRepository,
)
from services.audit import AdminAuditService
from services.broadcasts import BroadcastService
from services.coworking import CoworkingService
from services.scheduler import PersistentScheduler
from controllers.coworking import CoworkingController
from web.routes import (
    admin_attendance_router,
    admin_achievements_router,
    admin_analytics_router,
    admin_attribution_router,
    admin_broadcasts_router,
    admin_coworking_router,
    admin_campaigns_router,
    admin_events_router,
    admin_knowledge_router,
    admin_occurrences_router,
    admin_participation_router,
    admin_roles_router,
    admin_series_router,
    admin_showcase_router,
    attendance_router,
    attendance_exports_router,
    mentorship_exports_router,
    auth_router,
    campaigns_router,
    cms_router,
    cms_auth_router,
    config_router,
    events_router,
    knowledge_router,
    participation_router,
    profiles_router,
    series_router,
    showcase_router,
    tracking_router,
    telemetry_router,
    privacy_router,
    feedback_router,
    directory_router,
    admin_clubs_router,
    media_router,
    personal_data_consent_router,
    legal_router,
    onboarding_router,
    admin_onboarding_router,
)
from web.rate_limit import (
    LocalRateLimiter,
    increment,
    limit_for_path,
    rate_bucket_for_path,
    request_identity,
)
from web.capacity import RequestBudgetMiddleware
from web.database import BoundedPool, DatabaseBusy
from web.observability import (
    bind_request_id,
    exception_location,
    pool_snapshot,
    reset_request_id,
)


log = logging.getLogger("uvicorn.error")
REQUEST_ID = re.compile(r"^[A-Za-z0-9._:-]{1,64}$")
RELEASE_LABEL = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
LEGACY_ASSET_ALIASES = frozenset({"AdminView.js", "index.css", "index.js"})


def cache_control_for_path(path: str) -> str:
    if path.startswith("/legal/consent-personal-data/"):
        return "public, max-age=31536000, immutable"
    if path.startswith("/uploads/"):
        return "public, max-age=31536000, immutable"
    if path.startswith("/app/assets/"):
        if path.rsplit("/", 1)[-1] in LEGACY_ASSET_ALIASES:
            return "no-cache"
        return "public, max-age=31536000, immutable"
    if path in {
        "/app",
        "/app/",
        "/app/index.html",
        "/app/itam.svg",
        "/app/sw.js",
        "/app/boot-recovery.js",
        "/app/telegram-bootstrap.js",
        "/app/telegram-web-app.js",
    }:
        return "no-cache"
    return "no-store"


def create_app(
    *,
    settings: Settings | None = None,
    pool: Any | None = None,
    auth_service: WebAuthService | None = None,
) -> FastAPI:
    from academic_credit.routes import router as credit_router

    app_settings = settings or Settings()  # type: ignore[call-arg]
    supplied_pool = pool
    supplied_auth_service = auth_service
    local_rate_limiter = LocalRateLimiter()
    supplied_release = os.getenv("RELEASE_COMMIT", "unknown")
    release = (
        supplied_release if RELEASE_LABEL.fullmatch(supplied_release) else "unknown"
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        owns_pool = supplied_pool is None
        pg_pool: Any = supplied_pool
        readiness_pool: Any = supplied_pool
        redis_client: Any = None
        readiness_redis: Any = None
        export_redis: Any = None
        cleanup_task: asyncio.Task[None] | None = None

        async def _close_resource(name: str, operation: Any) -> bool:
            try:
                await asyncio.wait_for(operation, timeout=5.0)
            except Exception as error:
                log.warning(
                    "api_lifespan service=api release=%s stage=shutdown "
                    "resource=%s outcome=error error_type=%s error_location=%s",
                    release,
                    name,
                    type(error).__name__,
                    exception_location(error),
                )
                return False
            return True

        try:
            pool_started_at = monotonic()
            if pg_pool is None:
                try:
                    pg_pool = await asyncpg.create_pool(
                        host=app_settings.postgres_host,
                        port=app_settings.postgres_port,
                        database=app_settings.postgres_db,
                        user=app_settings.database_user(),
                        password=app_settings.database_password(),
                        min_size=app_settings.postgres_pool_min_size,
                        max_size=app_settings.postgres_pool_max_size,
                        command_timeout=app_settings.api_database_command_timeout,
                        server_settings={
                            "application_name": "itam-api",
                            "statement_timeout": str(int(app_settings.api_database_command_timeout * 1000)),
                            "lock_timeout": str(int(app_settings.api_database_lock_timeout * 1000)),
                            "idle_in_transaction_session_timeout": "5000",
                            "jit": "off",
                        },
                    )
                except Exception as error:
                    log.error(
                        "api_lifespan service=api release=%s stage=postgres_pool "
                        "outcome=error "
                        "duration_ms=%s error_type=%s error_location=%s",
                        release,
                        round((monotonic() - pool_started_at) * 1000, 1),
                        type(error).__name__,
                        exception_location(error),
                    )
                    raise
            log.info(
                "api_lifespan service=api release=%s stage=postgres_pool outcome=ok "
                "duration_ms=%s "
                "pool_min=%s pool_max=%s",
                release,
                round((monotonic() - pool_started_at) * 1000, 1),
                app_settings.postgres_pool_min_size,
                app_settings.postgres_pool_max_size,
            )
            if owns_pool:
                pg_pool = BoundedPool(
                    pg_pool, acquire_timeout=app_settings.api_database_acquire_timeout,
                )
            app.state.pool = pg_pool
            # Reserve one connection for dependency probes. User traffic retains
            # its own bounded pool and request/error monitoring under saturation.
            if owns_pool:
                readiness_pool = await asyncpg.create_pool(
                    host=app_settings.postgres_host,
                    port=app_settings.postgres_port,
                    database=app_settings.postgres_db,
                    user=app_settings.database_user(),
                    password=app_settings.database_password(),
                    min_size=1, max_size=1,
                    command_timeout=app_settings.api_readiness_timeout,
                    server_settings={
                        "application_name": "itam-api-health",
                        "statement_timeout": str(int(app_settings.api_readiness_timeout * 1000)),
                        "jit": "off",
                    },
                )
            app.state.readiness_pool = readiness_pool
            redis_client = redis.from_url(
                app_settings.redis_dsn(),
                encoding="utf-8",
                decode_responses=True,
                socket_connect_timeout=0.25,
                socket_timeout=0.25,
            )
            app.state.redis = redis_client
            # Rate-limit lookups fail fast; a dependency probe has its own bounded
            # connection and must tolerate a brief scheduling or fsync delay.
            readiness_redis = redis.from_url(
                app_settings.redis_dsn(), encoding="utf-8", decode_responses=True,
                socket_connect_timeout=app_settings.api_readiness_timeout,
                socket_timeout=app_settings.api_readiness_timeout,
                max_connections=2,
            )
            app.state.readiness_redis = readiness_redis
            # Export blobs can be several megabytes; isolate them from the 250ms
            # rate-limit socket timeout so large downloads do not spuriously fail.
            export_redis = redis.from_url(
                app_settings.redis_dsn(),
                encoding="utf-8",
                decode_responses=True,
                socket_connect_timeout=1.0,
                socket_timeout=3.0,
                max_connections=4,
            )
            app.state.export_redis = export_redis
            app.state.settings = app_settings
            app.state.credit_service = CreditService(pg_pool, app_settings.owner_ids())
            auth_repository = PostgresAuthRepository(pg_pool)
            app.state.auth_service = supplied_auth_service or WebAuthService(
                auth_repository,
                TelegramInitDataValidator(
                    app_settings.bot_token.get_secret_value(),
                    app_settings.web_auth_max_age_seconds,
                ),
                app_settings.web_session_ttl_seconds,
                app_settings.owner_ids(),
            )
            audit_service = AdminAuditService(AdminAuditRepositoryPostgres(pg_pool))
            app.state.audit_service = audit_service
            app.state.broadcast_repository = BroadcastRepositoryPostgres(pg_pool)
            coworking_repository = CoworkingRepositoryPostgres(pg_pool)
            user_repository = UserRepositoryPostgres(pg_pool)
            coworking_broadcasts = BroadcastService(
                app.state.broadcast_repository,
                user_repository,
                audit_service,
                # The API only enqueues; the bot process owns Telegram delivery.
                None,  # type: ignore[arg-type]
                timezone_name=app_settings.app_timezone,
            )
            coworking_scheduler = PersistentScheduler(
                ScheduledJobRepositoryPostgres(pg_pool),
                user_repository,
                coworking_repository,
                # The API schedules durable jobs but never starts this worker.
                None,  # type: ignore[arg-type]
                timezone_name=app_settings.app_timezone,
                broadcasts=coworking_broadcasts,
            )
            app.state.coworking_service = CoworkingService(
                CoworkingController(coworking_repository, user_repository),
                coworking_scheduler,
                coworking_broadcasts,
                audit_service,
            )
            app.state.coworking_operation_repository = CoworkingOperationRepositoryPostgres(
                pg_pool
            )
            app.state.notification_service = CommunityNotificationService(
                PostgresNotificationRepository(pg_pool),
                PostgresNotificationQueue(
                    app.state.broadcast_repository,
                    audit_service,
                ),
                app_settings.mini_app_url,
                app_settings.app_timezone,
            )
            app.state.event_service = EventService(
                PostgresEventRepository(pg_pool), audit_service
            )
            app.state.campaign_service = CampaignService(
                PostgresCampaignRepository(pg_pool), audit_service
            )
            app.state.analytics_repository = PostgresAnalyticsRepository(pg_pool)
            app.state.achievement_repository = PostgresAchievementRepository(pg_pool)
            app.state.profile_repository = PostgresProfileRepository(pg_pool)
            app.state.role_repository = PostgresRoleRepository(pg_pool)
            app.state.tracking_repository = PostgresTrackingRepository(pg_pool)
            app.state.attribution_repository = PostgresAttributionRepository(pg_pool)
            app.state.privacy_repository = PostgresPrivacyRepository(pg_pool)
            app.state.feedback_repository = PostgresFeedbackRepository(pg_pool)
            app.state.directory_repository = PostgresDirectoryRepository(pg_pool)
            app.state.personal_data_consent_repository = (
                PostgresPersonalDataConsentRepository(pg_pool)
            )
            app.state.cms_auth_repository = PostgresCmsAuthRepository(pg_pool)
            app.state.onboarding_repository = PostgresOnboardingRepository(pg_pool)
            app.state.attendance_service = AttendanceService(
                PostgresAttendanceRepository(pg_pool, track_outcomes=app_settings.feature_analytics_enabled),
                audit_service,
                QrChallengeSigner(
                    app_settings.secret,
                    app_settings.qr_challenge_ttl_seconds,
                    app_settings.qr_challenge_grace_seconds,
                ),
                AttendanceDisplayLinkSigner(app_settings.secret),
                app_settings.qr_session_max_seconds,
            )
            app.state.knowledge_service = KnowledgeService(
                PostgresKnowledgeRepository(pg_pool),
                audit_service,
            )
            app.state.participation_service = ParticipationService(
                PostgresParticipationRepository(pg_pool),
                audit_service,
            )
            app.state.series_service = SeriesService(
                PostgresSeriesRepository(pg_pool),
                audit_service,
            )
            app.state.showcase_service = ShowcaseService(
                PostgresShowcaseRepository(pg_pool),
                audit_service,
            )

            async def cleanup_sessions() -> None:
                while True:
                    # Keep startup and login latency independent of maintenance.
                    await asyncio.sleep(300)
                    try:
                        count = await auth_repository.cleanup_expired_sessions()
                        if count:
                            log.info("session_cleanup outcome=ok rows=%s", count)
                    except asyncio.CancelledError:
                        raise
                    except Exception as error:
                        log.warning(
                            "session_cleanup outcome=error error_type=%s",
                            type(error).__name__,
                        )

            cleanup_task = asyncio.create_task(cleanup_sessions()) if owns_pool else None
            log.info(
                "api_lifespan service=api release=%s stage=serve outcome=started",
                release,
            )
            yield
        finally:
            if cleanup_task is not None:
                cleanup_task.cancel()
                with suppress(asyncio.CancelledError, TimeoutError):
                    await asyncio.wait_for(cleanup_task, timeout=5.0)
            log.info(
                "api_lifespan service=api release=%s stage=shutdown outcome=started",
                release,
            )
            outcomes: list[bool] = []
            if redis_client is not None:
                outcomes.append(
                    await _close_resource("redis", redis_client.aclose())
                )
            if readiness_redis is not None:
                outcomes.append(
                    await _close_resource("readiness_redis", readiness_redis.aclose())
                )
            if export_redis is not None:
                outcomes.append(
                    await _close_resource("export_redis", export_redis.aclose())
                )
            if owns_pool:
                if readiness_pool is not None:
                    outcomes.append(
                        await _close_resource("readiness_pool", readiness_pool.close())
                    )
                if pg_pool is not None:
                    outcomes.append(
                        await _close_resource("postgres_pool", pg_pool.close())
                    )
            log.info(
                "api_lifespan service=api release=%s stage=shutdown outcome=%s "
                "failed_steps=%s",
                release,
                "ok" if all(outcomes) else "partial_failure",
                outcomes.count(False),
            )

    app = FastAPI(
        title="ITAM Community Platform API",
        version="0.1.0",
        docs_url="/api/docs" if app_settings.app_environment != "production" else None,
        redoc_url=None,
        lifespan=lifespan,
    )
    app.state.local_rate_limiter = local_rate_limiter
    app.add_middleware(
        RequestBudgetMiddleware,
        max_inflight=app_settings.api_max_inflight,
        timeout=app_settings.api_request_timeout,
        auth_max_inflight=app_settings.api_auth_max_inflight,
        execution_max_inflight=app_settings.api_execution_max_inflight,
    )

    @app.middleware("http")
    async def security_headers(request: Request, call_next: Any) -> Any:
        supplied_request_id = request.headers.get("x-request-id", "")
        request_id = (
            supplied_request_id
            if REQUEST_ID.fullmatch(supplied_request_id)
            else secrets.token_hex(8)
        )
        supplied_client_request_id = request.headers.get("x-client-request-id", "")
        client_request_id = (
            supplied_client_request_id
            if REQUEST_ID.fullmatch(supplied_client_request_id)
            else "none"
        )
        request.state.request_id = request_id
        request.state.client_request_id = client_request_id
        request_id_token = bind_request_id(request_id)
        started_at = monotonic()
        bucket = rate_bucket_for_path(request.url.path) or "none"
        try:
            response: Any | None = None
            try:
                limit = limit_for_path(request.url.path)
                if limit is not None:
                    rate_key = (
                        f"web-rate:{bucket}:"
                        f"{request_identity(request, app_settings.trusted_proxies())}:"
                        f"{limit.seconds}"
                    )
                    try:
                        count = await increment(
                            app.state.redis,
                            rate_key,
                            limit.seconds,
                        )
                    except Exception as error:
                        log.warning(
                            "rate_limit_unavailable request_id=%s bucket=%s "
                            "error_type=%s",
                            request_id,
                            bucket,
                            type(error).__name__,
                        )
                        count = await local_rate_limiter.increment(
                            rate_key,
                            limit.seconds,
                        )
                    if count > limit.requests:
                        log.warning(
                            "rate_limit_exceeded request_id=%s bucket=%s limit=%s "
                            "window_seconds=%s",
                            request_id,
                            bucket,
                            limit.requests,
                            limit.seconds,
                        )
                        response = JSONResponse(
                            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                            content={"detail": "Too many requests"},
                            headers={"Retry-After": str(limit.seconds)},
                        )
                if response is None:
                    response = await call_next(request)
            except Exception as error:
                duration_ms = round((monotonic() - started_at) * 1000, 1)
                snapshot = pool_snapshot(getattr(app.state, "pool", None))
                route = getattr(request.scope.get("route"), "path", "unmatched")
                log.error(
                    "http_request_failed request_id=%s client_request_id=%s "
                    "method=%s route=%s duration_ms=%s error_type=%s "
                    "error_location=%s pool_size=%s pool_idle=%s pool_used=%s "
                    "pool_max=%s",
                    request_id,
                    client_request_id,
                    request.method,
                    route,
                    duration_ms,
                    type(error).__name__,
                    exception_location(error),
                    snapshot.size,
                    snapshot.idle,
                    snapshot.used,
                    snapshot.maximum,
                )
                temporary = isinstance(error, (
                    DatabaseBusy, TimeoutError, asyncpg.QueryCanceledError,
                    asyncpg.LockNotAvailableError, asyncpg.DeadlockDetectedError,
                    asyncpg.PostgresConnectionError,
                ))
                response = JSONResponse(
                    status_code=503 if temporary else 500,
                    content={"detail": "Service temporarily busy" if temporary else "Internal server error"},
                    headers={"Retry-After": "2"} if temporary else {},
                )

            duration_ms = round((monotonic() - started_at) * 1000, 1)
            response.headers["X-Request-ID"] = request_id
            response.headers["Server-Timing"] = f"app;dur={duration_ms}"
            response.headers["X-Content-Type-Options"] = "nosniff"
            response.headers["Referrer-Policy"] = "no-referrer"
            response.headers["Permissions-Policy"] = "camera=(self)"
            response.headers["Content-Security-Policy"] = (
                "default-src 'self'; script-src 'self' https://telegram.org; "
                "style-src 'self' 'unsafe-inline'; img-src 'self' data: blob: https:; "
                "connect-src 'self'; frame-src 'self' blob:; "
                "frame-ancestors 'self' https://web.telegram.org"
            )
            response.headers["Cache-Control"] = cache_control_for_path(request.url.path)
            snapshot = pool_snapshot(getattr(app.state, "pool", None))
            route = getattr(request.scope.get("route"), "path", None)
            if route is None:
                route = f"bucket:{bucket}" if bucket != "none" else "unmatched"
            log_method = (
                log.warning
                if response.status_code >= 500
                or duration_ms >= app_settings.http_slow_request_ms
                else log.info
            )
            log_method(
                "http_request request_id=%s client_request_id=%s method=%s "
                "route=%s status=%s duration_ms=%s pool_size=%s pool_idle=%s "
                "pool_used=%s pool_max=%s",
                request_id,
                client_request_id,
                request.method,
                route,
                response.status_code,
                duration_ms,
                snapshot.size,
                snapshot.idle,
                snapshot.used,
                snapshot.maximum,
            )
            return response
        finally:
            reset_request_id(request_id_token)

    # Register CORS outermost so 429/500/503 responses from inner middleware retain CORS headers.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=app_settings.allowed_origins(),
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=[
            "Authorization",
            "Content-Type",
            "Idempotency-Key",
            "X-Client-Request-ID",
            "X-Request-ID",
        ],
        expose_headers=["Server-Timing", "X-Request-ID"],
        max_age=600,
    )

    @app.get("/health/live", tags=["health"])
    async def live() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/", include_in_schema=False)
    async def root() -> RedirectResponse:
        return RedirectResponse(
            url="/app/", status_code=status.HTTP_307_TEMPORARY_REDIRECT
        )

    @app.get("/health/ready", tags=["health"])
    async def ready(request: Request) -> JSONResponse:
        postgres_started_at = monotonic()
        try:
            async with asyncio.timeout(app_settings.api_readiness_timeout):
                await request.app.state.readiness_pool.fetchval("SELECT 1")
        except Exception as error:
            log.warning(
                "readiness_check request_id=%s dependency=postgres outcome=error "
                "duration_ms=%s error_type=%s",
                getattr(request.state, "request_id", "unknown"),
                round((monotonic() - postgres_started_at) * 1000, 1),
                type(error).__name__,
            )
            return JSONResponse(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                content={"status": "not_ready"},
            )
        redis_started_at = monotonic()
        try:
            async with asyncio.timeout(app_settings.api_readiness_timeout):
                await getattr(request.app.state, "readiness_redis", request.app.state.redis).ping()
        except Exception as error:
            log.warning(
                "readiness_check request_id=%s dependency=redis outcome=degraded "
                "duration_ms=%s error_type=%s",
                getattr(request.state, "request_id", "unknown"),
                round((monotonic() - redis_started_at) * 1000, 1),
                type(error).__name__,
            )
            return JSONResponse(
                status_code=status.HTTP_200_OK,
                content={
                    "status": "degraded",
                    "warnings": ["redis_unavailable"],
                },
            )
        return JSONResponse(content={"status": "ok"})

    app.include_router(credit_router)
    app.include_router(auth_router)
    app.include_router(personal_data_consent_router)
    app.include_router(legal_router)
    app.include_router(onboarding_router)
    app.include_router(campaigns_router)
    app.include_router(cms_router)
    app.include_router(cms_auth_router)
    app.include_router(config_router)
    app.include_router(events_router)
    app.include_router(attendance_router)
    app.include_router(attendance_exports_router)
    app.include_router(mentorship_exports_router)
    app.include_router(knowledge_router)
    app.include_router(participation_router)
    app.include_router(profiles_router)
    app.include_router(series_router)
    app.include_router(showcase_router)
    app.include_router(tracking_router)
    app.include_router(telemetry_router)
    app.include_router(privacy_router)
    app.include_router(feedback_router)
    app.include_router(directory_router)
    app.include_router(admin_events_router)
    app.include_router(admin_achievements_router)
    app.include_router(admin_campaigns_router)
    app.include_router(admin_analytics_router)
    app.include_router(admin_attribution_router)
    app.include_router(admin_broadcasts_router)
    app.include_router(admin_coworking_router)
    app.include_router(admin_attendance_router)
    app.include_router(admin_knowledge_router)
    app.include_router(admin_occurrences_router)
    app.include_router(admin_participation_router)
    from web.routes.event_administration import router as event_administration_router
    app.include_router(event_administration_router)
    app.include_router(admin_roles_router)
    app.include_router(admin_series_router)
    app.include_router(admin_showcase_router)
    app.include_router(admin_clubs_router)
    app.include_router(admin_onboarding_router)
    app.include_router(media_router)
    frontend_dist = Path(__file__).resolve().parents[2] / "frontend" / "dist"
    if frontend_dist.is_dir():
        app.mount(
            "/app",
            StaticFiles(directory=frontend_dist, html=True),
            name="mini-app",
        )
    return app
