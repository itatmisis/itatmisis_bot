from __future__ import annotations

import logging
from datetime import UTC, datetime
from enum import Enum
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field, model_validator

from web.observability import current_request_id


router = APIRouter(prefix="/api/v1/telemetry", tags=["telemetry"])
log = logging.getLogger(__name__)


class BootEvent(str, Enum):
    BOOT_STARTED = "boot_started"
    TELEGRAM_SDK_READY = "telegram_sdk_ready"
    APP_MODULE_STARTED = "app_module_started"
    AUTH_STARTED = "auth_started"
    AUTH_SUCCEEDED = "auth_succeeded"
    BOOT_SUCCEEDED = "boot_succeeded"
    BOOT_FAILED = "boot_failed"
    RECOVERY_SHOWN = "recovery_shown"


class BootStage(str, Enum):
    DOCUMENT = "document"
    TELEGRAM_SDK = "telegram_sdk"
    MODULE = "module"
    REACT = "react"
    AUTH = "auth"
    BOOTSTRAP = "bootstrap"
    RECOVERY = "recovery"


class BootOutcome(str, Enum):
    STARTED = "started"
    OK = "ok"
    TIMEOUT = "timeout"
    ERROR = "error"
    MISSING = "missing"


_EXPECTED_EVENT_VALUES: dict[BootEvent, tuple[BootStage, frozenset[BootOutcome]]] = {
    BootEvent.BOOT_STARTED: (BootStage.DOCUMENT, frozenset({BootOutcome.STARTED})),
    BootEvent.TELEGRAM_SDK_READY: (
        BootStage.TELEGRAM_SDK,
        frozenset({BootOutcome.OK}),
    ),
    BootEvent.APP_MODULE_STARTED: (
        BootStage.MODULE,
        frozenset({BootOutcome.STARTED}),
    ),
    BootEvent.AUTH_STARTED: (BootStage.AUTH, frozenset({BootOutcome.STARTED})),
    BootEvent.AUTH_SUCCEEDED: (BootStage.AUTH, frozenset({BootOutcome.OK})),
    BootEvent.BOOT_SUCCEEDED: (BootStage.BOOTSTRAP, frozenset({BootOutcome.OK})),
    BootEvent.BOOT_FAILED: (
        BootStage.DOCUMENT,
        frozenset({BootOutcome.TIMEOUT, BootOutcome.ERROR, BootOutcome.MISSING}),
    ),
    BootEvent.RECOVERY_SHOWN: (
        BootStage.RECOVERY,
        frozenset({BootOutcome.TIMEOUT, BootOutcome.ERROR}),
    ),
}
_AGGREGATE_TTL_SECONDS = 14 * 24 * 60 * 60
_AGGREGATE_SCRIPT = """
local count = redis.call('HINCRBY', KEYS[1], ARGV[1], 1)
redis.call('EXPIRE', KEYS[1], ARGV[2])
return count
"""


class BootTelemetry(BaseModel):
    """Low-cardinality, anonymous Mini App bootstrap telemetry.

    Free-form error messages, URLs, Telegram initData and session values are
    intentionally absent from the contract so they cannot reach application
    logs accidentally.
    """

    model_config = ConfigDict(extra="forbid")

    schema_version: Literal[1]
    event: BootEvent
    stage: BootStage
    outcome: BootOutcome
    elapsed_ms: int = Field(ge=0, le=120_000)
    client_request_id: str = Field(pattern=r"^[A-Za-z0-9._:-]{1,64}$")
    app_version: str | None = Field(
        default=None,
        min_length=1,
        max_length=64,
        pattern=r"^[A-Za-z0-9._-]+$",
    )

    @model_validator(mode="after")
    def validate_event_shape(self) -> "BootTelemetry":
        expected_stage, expected_outcomes = _EXPECTED_EVENT_VALUES[self.event]
        stage_matches = self.stage == expected_stage
        if self.event == BootEvent.BOOT_FAILED:
            stage_matches = self.stage != BootStage.RECOVERY
        if not stage_matches or self.outcome not in expected_outcomes:
            raise ValueError("event, stage and outcome do not form a supported state")
        return self


async def _record_boot_aggregate(
    redis_client: object,
    payload: BootTelemetry,
    request_id: str,
) -> None:
    bucket = datetime.now(UTC).strftime("%Y%m%d%H")
    key = f"mini-app-boot-aggregate:{bucket}"
    field = f"{payload.event.value}:{payload.stage.value}:{payload.outcome.value}"
    try:
        await redis_client.eval(  # type: ignore[attr-defined]
            _AGGREGATE_SCRIPT,
            1,
            key,
            field,
            _AGGREGATE_TTL_SECONDS,
        )
    except Exception as error:
        # The raw event is still present in the application log. Aggregation is
        # best-effort and must never change the endpoint response.
        log.warning(
            "mini_app_boot_aggregate request_id=%s outcome=error error_type=%s",
            request_id,
            type(error).__name__,
        )


@router.post(
    "/boot",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    response_model=None,
)
async def record_boot_telemetry(
    payload: BootTelemetry,
    request: Request,
    background_tasks: BackgroundTasks,
) -> None:
    # Only validated enums, bounded numbers and random per-page identifiers are
    # logged. Do not add request bodies, headers, user agents or exception text.
    request_id = getattr(request.state, "request_id", current_request_id())
    log.info(
        "mini_app_boot request_id=%s client_request_id=%s event=%s stage=%s "
        "outcome=%s elapsed_ms=%s app_version=%s",
        request_id,
        payload.client_request_id,
        payload.event.value,
        payload.stage.value,
        payload.outcome.value,
        payload.elapsed_ms,
        payload.app_version or "unknown",
    )
    background_tasks.add_task(
        _record_boot_aggregate,
        request.app.state.redis,
        payload,
        request_id,
    )
