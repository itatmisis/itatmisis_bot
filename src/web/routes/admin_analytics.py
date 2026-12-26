from __future__ import annotations

from typing import Annotated, Literal
import csv
from io import StringIO

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status

from community.access import ResourceScope, has_permission
from bot.settings import Settings
from community.analytics import (
    AnalyticsSummary,
    ConsultantDashboard,
    UsageAnalyticsDashboard,
)
from repositories.community import PostgresAnalyticsRepository
from web.analytics_period import PeriodFilter, analytics_period_filter
from web.dependencies import CurrentUser, get_analytics_repository, get_settings


router = APIRouter(prefix="/api/v1/admin/analytics", tags=["admin-analytics"])


def require_analytics_permission(
    user: CurrentUser,
    settings: Settings,
    community_id: int,
    campaign_id: int | None,
) -> None:
    if not settings.feature_analytics_enabled:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Disabled")
    if not has_permission(
        user,
        "analytics.read",
        ResourceScope(community_id=community_id, campaign_id=campaign_id),
    ):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")


def csv_cell(value: object) -> object:
    if isinstance(value, str) and value.startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


@router.get("/consultant", response_model=ConsultantDashboard)
async def consultant_dashboard(
    user: CurrentUser,
    repository: Annotated[
        PostgresAnalyticsRepository, Depends(get_analytics_repository)
    ],
) -> ConsultantDashboard:
    if not has_permission(
        user, "consultant.dashboard.read", ResourceScope(community_id=1)
    ):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")
    return await repository.consultant_dashboard()


@router.get("/usage", response_model=UsageAnalyticsDashboard)
async def usage_analytics(
    user: CurrentUser,
    repository: Annotated[
        PostgresAnalyticsRepository, Depends(get_analytics_repository)
    ],
    settings: Annotated[Settings, Depends(get_settings)],
    period: Annotated[PeriodFilter, Depends(analytics_period_filter)],
    community_id: int = Query(default=1, gt=0),
    surface: Literal["bot", "mini_app"] | None = None,
) -> UsageAnalyticsDashboard:
    require_analytics_permission(user, settings, community_id, None)
    return await repository.usage_dashboard(
        community_id=community_id,
        days=period.days or 30,
        from_at=period.from_at,
        to_at=period.to_at,
        surface=surface,
    )


@router.get("/summary", response_model=AnalyticsSummary)
async def analytics_summary(
    user: CurrentUser,
    repository: Annotated[
        PostgresAnalyticsRepository, Depends(get_analytics_repository)
    ],
    settings: Annotated[Settings, Depends(get_settings)],
    period: Annotated[PeriodFilter, Depends(analytics_period_filter)],
    community_id: int = Query(default=1, gt=0),
    campaign_id: int | None = Query(default=None, gt=0),
) -> AnalyticsSummary:
    require_analytics_permission(user, settings, community_id, campaign_id)
    return await repository.summary(
        community_id=community_id,
        campaign_id=campaign_id,
        days=period.days or "all",
        from_at=period.from_at,
        to_at=period.to_at,
    )


@router.get("/events.csv", response_class=Response)
async def analytics_csv(
    user: CurrentUser,
    repository: Annotated[
        PostgresAnalyticsRepository, Depends(get_analytics_repository)
    ],
    settings: Annotated[Settings, Depends(get_settings)],
    community_id: int = Query(default=1, gt=0),
    campaign_id: int | None = Query(default=None, gt=0),
    activity_origin: Literal["own", "partner", "external", "unknown"] | None = None,
    activity_type_id: int | None = Query(default=None, gt=0),
    club_id: int | None = Query(default=None, gt=0),
    club_role: Literal["any", "lead", "participant"] = "any",
    partner_id: int | None = Query(default=None, gt=0),
) -> Response:
    require_analytics_permission(user, settings, community_id, campaign_id)
    summary = await repository.summary(
        community_id=community_id,
        campaign_id=campaign_id,
    )
    output = StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(
        [
            "event_id",
            "title",
            "views",
            "activity_origin",
            "activity_type",
            "lead_club",
            "planned",
            "applications",
            "approved",
            "attended",
            "no_show",
        ]
    )
    events = summary.events
    if activity_origin is not None:
        events = [item for item in events if item.activity_origin == activity_origin]
    if activity_type_id is not None:
        events = [item for item in events if item.activity_type_id == activity_type_id]
    if club_id is not None:
        if club_role == "lead":
            events = [item for item in events if item.lead_club_id == club_id]
        elif club_role == "participant":
            events = [item for item in events if club_id in item.participating_club_ids]
        else:
            events = [
                item
                for item in events
                if item.lead_club_id == club_id
                or club_id in item.participating_club_ids
            ]
    if partner_id is not None:
        events = [item for item in events if partner_id in item.partner_ids]
    for event in events:
        writer.writerow(
            [
                event.event_id,
                csv_cell(event.title),
                event.views,
                event.activity_origin,
                csv_cell(event.activity_type or ""),
                csv_cell(event.lead_club or ""),
                event.planned,
                event.applications,
                event.approved,
                event.attended,
                event.no_show,
            ]
        )
    return Response(
        content="\ufeff" + output.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": "attachment; filename=itam-event-analytics.csv",
            "X-Content-Type-Options": "nosniff",
        },
    )
