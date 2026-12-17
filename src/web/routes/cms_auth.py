from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from community.cms_auth import CmsActor, CmsLoginChallengeResult
from repositories.community.cms_auth import PostgresCmsAuthRepository
from web.dependencies import CmsServiceAccess, get_cms_auth_repository


router = APIRouter(prefix="/api/v1/cms/auth", tags=["cms-auth"])


class CmsChallengeToken(BaseModel):
    token: str = Field(min_length=32, max_length=56, pattern=r"^[A-Za-z0-9_-]+$")


@router.post("/challenges", status_code=status.HTTP_201_CREATED)
async def create_challenge(
    payload: CmsChallengeToken,
    service_access: CmsServiceAccess,
    repository: Annotated[
        PostgresCmsAuthRepository,
        Depends(get_cms_auth_repository),
    ],
) -> dict[str, object]:
    del service_access
    expires_at = await repository.create_challenge(token=payload.token)
    return {"status": "pending", "expires_at": expires_at}


@router.post("/challenges/status", response_model=CmsLoginChallengeResult)
async def consume_challenge(
    payload: CmsChallengeToken,
    service_access: CmsServiceAccess,
    repository: Annotated[
        PostgresCmsAuthRepository,
        Depends(get_cms_auth_repository),
    ],
) -> CmsLoginChallengeResult:
    del service_access
    return await repository.consume_challenge(token=payload.token)


@router.get("/actors/{actor_id}", response_model=CmsActor)
async def get_actor(
    actor_id: int,
    service_access: CmsServiceAccess,
    repository: Annotated[
        PostgresCmsAuthRepository,
        Depends(get_cms_auth_repository),
    ],
) -> CmsActor:
    del service_access
    actor = await repository.actor(user_id=actor_id)
    if actor is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")
    return actor
