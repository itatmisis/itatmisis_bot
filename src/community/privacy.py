from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


PrivacyRequestType = Literal[
    "access", "correction", "deletion", "attendance_appeal"
]
PrivacyRequestStatus = Literal["submitted", "in_progress", "completed", "rejected"]


class PrivacyRequestCreate(BaseModel):
    request_type: PrivacyRequestType
    subject_id: int | None = Field(default=None, gt=0)
    request_message: str = Field(default="", max_length=2000)

    def model_post_init(self, __context: object) -> None:
        if self.request_type == "attendance_appeal":
            if self.subject_id is None or len(self.request_message.strip()) < 5:
                raise ValueError(
                    "attendance appeal requires occurrence ID and an explanation"
                )


class PrivacyRequestReview(BaseModel):
    status: Literal["in_progress", "completed", "rejected"]
    resolution_note: str = Field(default="", max_length=2000)


class PrivacyRequestView(BaseModel):
    id: int
    user_id: int
    user_name: str | None = None
    request_type: PrivacyRequestType
    subject_id: int | None = None
    request_message: str = ""
    status: PrivacyRequestStatus
    handled_by: int | None = None
    resolution_note: str
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None = None
