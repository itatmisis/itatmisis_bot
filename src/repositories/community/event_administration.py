from __future__ import annotations

import json

from community.participation import Application
from repositories.community.participation import PostgresParticipationRepository


ACTIVE_STATUSES = frozenset({"submitted", "approved", "waitlisted"})


class PostgresEventAdministrationRepository:
    def __init__(self, pool):
        self.pool = pool

    async def registrations(self, event_id: int) -> list[Application]:
        applications = await PostgresParticipationRepository(
            self.pool
        ).list_event_applications(event_id=event_id)
        active = [item for item in applications if item.status in ACTIVE_STATUSES]
        people = {item.user_id: item for item in active}
        team_applications = {
            item.team_id: item for item in active if item.team_id is not None
        }
        if team_applications:
            members = await self.pool.fetch(
                """
                SELECT member.team_id, member.user_id, account.username,
                       COALESCE(NULLIF(profile.fio, ''),
                                NULLIF(concat_ws(' ', account.first_name, account.last_name), ''),
                                account.id::text) AS display_name,
                       profile.educational_group
                FROM event_team_members member
                JOIN telegram_users account ON account.id=member.user_id
                LEFT JOIN profiles profile ON profile.user_id=member.user_id
                WHERE member.team_id=ANY($1::bigint[])
                ORDER BY member.team_id, member.user_id
            """,
                sorted(team_applications),
            )
            for member in members:
                if member["user_id"] in people:
                    continue
                captain = team_applications[member["team_id"]]
                # A member did not supply the captain's personal answers.
                people[member["user_id"]] = captain.model_copy(
                    update={
                        "user_id": member["user_id"],
                        "user_display_name": member["display_name"],
                        "user_username": member["username"],
                        "user_educational_group": member["educational_group"],
                        "form_answers": {},
                        "form_snapshot": [],
                        "note": "Участник команды",
                    }
                )
        return sorted(
            people.values(), key=lambda item: (item.created_at, item.id, item.user_id)
        )

    async def registration_confirmation_counts(self, event_id: int) -> tuple[int, int]:
        row = await self.pool.fetchrow(
            """
            SELECT count(*) FILTER (WHERE response = 'confirmed') AS confirmed,
                   count(*) FILTER (WHERE response = 'declined') AS declined
            FROM (
                SELECT DISTINCT ON (recipient.user_id) recipient.response
                FROM event_registration_confirmation_recipients AS recipient
                JOIN broadcasts AS broadcast ON broadcast.id = recipient.broadcast_id
                WHERE recipient.event_id = $1 AND recipient.response IS NOT NULL
                  AND NOT broadcast.is_test
                ORDER BY recipient.user_id, recipient.responded_at DESC NULLS LAST,
                         recipient.broadcast_id DESC
            ) AS latest_responses
            """,
            event_id,
        )
        return row["confirmed"], row["declined"]

    async def audience(
        self, event_id: int, audience: str, *, connection=None
    ) -> list[int]:
        db = connection or self.pool
        if audience == "registered":
            rows = await db.fetch(
                """
                SELECT user_id FROM event_applications
                WHERE event_id=$1 AND status IN ('submitted','approved','waitlisted')
                UNION
                SELECT member.user_id FROM event_team_members member
                JOIN event_applications application ON application.team_id=member.team_id
                WHERE application.event_id=$1 AND application.status IN ('submitted','approved','waitlisted')
                ORDER BY user_id
            """,
                event_id,
            )
        elif audience == "attended":
            rows = await db.fetch(
                """
                SELECT DISTINCT record.user_id FROM attendance_records record
                JOIN event_occurrences occurrence ON occurrence.id=record.occurrence_id
                WHERE occurrence.event_id=$1 AND record.status='confirmed'
                ORDER BY record.user_id
            """,
                event_id,
            )
        elif audience == "feedback":
            rows = await db.fetch(
                """
                SELECT DISTINCT user_id FROM user_feedback
                WHERE event_id=$1 AND feedback_type='feedback' ORDER BY user_id
            """,
                event_id,
            )
        else:
            raise ValueError("Unknown event audience")
        return [row["user_id"] for row in rows]

    async def award_preview(
        self, event_id: int, achievement_id: int, audience: str
    ) -> dict:
        recipients = await self.audience(event_id, audience)
        already_rows = await self.pool.fetch(
            """
            SELECT user_id FROM achievement_awards
            WHERE achievement_id=$1 AND user_id=ANY($2::bigint[]) AND revoked_at IS NULL
        """,
            achievement_id,
            recipients,
        )
        already = {row["user_id"] for row in already_rows}
        return {
            "user_ids": recipients,
            "award_user_ids": sorted(set(recipients) - already),
            "recipient_count": len(recipients),
            "already_awarded": len(already),
            "to_award": len(recipients) - len(already),
        }

    async def award(
        self,
        *,
        event_id: int,
        achievement_id: int,
        audience: str,
        expected_users: list[int],
        expected_award_users: list[int],
        actor_id: int,
        reason: str,
    ) -> dict:
        async with self.pool.acquire() as connection:
            async with connection.transaction():
                definition = await connection.fetchrow(
                    """
                    SELECT status,has_levels FROM achievement_definitions WHERE id=$1 FOR UPDATE
                """,
                    achievement_id,
                )
                if not definition or definition["status"] != "published":
                    raise ValueError("Ачивка больше не опубликована. Обновите выбор.")
                if definition["has_levels"] and not await connection.fetchval(
                    """
                    SELECT EXISTS(SELECT 1 FROM achievement_levels WHERE achievement_id=$1 AND level=1)
                """,
                    achievement_id,
                ):
                    raise ValueError("У ачивки не настроен первый уровень.")
                recipients = await self.audience(
                    event_id, audience, connection=connection
                )
                if recipients != sorted(set(expected_users)):
                    raise ValueError(
                        "Список получателей изменился. Проверьте получателей ещё раз."
                    )
                active_rows = await connection.fetch(
                    """SELECT user_id FROM achievement_awards
                       WHERE achievement_id=$1 AND user_id=ANY($2::bigint[])
                         AND revoked_at IS NULL""",
                    achievement_id,
                    recipients,
                )
                eligible = set(recipients) - {row["user_id"] for row in active_rows}
                if not eligible.issubset(set(expected_award_users)):
                    raise ValueError(
                        "Список для выдачи изменился. Проверьте получателей ещё раз."
                    )
                awards = await connection.fetch(
                    """
                    INSERT INTO achievement_awards(achievement_id,user_id,awarded_by,reason,current_level)
                    SELECT $1,person,$3,$4,1 FROM unnest($2::bigint[]) AS person
                    ON CONFLICT(achievement_id,user_id) DO UPDATE
                    SET awarded_by=EXCLUDED.awarded_by,reason=EXCLUDED.reason,current_level=1,
                        awarded_at=CURRENT_TIMESTAMP,revoked_at=NULL,revoked_by=NULL
                    WHERE achievement_awards.revoked_at IS NOT NULL
                    RETURNING id,user_id
                """,
                    achievement_id,
                    sorted(eligible),
                    actor_id,
                    reason,
                )
                if awards:
                    await connection.executemany(
                        """
                        INSERT INTO achievement_award_history(award_id,action,level,reason,actor_id)
                        VALUES($1,'granted',1,$2,$3)
                    """,
                        [(row["id"], reason, actor_id) for row in awards],
                    )
                result = {
                    "recipient_count": len(recipients),
                    "awarded": len(awards),
                    "skipped": len(recipients) - len(awards),
                }
                await connection.execute(
                    """
                    INSERT INTO admin_audit_log(actor_id,action,entity_type,entity_id,details)
                    VALUES($1,'event.achievement_awarded','event',$2,$3::jsonb)
                """,
                    actor_id,
                    str(event_id),
                    json.dumps(
                        {
                            **result,
                            "achievement_id": achievement_id,
                            "audience": audience,
                            "reason": reason,
                        }
                    ),
                )
                return result
