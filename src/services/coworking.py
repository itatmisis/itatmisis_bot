from __future__ import annotations

from datetime import datetime, timedelta

from controllers.coworking import CoworkingController
from repositories.coworking.models import CoworkingStatus
from repositories.users.models import TelegramUser
from services.audit import AdminAuditService
from services.broadcasts import BroadcastService
from services.scheduler import PersistentScheduler


class InvalidCoworkingDuration(ValueError):
    pass


class CoworkingService:
    """Orchestrates status, timers, notifications and audit as one use case."""

    def __init__(
        self,
        controller: CoworkingController,
        scheduler: PersistentScheduler,
        broadcasts: BroadcastService,
        audit: AdminAuditService,
    ) -> None:
        self.controller = controller
        self.scheduler = scheduler
        self.broadcasts = broadcasts
        self.audit = audit

    async def get_status(self) -> CoworkingStatus | None:
        return await self.controller.get_status()

    async def get_subscriber_count(self) -> int:
        return len(await self.controller.get_subscribed_ids())

    async def is_subscribed(self, user_id: int) -> bool:
        return await self.controller.is_subscribed(user_id)

    async def subscribe(self, user_id: int, subscribed: bool) -> None:
        await self.controller.subscribe_user(user_id, subscribed)

    @staticmethod
    def validate_duration(
        value: str | None, now: datetime | None = None, *, latest_hour: int = 20
    ) -> int:
        try:
            duration = int(value or "")
        except ValueError as error:
            raise InvalidCoworkingDuration("not_a_positive_integer") from error
        if duration <= 0:
            raise InvalidCoworkingDuration("not_a_positive_integer")
        now = now or datetime.now()
        if now + timedelta(minutes=duration) > now.replace(
            hour=latest_hour, minute=0, second=0, microsecond=0
        ):
            raise InvalidCoworkingDuration(f"after_{latest_hour:02d}_00")
        return duration

    async def gain_control(
        self,
        actor: TelegramUser,
        *,
        autoclose_message: str,
        autoclose_admin_message: str,
        permission_prevalidated: bool = False,
    ) -> None:
        await self._set_status(
            actor,
            CoworkingStatus.OPEN,
            permission_prevalidated=permission_prevalidated,
        )
        await self._schedule_autoclose(
            actor, autoclose_message, autoclose_admin_message
        )
        await self.audit.record(
            actor_id=actor.tg_id,
            action="coworking.control_gained",
            entity_type="coworking",
            entity_id="status",
        )

    async def open(
        self,
        actor: TelegramUser,
        *,
        notification_message: str,
        autoclose_message: str,
        autoclose_admin_message: str,
        permission_prevalidated: bool = False,
    ) -> None:
        await self._set_status(
            actor,
            CoworkingStatus.OPEN,
            permission_prevalidated=permission_prevalidated,
        )
        await self.scheduler.cancel("coworking_status")
        await self.broadcasts.cancel_prefix("cw_reopen_", actor.tg_id)
        await self._schedule_autoclose(
            actor, autoclose_message, autoclose_admin_message
        )
        await self._notify(actor.tg_id, notification_message, "cw_open")
        await self.audit.record(
            actor_id=actor.tg_id,
            action="coworking.opened",
            entity_type="coworking",
            entity_id="status",
        )

    async def close(
        self,
        actor: TelegramUser,
        *,
        duration: int,
        notification_message: str,
        reopen_message: str | None = None,
        reopen_at: datetime | None = None,
        permission_prevalidated: bool = False,
    ) -> None:
        normalized_duration = duration if duration > 0 else None
        await self._set_status(
            actor,
            CoworkingStatus.CLOSE,
            normalized_duration,
            permission_prevalidated=permission_prevalidated,
        )
        if duration == -1:
            await self.scheduler.cancel("coworking_status")
            await self.broadcasts.cancel_prefix("cw_reopen_", actor.tg_id)
            await self._cancel_autoclose(actor.tg_id)
        else:
            run_at = reopen_at or datetime.now() + timedelta(minutes=duration)
            await self.scheduler.schedule_coworking_status(
                job_id="coworking_status",
                run_at=run_at,
                user_id=actor.tg_id,
                status=CoworkingStatus.OPEN,
            )
            if reopen_message is None:
                raise ValueError("Reopen message is required for temporary closure")
            await self.broadcasts.enqueue(
                actor_id=actor.tg_id,
                audience="coworking",
                message=reopen_message,
                run_at=run_at,
                broadcast_id=BroadcastService.new_id("cw_reopen", run_at),
            )
        await self._notify(actor.tg_id, notification_message, "cw_close")
        await self.audit.record(
            actor_id=actor.tg_id,
            action="coworking.closed",
            entity_type="coworking",
            entity_id="status",
            details={"duration": normalized_duration},
        )

    async def _notify(self, actor_id: int, message: str, prefix: str) -> None:
        run_at = datetime.now()
        await self.broadcasts.enqueue(
            actor_id=actor_id,
            audience="coworking",
            message=message,
            run_at=run_at,
            broadcast_id=BroadcastService.new_id(prefix, run_at),
        )

    async def _set_status(
        self,
        actor: TelegramUser,
        status: str,
        duration: int | None = None,
        *,
        permission_prevalidated: bool,
    ) -> CoworkingStatus:
        if permission_prevalidated:
            if duration is None:
                return await self.controller.set_status_for_authorized_actor(
                    actor, status
                )
            return await self.controller.set_status_for_authorized_actor(
                actor, status, duration
            )
        if duration is None:
            return await self.controller.set_status(actor.tg_id, status)
        return await self.controller.set_status(actor.tg_id, status, duration)

    async def _schedule_autoclose(
        self,
        actor: TelegramUser,
        close_message: str,
        admin_message: str,
    ) -> None:
        await self._cancel_autoclose(actor.tg_id)
        current_time = datetime.now()
        run_at = current_time.replace(hour=22, minute=0, second=0, microsecond=0)
        if run_at <= current_time:
            run_at += timedelta(days=1)
        await self.scheduler.schedule_coworking_status(
            job_id="coworking_autoclose",
            run_at=run_at,
            user_id=actor.tg_id,
            status=CoworkingStatus.CLOSE,
        )
        await self.broadcasts.enqueue(
            actor_id=actor.tg_id,
            audience="coworking",
            message=close_message,
            run_at=run_at,
            broadcast_id=BroadcastService.new_id("cw_autoclose_users", run_at),
        )
        # Opening and gaining control both replace the previous autoclose jobs.
        # The actor is therefore the current responsible, not the admin audience.
        await self.broadcasts.enqueue_to_users(
            actor_id=actor.tg_id,
            user_ids=[actor.tg_id],
            message=admin_message,
            run_at=run_at,
            broadcast_id=BroadcastService.new_id("cw_autoclose_admins", run_at),
        )

    async def _cancel_autoclose(self, actor_id: int) -> None:
        await self.scheduler.cancel("coworking_autoclose")
        await self.broadcasts.cancel_prefix("cw_autoclose_", actor_id)
