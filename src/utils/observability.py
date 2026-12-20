"""Privacy-safe logging helpers shared by the bot and its background workers."""

from __future__ import annotations

import asyncio
from contextlib import contextmanager
from contextvars import ContextVar
import logging
import os
from pathlib import Path
import re
import secrets
import sys
from types import TracebackType
from typing import Iterator


_CORRELATION_ID: ContextVar[str] = ContextVar("correlation_id", default="-")
_SAFE_LABEL = re.compile(r"[^A-Za-z0-9_.:-]+")
_VALID_LEVELS = {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}


def safe_label(value: object, *, default: str = "unknown", limit: int = 80) -> str:
    """Return a bounded, single-token value suitable for a structured log field."""
    normalized = _SAFE_LABEL.sub("_", str(value)).strip("_.:-")[:limit]
    return normalized or default


def _safe_float(value: object, default: float = 0.0) -> float:
    if not isinstance(value, (int, float, str)):
        return default
    try:
        return float(value)
    except ValueError:
        return default


def _safe_int(value: object, default: int = 0) -> int:
    if not isinstance(value, (int, float, str)):
        return default
    try:
        return int(value)
    except ValueError:
        return default


def current_correlation_id() -> str:
    return _CORRELATION_ID.get()


@contextmanager
def correlation_scope(prefix: str) -> Iterator[str]:
    """Create an opaque correlation id without deriving it from user data."""
    correlation_id = f"{safe_label(prefix, limit=12)}-{secrets.token_hex(6)}"
    token = _CORRELATION_ID.set(correlation_id)
    try:
        yield correlation_id
    finally:
        _CORRELATION_ID.reset(token)


def _last_traceback(error: BaseException) -> TracebackType | None:
    traceback = error.__traceback__
    while traceback is not None and traceback.tb_next is not None:
        traceback = traceback.tb_next
    return traceback


def error_fields(error: BaseException) -> tuple[str, str]:
    """Return exception type and source location, deliberately excluding its message."""
    traceback = _last_traceback(error)
    if traceback is None:
        location = "unknown"
    else:
        frame = traceback.tb_frame
        location = (
            f"{Path(frame.f_code.co_filename).name}:"
            f"{safe_label(frame.f_code.co_name, limit=48)}:"
            f"{traceback.tb_lineno}"
        )
    return safe_label(type(error).__name__, limit=64), location


def error_summary(error: BaseException) -> str:
    error_type, location = error_fields(error)
    return f"{error_type}@{location}"


class RuntimeLogFilter(logging.Filter):
    """Add runtime context and redact third-party records that can contain PII."""

    def __init__(self, service: str, release: object | None = None) -> None:
        super().__init__()
        self.service = safe_label(service, limit=32)
        self.release = safe_label(
            os.getenv("RELEASE_COMMIT", "unknown") if release is None else release,
            limit=64,
        )

    @staticmethod
    def _replace(record: logging.LogRecord, message: str) -> None:
        record.msg = message
        record.args = ()
        record.exc_info = None
        record.exc_text = None
        record.stack_info = None

    @staticmethod
    def _strict_error_type(candidate: object) -> str:
        if isinstance(candidate, BaseException):
            return safe_label(type(candidate).__name__, limit=64)
        if isinstance(candidate, str) and re.fullmatch(
            r"[A-Za-z_][A-Za-z0-9_]{0,63}", candidate
        ):
            return candidate
        return "unknown"

    @staticmethod
    def _record_arguments(record: logging.LogRecord) -> tuple[object, ...]:
        if isinstance(record.args, tuple):
            return record.args
        if isinstance(record.args, dict):
            return tuple(record.args.values())
        return ()

    @classmethod
    def _record_error(cls, record: logging.LogRecord) -> BaseException | None:
        """Find an attached exception without rendering arbitrary log arguments."""
        if record.exc_info is not None and isinstance(
            record.exc_info[1], BaseException
        ):
            return record.exc_info[1]
        for candidate in cls._record_arguments(record):
            if isinstance(candidate, BaseException):
                return candidate
            if isinstance(candidate, asyncio.Future):
                if not candidate.done() or candidate.cancelled():
                    continue
                try:
                    error = candidate.exception()
                except (asyncio.CancelledError, asyncio.InvalidStateError):
                    continue
                if isinstance(error, BaseException):
                    return error
        return None

    @classmethod
    def _has_runtime_object_argument(cls, record: logging.LogRecord) -> bool:
        return any(
            isinstance(candidate, (BaseException, asyncio.Future))
            for candidate in cls._record_arguments(record)
        )

    def _sanitize_asyncio(self, record: logging.LogRecord) -> None:
        error = self._record_error(record)
        if error is None:
            error_type, location = "unknown", "unknown"
        else:
            error_type, location = error_fields(error)
        outcome = (
            "failure"
            if error is not None or record.levelno >= logging.ERROR
            else "redacted"
        )
        self._replace(
            record,
            f"event=asyncio_runtime outcome={outcome} "
            f"error_type={error_type} error_location={location} "
            "details_redacted=true",
        )

    def _sanitize_aiogram_dispatcher(self, record: logging.LogRecord) -> bool:
        template = str(record.msg)
        args = record.args if isinstance(record.args, tuple) else ()
        keep = True
        if template.startswith("Failed to fetch updates"):
            error_type = self._strict_error_type(args[0] if args else None)
            message = (
                "event=telegram_poll stage=request outcome=retry "
                f"error_type={error_type} details_redacted=true"
            )
            keep = False
        elif template.startswith("Sleep for"):
            delay = max(0.0, _safe_float(args[0] if args else None))
            attempt = max(0, _safe_int(args[1] if len(args) > 1 else None))
            message = (
                "event=telegram_poll stage=backoff outcome=retry "
                f"delay_s={delay:.3f} failure_count={attempt}"
            )
        elif template.startswith("Connection established"):
            attempts = max(0, _safe_int(args[0] if args else None))
            message = (
                "event=telegram_poll stage=request outcome=recovered "
                f"failure_count={attempts}"
            )
        elif template.startswith(("Start polling", "Run polling for bot")):
            message = "event=telegram_polling stage=start outcome=success"
        elif template.startswith("Polling stopped"):
            message = "event=telegram_polling stage=stop outcome=success"
        elif template.startswith("Received") and "signal" in template:
            signal_name = safe_label(args[0] if args else "unknown", limit=24)
            message = (
                "event=telegram_polling stage=signal outcome=received "
                f"signal={signal_name}"
            )
        else:
            message = (
                "event=telegram_runtime_log outcome=redacted "
                f"level={record.levelname.lower()}"
            )
        self._replace(record, message)
        return keep

    def _sanitize_aiogram_event(self, record: logging.LogRecord) -> bool:
        template = str(record.msg)
        args = record.args if isinstance(record.args, tuple) else ()
        if template.startswith("Update id="):
            # BotObservabilityMiddleware replaces this lifecycle record.
            return False
        if template.startswith("Cause exception while process update"):
            candidate = args[2] if len(args) > 2 else None
            error_type = self._strict_error_type(candidate)
            message = (
                "event=telegram_update_dispatch outcome=failure "
                f"error_type={error_type} details_redacted=true"
            )
        elif template.startswith("Failed to make answer"):
            error_type = self._strict_error_type(args[0] if args else None)
            message = (
                "event=telegram_answer outcome=failure "
                f"error_type={error_type} details_redacted=true"
            )
        else:
            message = (
                "event=telegram_event_log outcome=redacted "
                f"level={record.levelname.lower()}"
            )
        self._replace(record, message)
        return True

    def filter(self, record: logging.LogRecord) -> bool:
        record.service = self.service
        record.release = self.release
        record.correlation_id = current_correlation_id()

        if record.name == "aiogram.event":
            return self._sanitize_aiogram_event(record)
        if record.name == "aiogram.dispatcher":
            return self._sanitize_aiogram_dispatcher(record)
        elif record.name == "asyncio" or record.name.startswith("asyncio."):
            # asyncio's default unhandled-task record interpolates Future.__repr__(),
            # which includes the exception message and can therefore expose secrets.
            self._sanitize_asyncio(record)
        elif record.name in {
            "aiogram",
            "aiohttp",
            "asyncpg",
            "redis",
        } or record.name.startswith(("aiogram.", "aiohttp.", "asyncpg.", "redis.")):
            dependency = safe_label(record.name.split(".", 1)[0], limit=24)
            self._replace(
                record,
                "event=dependency_log outcome=redacted "
                f"dependency={dependency} level={record.levelname.lower()}",
            )
        elif self._has_runtime_object_argument(record):
            # Exception and Future reprs include their message/task name. Treat
            # them as untrusted even when an application logger passed them via %s.
            error = self._record_error(record)
            if error is None:
                error_type, location = "unknown", "unknown"
            else:
                error_type, location = error_fields(error)
            self._replace(
                record,
                "event=runtime_exception_log outcome=failure "
                f"error_type={error_type} error_location={location} "
                "details_redacted=true",
            )
        else:
            # Tracebacks include exception messages. Application logs use error_fields()
            # so the useful type/location remain available without leaking content.
            record.exc_info = None
            record.exc_text = None
            record.stack_info = None
        return True


def configure_logging(
    level: object = "INFO",
    *,
    service: str = "bot",
    release: object | None = None,
) -> str:
    """Install one deterministic stdout handler and return the effective level."""
    requested = str(level).upper()
    effective = requested if requested in _VALID_LEVELS else "INFO"
    handler = logging.StreamHandler(sys.stdout)
    handler.addFilter(RuntimeLogFilter(service, release))
    handler.setFormatter(
        logging.Formatter(
            "%(asctime)s level=%(levelname)s service=%(service)s release=%(release)s "
            "logger=%(name)s correlation_id=%(correlation_id)s %(message)s"
        )
    )
    logging.basicConfig(
        level=getattr(logging, effective),
        handlers=[handler],
        force=True,
    )
    if effective != requested:
        logging.getLogger(__name__).warning(
            "event=logging_config outcome=fallback effective_level=INFO"
        )
    return effective
