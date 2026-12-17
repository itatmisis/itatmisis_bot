"""Preview or restore future eligible reminders. Never sends Telegram messages."""
from __future__ import annotations

import argparse
import asyncio
from collections import Counter
from datetime import UTC, datetime
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import asyncpg

from bot.settings import Settings
from community.consents import PERSONAL_DATA_CONSENT_VERSION
from community.notifications import CommunityNotificationService, PostgresNotificationQueue
from repositories.audit import AdminAuditRepositoryPostgres
from repositories.broadcasts import BroadcastRepositoryPostgres
from repositories.community.notifications import PostgresNotificationRepository
from services.audit import AdminAuditService


async def reconcile(*, apply: bool) -> dict[str, object]:
    settings = Settings()  # type: ignore[call-arg]
    pool = await asyncpg.create_pool(
        host=settings.postgres_host, port=settings.postgres_port,
        database=settings.postgres_db, user=settings.database_user(),
        password=settings.database_password(), min_size=1, max_size=2,
        command_timeout=30,
        server_settings={"default_transaction_read_only": "on"} if not apply else {},
    )
    try:
        repository = PostgresNotificationRepository(pool)
        service = CommunityNotificationService(
            repository,
            PostgresNotificationQueue(BroadcastRepositoryPostgres(pool),
                AdminAuditService(AdminAuditRepositoryPostgres(pool))),
            settings.mini_app_url, settings.app_timezone,
        )
        now = datetime.now(UTC)
        occurrences = await pool.fetch(
            """SELECT occurrence.id, event.title
               FROM event_occurrences occurrence JOIN events event ON event.id=occurrence.event_id
               WHERE event.status='published' AND NOT event.hidden_from_public
                 AND occurrence.status<>'cancelled' AND occurrence.starts_at>$1
               ORDER BY occurrence.id""", now)
        candidate_ids: list[str] = []
        pairs: set[tuple[int,int]] = set()
        per_event: Counter[str] = Counter()
        consent_excluded = 0
        for item in occurrences:
            occurrence = await repository.get_occurrence(item['id'])
            if occurrence is None:
                continue
            for user_id in await repository.get_occurrence_recipients(occurrence.id):
                consent = await pool.fetchval(
                    "SELECT EXISTS(SELECT 1 FROM personal_data_consents WHERE user_id=$1 AND consent_version=$2 AND revoked_at IS NULL)",
                    user_id, PERSONAL_DATA_CONSENT_VERSION)
                if not consent:
                    consent_excluded += 1
                    continue
                for offset in service.REMINDER_OFFSETS:
                    due = occurrence.starts_at-offset
                    if due<=now:
                        continue
                    reminder_id=service._reminder_id(occurrence.id,user_id,int(offset.total_seconds()//60))
                    current=await pool.fetchrow(
                        "SELECT b.status,b.scheduled_at,j.id AS job_id FROM broadcasts b LEFT JOIN scheduled_jobs j ON j.id=b.id WHERE b.id=$1",
                        reminder_id)
                    if current is None or current['status']=='cancelled' or (
                        current['status']=='queued' and (current['job_id'] is None or current['scheduled_at']!=due)
                    ):
                        candidate_ids.append(reminder_id)
                        pairs.add((occurrence.id,user_id))
                        per_event[item['title']]+=1
        if apply:
            for occurrence_id,user_id in sorted(pairs):
                # Re-check eligibility and the clock after the preview scan.
                await service.sync_user_reminders(occurrence_id,user_id)
            restored=await pool.fetchval(
                "SELECT count(*) FROM broadcasts b JOIN scheduled_jobs j ON j.id=b.id WHERE b.id=ANY($1::text[]) AND b.status='queued' AND j.status='pending' AND j.run_at>CURRENT_TIMESTAMP",
                candidate_ids)
            if restored != len(candidate_ids):
                raise RuntimeError(f"Expected {len(candidate_ids)} queued future reminders, found {restored}; rerun preview to inspect current eligibility")
        return {'mode':'apply' if apply else 'preview','future_occurrences':len(occurrences),
                'reminders_to_restore':len(candidate_ids),'participant_occurrences':len(pairs),
                'by_event':dict(per_event),'excluded_without_consent':consent_excluded,
                'restored':len(candidate_ids) if apply else 0}
    finally:
        await pool.close()


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--apply',action='store_true',help='Restore future queue records after reviewing the preview')
    args=parser.parse_args()
    print(json.dumps(asyncio.run(reconcile(apply=args.apply)),ensure_ascii=False))
