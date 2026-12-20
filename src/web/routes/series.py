from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status

from community.series import SeriesService, SeriesType, SeriesView
from web.dependencies import CurrentUser, get_series_service


router = APIRouter(prefix="/api/v1/series", tags=["series"])


@router.get("", response_model=list[SeriesView])
async def list_series(
    user: CurrentUser,
    service: Annotated[SeriesService, Depends(get_series_service)],
    community_id: int = Query(default=1, gt=0),
    series_type: SeriesType | None = None,
) -> list[SeriesView]:
    return await service.repository.list_series(
        user_id=user.id,
        community_id=community_id,
        series_type=series_type,
    )


@router.get("/{series_id}", response_model=SeriesView)
async def get_series(
    series_id: int,
    user: CurrentUser,
    service: Annotated[SeriesService, Depends(get_series_service)],
) -> SeriesView:
    result = await service.repository.get_series(series_id=series_id, user_id=user.id)
    if result is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Series not found"
        )
    return result
