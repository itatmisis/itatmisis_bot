from __future__ import annotations

import logging
import re
import secrets
from time import monotonic
from typing import Annotated

from fastapi import BackgroundTasks, Depends, Header, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from bot.settings import Settings
from community.access import is_external_consultant
from community.auth import WebAuthService
from community.attendance import AttendanceService
from community.campaigns import CampaignService
from community.events import EventService
from community.knowledge import KnowledgeService
from community.notifications import CommunityNotificationService
from community.participation import ParticipationService
from community.series import SeriesService
from community.showcase import ShowcaseService
from community.tracking_outcomes import OutcomeRecorder
from community.models import AuthenticatedUser
from community.cms_auth import CmsActor, CmsPermission
from repositories.community import (
    PostgresAnalyticsRepository,
    PostgresAchievementRepository,
    PostgresProfileRepository,
    PostgresRoleRepository,
    PostgresTrackingRepository,
    PostgresAttributionRepository,
    PostgresPrivacyRepository,
    PostgresFeedbackRepository,
    PostgresDirectoryRepository,
    PostgresPersonalDataConsentRepository,
    PostgresCmsAuthRepository,
    PostgresOnboardingRepository,
)
from repositories.broadcasts import BroadcastRepositoryPostgres
from repositories.community.registration_confirmations import PostgresRegistrationConfirmations
from repositories.coworking import CoworkingOperationRepositoryPostgres
from services.audit import AdminAuditService
from services.coworking import CoworkingService
from web.rate_limit import (
    authenticated_rate_bucket_for_path,
    authenticated_limit_for_path,
    authenticated_rate_key,
    increment,
)
from web.observability import current_request_id


bearer_scheme = HTTPBearer(auto_error=False)
log = logging.getLogger(__name__)

_UUID_SEGMENT = (
    r"(?:[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
    r"|[0-9a-fA-F]{32})"
)
_CREDIT_RECORD_PATH_RE = re.compile(rf"^/api/v1/credit/records/{_UUID_SEGMENT}$")
_CREDIT_RECORD_FILES_PATH_RE = re.compile(
    rf"^/api/v1/credit/records/{_UUID_SEGMENT}/files$"
)
_CREDIT_FILE_PATH_RE = re.compile(rf"^/api/v1/credit/files/{_UUID_SEGMENT}$")
_CREDIT_CATALOG_PATH_RE = re.compile(r"^/api/v1/credit/catalog/(?:competition|course)$")
_FALSE_QUERY_VALUES = frozenset({"", "0", "false", "no", "off", "n", "f"})
_CONSULTANT_STUDENT_CREDIT_EXACT: frozenset[tuple[str, str]] = frozenset(
    {
        ("GET", "/api/v1/credit/bootstrap"),
        ("GET", "/api/v1/credit/selection-summary"),
        ("GET", "/api/v1/credit/selection/trial"),
        ("POST", "/api/v1/credit/selection/trial/subjects"),
        ("POST", "/api/v1/credit/achievements"),
        ("POST", "/api/v1/credit/logout"),
    }
)


def _query_flag_is_false(request: Request, name: str) -> bool:
    return all(
        value.strip().lower() in _FALSE_QUERY_VALUES
        for value in request.query_params.getlist(name)
    )


def _query_param_absent(request: Request, name: str) -> bool:
    return all(not value.strip() for value in request.query_params.getlist(name))


def _is_external_consultant_allowed_credit_request(
    request: Request, *, resolution_kind: str
) -> bool:
    """Allow student self-service credit flows while failing closed on staff routes."""
    if resolution_kind != "web_session":
        return False
    method = request.method.upper()
    path = request.url.path
    if (method, path) in _CONSULTANT_STUDENT_CREDIT_EXACT:
        return True
    if method == "GET" and path == "/api/v1/credit/records":
        return _query_flag_is_false(request, "staff") and _query_param_absent(
            request, "student_id"
        )
    if method == "GET" and _CREDIT_RECORD_PATH_RE.fullmatch(path):
        return _query_flag_is_false(request, "staff")
    if method == "POST" and path == "/api/v1/credit/subjects":
        return _query_flag_is_false(request, "imported")
    if method == "POST" and _CREDIT_RECORD_FILES_PATH_RE.fullmatch(path):
        return True
    if method == "GET" and _CREDIT_FILE_PATH_RE.fullmatch(path):
        return True
    if method == "GET" and _CREDIT_CATALOG_PATH_RE.fullmatch(path):
        return True
    if method == "POST" and _CREDIT_CATALOG_PATH_RE.fullmatch(path):
        return _query_flag_is_false(request, "verified") and _query_param_absent(
            request, "catalog_id"
        )
    return False


def get_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_auth_service(request: Request) -> WebAuthService:
    return request.app.state.auth_service


def get_event_service(request: Request) -> EventService:
    return request.app.state.event_service


def get_campaign_service(request: Request) -> CampaignService:
    return request.app.state.campaign_service


def get_analytics_repository(request: Request) -> PostgresAnalyticsRepository:
    return request.app.state.analytics_repository


def get_broadcast_repository(request: Request) -> BroadcastRepositoryPostgres:
    return request.app.state.broadcast_repository


def get_coworking_service(request: Request) -> CoworkingService:
    return request.app.state.coworking_service


def get_coworking_operation_repository(
    request: Request,
) -> CoworkingOperationRepositoryPostgres:
    return request.app.state.coworking_operation_repository


def get_audit_service(request: Request) -> AdminAuditService:
    return request.app.state.audit_service


def get_profile_repository(request: Request) -> PostgresProfileRepository:
    return request.app.state.profile_repository


def get_role_repository(request: Request) -> PostgresRoleRepository:
    return request.app.state.role_repository


def get_tracking_repository(request: Request) -> PostgresTrackingRepository:
    return request.app.state.tracking_repository


def get_outcome_recorder(request: Request, background_tasks: BackgroundTasks) -> OutcomeRecorder | None:
    if not get_settings(request).feature_analytics_enabled:
        return None
    repository = get_tracking_repository(request)
    return lambda user_id, event: background_tasks.add_task(repository.record_outcome, user_id, event)


TrackOutcome = Annotated[OutcomeRecorder | None, Depends(get_outcome_recorder)]


def get_attribution_repository(request: Request) -> PostgresAttributionRepository:
    return request.app.state.attribution_repository


def get_privacy_repository(request: Request) -> PostgresPrivacyRepository:
    return request.app.state.privacy_repository


def get_feedback_repository(request: Request) -> PostgresFeedbackRepository:
    return request.app.state.feedback_repository


def get_directory_repository(request: Request) -> PostgresDirectoryRepository:
    return request.app.state.directory_repository


def get_achievement_repository(request: Request) -> PostgresAchievementRepository:
    return request.app.state.achievement_repository


def get_personal_data_consent_repository(
    request: Request,
) -> PostgresPersonalDataConsentRepository:
    return request.app.state.personal_data_consent_repository


def get_cms_auth_repository(request: Request) -> PostgresCmsAuthRepository:
    return request.app.state.cms_auth_repository


def get_onboarding_repository(request: Request) -> PostgresOnboardingRepository:
    return request.app.state.onboarding_repository


def get_attendance_service(request: Request) -> AttendanceService:
    return request.app.state.attendance_service


def get_knowledge_service(request: Request) -> KnowledgeService:
    return request.app.state.knowledge_service


def get_participation_service(request: Request) -> ParticipationService:
    return request.app.state.participation_service


def get_series_service(request: Request) -> SeriesService:
    return request.app.state.series_service


def get_showcase_service(request: Request) -> ShowcaseService:
    return request.app.state.showcase_service


def get_registration_confirmations(request: Request) -> PostgresRegistrationConfirmations:
    return PostgresRegistrationConfirmations(request.app.state.pool)


def get_notification_service(request: Request) -> CommunityNotificationService:
    return request.app.state.notification_service


async def get_current_token(
    credentials: Annotated[
        HTTPAuthorizationCredentials | None,
        Depends(bearer_scheme),
    ],
) -> str:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return credentials.credentials


async def get_session_user(
    request: Request,
    credentials: Annotated[
        HTTPAuthorizationCredentials | None,
        Depends(bearer_scheme),
    ],
    auth_service: Annotated[WebAuthService, Depends(get_auth_service)],
    cms_repository: Annotated[
        PostgresCmsAuthRepository,
        Depends(get_cms_auth_repository),
    ],
    cms_token: Annotated[str | None, Header(alias="X-ITAM-CMS-Token")] = None,
    cms_actor_id: Annotated[
        int | None,
        Header(alias="X-ITAM-CMS-Actor-Id"),
    ] = None,
) -> AuthenticatedUser:
    route = getattr(request.scope.get("route"), "path", "unknown")
    resolution_started_at = monotonic()
    if credentials is not None and credentials.scheme.lower() == "bearer":
        if credentials.credentials.startswith("acp_") and not route.startswith("/api/v1/credit/"):
            raise HTTPException(status_code=403, detail="Credit portal session only")
        user = await auth_service.resolve(credentials.credentials)
        resolution_kind = "web_session"
    else:
        settings: Settings = request.app.state.settings
        configured = settings.cms_service_token.get_secret_value()
        portal_path_allowed = (
            request.url.path == "/api/v1/auth/me"
            or request.url.path == "/api/v1/admin"
            or request.url.path.startswith("/api/v1/admin/")
        )
        if (
            not portal_path_allowed
            or not configured
            or cms_token is None
            or not secrets.compare_digest(cms_token, configured)
            or cms_actor_id is None
            or cms_actor_id <= 0
        ):
            log.warning(
                "session_resolution request_id=%s route=%s kind=missing "
                "outcome=rejected duration_ms=%s",
                current_request_id(),
                route,
                round((monotonic() - resolution_started_at) * 1000, 1),
            )
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Authentication required",
                headers={"WWW-Authenticate": "Bearer"},
            )
        actor = await cms_repository.actor(user_id=cms_actor_id)
        if actor is None or "administration" not in actor.permissions:
            log.warning(
                "session_resolution request_id=%s route=%s kind=cms "
                "outcome=forbidden duration_ms=%s",
                current_request_id(),
                route,
                round((monotonic() - resolution_started_at) * 1000, 1),
            )
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden"
            )
        user = await auth_service.resolve_user(actor.id)
        resolution_kind = "cms"
    resolution_ms = round((monotonic() - resolution_started_at) * 1000, 1)
    if user is None:
        log.warning(
            "session_resolution request_id=%s route=%s kind=%s "
            "outcome=invalid duration_ms=%s",
            current_request_id(),
            route,
            resolution_kind,
            resolution_ms,
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session is invalid or expired",
            headers={"WWW-Authenticate": "Bearer"},
        )
    if resolution_ms >= 250:
        log.warning(
            "session_resolution request_id=%s route=%s kind=%s outcome=slow_ok "
            "duration_ms=%s",
            current_request_id(),
            route,
            resolution_kind,
            resolution_ms,
        )
    path = request.url.path
    is_admin_path = path == "/api/v1/admin" or path.startswith("/api/v1/admin/")
    # One boundary for all admin routers, for both bearer sessions and CMS actors.
    # An analyst assignment must not be escalated into a write via a second grant
    # or legacy bot rights. Member self-service and authentication are separate.
    admin_handler = route == "/api/v1/admin" or route.startswith("/api/v1/admin/")
    if (
        (admin_handler or is_admin_path)
        and request.method not in {"GET", "HEAD", "OPTIONS"}
        and any(assignment.role == "analyst" for assignment in user.roles)
    ):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")
    if is_external_consultant(user):
        is_credit_path = path == "/api/v1/credit" or path.startswith("/api/v1/credit/")
        if is_admin_path and (request.method, path) != (
            "GET",
            "/api/v1/admin/analytics/consultant",
        ):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden"
            )
        if is_credit_path and not _is_external_consultant_allowed_credit_request(
            request, resolution_kind=resolution_kind
        ):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden"
            )
    limit = authenticated_limit_for_path(path)
    if limit is not None:
        rate_key = authenticated_rate_key(request.url.path, user.id, limit)
        try:
            count = await increment(request.app.state.redis, rate_key, limit.seconds)
        except Exception as error:
            log.warning(
                "authenticated_rate_limit_unavailable request_id=%s route=%s "
                "bucket=%s error_type=%s",
                current_request_id(),
                route,
                authenticated_rate_bucket_for_path(request.url.path) or "api",
                type(error).__name__,
            )
            count = await request.app.state.local_rate_limiter.increment(
                rate_key,
                limit.seconds,
            )
        if count > limit.requests:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many requests",
                headers={"Retry-After": str(limit.seconds)},
            )
    return user


async def get_current_user(
    user: Annotated[AuthenticatedUser, Depends(get_session_user)],
) -> AuthenticatedUser:
    if not user.personal_data_consent.accepted:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Personal data consent required",
        )
    return user


SessionUser = Annotated[AuthenticatedUser, Depends(get_session_user)]
CurrentUser = Annotated[AuthenticatedUser, Depends(get_current_user)]
CurrentToken = Annotated[str, Depends(get_current_token)]


async def get_cms_service_access(
    request: Request,
    cms_token: Annotated[str | None, Header(alias="X-ITAM-CMS-Token")] = None,
) -> bool:
    settings: Settings = request.app.state.settings
    configured = settings.cms_service_token.get_secret_value()
    if not configured:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="CMS service access is not configured",
        )
    if cms_token is None or not secrets.compare_digest(cms_token, configured):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="CMS service authentication failed",
        )
    return True


CmsServiceAccess = Annotated[bool, Depends(get_cms_service_access)]


async def get_cms_actor(
    service_access: CmsServiceAccess,
    repository: Annotated[
        PostgresCmsAuthRepository,
        Depends(get_cms_auth_repository),
    ],
    actor_id: Annotated[int | None, Header(alias="X-ITAM-CMS-Actor-Id")] = None,
) -> CmsActor:
    del service_access
    if actor_id is None or actor_id <= 0:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="CMS actor authentication failed",
        )
    actor = await repository.actor(user_id=actor_id)
    if actor is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")
    return actor


def _cms_permission_dependency(permission: CmsPermission):
    async def dependency(
        actor: Annotated[CmsActor, Depends(get_cms_actor)],
    ) -> int:
        if permission not in actor.permissions:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Forbidden",
            )
        return actor.id

    return dependency


async def get_cms_mentor_actor_id(
    actor: Annotated[CmsActor, Depends(get_cms_actor)],
) -> int:
    if not {"content", "mentorship"}.intersection(actor.permissions):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")
    return actor.id


async def get_cms_actor_id(
    actor: Annotated[CmsActor, Depends(get_cms_actor)],
) -> int:
    return actor.id


CmsActorId = Annotated[int, Depends(get_cms_actor_id)]
CmsContentActorId = Annotated[
    int,
    Depends(_cms_permission_dependency("content")),
]
CmsMentorshipActorId = Annotated[
    int,
    Depends(_cms_permission_dependency("mentorship")),
]
CmsAnalyticsActorId = Annotated[
    int,
    Depends(_cms_permission_dependency("analytics")),
]
CmsMentorActorId = Annotated[int, Depends(get_cms_mentor_actor_id)]
