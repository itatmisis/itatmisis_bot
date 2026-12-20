from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from html import unescape
import logging
import re
import secrets
from datetime import datetime, timezone
from time import monotonic
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from aiogram import Bot
from aiogram.exceptions import (
    TelegramBadRequest,
    TelegramForbiddenError,
    TelegramNotFound,
    TelegramRetryAfter,
    TelegramUnauthorizedError,
)
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, WebAppInfo

from community.registration_confirmations import CALLBACK_PREFIX, CONFIRMATION_PREFIX, DAY_REMINDER_ID
from repositories.broadcasts import BroadcastRepositoryPostgres, ClaimedDelivery
from repositories.users import UserRepositoryBase
from services.audit import AdminAuditService
from utils.observability import correlation_scope, error_fields, safe_label


log = logging.getLogger(__name__)


class BroadcastAlreadyRunningError(RuntimeError):
    """Raised when a broadcast is claimed while already executing in this process."""


class BroadcastInterruptedError(RuntimeError):
    """Raised when broadcast execution pauses cleanly for graceful shutdown."""


def delivery_failure(error: Exception) -> tuple[str, bool]:
    """Persist only safe categories; never save Telegram's raw description."""
    if isinstance(error, TelegramForbiddenError):
        description = error.message.lower()
        reason = "forbidden"
        for fragment, category in (
            ("blocked by the user", "blocked"),
            ("user is deactivated", "deactivated"),
            ("can't initiate conversation", "conversation_not_started"),
            ("kicked", "kicked"),
        ):
            if fragment in description:
                reason = category
                break
        return f"terminal:recipient_unavailable:{reason}", True
    if isinstance(
        error, (TelegramBadRequest, TelegramNotFound, TelegramUnauthorizedError)
    ):
        return f"terminal:{type(error).__name__}", True
    return type(error).__name__, False


_HTML_ANCHOR = re.compile(
    r'<a\s+href=(?P<quote>["\'])(?P<url>.*?)(?P=quote)\s*>' r"(?P<label>.*?)</a>",
    flags=re.IGNORECASE | re.DOTALL,
)
_HTML_TAG = re.compile(r"<[^>]+>")


def _normalized_app_paths(mini_app_url: str) -> set[str]:
    """Accept the configured route and its unversioned predecessor."""
    path = urlsplit(mini_app_url).path.rstrip("/") or "/"
    paths = {path}
    unversioned = re.sub(r"-v\d+$", "", path)
    if unversioned:
        paths.add(unversioned)
    return paths


def build_web_app_delivery(
    message: str,
    mini_app_url: str | None,
) -> tuple[str, InlineKeyboardMarkup | None]:
    """Move an in-message Mini App link into a native Telegram web_app button."""
    if not mini_app_url:
        return message, None

    configured = urlsplit(mini_app_url)
    allowed_paths = _normalized_app_paths(mini_app_url)
    for match in _HTML_ANCHOR.finditer(message):
        candidate_url = unescape(match.group("url"))
        candidate = urlsplit(candidate_url)
        candidate_path = candidate.path.rstrip("/") or "/"
        if (
            candidate.scheme.lower() not in {"http", "https"}
            or candidate.scheme.lower() != configured.scheme.lower()
            or candidate.netloc.lower() != configured.netloc.lower()
            or candidate_path not in allowed_paths
        ):
            continue

        button_text = unescape(_HTML_TAG.sub("", match.group("label"))).strip()
        button_text = button_text[:64] or "Открыть приложение"
        outgoing = f"{message[:match.start()]}{message[match.end():]}"
        outgoing = re.sub(r"[ \t]+\n", "\n", outgoing)
        outgoing = re.sub(r"\n{3,}", "\n\n", outgoing).strip()
        if not outgoing:
            outgoing = button_text
        markup = InlineKeyboardMarkup(
            inline_keyboard=[
                [
                    InlineKeyboardButton(
                        text=button_text,
                        web_app=WebAppInfo(url=candidate_url),
                    )
                ]
            ]
        )
        return outgoing, markup

    return message, None


class AsyncRateLimiter:
    """Reserve globally spaced send slots without holding a lock during I/O."""

    def __init__(self, rate_per_second: float) -> None:
        self.interval = 1.0 / rate_per_second
        self._next_slot = 0.0
        self._lock = asyncio.Lock()
        self._paused_until = 0.0

    async def pause(self, seconds: float) -> None:
        async with self._lock:
            self._paused_until = max(self._paused_until, monotonic() + max(0, seconds))

    async def wait(self, stop_event: asyncio.Event | None = None) -> bool:
        while True:
            if stop_event is not None and stop_event.is_set():
                return False
            async with self._lock:
                now = monotonic()
                slot = max(now, self._next_slot, self._paused_until)
                delay = slot - now
                self._next_slot = slot + self.interval
            if delay:
                if stop_event is None:
                    await asyncio.sleep(delay)
                else:
                    try:
                        await asyncio.wait_for(stop_event.wait(), timeout=delay)
                        return False
                    except TimeoutError:
                        pass
            async with self._lock:
                if monotonic() >= self._paused_until:
                    return True


class BroadcastService:
    """Application service for durable, resumable and idempotent broadcasts."""

    def __init__(
        self,
        repository: BroadcastRepositoryPostgres,
        users: UserRepositoryBase,
        audit: AdminAuditService,
        bot: Bot,
        *,
        timezone_name: str = "Europe/Moscow",
        concurrency: int = 10,
        rate_limit: float = 20.0,
        max_delivery_attempts: int = 3,
        mini_app_url: str | None = None,
        confirmation_delivery: Callable[[str, int], Awaitable[str | None]] | None = None,
        rate_limiter: AsyncRateLimiter | None = None,
    ) -> None:
        self.repository = repository
        self.confirmation_delivery = confirmation_delivery
        self.users = users
        self.audit = audit
        self.bot = bot
        self.timezone = ZoneInfo(timezone_name)
        self.concurrency = concurrency
        self.max_delivery_attempts = max_delivery_attempts
        self.mini_app_url = mini_app_url
        self.rate_limiter = rate_limiter or AsyncRateLimiter(rate_limit)
        self._running_broadcasts: set[str] = set()

    def to_utc(self, value: datetime) -> datetime:
        if value.tzinfo is None:
            value = value.replace(tzinfo=self.timezone)
        return value.astimezone(timezone.utc)

    @staticmethod
    def new_id(audience: str, run_at: datetime) -> str:
        return f"{audience}_{run_at.strftime('%Y%m%d%H%M')}_{secrets.token_hex(4)}"

    async def enqueue(
        self,
        *,
        actor_id: int | None,
        audience: str,
        message: str,
        run_at: datetime,
        broadcast_id: str | None = None,
        disable_notification: bool = False,
        alumni_relevant: bool = False,
    ) -> tuple[str, bool]:
        utc_run_at = self.to_utc(run_at)
        broadcast_id = broadcast_id or self.new_id(audience, utc_run_at)
        created = await self.repository.enqueue(
            broadcast_id=broadcast_id,
            actor_id=actor_id,
            audience=audience,
            message=message,
            run_at=utc_run_at,
            disable_notification=disable_notification,
            alumni_relevant=alumni_relevant,
        )
        if created:
            await self.audit.record(
                actor_id=actor_id,
                action="broadcast.queued",
                entity_type="broadcast",
                entity_id=broadcast_id,
                details={
                    "audience": audience,
                    "scheduled_at": utc_run_at.isoformat(),
                    "alumni_relevant": alumni_relevant,
                },
            )
        return broadcast_id, created

    async def enqueue_to_users(
        self,
        *,
        actor_id: int | None,
        user_ids: list[int],
        message: str,
        run_at: datetime,
        broadcast_id: str,
        disable_notification: bool = False,
    ) -> tuple[str, bool]:
        utc_run_at = self.to_utc(run_at)
        created = await self.repository.enqueue_explicit(
            broadcast_id=broadcast_id,
            actor_id=actor_id,
            user_ids=user_ids,
            message=message,
            run_at=utc_run_at,
            disable_notification=disable_notification,
        )
        if created:
            await self.audit.record(
                actor_id=actor_id,
                action="notification.queued",
                entity_type="broadcast",
                entity_id=broadcast_id,
                details={
                    "recipient_count": len(set(user_ids)),
                    "scheduled_at": utc_run_at.isoformat(),
                },
            )
        return broadcast_id, created

    async def cancel(self, broadcast_id: str, actor_id: int) -> bool:
        cancelled = await self.repository.cancel(broadcast_id)
        if cancelled:
            await self.audit.record(
                actor_id=actor_id,
                action="broadcast.cancelled",
                entity_type="broadcast",
                entity_id=broadcast_id,
            )
        return cancelled

    async def cancel_prefix(self, prefix: str, actor_id: int | None) -> int:
        count = await self.repository.cancel_prefix(prefix)
        if count:
            await self.audit.record(
                actor_id=actor_id,
                action="broadcast.cancelled_batch",
                entity_type="broadcast",
                entity_id=prefix,
                details={"count": count},
            )
        return count

    async def list_pending(self, audience: str) -> dict[str, datetime]:
        jobs = await self.repository.list_pending(audience)
        return {
            job_id: run_at.astimezone(self.timezone) for job_id, run_at in jobs.items()
        }

    async def _release_interrupted_job(self, broadcast_id: str) -> None:
        release = getattr(self.repository, "release_scheduled_job", None)
        if not callable(release):
            return
        try:
            await asyncio.wait_for(release(broadcast_id), timeout=3.0)
        except Exception as error:
            error_type, location = error_fields(error)
            log.warning(
                "event=broadcast stage=release_job outcome=failure "
                "error_type=%s error_location=%s",
                error_type,
                location,
            )

    async def _requeue_delivery(
        self,
        broadcast_id: str,
        user_id: int,
        *,
        error: str | None,
    ) -> None:
        requeue = getattr(self.repository, "requeue_delivery", None)
        if callable(requeue):
            await requeue(broadcast_id, user_id, error=error)
            return
        if error is not None:
            await self.repository.mark_failed(broadcast_id, user_id, error)

    async def execute(
        self,
        broadcast_id: str,
        *,
        stop_event: asyncio.Event | None = None,
    ) -> None:
        if broadcast_id in self._running_broadcasts:
            raise BroadcastAlreadyRunningError(
                f"Broadcast {broadcast_id} is already running"
            )
        self._running_broadcasts.add(broadcast_id)
        try:
            await self._execute(broadcast_id, stop_event=stop_event)
        finally:
            self._running_broadcasts.remove(broadcast_id)

    async def _execute(
        self,
        broadcast_id: str,
        *,
        stop_event: asyncio.Event | None = None,
    ) -> None:
        started_at = monotonic()
        if stop_event is not None and stop_event.is_set():
            await self._release_interrupted_job(broadcast_id)
            log.info(
                "event=broadcast stage=drain outcome=interrupted_before_start "
                "duration_ms=%s",
                max(0, round((monotonic() - started_at) * 1000)),
            )
            raise BroadcastInterruptedError(
                f"Broadcast {broadcast_id} interrupted for graceful shutdown"
            )
        broadcast = await self.repository.get(broadcast_id)
        if broadcast is None:
            raise ValueError("Broadcast not found")
        audience = safe_label(broadcast.audience, limit=32)
        if broadcast.status in {
            "cancelled",
            "completed",
            "completed_with_errors",
            "failed",
        }:
            log.info(
                "event=broadcast stage=start outcome=skipped audience=%s state=%s",
                audience,
                safe_label(broadcast.status, limit=32),
            )
            return

        if broadcast.audience == "explicit":
            recipients = []
        elif broadcast.audience == "admins":
            recipients = await self.users.get_admins()
        else:
            recipients = await self.users.get_broadcast_users(
                broadcast.audience,
                include_alumni=broadcast.alumni_relevant,
            )
        log.info(
            "event=broadcast stage=start outcome=starting audience=%s "
            "recipient_count=%s concurrency=%s max_delivery_attempts=%s",
            audience,
            len(recipients),
            self.concurrency,
            self.max_delivery_attempts,
        )
        if not await self.repository.start(broadcast_id, recipients):
            log.info(
                "event=broadcast stage=start outcome=already_started audience=%s",
                audience,
            )
            return

        outgoing_message, reply_markup = build_web_app_delivery(
            broadcast.message,
            self.mini_app_url,
        )

        while True:
            if stop_event is not None and stop_event.is_set():
                await self._release_interrupted_job(broadcast_id)
                log.info(
                    "event=broadcast stage=drain outcome=interrupted "
                    "audience=%s duration_ms=%s",
                    audience,
                    max(0, round((monotonic() - started_at) * 1000)),
                )
                raise BroadcastInterruptedError(
                    f"Broadcast {broadcast_id} interrupted for graceful shutdown"
                )
            deliveries = await self.repository.claim_deliveries(
                broadcast_id,
                limit=max(self.concurrency * 2, self.concurrency),
                max_attempts=self.max_delivery_attempts,
            )
            if not deliveries:
                break
            log.info(
                "event=broadcast_batch outcome=claimed count=%s "
                "capacity_exhausted=%s",
                len(deliveries),
                str(
                    len(deliveries) >= max(self.concurrency * 2, self.concurrency)
                ).lower(),
            )
            semaphore = asyncio.Semaphore(self.concurrency)
            try:
                batch_results = await asyncio.gather(
                    *(
                        self._deliver(
                            broadcast_id,
                            delivery,
                            outgoing_message,
                            broadcast.disable_notification,
                            reply_markup,
                            semaphore,
                            stop_event=stop_event,
                        )
                        for delivery in deliveries
                    ),
                    return_exceptions=True,
                )
            except asyncio.CancelledError:
                await self._release_interrupted_job(broadcast_id)
                raise
            cancelled_error: asyncio.CancelledError | None = None
            for delivery, item_result in zip(deliveries, batch_results, strict=True):
                if isinstance(item_result, asyncio.CancelledError):
                    if cancelled_error is None:
                        cancelled_error = item_result
                    continue
                if isinstance(item_result, BaseException):
                    if not isinstance(item_result, Exception):
                        raise item_result
                    log.warning(
                        "event=broadcast_delivery outcome=unexpected_error error_type=%s",
                        type(item_result).__name__,
                    )
                    user_id = getattr(delivery, "user_id", None)
                    mark_failed = getattr(self.repository, "mark_failed", None)
                    if user_id is not None and mark_failed is not None:
                        try:
                            await mark_failed(
                                broadcast_id,
                                user_id,
                                f"unexpected:{type(item_result).__name__}",
                            )
                        except Exception as mark_error:
                            log.warning(
                                "event=broadcast_delivery outcome=mark_failed_error "
                                "error_type=%s",
                                type(mark_error).__name__,
                            )
            if cancelled_error is not None:
                await self._release_interrupted_job(broadcast_id)
                raise cancelled_error

        sent_count, failed_count = await self.repository.finish(
            broadcast_id, self.max_delivery_attempts
        )
        unavailable_count = (
            await self.repository.recipient_unavailable_count(broadcast_id)
            if failed_count
            else 0
        )
        await self.audit.record(
            actor_id=broadcast.created_by,
            action="broadcast.completed",
            entity_type="broadcast",
            entity_id=broadcast_id,
            details={
                "sent": sent_count,
                "failed": failed_count,
                "recipient_unavailable": unavailable_count,
            },
        )
        log.info(
            "event=broadcast stage=finish outcome=%s audience=%s "
            "sent_count=%s failed_count=%s recipient_unavailable_count=%s duration_ms=%s",
            (
                "completed_with_unavailable_recipients"
                if failed_count and unavailable_count == failed_count
                else "completed_with_errors"
                if failed_count
                else "success"
            ),
            audience,
            sent_count,
            failed_count,
            unavailable_count,
            max(0, round((monotonic() - started_at) * 1000)),
        )

    async def fail(self, broadcast_id: str, error: str) -> None:
        broadcast = await self.repository.get(broadcast_id)
        await self.repository.fail(broadcast_id)
        await self.audit.record(
            actor_id=broadcast.created_by if broadcast else None,
            action="broadcast.failed",
            entity_type="broadcast",
            entity_id=broadcast_id,
            details={"error": error[:500]},
        )
        log.error("event=broadcast stage=finish outcome=failed")

    async def _deliver(
        self,
        broadcast_id: str,
        delivery: ClaimedDelivery,
        message: str,
        disable_notification: bool,
        reply_markup: InlineKeyboardMarkup | None,
        semaphore: asyncio.Semaphore,
        *,
        stop_event: asyncio.Event | None = None,
    ) -> None:
        with correlation_scope("delivery"):
            await self._deliver_attempt(
                broadcast_id,
                delivery,
                message,
                disable_notification,
                reply_markup,
                semaphore,
                stop_event=stop_event,
            )

    async def _deliver_attempt(
        self,
        broadcast_id: str,
        delivery: ClaimedDelivery,
        message: str,
        disable_notification: bool,
        reply_markup: InlineKeyboardMarkup | None,
        semaphore: asyncio.Semaphore,
        *,
        stop_event: asyncio.Event | None = None,
    ) -> None:
        async with semaphore:
            started_at = monotonic()
            send_started = False
            try:
                proceed = await self.rate_limiter.wait(stop_event=stop_event)
                if not proceed:
                    await self._requeue_delivery(
                        broadcast_id,
                        delivery.user_id,
                        error=None,
                    )
                    return
                manual_confirmation = broadcast_id.startswith(CONFIRMATION_PREFIX)
                reminder = DAY_REMINDER_ID.fullmatch(broadcast_id)
                if manual_confirmation or reminder:
                    kind = (
                        await self.confirmation_delivery(broadcast_id, delivery.user_id)
                        if self.confirmation_delivery is not None else None
                    )
                    if kind is None and manual_confirmation:
                        await self.repository.mark_failed(
                            broadcast_id, delivery.user_id, "terminal:registration_changed"
                        )
                        return
                    if kind == "skip":
                        await self.repository.mark_failed(
                            broadcast_id, delivery.user_id, "terminal:reminder_no_longer_valid"
                        )
                        return
                    if kind is not None:
                        key_id = f"o{reminder[1]}" if reminder else broadcast_id.removeprefix(CONFIRMATION_PREFIX)
                        key = f"{CALLBACK_PREFIX}:{key_id}"
                        buttons = [
                            InlineKeyboardButton(text="Подтвердить участие", callback_data=f"{key}:yes"),
                            InlineKeyboardButton(text="Не смогу прийти", callback_data=f"{key}:no"),
                        ]
                        rows = reply_markup.inline_keyboard if reply_markup else []
                        reply_markup = InlineKeyboardMarkup(inline_keyboard=[buttons, *rows])
                        if reminder:
                            message += "\n\nПодтвердите, сможете ли прийти. Если не ответите, регистрация сохранится."
                        if kind == "captain":
                            message += "\n\nВы капитан команды. Отказ отменит регистрацию всей команды."
                        elif kind == "member":
                            message += "\n\nОтказ отменит только ваше участие в команде."
                send_started = True
                await self.bot.send_message(
                    delivery.user_id,
                    message,
                    disable_notification=disable_notification,
                    reply_markup=reply_markup,
                )
            except asyncio.CancelledError:
                if not send_started:
                    try:
                        await asyncio.wait_for(
                            self._requeue_delivery(
                                broadcast_id,
                                delivery.user_id,
                                error=None,
                            ),
                            timeout=2.0,
                        )
                    except Exception:
                        pass
                raise
            except TelegramRetryAfter as error:
                retry_after = max(0.0, float(error.retry_after))
                error_type, location = error_fields(error)
                log.warning(
                    "event=broadcast_delivery outcome=rate_limited attempt=%s "
                    "max_attempts=%s retry_after_s=%s duration_ms=%s "
                    "error_type=%s error_location=%s",
                    delivery.attempts,
                    self.max_delivery_attempts,
                    retry_after,
                    max(0, round((monotonic() - started_at) * 1000)),
                    error_type,
                    location,
                )
                await self.rate_limiter.pause(retry_after)
                await self._requeue_delivery(
                    broadcast_id,
                    delivery.user_id,
                    error=error_type,
                )
            except Exception as error:
                error_type, location = error_fields(error)
                category, terminal = delivery_failure(error)
                unavailable = category.startswith("terminal:recipient_unavailable:")
                outcome = (
                    "unavailable"
                    if unavailable
                    else "failed"
                    if terminal or delivery.attempts >= self.max_delivery_attempts
                    else "retry"
                )
                (log.warning if unavailable else log.error)(
                    "event=broadcast_delivery outcome=%s attempt=%s "
                    "max_attempts=%s duration_ms=%s error_type=%s error_location=%s failure_category=%s",
                    outcome,
                    delivery.attempts,
                    self.max_delivery_attempts,
                    max(0, round((monotonic() - started_at) * 1000)),
                    error_type,
                    location,
                    category,
                )
                await self.repository.mark_failed(
                    broadcast_id,
                    delivery.user_id,
                    category,
                )
                if outcome == "retry":
                    await asyncio.sleep(min(8, 2 ** max(0, delivery.attempts - 1)))
            else:
                # A persistence failure must not be treated as a Telegram send failure.
                await self.repository.mark_sent(broadcast_id, delivery.user_id)
                log.debug(
                    "event=broadcast_delivery outcome=success attempt=%s duration_ms=%s",
                    delivery.attempts,
                    max(0, round((monotonic() - started_at) * 1000)),
                )
