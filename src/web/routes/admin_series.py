from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status

from community.access import (
    ResourceScope,
    can_use_club_attribution,
    has_permission,
)
from community.series import (
    SeriesCreate,
    SeriesPublicationResult,
    SeriesService,
    SeriesUpdate,
    SeriesView,
)
from web.dependencies import CurrentUser, get_series_service


router = APIRouter(prefix="/api/v1/admin/series", tags=["admin-series"])


@router.get("", response_model=list[SeriesView])
async def list_admin_series(
    user: CurrentUser,
    service: Annotated[SeriesService, Depends(get_series_service)],
    community_id: int = 1,
) -> list[SeriesView]:
    broad_access = has_permission(
        user,
        "events.read",
        ResourceScope(community_id=community_id),
    )
    series = await service.repository.list_series(
        user_id=user.id,
        community_id=community_id,
        series_type=None,
        include_unpublished=True,
    )
    if broad_access:
        return series
    return [
        item
        for item in series
        if has_permission(
            user,
            "events.read",
            ResourceScope(
                community_id=community_id,
                series_id=item.id,
                club_id=item.attribution.lead_club_id,
            ),
        )
    ]


@router.post("", response_model=SeriesView, status_code=status.HTTP_201_CREATED)
async def create_series(
    payload: SeriesCreate,
    user: CurrentUser,
    service: Annotated[SeriesService, Depends(get_series_service)],
) -> SeriesView:
    if not has_permission(
        user,
        "events.write",
        ResourceScope(
            community_id=payload.community_id,
            club_id=payload.lead_club_id,
        ),
    ):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")
    if not can_use_club_attribution(
        user,
        "events.write",
        community_id=payload.community_id,
        lead_club_id=payload.lead_club_id,
        participating_club_ids=payload.participating_club_ids,
    ):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")
    return await service.create(payload, actor_id=user.id)


@router.patch("/{series_id}", response_model=SeriesView)
async def update_series(
    series_id: int,
    payload: SeriesUpdate,
    user: CurrentUser,
    service: Annotated[SeriesService, Depends(get_series_service)],
) -> SeriesView:
    community_id = await service.repository.get_series_community_id(series_id)
    if community_id is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Series not found"
        )
    current = await service.repository.get_series(
        series_id=series_id,
        user_id=user.id,
        include_unpublished=True,
    )
    if current is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Series not found"
        )
    if not has_permission(
        user,
        "events.write",
        ResourceScope(
            community_id=community_id,
            series_id=series_id,
            club_id=current.attribution.lead_club_id,
        ),
    ):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")
    attribution_fields = {
        "lead_club_id",
        "participating_club_ids",
        "partner_ids",
        "activity_origin",
        "activity_type_id",
        "semester_id",
    }
    if attribution_fields.intersection(
        payload.model_fields_set
    ) and not can_use_club_attribution(
        user,
        "events.write",
        community_id=community_id,
        lead_club_id=(
            payload.lead_club_id
            if "lead_club_id" in payload.model_fields_set
            else current.attribution.lead_club_id
        ),
        participating_club_ids=(
            payload.participating_club_ids
            if payload.participating_club_ids is not None
            else current.attribution.participating_club_ids
        ),
    ):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")
    try:
        result = await service.update(series_id, payload, actor_id=user.id)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    if result is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Series not found"
        )
    return result


@router.post(
    "/{series_id}/publish-program",
    response_model=SeriesPublicationResult,
)
async def publish_series_program(
    series_id: int,
    user: CurrentUser,
    service: Annotated[SeriesService, Depends(get_series_service)],
) -> SeriesPublicationResult:
    current = await service.repository.get_series(
        series_id=series_id,
        user_id=user.id,
        include_unpublished=True,
    )
    if current is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Series not found"
        )
    if not has_permission(
        user,
        "events.write",
        ResourceScope(
            community_id=current.community_id,
            club_id=current.attribution.lead_club_id,
            series_id=series_id,
        ),
    ):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")
    try:
        result = await service.publish_program(series_id, actor_id=user.id)
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    if result is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Series not found"
        )
    return result
