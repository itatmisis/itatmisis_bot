from __future__ import annotations

import unittest
import re
from types import SimpleNamespace
from unittest.mock import AsyncMock
from datetime import UTC, datetime, timedelta
from pathlib import Path

from pydantic import ValidationError

from bot.handlers.common import mini_app_deep_link
from utils.links import (
    get_event_application_link,
    get_event_mini_app_link,
    get_event_open_link,
    get_event_registration_link,
)
from bot.middlewares.analytics import classify_bot_update, normalize_bot_action
from bot.settings import Settings
from community.campaigns import CampaignCreate
from community.attribution import (
    ActivityAttribution,
    ActivityTypeSummary,
    AttributionCatalog,
    OrganizationUnitSummary,
    SemesterSummary,
)
from community.knowledge import KnowledgeArticleCreate, KnowledgeArticleUpdate
from community.models import AuthenticatedUser, RoleAssignment
from community.tracking import (
    ANALYTICS_EVENT_NAMES,
    AnalyticsEventCreate,
    UnknownAnalyticsEventError,
)
from web.app import cache_control_for_path, create_app
from web.dependencies import get_session_user
from web.rate_limit import (
    LocalRateLimiter,
    authenticated_limit_for_path,
    authenticated_rate_key,
    increment,
    limit_for_path,
    rate_bucket_for_path,
    request_identity,
)
from fastapi import HTTPException
from starlette.requests import Request
from fastapi.security import HTTPAuthorizationCredentials
from web.routes.admin_analytics import csv_cell
from web.routes.admin_broadcasts import BroadcastPreflightCreate
from web.routes.cms import _ensure_cms_attribution
from aiogram.types import Update


def settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "bot_token": "123456:TEST_TOKEN",
        "bot_name": "itam",
        "postgres_host": "postgres",
        "postgres_db": "itam",
        "postgres_password": "password",
        "postgres_user": "itam",
        "redis_host": "redis",
        "secret": "a-secure-test-secret-with-32-bytes",
        "community_owner_ids": "42, 99,42",
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)  # type: ignore[arg-type]


class CommunityPlatformUtilityTests(unittest.TestCase):
    def test_versioned_consent_document_is_immutable(self) -> None:
        self.assertEqual(
            cache_control_for_path(
                "/legal/consent-personal-data/2026-08-26-v2"
            ),
            "public, max-age=31536000, immutable",
        )

    def test_bot_actions_are_classified_without_entity_identifiers(self) -> None:
        self.assertEqual(normalize_bot_action("event:open:12345"), "event:open:id")
        self.assertEqual(normalize_bot_action("/start@itam_bot"), "start")
        callback = Update.model_validate(
            {
                "update_id": 71,
                "callback_query": {
                    "id": "callback-1",
                    "from": {"id": 42, "is_bot": False, "first_name": "Test"},
                    "chat_instance": "instance",
                    "data": "event:open:12345",
                },
            }
        )
        self.assertEqual(
            classify_bot_update(callback),
            ("bot_button_clicked", "event:open:id", None),
        )

    def test_bot_start_is_a_distinct_usage_action(self) -> None:
        update = Update.model_validate(
            {
                "update_id": 72,
                "message": {
                    "message_id": 1,
                    "date": 1_700_000_000,
                    "chat": {"id": 42, "type": "private"},
                    "from": {"id": 42, "is_bot": False, "first_name": "Test"},
                    "text": "/start source-code",
                },
            }
        )
        self.assertEqual(classify_bot_update(update), ("bot_started", "start", None))

    def test_frontend_analytics_literals_match_backend_contract(self) -> None:
        frontend = Path(__file__).parents[1] / "frontend" / "src"
        used: set[str] = set()
        for source in frontend.rglob("*.tsx"):
            used.update(
                re.findall(r'api\.track\(["\']([a-z0-9_]+)["\']', source.read_text())
            )
        self.assertTrue(used)
        self.assertEqual(used - ANALYTICS_EVENT_NAMES, set())
        self.assertIn("mentor_opened", used)
        self.assertIn("checkin_attempted", used)

    def test_unknown_or_sensitive_analytics_payload_is_rejected(self) -> None:
        event = AnalyticsEventCreate(event_name="unknown_frontend_event")
        with self.assertRaises(UnknownAnalyticsEventError):
            event.ensure_known_event()
        with self.assertRaises(ValueError):
            AnalyticsEventCreate(
                event_name="event_opened",
                properties={"init_data": "secret"},
            )

    def test_owner_bootstrap_ids_are_explicit_and_deduplicated(self) -> None:
        self.assertEqual(settings().owner_ids(), {42, 99})
        with self.assertRaises(ValueError):
            settings(community_owner_ids="-1").owner_ids()

    def test_deep_link_preserves_existing_query(self) -> None:
        self.assertEqual(
            mini_app_deep_link("https://example.org/app/?source=bot", "event", "7"),
            "https://example.org/app/?source=bot&event=7",
        )

    def test_event_registration_link_uses_safe_start_payload(self) -> None:
        self.assertEqual(
            get_event_registration_link("@itatmisis_bot", 17),
            "https://t.me/itatmisis_bot?start=register_17",
        )
        with self.assertRaises(ValueError):
            get_event_registration_link("itatmisis_bot", 0)

    def test_event_mini_app_link_uses_startapp_payload(self) -> None:
        self.assertEqual(
            get_event_mini_app_link("@itatmisis_bot", 17, "community"),
            "https://t.me/itatmisis_bot/community?startapp=event_17",
        )
        self.assertEqual(
            get_event_mini_app_link("@itatmisis_bot", 17),
            "https://t.me/itatmisis_bot?start=event_17",
        )

    def test_event_application_link_opens_form_directly(self) -> None:
        self.assertEqual(
            get_event_application_link("@itatmisis_bot", 17, "community"),
            "https://t.me/itatmisis_bot/community?startapp=apply_17",
        )
        self.assertEqual(
            get_event_application_link("@itatmisis_bot", 17),
            "https://t.me/itatmisis_bot?start=register_17",
        )

    def test_event_open_link_uses_reliable_bot_start_payload(self) -> None:
        self.assertEqual(
            get_event_open_link("@itatmisis_bot", 17),
            "https://t.me/itatmisis_bot?start=event_17",
        )

    def test_csv_cells_neutralize_spreadsheet_formulas(self) -> None:
        self.assertEqual(csv_cell("=IMPORTXML(...)"), "'=IMPORTXML(...)")
        self.assertEqual(csv_cell("Normal event"), "Normal event")

    def test_sensitive_endpoints_have_stricter_rate_limits(self) -> None:
        self.assertEqual(limit_for_path("/api/v1/auth/telegram").requests, 1500)  # type: ignore[union-attr]
        self.assertEqual(limit_for_path("/api/v1/events").requests, 12_000)  # type: ignore[union-attr]
        self.assertEqual(authenticated_limit_for_path("/api/v1/attendance/check-in").requests, 20)  # type: ignore[union-attr]
        self.assertEqual(authenticated_limit_for_path("/api/v1/me/feedback").requests, 10)  # type: ignore[union-attr]
        self.assertEqual(authenticated_limit_for_path("/api/v1/analytics/events").requests, 1200)  # type: ignore[union-attr]
        self.assertEqual(rate_bucket_for_path("/api/v1/me/feedback"), "feedback")
        self.assertIsNone(limit_for_path("/health/live"))
        self.assertEqual(rate_bucket_for_path("/api/v1/admin/events/17"), "admin")
        self.assertEqual(rate_bucket_for_path("/api/v1/admin/events/99"), "admin")

    def test_authenticated_users_receive_independent_rate_limit_buckets(self) -> None:
        limit = authenticated_limit_for_path("/api/v1/events")
        assert limit is not None
        first = authenticated_rate_key("/api/v1/events", 101, limit)
        second = authenticated_rate_key("/api/v1/events", 202, limit)
        self.assertNotEqual(first, second)
        self.assertEqual(first, "web-user-rate:api:user:101:60")

    def test_authenticated_user_bucket_does_not_depend_on_ip(self) -> None:
        limit = authenticated_limit_for_path("/api/v1/analytics/events")
        assert limit is not None
        self.assertEqual(
            authenticated_rate_key("/api/v1/analytics/events", 42, limit),
            "web-user-rate:analytics.events:user:42:60",
        )

    def test_trusted_proxy_uses_real_visitor_for_rate_limit(self) -> None:
        request = Request(
            {
                "type": "http",
                "method": "GET",
                "path": "/api/v1/public/showcase",
                "headers": [(b"x-forwarded-for", b"203.0.113.8, 172.21.0.3")],
                "client": ("172.21.0.3", 41234),
                "server": ("localhost", 80),
                "scheme": "http",
                "query_string": b"",
            }
        )
        self.assertEqual(
            request_identity(request, ["172.16.0.0/12"]),
            "ip:203.0.113.8",
        )

    def test_untrusted_peer_cannot_spoof_forwarded_address(self) -> None:
        request = Request(
            {
                "type": "http",
                "method": "GET",
                "path": "/api/v1/public/showcase",
                "headers": [(b"x-forwarded-for", b"203.0.113.8")],
                "client": ("198.51.100.4", 41234),
                "server": ("localhost", 80),
                "scheme": "http",
                "query_string": b"",
            }
        )
        self.assertEqual(
            request_identity(request, ["172.16.0.0/12"]),
            "ip:198.51.100.4",
        )

    def test_unverified_credentials_cannot_rotate_rate_limit_bucket(self) -> None:
        request = Request(
            {
                "type": "http",
                "method": "POST",
                "path": "/api/v1/auth/telegram",
                "headers": [
                    (b"authorization", b"Bearer attacker-controlled"),
                    (b"x-itam-cms-token", b"also-attacker-controlled"),
                ],
                "client": ("198.51.100.4", 41234),
                "server": ("localhost", 80),
                "scheme": "http",
                "query_string": b"",
            }
        )
        self.assertEqual(request_identity(request), "ip:198.51.100.4")

    def test_client_supplied_xff_prefix_cannot_bypass_proxy_identity(self) -> None:
        request = Request(
            {
                "type": "http",
                "method": "GET",
                "path": "/api/v1/auth/telegram",
                "headers": [
                    (b"x-forwarded-for", b"192.0.2.44, 203.0.113.8, 172.21.0.3")
                ],
                "client": ("172.21.0.4", 41234),
                "server": ("localhost", 80),
                "scheme": "http",
                "query_string": b"",
            }
        )
        self.assertEqual(
            request_identity(request, ["172.16.0.0/12"]),
            "ip:203.0.113.8",
        )

    def test_mini_app_cache_policy_separates_html_and_hashed_assets(self) -> None:
        self.assertEqual(cache_control_for_path("/app/"), "no-cache")
        self.assertEqual(
            cache_control_for_path("/app/telegram-bootstrap.js"), "no-cache"
        )
        self.assertEqual(
            cache_control_for_path("/app/telegram-web-app.js"), "no-cache"
        )
        self.assertEqual(cache_control_for_path("/app/boot-recovery.js"), "no-cache")
        self.assertEqual(cache_control_for_path("/app/assets/index.js"), "no-cache")
        self.assertEqual(
            cache_control_for_path("/app/assets/index-a1b2c3.js"),
            "public, max-age=31536000, immutable",
        )
        self.assertEqual(cache_control_for_path("/api/v1/events"), "no-store")

    def test_campaign_requires_timezone_and_valid_interval(self) -> None:
        now = datetime(2026, 9, 1, tzinfo=UTC)
        campaign = CampaignCreate(
            community_id=1,
            slug="festival",
            title="Festival",
            starts_at=now,
            ends_at=now + timedelta(days=14),
        )
        self.assertEqual(campaign.slug, "festival")
        with self.assertRaises(ValueError):
            CampaignCreate(
                community_id=1,
                slug="festival-two",
                title="Festival",
                starts_at=now,
                ends_at=now,
            )

    def test_event_registrant_preflight_requires_exact_event_scope(self) -> None:
        payload = BroadcastPreflightCreate(
            audience="event_registrants",
            event_id=7,
            occurrence_id=11,
        )
        self.assertEqual(payload.event_id, 7)
        self.assertEqual(payload.occurrence_id, 11)
        with self.assertRaises(ValueError):
            BroadcastPreflightCreate(audience="event_registrants")
        with self.assertRaises(ValueError):
            BroadcastPreflightCreate(audience="all", event_id=7, occurrence_id=11)

    def test_app_registers_user_admin_and_health_routes(self) -> None:
        app = create_app(settings=settings(), pool=object())
        paths = {getattr(route, "path", None) for route in app.routes}
        paths.update(app.openapi()["paths"])
        for path in (
            "/api/v1/events",
            "/api/v1/admin/events",
            "/api/v1/admin/events/{event_id}/registration-link",
            "/api/v1/admin/analytics/summary",
            "/api/v1/auth/telegram",
            "/api/v1/public/showcase",
            "/api/v1/public/showcase/pages/{page_slug}",
            "/api/v1/mentors",
            "/api/v1/admin/mentors",
            "/api/v1/cms/knowledge/articles",
            "/api/v1/cms/mentors",
            "/health/ready",
            "/",
        ):
            self.assertIn(path, paths)

    def test_article_summary_accepts_complete_authored_copy_or_rejects_it(self) -> None:
        text = "ю" * 2_000
        values = {
            "section_id": 1,
            "slug": "material",
            "title": "Материал",
            "article_type": "help",
        }
        for model, fields in (
            (KnowledgeArticleCreate, values),
            (KnowledgeArticleUpdate, {}),
        ):
            self.assertEqual(
                model.model_validate({**fields, "summary": text}).summary, text
            )
            with self.assertRaises(ValidationError):
                model.model_validate({**fields, "summary": text + "я"})

    def test_article_update_accepts_legacy_club_slug(self) -> None:
        payload = KnowledgeArticleUpdate(slug="robot_club")

        self.assertEqual(payload.slug, "robot_club")

    def test_cms_supplies_safe_attribution_when_publishing_native_content(self) -> None:
        payload = KnowledgeArticleUpdate(title="Программа менторства")
        catalog = AttributionCatalog(
            units=[
                OrganizationUnitSummary(
                    id=7,
                    slug="itam",
                    title="ITAM",
                    unit_type="platform_unit",
                    lifecycle_status="active",
                )
            ],
            activity_types=[
                ActivityTypeSummary(id=7, slug="mentorship", title="Менторство")
            ],
            semesters=[
                SemesterSummary(
                    id=1,
                    slug="2026-autumn",
                    title="Осенний семестр 2026",
                    status="active",
                )
            ],
        )
        _ensure_cms_attribution(
            payload,
            article_type="opportunity",
            article_slug="programma-mentorstva",
            current=ActivityAttribution(),
            catalog=catalog,
        )
        self.assertEqual(payload.activity_origin, "own")
        self.assertEqual(payload.activity_type_id, 7)
        self.assertEqual(payload.semester_id, 1)
        self.assertEqual(payload.lead_club_id, 7)


class RateLimitWindowTests(unittest.IsolatedAsyncioTestCase):
    async def test_local_rate_limit_fallback_is_not_fail_open(self) -> None:
        limiter = LocalRateLimiter()
        self.assertEqual(await limiter.increment("auth:visitor", 60), 1)
        self.assertEqual(await limiter.increment("auth:visitor", 60), 2)

    async def test_counter_uses_atomic_fixed_window_script(self) -> None:
        redis = AsyncMock()
        redis.eval.return_value = 2
        self.assertEqual(await increment(redis, "key", 60), 2)
        script = redis.eval.await_args.args[0]
        self.assertIn("if count == 1", script)
        self.assertIn("EXPIRE", script)

    async def test_session_user_limit_uses_verified_user_not_ip_or_token(self) -> None:
        redis = AsyncMock()
        redis.eval.return_value = 1
        app = SimpleNamespace(
            state=SimpleNamespace(
                redis=redis,
                local_rate_limiter=LocalRateLimiter(),
            )
        )
        request = Request(
            {
                "type": "http",
                "method": "GET",
                "path": "/api/v1/events",
                "headers": [],
                "client": ("198.51.100.4", 41234),
                "server": ("localhost", 80),
                "scheme": "http",
                "query_string": b"",
                "app": app,
            }
        )
        auth_service = AsyncMock()
        auth_service.resolve.return_value = AuthenticatedUser(
            id=42,
            first_name="Test",
        )

        user = await get_session_user(
            request,
            HTTPAuthorizationCredentials(scheme="Bearer", credentials="secret-token"),
            auth_service,
            AsyncMock(),
        )

        self.assertEqual(user.id, 42)
        rate_key = redis.eval.await_args.args[2]
        self.assertEqual(rate_key, "web-user-rate:api:user:42:60")
        self.assertNotIn("198.51.100.4", rate_key)
        self.assertNotIn("secret-token", rate_key)

    async def test_external_consultant_allowed_student_credit_routes(self) -> None:
        redis = AsyncMock()
        redis.eval = AsyncMock(return_value=1)
        app = SimpleNamespace(
            state=SimpleNamespace(
                redis=redis,
                local_rate_limiter=LocalRateLimiter(),
            )
        )
        consultant = AuthenticatedUser(
            id=777001,
            first_name="Consultant",
            roles=[
                RoleAssignment(
                    role="external_consultant", scope_type="community", scope_id=1
                )
            ],
        )
        auth_service = AsyncMock()
        auth_service.resolve.return_value = consultant
        sample_uuid = "11111111-2222-3333-4444-555555555555"

        allowed_cases = [
            ("GET", "/api/v1/admin/analytics/consultant", b""),
            ("GET", "/api/v1/credit/bootstrap", b""),
            ("GET", "/api/v1/credit/selection-summary", b""),
            ("GET", "/api/v1/credit/selection/trial", b""),
            ("POST", "/api/v1/credit/selection/trial/subjects", b""),
            ("POST", "/api/v1/credit/logout", b""),
            ("GET", "/api/v1/credit/records", b""),
            ("GET", "/api/v1/credit/records", b"staff=false&campaign_id=1"),
            ("GET", f"/api/v1/credit/records/{sample_uuid}", b""),
            ("GET", f"/api/v1/credit/records/{sample_uuid}", b"staff=false&version=1"),
            ("POST", "/api/v1/credit/achievements", b""),
            ("POST", "/api/v1/credit/subjects", b""),
            ("POST", "/api/v1/credit/subjects", b"imported=false"),
            ("POST", f"/api/v1/credit/records/{sample_uuid}/files", b"category=diploma&filename=a.pdf"),
            ("GET", f"/api/v1/credit/files/{sample_uuid}", b""),
            ("GET", "/api/v1/credit/catalog/competition", b"campaign_id=1"),
            ("GET", "/api/v1/credit/catalog/course", b"campaign_id=1"),
            ("POST", "/api/v1/credit/catalog/competition", b"campaign_id=1&verified=false"),
            ("POST", "/api/v1/credit/catalog/course", b"campaign_id=1&verified=false"),
        ]
        for method, path, query_string in allowed_cases:
            request = Request(
                {
                    "type": "http",
                    "method": method,
                    "path": path,
                    "headers": [],
                    "client": ("198.51.100.4", 41234),
                    "server": ("localhost", 80),
                    "scheme": "http",
                    "query_string": query_string,
                    "app": app,
                }
            )
            user = await get_session_user(
                request,
                HTTPAuthorizationCredentials(scheme="Bearer", credentials="tok"),
                auth_service,
                AsyncMock(),
            )
            self.assertEqual(user.id, 777001, (method, path, query_string))

    async def test_external_consultant_blocked_staff_credit_and_admin_routes(self) -> None:
        redis = AsyncMock()
        redis.eval = AsyncMock(return_value=1)
        app = SimpleNamespace(
            state=SimpleNamespace(
                redis=redis,
                local_rate_limiter=LocalRateLimiter(),
            )
        )
        consultant = AuthenticatedUser(
            id=777001,
            first_name="Consultant",
            roles=[
                RoleAssignment(
                    role="external_consultant", scope_type="community", scope_id=1
                )
            ],
        )
        auth_service = AsyncMock()
        auth_service.resolve.return_value = consultant
        sample_uuid = "11111111-2222-3333-4444-555555555555"

        blocked_cases = [
            ("GET", "/api/v1/admin", b""),
            ("GET", "/api/v1/admin/events", b""),
            ("POST", "/api/v1/admin/analytics/consultant", b""),
            ("GET", "/api/v1/credit", b""),
            ("GET", "/api/v1/credit/records", b"staff=true"),
            ("GET", "/api/v1/credit/records", b"staff=1"),
            ("GET", "/api/v1/credit/records", b"staff=false&staff=true"),
            ("GET", "/api/v1/credit/records", b"staff=unexpected"),
            ("GET", "/api/v1/credit/records", f"student_id={sample_uuid}".encode()),
            ("GET", f"/api/v1/credit/records/{sample_uuid}", b"staff=true"),
            ("GET", f"/api/v1/credit/records/{sample_uuid}", b"staff=false&staff=1"),
            ("POST", "/api/v1/credit/subjects", b"imported=true"),
            ("POST", "/api/v1/credit/subjects", b"imported=false&imported=1"),
            ("POST", "/api/v1/credit/catalog/course", b"campaign_id=1&verified=true"),
            ("POST", "/api/v1/credit/catalog/course", f"campaign_id=1&catalog_id={sample_uuid}".encode()),
            ("POST", "/api/v1/credit/catalog/other", b"campaign_id=1"),
            ("POST", f"/api/v1/credit/records/{sample_uuid}/review", b""),
            ("POST", f"/api/v1/credit/records/{sample_uuid}/check", b""),
            ("POST", f"/api/v1/credit/records/{sample_uuid}/preliminary", b""),
            ("POST", f"/api/v1/credit/records/{sample_uuid}/reopen", b""),
            ("GET", "/api/v1/credit/campaigns/1/selection-preview", b""),
            ("POST", "/api/v1/credit/campaigns/1/selection-trial", b""),
            ("POST", "/api/v1/credit/campaigns", b""),
            ("POST", "/api/v1/credit/campaigns/1/gate", b""),
            ("GET", "/api/v1/credit/access", b""),
            ("POST", "/api/v1/credit/access", b""),
            ("GET", "/api/v1/credit/staff-users", b""),
            ("GET", "/api/v1/credit/students", b""),
            ("POST", f"/api/v1/credit/students/{sample_uuid}", b""),
            ("POST", f"/api/v1/credit/students/{sample_uuid}/merge", b""),
            ("POST", "/api/v1/credit/imports/preview", b"filename=list.xlsx"),
            ("POST", "/api/v1/credit/imports", b""),
            ("GET", "/api/v1/credit/imports/source/" + "a" * 64, b""),
            ("GET", "/api/v1/credit/exports", b"campaign_id=1"),
            ("POST", "/api/v1/credit/exports", b""),
            ("GET", f"/api/v1/credit/exports/{sample_uuid}/download", b""),
            ("POST", f"/api/v1/credit/exports/{sample_uuid}/retry", b""),
            ("GET", "/api/v1/credit/notifications", b""),
            ("POST", "/api/v1/credit/notifications/1/retry", b""),
        ]
        for method, path, query_string in blocked_cases:
            request = Request(
                {
                    "type": "http",
                    "method": method,
                    "path": path,
                    "headers": [],
                    "client": ("198.51.100.4", 41234),
                    "server": ("localhost", 80),
                    "scheme": "http",
                    "query_string": query_string,
                    "app": app,
                }
            )
            with self.assertRaises(HTTPException, msg=(method, path, query_string)) as ctx:
                await get_session_user(
                    request,
                    HTTPAuthorizationCredentials(scheme="Bearer", credentials="tok"),
                    auth_service,
                    AsyncMock(),
                )
            self.assertEqual(ctx.exception.status_code, 403, (method, path, query_string))


if __name__ == "__main__":
    unittest.main()
