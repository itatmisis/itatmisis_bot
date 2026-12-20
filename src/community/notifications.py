from __future__ import annotations

from datetime import UTC, datetime, timedelta
from html import escape
import re
from typing import Protocol
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from zoneinfo import ZoneInfo

from pydantic import BaseModel

from repositories.broadcasts import BroadcastRepositoryPostgres
from services.audit import AdminAuditService


_SAFE_URL_RE = re.compile(r"https?://[^\s<>\"'`]+", re.IGNORECASE)


class NotificationOccurrence(BaseModel):
    id: int
    event_id: int
    series_id: int | None = None
    title: str
    starts_at: datetime
    place_name: str
    online_url: str | None = None
    status: str
    change_note: str | None = None
    updated_at: datetime


def _normalize_http_url(raw: str | None) -> str | None:
    if not raw:
        return None
    candidate = raw.strip()
    if not candidate:
        return None
    if candidate.lower().startswith(("http://", "https://")) and not any(
        ch.isspace() for ch in candidate
    ):
        return candidate
    return None


def _extract_stream_url(occurrence: NotificationOccurrence) -> str | None:
    direct = _normalize_http_url(occurrence.online_url)
    if direct is not None:
        return direct
    if occurrence.place_name:
        match = _SAFE_URL_RE.search(occurrence.place_name)
        if match:
            cleaned = match.group(0).rstrip(".,);:!?]")
            if cleaned.lower().startswith(("http://", "https://")):
                return cleaned
    return None


class NotificationRepository(Protocol):
    async def get_occurrence(self, occurrence_id: int) -> NotificationOccurrence | None:
        ...

    async def get_occurrence_recipients(
        self,
        occurrence_id: int,
        *,
        include_hidden: bool = False,
    ) -> list[int]:
        ...

    async def get_series_occurrences(
        self,
        series_id: int,
        *,
        include_hidden: bool = False,
    ) -> list[int]:
        ...

    async def get_event_occurrences(
        self,
        event_id: int,
        *,
        include_hidden: bool = False,
    ) -> list[int]:
        ...

    async def get_application_recipients(self, application_id: int) -> list[int]:
        ...

    async def get_event_title(self, event_id: int) -> str | None:
        ...


class NotificationQueue(Protocol):
    async def enqueue(
        self,
        *,
        broadcast_id: str,
        actor_id: int | None,
        user_ids: list[int],
        message: str,
        run_at: datetime,
        disable_notification: bool = False,
    ) -> bool:
        ...

    async def cancel(self, broadcast_id: str) -> bool:
        ...


class PostgresNotificationQueue:
    def __init__(
        self,
        repository: BroadcastRepositoryPostgres,
        audit: AdminAuditService,
    ) -> None:
        self.repository = repository
        self.audit = audit

    async def enqueue(
        self,
        *,
        broadcast_id: str,
        actor_id: int | None,
        user_ids: list[int],
        message: str,
        run_at: datetime,
        disable_notification: bool = False,
    ) -> bool:
        created = await self.repository.enqueue_explicit(
            broadcast_id=broadcast_id,
            actor_id=actor_id,
            user_ids=user_ids,
            message=message,
            run_at=run_at,
            disable_notification=disable_notification,
        )
        if created:
            await self.audit.record(
                actor_id=actor_id,
                action="notification.queued",
                entity_type="broadcast",
                entity_id=broadcast_id,
                details={"recipient_count": len(set(user_ids))},
            )
        return created

    async def cancel(self, broadcast_id: str) -> bool:
        return await self.repository.cancel(broadcast_id)

    async def cancel_many(self, broadcast_ids: list[str]) -> int:
        return await self.repository.cancel_many(broadcast_ids)

    async def enqueue_many(
        self,
        *,
        actor_id: int | None,
        items: list[tuple[str, int, str, datetime]],
        disable_notification: bool = False,
    ) -> list[str]:
        created = await self.repository.enqueue_explicit_batch(
            actor_id=actor_id,
            items=items,
            disable_notification=disable_notification,
        )
        if created:
            await self.audit.record(
                actor_id=actor_id,
                action="notification.queued",
                entity_type="broadcast",
                entity_id=created[0],
                details={
                    "recipient_count": len(created),
                    "batch_count": len(created),
                },
            )
        return created

    async def replace_reminders(
        self,
        *,
        cancel_ids: list[str],
        items: list[tuple[str, int, str, datetime]],
        actor_id: int | None,
        disable_notification: bool = False,
    ) -> list[str]:
        created = await self.repository.replace_reminders(
            cancel_ids=cancel_ids,
            items=items,
            actor_id=actor_id,
            disable_notification=disable_notification,
        )
        if created:
            await self.audit.record(
                actor_id=actor_id,
                action="notification.queued",
                entity_type="broadcast",
                entity_id=created[0],
                details={
                    "recipient_count": len(created),
                    "batch_count": len(created),
                },
            )
        return created


class CommunityNotificationService:
    REMINDER_OFFSETS = (timedelta(hours=24), timedelta(hours=1))

    def __init__(
        self,
        repository: NotificationRepository,
        queue: NotificationQueue,
        mini_app_url: str,
        timezone_name: str = "Europe/Moscow",
    ) -> None:
        self.repository = repository
        self.queue = queue
        # Keep the canonical directory URL.  Without the trailing slash nginx
        # redirects to it, and older redirect configs dropped the query string
        # containing the event id.
        self.mini_app_url = f"{mini_app_url.rstrip('/')}/"
        self.timezone = ZoneInfo(timezone_name)

    @staticmethod
    def _reminder_id(occurrence_id: int, user_id: int, minutes: int) -> str:
        return f"community:reminder:{occurrence_id}:{user_id}:{minutes}"

    def _event_url(self, event_id: int, *, delivery_id: str, content: str) -> str:
        parsed = urlsplit(self.mini_app_url)
        query = dict(parse_qsl(parsed.query, keep_blank_values=True))
        query.update(
            {
                "event": str(event_id),
                "source": "broadcast",
                "medium": "telegram",
                "content": content,
                "delivery": delivery_id[:128],
            }
        )
        return urlunsplit(
            (
                parsed.scheme,
                parsed.netloc,
                parsed.path,
                urlencode(query),
                parsed.fragment,
            )
        )

    async def schedule_user_reminders(
        self,
        occurrence_id: int,
        user_id: int,
        *,
        actor_id: int | None = None,
        now: datetime | None = None,
        occurrence: NotificationOccurrence | None = None,
    ) -> None:
        if occurrence is None:
            occurrence = await self.repository.get_occurrence(occurrence_id)
        if occurrence is None or occurrence.status == "cancelled":
            return
        current_time = now or datetime.now(UTC)
        local_starts_at = occurrence.starts_at.astimezone(self.timezone)
        for offset in self.REMINDER_OFFSETS:
            run_at = occurrence.starts_at - offset
            if run_at <= current_time:
                continue
            minutes = int(offset.total_seconds() // 60)
            delivery_id = self._reminder_id(occurrence_id, user_id, minutes)
            stream_url = _extract_stream_url(occurrence)
            stream_line = (
                f'Трансляция: <a href="{escape(stream_url, quote=True)}">подключиться</a>\n'
                if stream_url
                else ""
            )
            message = (
                f"⏰ <b>{escape(occurrence.title)}</b>\n"
                f"Начало: {local_starts_at:%d.%m.%Y %H:%M}\n"
                f"Место: {escape(occurrence.place_name or 'будет уточнено')}\n"
                f"{stream_line}\n"
                f'<a href="{escape(self._event_url(occurrence.event_id, delivery_id=delivery_id, content=f"reminder_{minutes}m"), quote=True)}">'
                "Открыть событие</a>"
            )
            await self.queue.enqueue(
                broadcast_id=delivery_id,
                actor_id=actor_id,
                user_ids=[user_id],
                message=message,
                run_at=run_at,
            )

    async def cancel_user_reminders(self, occurrence_id: int, user_id: int) -> None:
        for offset in self.REMINDER_OFFSETS:
            minutes = int(offset.total_seconds() // 60)
            await self.queue.cancel(self._reminder_id(occurrence_id, user_id, minutes))

    async def sync_user_reminders(
        self,
        occurrence_id: int,
        user_id: int,
        *,
        actor_id: int | None = None,
        now: datetime | None = None,
        occurrence: NotificationOccurrence | None = None,
        qualified_recipients: set[int] | None = None,
    ) -> None:
        """Keep reminders while any source still qualifies the participant."""
        if occurrence is None:
            occurrence = await self.repository.get_occurrence(occurrence_id)
        if occurrence is not None and occurrence.status != "cancelled":
            if qualified_recipients is None:
                qualified_recipients = set(
                    await self.repository.get_occurrence_recipients(occurrence_id)
                )
            if user_id in qualified_recipients:
                await self.schedule_user_reminders(
                    occurrence_id,
                    user_id,
                    actor_id=actor_id,
                    now=now,
                    occurrence=occurrence,
                )
                return
        await self.cancel_user_reminders(occurrence_id, user_id)

    async def sync_application_reminders(
        self,
        application_id: int,
        event_id: int,
        *,
        actor_id: int | None = None,
    ) -> None:
        recipients = await self.repository.get_application_recipients(application_id)
        await self.sync_event_reminders(event_id, recipients, actor_id=actor_id)

    async def sync_event_reminders(
        self,
        event_id: int,
        recipients: list[int],
        *,
        actor_id: int | None = None,
    ) -> None:
        if not recipients:
            return
        for occurrence_id in await self.repository.get_event_occurrences(
            event_id, include_hidden=True
        ):
            occurrence = await self.repository.get_occurrence(occurrence_id)
            if occurrence is None or occurrence.status == "cancelled":
                for user_id in recipients:
                    await self.cancel_user_reminders(occurrence_id, user_id)
                continue
            qualified_recipients = set(
                await self.repository.get_occurrence_recipients(occurrence_id)
            )
            for user_id in recipients:
                await self.sync_user_reminders(
                    occurrence_id,
                    user_id,
                    actor_id=actor_id,
                    occurrence=occurrence,
                    qualified_recipients=qualified_recipients,
                )

    async def schedule_series_reminders(
        self,
        series_id: int,
        user_id: int,
        *,
        actor_id: int | None = None,
    ) -> None:
        for occurrence_id in await self.repository.get_series_occurrences(series_id):
            await self.schedule_user_reminders(
                occurrence_id,
                user_id,
                actor_id=actor_id,
            )

    async def cancel_series_reminders(self, series_id: int, user_id: int) -> None:
        for occurrence_id in await self.repository.get_series_occurrences(
            series_id,
            include_hidden=True,
        ):
            await self.sync_user_reminders(occurrence_id, user_id)

    def _build_occurrence_reminder_items(
        self,
        occurrence: NotificationOccurrence,
        recipients: list[int],
        *,
        now: datetime,
    ) -> list[tuple[str, int, str, datetime]]:
        if occurrence.status == "cancelled" or not recipients:
            return []
        local_starts_at = occurrence.starts_at.astimezone(self.timezone)
        stream_url = _extract_stream_url(occurrence)
        stream_line = (
            f'Трансляция: <a href="{escape(stream_url, quote=True)}">подключиться</a>\n'
            if stream_url
            else ""
        )
        escaped_title = escape(occurrence.title)
        escaped_place = escape(occurrence.place_name or "будет уточнено")
        due_offsets: list[tuple[int, datetime]] = []
        for offset in self.REMINDER_OFFSETS:
            run_at = occurrence.starts_at - offset
            if run_at > now:
                due_offsets.append((int(offset.total_seconds() // 60), run_at))
        if not due_offsets:
            return []
        items: list[tuple[str, int, str, datetime]] = []
        for user_id in recipients:
            for minutes, run_at in due_offsets:
                delivery_id = self._reminder_id(occurrence.id, user_id, minutes)
                message = (
                    f"⏰ <b>{escaped_title}</b>\n"
                    f"Начало: {local_starts_at:%d.%m.%Y %H:%M}\n"
                    f"Место: {escaped_place}\n"
                    f"{stream_line}\n"
                    f'<a href="{escape(self._event_url(occurrence.event_id, delivery_id=delivery_id, content=f"reminder_{minutes}m"), quote=True)}">'
                    "Открыть событие</a>"
                )
                items.append((delivery_id, user_id, message, run_at))
        return items

    def _queue_method(self, name: str):
        queue_vars = getattr(self.queue, "__dict__", {})
        method = getattr(type(self.queue), name, None)
        if callable(method):
            return getattr(self.queue, name)
        candidate = queue_vars.get(name)
        return candidate if callable(candidate) else None

    def _repo_method(self, name: str):
        repo_vars = getattr(self.repository, "__dict__", {})
        method = getattr(type(self.repository), name, None)
        if callable(method):
            return getattr(self.repository, name)
        candidate = repo_vars.get(name)
        return candidate if callable(candidate) else None

    async def schedule_event_reminders(
        self,
        event_id: int,
        *,
        actor_id: int | None = None,
    ) -> None:
        occurrence_ids = await self.repository.get_event_occurrences(event_id)
        if not occurrence_ids:
            return
        get_many = self._repo_method("get_occurrences_by_ids")
        occurrences_map = (
            await get_many(occurrence_ids)
            if get_many is not None and len(occurrence_ids) > 1
            else None
        )
        enqueue_many = self._queue_method("enqueue_many")
        now = datetime.now(UTC)
        all_items: list[tuple[str, int, str, datetime]] = []
        for occurrence_id in occurrence_ids:
            occurrence = (
                occurrences_map.get(occurrence_id)
                if occurrences_map is not None
                else await self.repository.get_occurrence(occurrence_id)
            )
            if occurrence is None or occurrence.status == "cancelled":
                continue
            recipients = await self.repository.get_occurrence_recipients(occurrence_id)
            if enqueue_many is not None:
                all_items.extend(
                    self._build_occurrence_reminder_items(
                        occurrence,
                        recipients,
                        now=now,
                    )
                )
            else:
                for user_id in recipients:
                    await self.schedule_user_reminders(
                        occurrence_id,
                        user_id,
                        actor_id=actor_id,
                        now=now,
                        occurrence=occurrence,
                    )
        if enqueue_many is not None and all_items:
            await enqueue_many(actor_id=actor_id, items=all_items)

    async def cancel_event_reminders(self, event_id: int) -> None:
        cancel_many = self._queue_method("cancel_many")
        cancel_ids: list[str] = []
        for occurrence_id in await self.repository.get_event_occurrences(
            event_id,
            include_hidden=True,
        ):
            recipients = await self.repository.get_occurrence_recipients(
                occurrence_id,
                include_hidden=True,
            )
            for user_id in recipients:
                for offset in self.REMINDER_OFFSETS:
                    minutes = int(offset.total_seconds() // 60)
                    cancel_ids.append(self._reminder_id(occurrence_id, user_id, minutes))
        if not cancel_ids:
            return
        if cancel_many is not None:
            await cancel_many(cancel_ids)
            return
        for broadcast_id in cancel_ids:
            await self.queue.cancel(broadcast_id)

    async def notify_occurrence_changed(
        self,
        occurrence_id: int,
        *,
        actor_id: int,
        now: datetime | None = None,
    ) -> None:
        occurrence = await self.repository.get_occurrence(occurrence_id)
        if occurrence is None:
            return
        recipients = await self.repository.get_occurrence_recipients(occurrence_id)
        if not recipients:
            return
        current_time = now or datetime.now(UTC)
        cancelled = occurrence.status == "cancelled"
        heading = "❌ Занятие отменено" if cancelled else "⚠️ Событие изменилось"
        details = escape(occurrence.change_note or "Проверьте новые время и место.")
        revision = int(occurrence.updated_at.timestamp() * 1_000_000)
        delivery_id = f"community:occurrence-change:{occurrence.id}:{revision}"
        local_starts_at = occurrence.starts_at.astimezone(self.timezone)
        message = (
            f"{heading}: <b>{escape(occurrence.title)}</b>\n"
            f"{local_starts_at:%d.%m.%Y %H:%M} · "
            f"{escape(occurrence.place_name or 'место уточняется')}\n"
            f"{details}\n\n"
            f'<a href="{escape(self._event_url(occurrence.event_id, delivery_id=delivery_id, content="occurrence_change"), quote=True)}">'
            "Открыть событие</a>"
        )
        await self.queue.enqueue(
            broadcast_id=delivery_id,
            actor_id=actor_id,
            user_ids=recipients,
            message=message,
            run_at=current_time,
        )
        await self._refresh_occurrence_reminders(
            occurrence,
            recipients,
            actor_id=actor_id,
            now=current_time,
        )

    async def reschedule_occurrence_reminders(
        self,
        occurrence_id: int,
        *,
        actor_id: int,
        now: datetime | None = None,
    ) -> None:
        """Move durable reminders without sending an immediate change message."""
        occurrence = await self.repository.get_occurrence(occurrence_id)
        if occurrence is None:
            return
        recipients = await self.repository.get_occurrence_recipients(occurrence_id)
        await self._refresh_occurrence_reminders(
            occurrence,
            recipients,
            actor_id=actor_id,
            now=now or datetime.now(UTC),
        )

    async def _refresh_occurrence_reminders(
        self,
        occurrence: NotificationOccurrence,
        recipients: list[int],
        *,
        actor_id: int,
        now: datetime,
    ) -> None:
        if not recipients:
            return
        cancel_ids = [
            self._reminder_id(
                occurrence.id,
                user_id,
                int(offset.total_seconds() // 60),
            )
            for user_id in recipients
            for offset in self.REMINDER_OFFSETS
        ]
        items = self._build_occurrence_reminder_items(
            occurrence,
            recipients,
            now=now,
        )
        replace_reminders = self._queue_method("replace_reminders")
        if replace_reminders is not None:
            await replace_reminders(
                cancel_ids=cancel_ids,
                items=items,
                actor_id=actor_id,
            )
            return
        cancel_many = self._queue_method("cancel_many")
        if cancel_many is not None:
            await cancel_many(cancel_ids)
        else:
            for broadcast_id in cancel_ids:
                await self.queue.cancel(broadcast_id)
        if not items:
            return
        enqueue_many = self._queue_method("enqueue_many")
        if enqueue_many is not None:
            await enqueue_many(actor_id=actor_id, items=items)
            return
        for delivery_id, user_id, message, run_at in items:
            await self.queue.enqueue(
                broadcast_id=delivery_id,
                actor_id=actor_id,
                user_ids=[user_id],
                message=message,
                run_at=run_at,
            )

    async def notify_application_status(
        self,
        application_id: int,
        event_id: int,
        application_status: str,
        *,
        actor_id: int,
        decision_message: str | None = None,
        now: datetime | None = None,
    ) -> None:
        recipients = await self.repository.get_application_recipients(application_id)
        title = await self.repository.get_event_title(event_id)
        if not recipients or title is None:
            return
        labels = {
            "approved": "✅ Заявка подтверждена",
            "waitlisted": "⏳ Вы в листе ожидания",
            "rejected": "Заявка не подтверждена",
        }
        label = labels.get(application_status, "Статус заявки изменён")
        delivery_id = (
            f"community:application:{application_id}:{application_status}:"
            f"{int((now or datetime.now(UTC)).timestamp() * 1_000_000)}"
        )
        event_link = escape(
            self._event_url(
                event_id,
                delivery_id=delivery_id,
                content="application_status",
            ),
            quote=True,
        )
        if application_status == "rejected":
            body = decision_message or (
                f"Привет! Твоя заявка на «{title}» не прошла отбор. "
                "Спасибо за интерес к мероприятию. Следи за афишей — "
                "впереди будут новые возможности."
            )
            message = f'{escape(body)}\n\n<a href="{event_link}">Открыть событие</a>'
        else:
            message = (
                f"{label}: <b>{escape(title)}</b>\n\n"
                f'<a href="{event_link}">Открыть событие</a>'
            )
        await self.queue.enqueue(
            broadcast_id=delivery_id,
            actor_id=actor_id,
            user_ids=recipients,
            message=message,
            run_at=now or datetime.now(UTC),
        )
