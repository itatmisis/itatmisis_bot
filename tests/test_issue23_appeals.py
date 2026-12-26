from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from community.events import EventService, EventSummary, OccurrenceView
from community.models import AuthenticatedUser, PersonalDataConsentStatus, PublicProfile
from repositories.community.events import PostgresEventRepository
from web.dependencies import get_current_user, get_event_service
from web.routes.events import router


def _sample_user(user_id: int = 42) -> AuthenticatedUser:
    return AuthenticatedUser(
        id=user_id,
        first_name="Igor",
        last_name=None,
        username="igor",
        language_code="ru",
        photo_url=None,
        is_admin=False,
        roles=[],
        legacy_rights=[],
        personal_data_consent=PersonalDataConsentStatus(
            accepted=True,
            required_version="2026-08-26-v2",
            accepted_version="2026-08-26-v2",
            accepted_at=datetime.now(UTC),
            source="mini_app_onboarding",
            document_url="https://itatmisis.ru/community/legal/consent-personal-data/2026-08-26-v2",
        ),
        profile=PublicProfile(
            public_name="Igor",
            fio="Игорь Глуховский",
            educational_group="ББИ-26-6-2",
            bio=None,
            communication_topics=[],
            looking_for=[],
            can_help_with=[],
            mentor=False,
            is_alumni=False,
            public_profile=True,
            public_profile_decided=True,
            public_achievements=True,
        ),
    )


def _sample_event_row(occurrence_id: int = 501) -> dict[str, Any]:
    now = datetime.now(UTC)
    return {
        "id": 10,
        "community_id": 1,
        "campaign_id": None,
        "series_id": 7,
        "series_type": "course",
        "series_title": "Backend Go",
        "slug": "go-lesson-2",
        "title": "Занятие 2",
        "summary": "Горутины и каналы",
        "cover_image_url": None,
        "event_type": "event",
        "participation_policy": "open",
        "capacity": None,
        "capacity_unit": "people",
        "approved_places": 0,
        "remaining_capacity": None,
        "approval_required": False,
        "waitlist_enabled": False,
        "registration_open": True,
        "alumni_relevant": False,
        "hidden_from_public": False,
        "status": "published",
        "activity_origin": "own",
        "activity_type_id": None,
        "activity_type_title": None,
        "semester_id": None,
        "semester_title": None,
        "lead_club_id": None,
        "participating_club_ids": [],
        "unit_ids": [],
        "unit_slugs": [],
        "unit_titles": [],
        "unit_types": [],
        "unit_statuses": [],
        "unit_logo_urls": [],
        "unit_canonical_urls": [],
        "partner_ids": [],
        "partner_slugs": [],
        "partner_titles": [],
        "partner_types": [],
        "partner_urls": [],
        "partner_statuses": [],
        "occurrence_id": occurrence_id,
        "starts_at": now - timedelta(days=3, hours=2),
        "ends_at": now - timedelta(days=3),
        "place_name": "К-210",
        "place_details": "",
        "occurrence_status": "completed",
        "change_note": None,
        "planned": True,
        "attended": False,
    }


class _FakePool:
    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self.rows = rows
        self.calls: list[tuple[str, tuple[Any, ...]]] = []

    async def fetch(self, sql: str, *args: Any) -> list[dict[str, Any]]:
        self.calls.append((sql, args))
        return self.rows


def test_past_appeal_occurrences_sql_covers_missed_eligible_past_sessions() -> None:
    sql = PostgresEventRepository._past_appeal_occurrences_sql()

    assert "occurrence.status <> 'cancelled'" in sql
    assert "e.status IN ('published', 'archived')" in sql
    assert "occurrence.ends_at < CURRENT_TIMESTAMP" in sql
    assert "make_interval(days => $2::int)" in sql
    assert "attendance.status = 'confirmed'" in sql
    assert "FROM event_plans plan" in sql
    assert "FROM event_applications application" in sql
    assert "FROM content_subscriptions subscription" in sql
    assert "subscription.target_type = 'series'" in sql
    assert "revoked_attendance.status = 'revoked'" in sql
    assert "e.participation_policy = 'open'" in sql
    assert "ORDER BY occurrence.starts_at DESC, occurrence.id DESC" in sql


@pytest.mark.asyncio
async def test_repository_list_past_appeal_occurrences_maps_rows_and_clamps_bounds() -> None:
    pool = _FakePool([_sample_event_row(occurrence_id=777)])
    repo = PostgresEventRepository(pool)  # type: ignore[arg-type]

    items = await repo.list_past_appeal_occurrences(user_id=42, days=999, limit=500)

    assert len(items) == 1
    assert items[0].title == "Занятие 2"
    assert items[0].series_title == "Backend Go"
    assert items[0].next_occurrence is not None
    assert items[0].next_occurrence.id == 777
    assert items[0].next_occurrence.attended is False
    assert items[0].next_occurrence.planned is True
    assert pool.calls[0][1] == (42, 180, 200)

    await repo.list_past_appeal_occurrences(user_id=42, days=0, limit=0)
    assert pool.calls[1][1] == (42, 1, 1)


def test_route_me_appeal_occurrences_forwards_days_and_validates_range() -> None:
    now = datetime.now(UTC)
    expected = [
        EventSummary(
            id=10,
            community_id=1,
            series_id=7,
            series_type="course",
            series_title="Backend Go",
            slug="go-lesson-2",
            title="Занятие 2",
            summary="Горутины",
            event_type="event",
            participation_policy="open",
            status="published",
            next_occurrence=OccurrenceView(
                id=501,
                starts_at=now - timedelta(days=2, hours=2),
                ends_at=now - timedelta(days=2),
                place_name="К-210",
                place_details="",
                status="completed",
                planned=True,
                attended=False,
            ),
        )
    ]

    class _StubRepo:
        def __init__(self) -> None:
            self.seen: list[tuple[int, int]] = []

        async def list_past_appeal_occurrences(
            self, *, user_id: int, days: int = 60, limit: int = 100
        ) -> list[EventSummary]:
            self.seen.append((user_id, days))
            return expected

    stub_repo = _StubRepo()
    service = EventService(repository=stub_repo, audit=None)  # type: ignore[arg-type]

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_current_user] = lambda: _sample_user(42)
    app.dependency_overrides[get_event_service] = lambda: service

    client = TestClient(app)
    res = client.get("/api/v1/me/appeal-occurrences?days=30")
    assert res.status_code == 200
    payload = res.json()
    assert len(payload) == 1
    assert payload[0]["series_title"] == "Backend Go"
    assert payload[0]["next_occurrence"]["id"] == 501
    assert stub_repo.seen == [(42, 30)]

    assert client.get("/api/v1/me/appeal-occurrences?days=0").status_code == 422
    assert client.get("/api/v1/me/appeal-occurrences?days=181").status_code == 422


def test_route_me_appeal_occurrences_returns_empty_for_repo_without_method() -> None:
    class _MinimalRepo:
        pass

    service = EventService(repository=_MinimalRepo(), audit=None)  # type: ignore[arg-type]

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_current_user] = lambda: _sample_user(42)
    app.dependency_overrides[get_event_service] = lambda: service

    client = TestClient(app)
    res = client.get("/api/v1/me/appeal-occurrences")
    assert res.status_code == 200
    assert res.json() == []
