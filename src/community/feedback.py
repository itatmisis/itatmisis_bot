from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, Field, field_validator, model_validator


FeedbackType = Literal["feedback", "bug_report"]
FeedbackStatus = Literal["new", "in_progress", "resolved", "closed"]


def _clean_text(value: object) -> object:
    return value.strip() if isinstance(value, str) else value


Rating = Annotated[int, Field(strict=True, ge=1, le=5)]


class EventFeedbackRatings(BaseModel):
    overall_rating: Rating
    organization_rating: Rating
    recommendation_rating: Annotated[int, Field(strict=True, ge=1, le=10)] | None = None
    usefulness_rating: Rating


class FeedbackCreate(BaseModel):
    feedback_type: FeedbackType
    message: str = Field(max_length=4000)
    ratings: EventFeedbackRatings | None = None
    event_id: int | None = Field(default=None, gt=0)

    _message_clean = field_validator("message", mode="before")(_clean_text)


    @model_validator(mode="after")
    def check_feedback_content(self) -> FeedbackCreate:
        if self.ratings is not None and (self.event_id is None or self.feedback_type != "feedback"):
            raise ValueError("Ratings are available for event feedback only")
        if len(self.message) < 3 and (self.message or self.ratings is None):
            raise ValueError("Feedback text must contain at least 3 characters")
        return self


class FeedbackReview(BaseModel):
    status: Literal["in_progress", "resolved", "closed"]
    resolution_note: str = Field(default="", max_length=2000)

    _resolution_note_clean = field_validator("resolution_note", mode="before")(_clean_text)


class FeedbackView(BaseModel):
    id: int
    community_id: int
    user_id: int
    user_name: str | None = None
    username: str | None = None
    event_id: int | None = None
    event_title: str | None = None
    feedback_type: FeedbackType
    message: str
    overall_rating: Rating | None = None
    organization_rating: Rating | None = None
    recommendation_rating: Annotated[int, Field(strict=True, ge=1, le=10)] | None = None
    usefulness_rating: Rating | None = None
    source: Literal["mini_app_profile", "mini_app_event"]
    status: FeedbackStatus
    handled_by: int | None = None
    resolution_note: str
    created_at: datetime
    updated_at: datetime
    resolved_at: datetime | None = None
