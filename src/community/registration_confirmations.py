from datetime import datetime
import re
from typing import Literal
from uuid import UUID

from pydantic import BaseModel

CONFIRMATION_PREFIX = "community:registration-confirmation:"
CALLBACK_PREFIX = "regconf"
REQUEST_ID = re.compile(r"[0-9a-f]{32}")
REMINDER_REQUEST_ID = re.compile(r"o([1-9][0-9]{0,18})")
DAY_REMINDER_ID = re.compile(r"community:reminder:([1-9][0-9]{0,18}):([1-9][0-9]*):1440")


def day_reminder_id(occurrence_id: int, user_id: int) -> str:
    return f"community:reminder:{occurrence_id}:{user_id}:1440"


ConfirmationAnswer = Literal["confirmed", "declined"]


def confirmation_broadcast_id(request_id: UUID) -> str:
    return CONFIRMATION_PREFIX + request_id.hex


class ConfirmationBatch(BaseModel):
    scheduled_at: datetime
    status: str
    recipient_count: int
    sent_count: int
    failed_count: int
    confirmed: int
    declined: int


class ConfirmationOverview(BaseModel):
    eligible_recipients: int
    latest: ConfirmationBatch | None = None
