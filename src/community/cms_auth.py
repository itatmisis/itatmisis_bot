from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


CmsPermission = Literal["administration", "content", "mentorship", "analytics"]


class CmsActor(BaseModel):
    id: int = Field(gt=0)
    display_name: str
    username: str | None = None
    permissions: list[CmsPermission] = Field(default_factory=list)


class CmsLoginChallengeResult(BaseModel):
    status: Literal["pending", "approved", "expired", "denied"]
    expires_at: datetime | None = None
    actor: CmsActor | None = None
