"""Build canonical success events from committed results, not client-reported state."""
from __future__ import annotations

from collections.abc import Callable
from typing import Literal

from community.attendance import AttendanceResult
from community.participation import ApplicationWithdrawal
from community.tracking import AnalyticsEventCreate

# Synchronous enqueue only. HTTP writes are deferred until after the response;
# bot writes until after the handler has sent its reply.
OutcomeRecorder = Callable[[int, AnalyticsEventCreate], None]


def checkin_succeeded(
    record: OutcomeRecorder | None, result: AttendanceResult,
    channel: Literal["mini_app_qr", "bot_photo", "manual"],
) -> None:
    if record is None or result.already_checked_in or result.tracking_community_id is None:
        return
    record(result.user_id, AnalyticsEventCreate(
        event_name="checkin_succeeded",
        community_id=result.tracking_community_id,
        surface="bot" if channel == "bot_photo" else "mini_app",
        occurrence_id=result.occurrence_id,
        entity_type="occurrence", entity_id=str(result.occurrence_id),
        properties={"channel": channel, "has_active_application": result.has_active_application},
    ))


def application_withdrawn(
    record: OutcomeRecorder | None, user_id: int, result: ApplicationWithdrawal | None,
    surface: Literal["mini_app", "bot"],
) -> None:
    if record is None or result is None or not result.changed:
        return
    record(user_id, AnalyticsEventCreate(
        event_name="application_withdrawn",
        community_id=result.community_id, surface=surface,
        entity_type="event", entity_id=str(result.event_id),
        properties={"event_id": result.event_id, "is_team": result.is_team},
    ))
