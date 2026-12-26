"""Common HTTP contract for the admin analytics reports."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import HTTPException
from pydantic import AwareDatetime

from community.analytics import AnalyticsDays, MOSCOW, last_report_day, local_midnight


OffsetDatetime = Annotated[datetime, AwareDatetime]


@dataclass(frozen=True)
class PeriodFilter:
    days: AnalyticsDays | None
    from_at: datetime | None
    to_at: datetime


def analytics_period_filter(
    days: AnalyticsDays | None = None,
    from_at: OffsetDatetime | None = None,
    to_at: OffsetDatetime | None = None,
) -> PeriodFilter:
    now = datetime.now(UTC)
    try:
        end = to_at.astimezone(UTC) if to_at else now
        start = from_at.astimezone(UTC) if from_at else None
    except OverflowError as exc:
        raise HTTPException(422, "Timestamp is outside the supported range") from exc
    # Reports are historical. Avoid generating years of future empty rows in all-time charts.
    if end > local_midnight(now.astimezone(MOSCOW).date() + timedelta(days=1)):
        raise HTTPException(
            422, "to_at cannot be later than the end of today in Moscow"
        )
    # Leave space for the previous comparison interval and local-calendar arithmetic.
    if end.year < 3 or (start is not None and start.year < 3):
        raise HTTPException(422, "Timestamp is outside the supported range")
    if start is not None:
        if start >= end:
            raise HTTPException(422, "from_at must be earlier than to_at")
        span = (last_report_day(end) - start.astimezone(MOSCOW).date()).days + 1
        if span > 365:
            raise HTTPException(
                422,
                "Explicit ranges may cover at most 365 days; use days=all for all history",
            )
        if days is not None and days != span:
            raise HTTPException(
                422, "days conflicts with the explicit from_at/to_at interval"
            )
    return PeriodFilter(days=days, from_at=start, to_at=end)
