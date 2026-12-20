from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from bot.settings import Settings
from web.dependencies import CurrentUser, get_settings


router = APIRouter(prefix="/api/v1", tags=["config"])


class FeatureFlags(BaseModel):
    leaderboard: bool
    bonus_points: bool
    manual_checkin: bool
    limited_applications: bool
    analytics: bool


@router.get("/config/features", response_model=FeatureFlags)
async def features(
    user: CurrentUser,
    settings: Annotated[Settings, Depends(get_settings)],
) -> FeatureFlags:
    return FeatureFlags(
        leaderboard=settings.feature_leaderboard_enabled,
        bonus_points=settings.feature_bonus_points_enabled,
        manual_checkin=settings.feature_manual_checkin_enabled,
        limited_applications=settings.feature_limited_applications_enabled,
        analytics=settings.feature_analytics_enabled,
    )
