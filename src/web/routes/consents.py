from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends

from community.auth import hash_session_token
from community.consents import (
    PersonalDataConsentDecision,
    PersonalDataConsentStatus,
)
from repositories.community import PostgresPersonalDataConsentRepository
from web.dependencies import (
    CurrentToken,
    SessionUser,
    get_personal_data_consent_repository,
)


router = APIRouter(
    prefix="/api/v1/me/personal-data-consent",
    tags=["personal-data-consent"],
)


@router.get("", response_model=PersonalDataConsentStatus)
async def consent_status(user: SessionUser) -> PersonalDataConsentStatus:
    return user.personal_data_consent


@router.post("", response_model=PersonalDataConsentStatus)
async def accept_consent(
    payload: PersonalDataConsentDecision,
    user: SessionUser,
    repository: Annotated[
        PostgresPersonalDataConsentRepository,
        Depends(get_personal_data_consent_repository),
    ],
) -> PersonalDataConsentStatus:
    # Literal[True] in the request model makes an unchecked/negative decision
    # impossible to persist as consent.
    del payload
    return await repository.accept(
        user_id=user.id,
        source="mini_app_onboarding",
    )


@router.delete("", response_model=PersonalDataConsentStatus)
async def revoke_consent(
    user: SessionUser,
    token: CurrentToken,
    repository: Annotated[
        PostgresPersonalDataConsentRepository,
        Depends(get_personal_data_consent_repository),
    ],
) -> PersonalDataConsentStatus:
    return await repository.revoke(
        user_id=user.id,
        keep_token_hash=hash_session_token(token),
    )
