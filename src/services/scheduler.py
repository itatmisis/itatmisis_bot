from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime, timezone
from typing import Any
from zoneinfo import ZoneInfo

from aiogram import Bot

from repositories.coworking import CoworkingRepositoryBase
from repositories.jobs import ScheduledJob, ScheduledJobRepositoryPostgres
from repositories.users import UserRepositoryBase
from services.broadcasts import (
    BroadcastAlreadyRunningError,
    BroadcastInterruptedError,
    BroadcastService,
)
from utils.broadcast import send_broadcast
from utils.worker_heartbeat import WorkerHeartbeat
from utils.observability import (
    correlation_scope,
    error_fields,
    error_summary,
    safe_label,
)


log = logging.getLogger(__name__)

BROADCAST_JOB = "broadcast"
COWORKING_STATUS_JOB = "coworking_status"


class PersistentScheduler:
    """Restart-safe scheduled job service backed by PostgreSQL."""

    def __init__(
        self,
        jobs: ScheduledJobRepositoryPostgres,
        users: UserRepositoryBase,
        coworking: CoworkingRepositoryBase,
        bot: Bot,
        *,
        timezone_name: str = "Europe/Moscow",
        poll_interval: float = 1.0,
        max_attempts: int = 5,
        concurrency: int = 4,
        stale_after_seconds: float = 300.0,
        lease_heartbeat_interval: float = 45.0,
        stop_timeout: float = 15.0,
        broadcasts: BroadcastService | None = None,
    ) -> None:
        self.jobs = jobs
        self.users = users
        self.coworking = coworking
        self.bot = bot
        self.timezone = ZoneInfo(timezone_name)
        self.poll_interval = poll_interval
        self.max_attempts = max_attempts
        self.concurrency = concurrency
        self.stale_after_seconds = stale_after_seconds
        self.lease_heartbeat_interval = lease_heartbeat_interval
        self.stop_timeout = stop_timeout
        self.broadcasts = broadcasts
        self._stop_event = asyncio.Event()
        self._task: asyncio.Task[None] | None = None
        self._running_tasks: set[asyncio.Task[None]] = set()
        self._active_job_ids: set[str] = set()
        self._last_saturation_log = 0.0
        self._claim_failure_count = 0
        self._last_claim_failure_log = 0.0
        self.heartbeat = WorkerHeartbeat("scheduler")

    def _to_utc(self, value: datetime) -> datetime:
        if value.tzinfo is None:
            value = value.replace(tzinfo=self.timezone)
        return value.astimezone(timezone.utc)

    async def start(self) -> None:
        if self._task is not None and not self._task.done():
            return
        self._stop_event.clear()
        self._task = asyncio.create_task(self._run(), name="persistent-scheduler")
        log.info(
            "event=scheduler stage=start outcome=success concurrency=%s "
            "poll_interval_s=%s max_attempts=%s stale_after_s=%s",
            self.concurrency,
            self.poll_interval,
            self.max_attempts,
            self.stale_after_seconds,
        )

    async def stop(self, *, timeout: float | None = None) -> None:
        started_at = time.monotonic()
        drain_timeout = self.stop_timeout if timeout is None else timeout
        deadline = started_at + max(0.0, drain_timeout)
        log.info(
            "event=scheduler stage=stop outcome=starting running_tasks=%s timeout_s=%s",
            len(self._running_tasks),
            drain_timeout,
        )
        self._stop_event.set()
        if self._task is not None:
            loop_timeout = max(0.1, min(5.0, deadline - time.monotonic()))
            try:
                await asyncio.wait_for(self._task, timeout=loop_timeout)
            except TimeoutError:
                log.warning(
                    "event=scheduler stage=stop outcome=loop_cancel_timeout timeout_s=%s",
                    loop_timeout,
                )
                self._task.cancel()
                await asyncio.gather(self._task, return_exceptions=True)
            self._task = None
        task_outcomes: list[bool] = []
        if self._running_tasks:
            tasks = tuple(self._running_tasks)
            remaining = max(0.0, deadline - time.monotonic())
            done, pending = await asyncio.wait(tasks, timeout=remaining)
            if pending:
                log.warning(
                    "event=scheduler stage=stop outcome=drain_timeout "
                    "pending_tasks=%s timeout_s=%s",
                    len(pending),
                    drain_timeout,
                )
                for task in pending:
                    task.cancel()
                cancel_done, still_pending = await asyncio.wait(
                    pending, timeout=3.0
                )
                done = done | cancel_done
                for task in still_pending:
                    self._running_tasks.discard(task)
                    task_outcomes.append(False)
            task_outcomes.extend(self._observe_task_result(task) for task in done)
        log.info(
            "event=scheduler stage=stop outcome=%s duration_ms=%s failed_tasks=%s",
            "success" if all(task_outcomes) else "partial_failure",
            max(0, round((time.monotonic() - started_at) * 1000)),
            task_outcomes.count(False),
        )

    async def schedule_broadcast(
        self,
        *,
        job_id: str,
        run_at: datetime,
        message: str,
        audience: str | None = None,
        user_ids: list[int] | None = None,
        disable_notification: bool = False,
    ) -> None:
        if (audience is None) == (user_ids is None):
            raise ValueError("Exactly one broadcast target must be supplied")
        payload: dict[str, Any] = {
            "message": message,
            "disable_notification": disable_notification,
        }
        if audience is not None:
            payload["audience"] = audience
        else:
            payload["user_ids"] = user_ids
        await self.jobs.schedule(job_id, BROADCAST_JOB, self._to_utc(run_at), payload)
        log.info(
            "event=scheduler_enqueue outcome=success job_kind=broadcast "
            "target=%s recipient_count=%s delay_s=%s",
            "audience" if audience is not None else "explicit",
            0 if user_ids is None else len(set(user_ids)),
            max(
                0,
                round(
                    (self._to_utc(run_at) - datetime.now(timezone.utc)).total_seconds()
                ),
            ),
        )

    async def schedule_coworking_status(
        self,
        *,
        job_id: str,
        run_at: datetime,
        user_id: int,
        status: str,
        duration: int | None = None,
    ) -> None:
        await self.jobs.schedule(
            job_id,
            COWORKING_STATUS_JOB,
            self._to_utc(run_at),
            {"user_id": user_id, "status": status, "duration": duration},
        )
        log.info(
            "event=scheduler_enqueue outcome=success job_kind=coworking_status "
            "delay_s=%s",
            max(
                0,
                round(
                    (self._to_utc(run_at) - datetime.now(timezone.utc)).total_seconds()
                ),
            ),
        )

    async def cancel(self, job_id: str) -> bool:
        return await self.jobs.cancel(job_id)

    async def get_jobs(self, prefix: str) -> dict[str, datetime]:
        jobs = await self.jobs.list_pending(prefix)
        return {
            job_id: run_at.astimezone(self.timezone) for job_id, run_at in jobs.items()
        }

    async def _run(self) -> None:
        while not self._stop_event.is_set():
            self._drain_done_tasks()
            available = self.concurrency - len(self._running_tasks)
            if available <= 0:
                now = time.monotonic()
                if now - self._last_saturation_log >= 60:
                    log.warning(
                        "event=scheduler_capacity outcome=saturated "
                        "running_tasks=%s concurrency=%s",
                        len(self._running_tasks),
                        self.concurrency,
                    )
                    self._last_saturation_log = now
                await self._wait_for_activity()
                self.heartbeat.beat()
                continue
            try:
                jobs = await self.jobs.claim_due(
                    limit=available,
                    stale_after_seconds=self.stale_after_seconds,
                )
            except Exception as error:
                self._claim_failure_count += 1
                now = time.monotonic()
                if (
                    self._claim_failure_count == 1
                    or now - self._last_claim_failure_log >= 60
                ):
                    error_type, location = error_fields(error)
                    log.error(
                        "event=scheduler_claim outcome=failure failure_count=%s "
                        "retry_delay_s=%s error_type=%s error_location=%s",
                        self._claim_failure_count,
                        self.poll_interval,
                        error_type,
                        location,
                    )
                    self._last_claim_failure_log = now
                await self._wait_for_next_poll()
                continue
            if self._claim_failure_count:
                log.info(
                    "event=scheduler_claim outcome=recovered failure_count=%s",
                    self._claim_failure_count,
                )
                self._claim_failure_count = 0
            self.heartbeat.beat()
            if jobs:
                now_utc = datetime.now(timezone.utc)
                oldest_lag_s = max(
                    0,
                    round(
                        max(
                            (now_utc - self._to_utc(job.run_at)).total_seconds()
                            for job in jobs
                        )
                    ),
                )
                kinds: dict[str, int] = {}
                for job in jobs:
                    kind = safe_label(job.kind, limit=32)
                    kinds[kind] = kinds.get(kind, 0) + 1
                kind_counts = ",".join(
                    f"{kind}:{count}" for kind, count in sorted(kinds.items())
                )
                log.info(
                    "event=scheduler_claim outcome=success count=%s kinds=%s "
                    "oldest_lag_s=%s capacity_exhausted=%s running_tasks=%s",
                    len(jobs),
                    kind_counts,
                    oldest_lag_s,
                    str(len(jobs) >= available).lower(),
                    len(self._running_tasks),
                )
            for job in jobs:
                if job.id in self._active_job_ids:
                    log.warning(
                        "event=scheduler_job stage=claim outcome=duplicate_active "
                        "job_kind=%s attempt=%s",
                        safe_label(job.kind, limit=32),
                        job.attempts,
                    )
                    continue
                self._active_job_ids.add(job.id)
                task = asyncio.create_task(
                    self._execute_safely(job, _claimed_active=True),
                    name="scheduled-job",
                )
                self._running_tasks.add(task)
            if jobs:
                continue
            await self._wait_for_activity()

    async def _wait_for_activity(self) -> None:
        if not self._running_tasks:
            await self._wait_for_next_poll()
            return
        stop_task = asyncio.create_task(self._stop_event.wait())
        done, pending = await asyncio.wait(
            {*self._running_tasks, stop_task},
            timeout=self.poll_interval,
            return_when=asyncio.FIRST_COMPLETED,
        )
        if stop_task in pending:
            stop_task.cancel()
        await asyncio.gather(stop_task, return_exceptions=True)
        for task in done:
            if task is not stop_task:
                self._observe_task_result(task)

    def _drain_done_tasks(self) -> None:
        for task in tuple(self._running_tasks):
            if task.done():
                self._observe_task_result(task)

    def _observe_task_result(self, task: asyncio.Task[Any]) -> bool:
        """Retrieve every task exception so asyncio never emits an unsafe repr."""
        self._running_tasks.discard(task)
        if task.cancelled():
            log.warning("event=scheduler_task outcome=cancelled")
            return False
        error = task.exception()
        if error is not None:
            error_type, location = error_fields(error)
            log.error(
                "event=scheduler_task outcome=unhandled_failure "
                "error_type=%s error_location=%s",
                error_type,
                location,
            )
            return False
        return True

    async def _wait_for_next_poll(self) -> None:
        if self._stop_event.is_set():
            return
        try:
            await asyncio.wait_for(self._stop_event.wait(), timeout=self.poll_interval)
        except TimeoutError:
            pass

    async def _lease_heartbeat(self, job_id: str, job_kind: str) -> None:
        touch_lease = getattr(self.jobs, "touch_lease", None)
        if touch_lease is None:
            return
        interval = min(
            self.lease_heartbeat_interval,
            max(1.0, self.stale_after_seconds / 3.0),
        )
        while True:
            await asyncio.sleep(interval)
            try:
                await touch_lease(job_id)
            except asyncio.CancelledError:
                raise
            except Exception as error:
                error_type, location = error_fields(error)
                log.warning(
                    "event=scheduler_lease outcome=failure job_kind=%s "
                    "error_type=%s error_location=%s",
                    job_kind,
                    error_type,
                    location,
                )

    async def _release_job(self, job: ScheduledJob, job_kind: str) -> None:
        try:
            jobs_vars = getattr(self.jobs, "__dict__", {})
            release_fn = getattr(type(self.jobs), "release", None)
            if callable(release_fn) or callable(jobs_vars.get("release")):
                await asyncio.wait_for(
                    self.jobs.release(job.id),  # type: ignore[attr-defined]
                    timeout=3.0,
                )
                return
            pool = jobs_vars.get("pool")
            if pool is None and isinstance(self.jobs, ScheduledJobRepositoryPostgres):
                pool = self.jobs.pool
            if pool is not None and callable(getattr(pool, "execute", None)):
                await asyncio.wait_for(
                    pool.execute(
                        """
                        UPDATE scheduled_jobs
                        SET
                            status = 'pending',
                            attempts = GREATEST(attempts - 1, 0),
                            locked_at = NULL,
                            updated_at = CURRENT_TIMESTAMP
                        WHERE id = $1 AND status = 'running'
                        """,
                        job.id,
                    ),
                    timeout=3.0,
                )
        except Exception as error:
            error_type, location = error_fields(error)
            log.warning(
                "event=scheduler_job stage=release outcome=failure job_kind=%s "
                "error_type=%s error_location=%s",
                job_kind,
                error_type,
                location,
            )

    async def _execute_safely(
        self, job: ScheduledJob, *, _claimed_active: bool = False
    ) -> None:
        job_kind = safe_label(job.kind, limit=32)
        if not _claimed_active:
            if job.id in self._active_job_ids:
                log.warning(
                    "event=scheduler_job stage=start outcome=duplicate_active "
                    "job_kind=%s attempt=%s",
                    job_kind,
                    job.attempts,
                )
                return
            self._active_job_ids.add(job.id)
        heartbeat_task = asyncio.create_task(
            self._lease_heartbeat(job.id, job_kind),
            name=f"scheduler-lease-{job.id}",
        )
        try:
            with correlation_scope("job"):
                started_at = time.monotonic()
                lag_s = max(
                    0,
                    round(
                        (
                            datetime.now(timezone.utc) - self._to_utc(job.run_at)
                        ).total_seconds()
                    ),
                )
                log.info(
                    "event=scheduler_job stage=start job_kind=%s attempt=%s lag_s=%s",
                    job_kind,
                    job.attempts,
                    lag_s,
                )
                try:
                    await self._execute(job)
                except BroadcastAlreadyRunningError:
                    log.warning(
                        "event=scheduler_job stage=finish outcome=already_running "
                        "job_kind=%s attempt=%s duration_ms=%s",
                        job_kind,
                        job.attempts,
                        max(0, round((time.monotonic() - started_at) * 1000)),
                    )
                    return
                except BroadcastInterruptedError:
                    await self._release_job(job, job_kind)
                    log.info(
                        "event=scheduler_job stage=finish outcome=interrupted "
                        "job_kind=%s attempt=%s duration_ms=%s",
                        job_kind,
                        job.attempts,
                        max(0, round((time.monotonic() - started_at) * 1000)),
                    )
                    return
                except asyncio.CancelledError:
                    await self._release_job(job, job_kind)
                    log.warning(
                        "event=scheduler_job stage=finish outcome=cancelled "
                        "job_kind=%s attempt=%s duration_ms=%s",
                        job_kind,
                        job.attempts,
                        max(0, round((time.monotonic() - started_at) * 1000)),
                    )
                    raise
                except Exception as error:
                    terminal = job.attempts >= self.max_attempts
                    retry_delay = min(30.0 * (2 ** (job.attempts - 1)), 600.0)
                    error_type, location = error_fields(error)
                    log.error(
                        "event=scheduler_job stage=finish outcome=%s job_kind=%s "
                        "attempt=%s max_attempts=%s retry_delay_s=%s duration_ms=%s "
                        "error_type=%s error_location=%s",
                        "failed" if terminal else "retry",
                        job_kind,
                        job.attempts,
                        self.max_attempts,
                        0 if terminal else retry_delay,
                        max(0, round((time.monotonic() - started_at) * 1000)),
                        error_type,
                        location,
                    )
                    if (
                        terminal
                        and job.kind == BROADCAST_JOB
                        and self.broadcasts is not None
                        and job.payload.get("broadcast_id") is not None
                    ):
                        try:
                            await self.broadcasts.fail(
                                str(job.payload["broadcast_id"]), error_summary(error)
                            )
                        except Exception as state_error:
                            state_error_type, state_location = error_fields(state_error)
                            log.error(
                                "event=broadcast_state outcome=mark_failed_error "
                                "error_type=%s error_location=%s",
                                state_error_type,
                                state_location,
                            )
                    await self.jobs.retry_or_fail(
                        job.id,
                        error_summary(error),
                        job.attempts,
                        self.max_attempts,
                        retry_delay,
                    )
                    return

                try:
                    await self.jobs.complete(job.id)
                except Exception as error:
                    error_type, location = error_fields(error)
                    log.error(
                        "event=scheduler_job stage=ack outcome=failure job_kind=%s "
                        "error_type=%s error_location=%s",
                        job_kind,
                        error_type,
                        location,
                    )
                    raise
                log.info(
                    "event=scheduler_job stage=finish outcome=success job_kind=%s "
                    "attempt=%s duration_ms=%s",
                    job_kind,
                    job.attempts,
                    max(0, round((time.monotonic() - started_at) * 1000)),
                )
        finally:
            heartbeat_task.cancel()
            await asyncio.gather(heartbeat_task, return_exceptions=True)
            self._active_job_ids.discard(job.id)

    async def _execute(self, job: ScheduledJob) -> None:
        if job.kind == BROADCAST_JOB:
            broadcast_id = job.payload.get("broadcast_id")
            if broadcast_id is not None:
                if self.broadcasts is None:
                    raise RuntimeError("Broadcast service is not configured")
                await self.broadcasts.execute(
                    str(broadcast_id),
                    stop_event=self._stop_event,
                )
                return
            await self._execute_broadcast(job.payload)
            return
        if job.kind == COWORKING_STATUS_JOB:
            await self.coworking.set_status(
                int(job.payload["user_id"]),
                str(job.payload["status"]),
                job.payload.get("duration"),
            )
            return
        raise ValueError(f"Unknown scheduled job kind: {job.kind}")

    async def _execute_broadcast(self, payload: dict[str, Any]) -> None:
        if "audience" in payload:
            audience = str(payload["audience"])
            if audience == "admins":
                users = await self.users.get_admins()
            else:
                users = await self.users.get_broadcast_users(
                    audience,
                    include_alumni=bool(payload.get("alumni_relevant", False)),
                )
        else:
            users = await self.users.filter_broadcast_users(
                [int(user_id) for user_id in payload["user_ids"]]
            )
        await send_broadcast(
            self.bot,
            str(payload["message"]),
            users,
            bool(payload.get("disable_notification", False)),
        )
