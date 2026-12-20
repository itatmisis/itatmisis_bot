from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status

from community.access import ResourceScope, allowed_club_ids, has_permission
from community.attribution import (
    AttributionBackfillRequest,
    AttributionBackfillResult,
    AttributionCatalog,
    OrganizationUnitCreate,
    OrganizationUnitSummary,
    PartnerCreate,
    PartnerSummary,
)
from repositories.community.attribution import PostgresAttributionRepository
from services.audit import AdminAuditService
from web.dependencies import (
    CurrentUser,
    get_attribution_repository,
    get_audit_service,
)


router = APIRouter(prefix="/api/v1/admin/attribution", tags=["admin-attribution"])


def require_content_permission(user: CurrentUser, community_id: int) -> None:
    if not has_permission(
        user, "content.write", ResourceScope(community_id=community_id)
    ):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")


@router.get("/catalog", response_model=AttributionCatalog)
async def catalog(
    user: CurrentUser,
    repository: Annotated[
        PostgresAttributionRepository, Depends(get_attribution_repository)
    ],
    community_id: int = 1,
) -> AttributionCatalog:
    broad_access = (
        has_permission(user, "events.read", ResourceScope(community_id=community_id))
        or has_permission(
            user, "content.write", ResourceScope(community_id=community_id)
        )
    )
    scoped_clubs = None if broad_access else (
        allowed_club_ids(
            user, "content.write", community_id=community_id
        )
        or allowed_club_ids(user, "events.read", community_id=community_id)
    )
    if not broad_access and not scoped_clubs:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")
    result = await repository.catalog(
        community_id=community_id,
        allowed_unit_ids=scoped_clubs,
    )
    if not broad_access and not result.units:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")
    return result


@router.post(
    "/units", response_model=OrganizationUnitSummary, status_code=status.HTTP_201_CREATED
)
async def create_unit(
    payload: OrganizationUnitCreate,
    user: CurrentUser,
    repository: Annotated[
        PostgresAttributionRepository, Depends(get_attribution_repository)
    ],
    audit: Annotated[AdminAuditService, Depends(get_audit_service)],
) -> OrganizationUnitSummary:
    require_content_permission(user, payload.community_id)
    try:
        result = await repository.create_unit(payload=payload)
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    await audit.record(
        actor_id=user.id,
        action="organization_unit.created",
        entity_type="club",
        entity_id=str(result.id),
        details={"slug": result.slug, "unit_type": result.unit_type},
    )
    return result


@router.post(
    "/partners", response_model=PartnerSummary, status_code=status.HTTP_201_CREATED
)
async def create_partner(
    payload: PartnerCreate,
    user: CurrentUser,
    repository: Annotated[
        PostgresAttributionRepository, Depends(get_attribution_repository)
    ],
    audit: Annotated[AdminAuditService, Depends(get_audit_service)],
) -> PartnerSummary:
    require_content_permission(user, payload.community_id)
    try:
        result = await repository.create_partner(payload=payload)
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    await audit.record(
        actor_id=user.id,
        action="partner.created",
        entity_type="partner",
        entity_id=str(result.id),
        details={"slug": result.slug, "partner_type": result.partner_type},
    )
    return result


@router.post("/backfill", response_model=AttributionBackfillResult)
async def bulk_backfill(
    payload: AttributionBackfillRequest,
    user: CurrentUser,
    repository: Annotated[
        PostgresAttributionRepository, Depends(get_attribution_repository)
    ],
    audit: Annotated[AdminAuditService, Depends(get_audit_service)],
    community_id: int = 1,
) -> AttributionBackfillResult:
    require_content_permission(user, community_id)
    try:
        result = await repository.backfill(
            community_id=community_id, items=payload.items
        )
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    await audit.record(
        actor_id=user.id,
        action="activity_attribution.bulk_backfilled",
        entity_type="community",
        entity_id=str(community_id),
        details={"updated": result.updated, "entity_ids": result.entity_ids},
    )
    return result
