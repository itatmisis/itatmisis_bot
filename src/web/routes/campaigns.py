from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status

from community.access import ResourceScope, has_permission
from community.campaigns import (
    CampaignCreate,
    CampaignPublicationResult,
    CampaignService,
    CampaignUpdate,
    CampaignView,
)
from web.dependencies import CurrentUser, get_campaign_service


router = APIRouter(prefix="/api/v1", tags=["campaigns"])
admin_router = APIRouter(prefix="/api/v1/admin/campaigns", tags=["admin-campaigns"])


@router.get("/campaigns", response_model=list[CampaignView])
async def list_campaigns(
    user: CurrentUser,
    service: Annotated[CampaignService, Depends(get_campaign_service)],
    community_id: int = Query(default=1, gt=0),
) -> list[CampaignView]:
    return await service.repository.list_campaigns(
        community_id=community_id,
        include_unpublished=False,
    )


@admin_router.get("", response_model=list[CampaignView])
async def list_admin_campaigns(
    user: CurrentUser,
    service: Annotated[CampaignService, Depends(get_campaign_service)],
    community_id: int = Query(default=1, gt=0),
) -> list[CampaignView]:
    if not has_permission(
        user, "events.read", ResourceScope(community_id=community_id)
    ):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")
    return await service.repository.list_campaigns(
        community_id=community_id,
        include_unpublished=True,
    )


@admin_router.post("", response_model=CampaignView, status_code=status.HTTP_201_CREATED)
async def create_campaign(
    payload: CampaignCreate,
    user: CurrentUser,
    service: Annotated[CampaignService, Depends(get_campaign_service)],
) -> CampaignView:
    if not has_permission(
        user, "events.write", ResourceScope(community_id=payload.community_id)
    ):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")
    return await service.create(payload, actor_id=user.id)


@admin_router.patch("/{campaign_id}", response_model=CampaignView)
async def update_campaign(
    campaign_id: int,
    payload: CampaignUpdate,
    user: CurrentUser,
    service: Annotated[CampaignService, Depends(get_campaign_service)],
) -> CampaignView:
    current = await service.repository.get_campaign(campaign_id)
    if current is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    if not has_permission(
        user,
        "events.write",
        ResourceScope(community_id=current.community_id, campaign_id=campaign_id),
    ):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")
    result = await service.update(campaign_id, payload, actor_id=user.id)
    if result is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    return result


@admin_router.post(
    "/{campaign_id}/publish-program",
    response_model=CampaignPublicationResult,
)
async def publish_campaign_program(
    campaign_id: int,
    user: CurrentUser,
    service: Annotated[CampaignService, Depends(get_campaign_service)],
) -> CampaignPublicationResult:
    current = await service.repository.get_campaign(campaign_id)
    if current is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    if not has_permission(
        user,
        "events.write",
        ResourceScope(community_id=current.community_id, campaign_id=campaign_id),
    ):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")
    try:
        result = await service.publish_program(campaign_id, actor_id=user.id)
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    if result is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    return result
