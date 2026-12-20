from __future__ import annotations

import asyncio
import logging
from pathlib import Path

from aiogram.exceptions import TelegramRetryAfter
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, WebAppInfo

from academic_credit.exports import build_export
from academic_credit.models import CreditError, can_preapprove, now
from academic_credit.service import rowdict
from community.consents import PERSONAL_DATA_CONSENT_VERSION
from repositories.community.auth import PostgresAuthRepository
from services.broadcasts import AsyncRateLimiter, delivery_failure
from utils.worker_heartbeat import WorkerHeartbeat


log = logging.getLogger(__name__)


class CreditWorker:
    """Durable jobs; several bot replicas can safely claim different rows."""

    def __init__(
        self,
        service,
        bot,
        root: Path,
        mini_app_url: str,
        *,
        rate_limiter: AsyncRateLimiter | None = None,
    ):
        self.service, self.bot, self.root = service, bot, root
        self.url = mini_app_url.rstrip("/")
        self.rate_limiter = rate_limiter or AsyncRateLimiter(20.0)
        self.task: asyncio.Task[None] | None = None
        self.export_task: asyncio.Task[None] | None = None
        self.heartbeat = WorkerHeartbeat("credit")

    async def start(self):
        self.task = asyncio.create_task(self.run(), name="academic-credit-worker")
        self.export_task = asyncio.create_task(
            self.run_exports(), name="academic-credit-exports"
        )

    async def stop(self):
        tasks = [task for task in (self.task, self.export_task) if task is not None]
        for task in tasks:
            task.cancel()
        if tasks:
            done, pending = await asyncio.wait(tasks, timeout=5.0)
            for task in done:
                try:
                    task.result()
                except asyncio.CancelledError:
                    pass
                except Exception:
                    log.exception("Academic credit worker task errored during shutdown")
            if pending:
                log.warning(
                    "Academic credit worker stop timed out with %s pending task(s)",
                    len(pending),
                )
        self.task = None
        self.export_task = None

    async def run(self):
        while True:
            try:
                await self.tick(include_exports=False)
                self.heartbeat.beat()
            except Exception:
                log.exception("Academic credit worker tick failed")
            await asyncio.sleep(5)

    async def run_exports(self):
        while True:
            try:
                await self.process_export()
            except Exception:
                log.exception("Academic export worker failed")
            await asyncio.sleep(5)

    async def tick(self, include_exports=True):
        pool = self.service.pool
        async with pool.acquire() as db, db.transaction():
            campaigns = await db.fetch(
                """SELECT * FROM ac_campaigns WHERE
                (opens_at <= now() AND NOT selection_open) OR (selection_open AND closes_at <= now())
                ORDER BY id FOR UPDATE SKIP LOCKED"""
            )
            for raw in campaigns:
                campaign = rowdict(raw)
                if campaign["closes_at"] and campaign["closes_at"] <= now():
                    await db.execute(
                        "UPDATE ac_campaigns SET selection_open=false,opens_at=NULL,closes_at=NULL WHERE id=$1",
                        campaign["id"],
                    )
                    action = "selection.closed_by_schedule"
                else:
                    await db.execute(
                        "UPDATE ac_campaigns SET selection_open=true,opens_at=NULL WHERE id=$1",
                        campaign["id"],
                    )
                    from academic_credit.selection import queue_selection_notifications
                    await queue_selection_notifications(self.service, db, campaign)
                    action = "selection.opened_by_schedule"
                await self.service.audit(
                    db, None, action, data={"campaign_id": campaign["id"]}
                )
        for _ in range(30):
            job = await pool.fetchrow(
                """UPDATE ac_outbox SET state='sending',locked_at=now(),attempts=attempts+1
                WHERE id=(SELECT id FROM ac_outbox WHERE (state='pending' AND available_at<=now())
                    OR (state='sending' AND locked_at<now()-interval '5 minutes')
                    ORDER BY id FOR UPDATE SKIP LOCKED LIMIT 1) RETURNING *"""
            )
            if not job:
                break
            await self.deliver(dict(job))
        if include_exports:
            await self.process_export()

    async def process_export(self):
        pool = self.service.pool
        job = await pool.fetchrow(
            """UPDATE ac_exports SET state='running',locked_at=now()
            WHERE id=(SELECT id FROM ac_exports WHERE state='pending'
                OR (state='running' AND locked_at<now()-interval '30 minutes')
                ORDER BY created_at FOR UPDATE SKIP LOCKED LIMIT 1) RETURNING *"""
        )
        if job:

            async def lease():
                while True:
                    await asyncio.sleep(60)
                    try:
                        await pool.execute(
                            "UPDATE ac_exports SET locked_at=now() WHERE id=$1 AND state='running'",
                            job["id"],
                        )
                    except asyncio.CancelledError:
                        raise
                    except Exception:
                        log.warning(
                            "Academic export lease heartbeat failed id=%s",
                            job["id"],
                            exc_info=True,
                        )

            heartbeat = asyncio.create_task(lease())
            try:
                await asyncio.to_thread(build_export, rowdict(job), self.root)
                await pool.execute(
                    "UPDATE ac_exports SET state='ready',error='' WHERE id=$1",
                    job["id"],
                )
            except asyncio.CancelledError:
                log.warning(
                    "Academic export cancelled; rolling back to pending id=%s",
                    job["id"],
                )
                try:
                    await asyncio.wait_for(
                        pool.execute(
                            "UPDATE ac_exports SET state='pending',locked_at=NULL WHERE id=$1 AND state='running'",
                            job["id"],
                        ),
                        timeout=3.0,
                    )
                except Exception:
                    log.exception(
                        "Failed to roll back cancelled academic export id=%s",
                        job["id"],
                    )
                raise
            except Exception:
                log.exception("Academic export failed id=%s", job["id"])
                await pool.execute(
                    "UPDATE ac_exports SET state='failed',error=$2 WHERE id=$1",
                    job["id"],
                    "Не удалось собрать выгрузку. Проверьте наличие материалов и журнал сервера; затем повторите сборку.",
                )
            finally:
                heartbeat.cancel()
                try:
                    await heartbeat
                except asyncio.CancelledError:
                    pass

    async def deliver(self, job):
        pool = self.service.pool
        try:
            record = (
                await self.service.record(job["record_id"])
                if job["record_id"]
                else None
            )
            if record and job["expected_status"]:
                if record["version"] != job["record_version"] or record[
                    "status"
                ] not in (
                    ("approved", "finalized")
                    if job["expected_status"] == "approved"
                    else (job["expected_status"],)
                ):
                    raise CreditError("Уведомление устарело")
            if job["event_key"].startswith("preliminary:"):
                votes = await pool.fetch(
                    "SELECT decision FROM ac_reviews WHERE record_id=$1 AND version=$2",
                    record["id"],
                    record["version"],
                )
                if not can_preapprove([v["decision"] for v in votes]):
                    raise CreditError("Предварительное решение устарело")
            if job["target"] == "staff":
                user = await PostgresAuthRepository(pool).get_user(
                    user_id=job["user_id"]
                )
                if not user:
                    raise CreditError("Нет получателя")
                await self.service.authorize(user, record, staff=True)
                campaign = await self.service.campaign(record["campaign_id"])
                if not any(
                    m["user_id"] == user.id and m["notify_uploads"]
                    for m in campaign["config"]["members"]
                ):
                    raise CreditError("Подписка отключена")
            if job["event_key"].startswith("selection:"):
                campaign = await self.service.campaign(
                    int(job["event_key"].split(":")[1])
                )
                from academic_credit.selection import ELIGIBLE, selection_message
                if not self.service.selection_available(campaign) or int(job['event_key'].split(':')[2]) != campaign['open_generation']:
                    raise CreditError("Выбор закрыт или уведомление устарело")
                available = await pool.fetchval('SELECT count(*) ' + ELIGIBLE + ' AND s.user_id=$2', campaign['id'], job['user_id'])
                if not available:
                    raise CreditError("Предметы уже выбраны")
                job['message'] = selection_message(campaign, available)
            if job['event_key'].startswith('selection-trial:'):
                current = await pool.fetchrow('SELECT generation,campaign_id FROM ac_selection_trials WHERE user_id=$1', job['user_id'])
                if not current or f"selection-trial:{current['campaign_id']}:{current['generation']}:" not in job['event_key']:
                    raise CreditError('Тест обновился')
            if job["target"] == "staff":
                url = self.url.rsplit("/app", 1)[0] + "/app/credit.html"
                if record:
                    url += "?record=" + str(record["id"])
                button = InlineKeyboardButton(text="Открыть достижение", url=url)
            else:
                selection = job['event_key'].startswith('selection:')
                trial = job['event_key'].startswith('selection-trial:')
                destination = 'trial' if trial else 'selection' if selection else str(record['id']) if record else '1'
                url = self.url + "/?credit=" + destination
                button = InlineKeyboardButton(
                    text="Выбрать предметы" if selection or trial else "Мои достижения", web_app=WebAppInfo(url=url)
                )
            has_consent = await pool.fetchval(
                """
                SELECT EXISTS (
                    SELECT 1
                    FROM personal_data_consents
                    WHERE user_id = $1
                      AND consent_version = $2
                      AND revoked_at IS NULL
                )
                """,
                job["user_id"],
                PERSONAL_DATA_CONSENT_VERSION,
            )
            if not has_consent:
                raise CreditError("Нет активного согласия на обработку ПДн")
            # At-least-once transport: an ambiguous Telegram timeout can duplicate a message,
            # but the outbox never creates a second event for the same state transition.
            await self.rate_limiter.wait()
            await self.bot.send_message(
                job["user_id"],
                job["message"][:4000],
                parse_mode=None,
                reply_markup=InlineKeyboardMarkup(inline_keyboard=[[button]]),
            )
            await pool.execute(
                "UPDATE ac_outbox SET state='sent',last_error='' WHERE id=$1", job["id"]
            )
        except CreditError:
            await pool.execute(
                "UPDATE ac_outbox SET state='cancelled' WHERE id=$1", job["id"]
            )
        except TelegramRetryAfter as error:
            retry_after = max(1.0, float(error.retry_after))
            await self.rate_limiter.pause(retry_after)
            await pool.execute(
                """UPDATE ac_outbox SET state='pending',locked_at=NULL,
                attempts=GREATEST(attempts-1,0),last_error=$2,
                available_at=now()+make_interval(secs=>$3) WHERE id=$1""",
                job["id"],
                type(error).__name__,
                retry_after,
            )
            log.warning(
                "Academic notification rate-limited id=%s retry_after_s=%s",
                job["id"],
                retry_after,
            )
        except Exception as error:
            category, terminal = delivery_failure(error)
            permanently_failed = terminal or job["attempts"] >= 8
            await pool.execute(
                """UPDATE ac_outbox SET state=$2,locked_at=NULL,last_error=$3,
                available_at=now()+make_interval(secs=>$4) WHERE id=$1""",
                job["id"],
                "failed" if permanently_failed else "pending",
                category if terminal else type(error).__name__,
                0 if permanently_failed else min(3600, 15 * 2 ** job["attempts"]),
            )
            log.warning(
                "Academic notification delivery failed id=%s type=%s terminal=%s",
                job["id"],
                type(error).__name__,
                permanently_failed,
            )
