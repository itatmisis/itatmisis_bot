from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field


class BroadcastRecord(BaseModel):
    id: str
    created_by: int | None
    audience: str
    message: str
    disable_notification: bool
    scheduled_at: datetime
    status: str
    alumni_relevant: bool = False


class ClaimedDelivery(BaseModel):
    broadcast_id: str
    user_id: int
    attempts: int


class BroadcastSummary(BaseModel):
    id: str
    audience: str
    message: str
    scheduled_at: datetime
    status: str
    recipient_count: int
    sent_count: int
    failed_count: int
    is_test: bool = False
    alumni_relevant: bool = False
    terminal_failures: dict[str, int] = Field(default_factory=dict)


class BroadcastPreview(BaseModel):
    id: str
    audience: str
    filters: dict[str, object]
    recipient_count: int
    excluded_count: int
    calculated_at: datetime
    expires_at: datetime


class BroadcastTestGroup(BaseModel):
    id: int
    community_id: int
    title: str
    member_user_ids: list[int]
    created_at: datetime
