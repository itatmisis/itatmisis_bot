import datetime as dt
import asyncio
import unittest
from unittest.mock import AsyncMock, patch

from repositories.jobs.models import ScheduledJob
from services.scheduler import BROADCAST_JOB, COWORKING_STATUS_JOB, PersistentScheduler


class PersistentSchedulerTests(unittest.IsolatedAsyncioTestCase):
    def scheduler(self) -> tuple[PersistentScheduler, AsyncMock]:
        jobs = AsyncMock()
        service = PersistentScheduler(
            jobs,
            AsyncMock(),
            AsyncMock(),
            AsyncMock(),
            timezone_name="Europe/Moscow",
        )
        return service, jobs

    async def test_schedule_converts_local_time_to_utc(self) -> None:
        service, jobs = self.scheduler()
        local_run_at = dt.datetime(2026, 8, 7, 18, 0)

        await service.schedule_broadcast(
            job_id="all_2026-08-07",
            run_at=local_run_at,
            message="hello",
            audience="all",
        )

        stored_run_at = jobs.schedule.await_args.args[2]
        self.assertEqual(stored_run_at.utcoffset(), dt.timedelta(0))
        self.assertEqual(stored_run_at.hour, 15)

    async def test_execute_broadcast_resolves_audience_at_run_time(self) -> None:
        service, _ = self.scheduler()
        service.users.get_broadcast_users.return_value = [1, 2]
        job = ScheduledJob(
            id="coworking_broadcast",
            kind=BROADCAST_JOB,
            run_at=dt.datetime.now(dt.UTC),
            payload={"audience": "coworking", "message": "status"},
            attempts=1,
        )

        with patch("services.scheduler.send_broadcast", new=AsyncMock()) as sender:
            await service._execute(job)

        service.users.get_broadcast_users.assert_awaited_once_with(
            "coworking", include_alumni=False
        )
        sender.assert_awaited_once_with(service.bot, "status", [1, 2], False)

    async def test_execute_coworking_status_uses_repository(self) -> None:
        service, _ = self.scheduler()
        job = ScheduledJob(
            id="coworking_status",
            kind=COWORKING_STATUS_JOB,
            run_at=dt.datetime.now(dt.UTC),
            payload={"user_id": 42, "status": "open", "duration": None},
            attempts=1,
        )

        await service._execute(job)

        service.coworking.set_status.assert_awaited_once_with(42, "open", None)

    async def test_due_jobs_execute_concurrently(self) -> None:
        service, jobs = self.scheduler()
        service.concurrency = 2
        due = [
            ScheduledJob(
                id=f"job-{index}",
                kind=COWORKING_STATUS_JOB,
                run_at=dt.datetime.now(dt.UTC),
                payload={"user_id": index, "status": "open", "duration": None},
                attempts=1,
            )
            for index in (1, 2)
        ]
        claims = 0

        async def claim_due(**kwargs: object) -> list[ScheduledJob]:
            nonlocal claims
            claims += 1
            return due if claims == 1 else []

        jobs.claim_due.side_effect = claim_due
        both_started = asyncio.Event()
        release = asyncio.Event()
        started: set[str] = set()

        async def execute(job: ScheduledJob) -> None:
            started.add(job.id)
            if len(started) == 2:
                both_started.set()
            await release.wait()

        with patch.object(service, "_execute", side_effect=execute):
            await service.start()
            await asyncio.wait_for(both_started.wait(), timeout=1)
            self.assertEqual(started, {"job-1", "job-2"})
            release.set()
            await service.stop()

        self.assertEqual(jobs.complete.await_count, 2)

    async def test_final_broadcast_failure_updates_domain_status(self) -> None:
        service, jobs = self.scheduler()
        service.max_attempts = 2
        service.broadcasts = AsyncMock()
        job = ScheduledJob(
            id="all_failed",
            kind=BROADCAST_JOB,
            run_at=dt.datetime.now(dt.UTC),
            payload={"broadcast_id": "all_failed"},
            attempts=2,
        )

        with patch.object(
            service, "_execute", new=AsyncMock(side_effect=RuntimeError("boom"))
        ):
            await service._execute_safely(job)

        service.broadcasts.fail.assert_awaited_once()
        broadcast_id, error = service.broadcasts.fail.await_args.args
        self.assertEqual(broadcast_id, "all_failed")
        self.assertRegex(error, r"^RuntimeError@[^:]+:[^:]+:[0-9]+$")
        self.assertNotIn("boom", error)
        jobs.retry_or_fail.assert_awaited_once()


if __name__ == "__main__":
    unittest.main()
