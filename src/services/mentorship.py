from __future__ import annotations

import asyncio
from html import escape
import logging
import time

from aiogram import Bot
from aiogram.exceptions import TelegramBadRequest, TelegramRetryAfter

from bot.keyboards.mentorship import mentorship_decision_keyboard
from community.showcase import MentorshipNotification
from repositories.community import PostgresShowcaseRepository
from services.broadcasts import AsyncRateLimiter, delivery_failure
from utils.worker_heartbeat import WorkerHeartbeat
from utils.observability import correlation_scope, error_fields, safe_label


log = logging.getLogger(__name__)


def _short(value: str, limit: int) -> str:
    return value if len(value) <= limit else value[: limit - 1].rstrip() + "…"


def _telegram_contact(username: str | None, user_id: int | None) -> str:
    if username:
        return f"@{escape(username.lstrip('@'))}"
    if user_id:
        return f'<a href="tg://user?id={user_id}">Открыть Telegram-профиль</a>'
    return "не привязан"


_HEADING_EMOJI = {
    "application": ("📎", "5204328188867536697"),
    "mentor": ("⭐", "5206377068656360729"),
    "people": ("⭐", "5204050892894010930"),
    "request": ("▶️", "5305603938614015653"),
    "context": ("🗺️", "5305560439185243538"),
    "format": ("🌐", "5206600664653788117"),
}


def _heading(title: str, kind: str, *, custom_emoji: bool) -> str:
    emoji, emoji_id = _HEADING_EMOJI[kind]
    if custom_emoji:
        emoji = f'<tg-emoji emoji-id="{emoji_id}">{emoji}</tg-emoji>'
    return f"{emoji} <b>{escape(title)}</b>"


def _formatted_details(value: str, limit: int) -> str:
    """Bold question labels from the current form, while escaping all answers."""
    formatted = []
    for block in _short(value, limit).split("\n\n"):
        first, separator, rest = block.partition("\n")
        if first.startswith(("Результат после работы с ментором: ", "Курс: ")):
            label, _, answer = first.partition(": ")
            content = f"<b>{escape(label)}:</b> {escape(answer)}"
            if separator:
                content += f"\n{escape(rest)}"
        elif separator and (
            first.endswith(("?", ":"))
            or first in {
                "Вставь план или ссылку на него",
                "Твои вопросы",
                "Резюме или ссылка на него",
            }
        ):
            content = f"<b>{escape(first)}</b>\n{escape(rest)}"
        else:
            content = escape(block)
        formatted.append(content)
    return "\n\n".join(formatted)


def mentorship_notification_text(
    item: MentorshipNotification, *, custom_emoji: bool = True
) -> str:
    mentee_contact = _telegram_contact(item.user_username, item.user_id)
    mentor_contact = _telegram_contact(
        item.mentor_telegram_username,
        item.mentor_telegram_user_id,
    )
    heading = _heading(
        "Вам поступил новый запрос на менторство"
        if item.recipient_kind == "mentor"
        else "Новая заявка в менторскую программу",
        "mentor" if item.recipient_kind == "mentor" else "application",
        custom_emoji=custom_emoji,
    )
    blocks = [
        heading,
        "\n".join(
            [
                _heading("Участники", "people", custom_emoji=custom_emoji),
                f"<b>Менти:</b> {escape(item.user_name)}",
                f"<b>Telegram менти:</b> {mentee_contact}",
                f"<b>Ментор:</b> {escape(item.mentor_name)}",
                f"<b>Telegram ментора:</b> {mentor_contact}",
            ]
        ),
        "\n".join(
            [
                _heading("Запрос", "request", custom_emoji=custom_emoji),
                _formatted_details(item.goal, 1500),
            ]
        ),
    ]
    if item.context:
        blocks.append(
            "\n".join(
                [
                    _heading("Контекст", "context", custom_emoji=custom_emoji),
                    _formatted_details(item.context, 1500),
                ]
            )
        )
    if item.preferred_format:
        blocks.append(
            "\n".join(
                [
                    _heading("Формат", "format", custom_emoji=custom_emoji),
                    escape(item.preferred_format),
                ]
            )
        )
    return "\n\n".join(blocks)


class MentorshipNotificationWorker:
    def __init__(
        self,
        repository: PostgresShowcaseRepository,
        bot: Bot,
        *,
        poll_interval: float = 1.0,
        max_attempts: int = 5,
        stop_timeout: float = 5.0,
        rate_limiter: AsyncRateLimiter | None = None,
    ) -> None:
        self.repository = repository
        self.bot = bot
        self.poll_interval = poll_interval
        self.max_attempts = max_attempts
        self.stop_timeout = stop_timeout
        self.rate_limiter = rate_limiter or AsyncRateLimiter(20.0)
        self._stop_event = asyncio.Event()
        self._task: asyncio.Task[None] | None = None
        self._failure_count = 0
        self._last_failure_log = 0.0
        self._custom_emoji_enabled = True
        self.heartbeat = WorkerHeartbeat("mentorship")

    async def start(self) -> None:
        if self._task is not None and not self._task.done():
            return
        self._stop_event.clear()
        self._task = asyncio.create_task(self._run(), name="mentorship-notifications")
        log.info(
            "event=mentorship_worker stage=start outcome=success "
            "poll_interval_s=%s max_attempts=%s",
            self.poll_interval,
            self.max_attempts,
        )

    async def stop(self, *, timeout: float | None = None) -> None:
        started_at = time.monotonic()
        drain_timeout = self.stop_timeout if timeout is None else timeout
        self._stop_event.set()
        outcome = "success"
        if self._task is not None:
            try:
                await asyncio.wait_for(self._task, timeout=max(0.0, drain_timeout))
            except TimeoutError:
                outcome = "cancelled_after_timeout"
                log.warning(
                    "event=mentorship_worker stage=stop outcome=drain_timeout "
                    "timeout_s=%s",
                    drain_timeout,
                )
                self._task.cancel()
                try:
                    await asyncio.wait_for(self._task, timeout=3.0)
                except (asyncio.CancelledError, TimeoutError):
                    pass
                except Exception as error:
                    outcome = "partial_failure"
                    error_type, location = error_fields(error)
                    log.error(
                        "event=mentorship_worker stage=stop outcome=failure "
                        "error_type=%s error_location=%s",
                        error_type,
                        location,
                    )
            self._task = None
        log.info(
            "event=mentorship_worker stage=stop outcome=%s duration_ms=%s",
            outcome,
            max(0, round((time.monotonic() - started_at) * 1000)),
        )

    async def _release_notification(self, notification_id: int) -> None:
        repo_vars = getattr(self.repository, "__dict__", {})
        pool = repo_vars.get("pool")
        if pool is None and isinstance(self.repository, PostgresShowcaseRepository):
            pool = self.repository.pool
        if pool is None or not callable(getattr(pool, "execute", None)):
            return
        try:
            await asyncio.wait_for(
                pool.execute(
                    """
                    UPDATE mentorship_notification_outbox
                    SET status = 'pending',
                        attempts = GREATEST(attempts - 1, 0),
                        locked_at = NULL,
                        updated_at = CURRENT_TIMESTAMP
                    WHERE id = $1 AND status = 'processing'
                    """,
                    notification_id,
                ),
                timeout=3.0,
            )
        except Exception as error:
            error_type, location = error_fields(error)
            log.warning(
                "event=mentorship_delivery stage=release outcome=failure "
                "error_type=%s error_location=%s",
                error_type,
                location,
            )

    async def _run(self) -> None:
        while not self._stop_event.is_set():
            items: list[MentorshipNotification] = []
            cycle_failed = False
            try:
                items = await self.repository.claim_notifications(
                    limit=10,
                    max_attempts=self.max_attempts,
                )
                if items:
                    kinds: dict[str, int] = {}
                    for item in items:
                        kind = safe_label(item.recipient_kind, limit=24)
                        kinds[kind] = kinds.get(kind, 0) + 1
                    kind_counts = ",".join(
                        f"{kind}:{count}" for kind, count in sorted(kinds.items())
                    )
                    log.info(
                        "event=mentorship_claim outcome=success count=%s kinds=%s "
                        "capacity_exhausted=%s",
                        len(items),
                        kind_counts,
                        str(len(items) >= 10).lower(),
                    )
                for index, item in enumerate(items):
                    if self._stop_event.is_set():
                        for remaining_item in items[index:]:
                            await self._release_notification(
                                remaining_item.notification_id
                            )
                        break
                    try:
                        await self._deliver(item)
                    except asyncio.CancelledError:
                        for remaining_item in items[index + 1 :]:
                            await self._release_notification(
                                remaining_item.notification_id
                            )
                        raise
                    self.heartbeat.beat()
                if self._failure_count:
                    log.info(
                        "event=mentorship_worker stage=claim_or_persist "
                        "outcome=recovered failure_count=%s",
                        self._failure_count,
                    )
                    self._failure_count = 0
                self.heartbeat.beat()
            except Exception as error:
                cycle_failed = True
                self._failure_count += 1
                now = time.monotonic()
                if self._failure_count == 1 or now - self._last_failure_log >= 60:
                    error_type, location = error_fields(error)
                    log.error(
                        "event=mentorship_worker stage=claim_or_persist "
                        "outcome=failure failure_count=%s retry_delay_s=%s "
                        "error_type=%s error_location=%s",
                        self._failure_count,
                        self.poll_interval,
                        error_type,
                        location,
                    )
                    self._last_failure_log = now
            if cycle_failed or not items:
                await self._wait_for_next_poll()

    async def _wait_for_next_poll(self) -> None:
        if self._stop_event.is_set():
            return
        try:
            await asyncio.wait_for(
                self._stop_event.wait(),
                timeout=self.poll_interval,
            )
        except TimeoutError:
            pass

    async def _deliver(self, item: MentorshipNotification) -> None:
        with correlation_scope("notify"):
            started_at = time.monotonic()
            recipient_kind = safe_label(item.recipient_kind, limit=24)
            log.info(
                "event=mentorship_delivery stage=start recipient_kind=%s attempt=%s",
                recipient_kind,
                item.attempts,
            )
            send_started = False
            try:
                async def send(text: str) -> bool:
                    nonlocal send_started
                    if not await self.rate_limiter.wait(stop_event=self._stop_event):
                        return False
                    send_started = True
                    await self.bot.send_message(
                        item.recipient_chat_id,
                        text,
                        message_thread_id=item.message_thread_id,
                        reply_markup=(
                            mentorship_decision_keyboard(item.request_id)
                            if item.recipient_kind == "mentor"
                            else None
                        ),
                    )
                    return True

                try:
                    sent = await send(
                        mentorship_notification_text(
                            item, custom_emoji=self._custom_emoji_enabled
                        )
                    )
                except TelegramBadRequest as error:
                    if not self._custom_emoji_enabled or "emoji" not in str(error).lower():
                        raise
                    self._custom_emoji_enabled = False
                    send_started = False
                    log.warning(
                        "event=mentorship_delivery stage=emoji_fallback "
                        "recipient_kind=%s",
                        recipient_kind,
                    )
                    sent = await send(
                        mentorship_notification_text(item, custom_emoji=False)
                    )
                if not sent:
                    await self._release_notification(item.notification_id)
                    log.info(
                        "event=mentorship_delivery stage=finish outcome=interrupted "
                        "recipient_kind=%s attempt=%s duration_ms=%s",
                        recipient_kind,
                        item.attempts,
                        max(0, round((time.monotonic() - started_at) * 1000)),
                    )
                    return
            except asyncio.CancelledError:
                if not send_started:
                    await self._release_notification(item.notification_id)
                raise
            except TelegramRetryAfter as error:
                retry_after = max(1.0, float(error.retry_after))
                await self.rate_limiter.pause(retry_after)
                error_type, location = error_fields(error)
                log.warning(
                    "event=mentorship_delivery stage=finish outcome=rate_limited "
                    "recipient_kind=%s attempt=%s retry_after_s=%s duration_ms=%s "
                    "error_type=%s error_location=%s",
                    recipient_kind,
                    item.attempts,
                    retry_after,
                    max(0, round((time.monotonic() - started_at) * 1000)),
                    error_type,
                    location,
                )
                repo_vars = getattr(self.repository, "__dict__", {})
                pool = repo_vars.get("pool")
                if pool is None and isinstance(
                    self.repository, PostgresShowcaseRepository
                ):
                    pool = self.repository.pool
                if pool is not None and callable(getattr(pool, "execute", None)):
                    await pool.execute(
                        """
                        UPDATE mentorship_notification_outbox
                        SET status = 'pending',
                            attempts = GREATEST(attempts - 1, 0),
                            available_at = CURRENT_TIMESTAMP
                                + ($3 * INTERVAL '1 second'),
                            locked_at = NULL,
                            last_error = $2,
                            updated_at = CURRENT_TIMESTAMP
                        WHERE id = $1 AND status = 'processing'
                        """,
                        item.notification_id,
                        error_type[:1000],
                        retry_after,
                    )
                else:
                    await self.repository.mark_notification_failed(
                        item.notification_id,
                        error_type,
                        max_attempts=max(self.max_attempts, item.attempts + 1),
                    )
            except Exception as error:
                category, terminal_error = delivery_failure(error)
                terminal = terminal_error or item.attempts >= self.max_attempts
                error_type, location = error_fields(error)
                log.error(
                    "event=mentorship_delivery stage=finish outcome=%s "
                    "recipient_kind=%s attempt=%s max_attempts=%s duration_ms=%s "
                    "error_type=%s error_location=%s",
                    "failed" if terminal else "retry",
                    recipient_kind,
                    item.attempts,
                    self.max_attempts,
                    max(0, round((time.monotonic() - started_at) * 1000)),
                    error_type,
                    location,
                )
                await self.repository.mark_notification_failed(
                    item.notification_id,
                    category if terminal_error else error_type,
                    max_attempts=(
                        min(1, item.attempts)
                        if terminal_error
                        else self.max_attempts
                    ),
                )
            else:
                await self.repository.mark_notification_sent(item.notification_id)
                log.info(
                    "event=mentorship_delivery stage=finish outcome=success "
                    "recipient_kind=%s attempt=%s duration_ms=%s",
                    recipient_kind,
                    item.attempts,
                    max(0, round((time.monotonic() - started_at) * 1000)),
                )
