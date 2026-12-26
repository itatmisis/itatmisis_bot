from __future__ import annotations

import json

import asyncpg

from community.events import ApplicationFormField
from repositories.community.event_registration import schedule_is_closed
from community.participation import (
    Application,
    ApplicationWithdrawal,
    ApplicationStatus,
    ParticipationError,
    Team,
    validate_application_answers,
)


def _application(row: asyncpg.Record) -> Application:
    values = dict(row)
    fallbacks: dict[str, object] = {"form_answers": {}, "form_snapshot": []}
    for key, fallback in fallbacks.items():
        value = values.get(key, fallback)
        values[key] = json.loads(value) if isinstance(value, str) else value
    first_name = values.pop("user_first_name", None)
    last_name = values.pop("user_last_name", None)
    profile_name = values.pop("user_profile_name", None)
    if profile_name or first_name:
        values["user_display_name"] = profile_name or " ".join(
            item for item in (first_name, last_name) if item
        )
    return Application(**values)


class PostgresParticipationRepository:
    def __init__(self, pool: asyncpg.Pool) -> None:
        self.pool = pool

    async def apply_individual(
        self,
        *,
        event_id: int,
        user_id: int,
        note: str,
        answers: dict[str, str],
    ) -> Application:
        async with self.pool.acquire() as connection:
            async with connection.transaction():
                event = await self._lock_event(connection, event_id)
                if not event["registration_open"] or await schedule_is_closed(connection, event_id):
                    raise ParticipationError("Регистрация завершена")
                if event["participation_policy"] == "open":
                    raise ParticipationError(
                        "open events do not require an application"
                    )
                await self._ensure_can_apply(
                    connection,
                    event_id=event_id,
                    user_id=user_id,
                )
                status = await self._initial_status(
                    connection, event, requested_places=1
                )
                form = self._application_form(event["application_form"])
                normalized_answers = validate_application_answers(
                    form,
                    answers,
                    team_names=await self._team_names(connection, event_id),
                )
                return await self._save_application(
                    connection,
                    event_id=event_id,
                    user_id=user_id,
                    status=status,
                    note=note,
                    answers=normalized_answers,
                    form=form,
                )

    async def create_team(
        self,
        *,
        event_id: int,
        captain_user_id: int,
        name: str,
        note: str,
        answers: dict[str, str],
    ) -> tuple[Team, Application]:
        async with self.pool.acquire() as connection:
            async with connection.transaction():
                event = await self._lock_event(connection, event_id)
                if not event["registration_open"] or await schedule_is_closed(connection, event_id):
                    raise ParticipationError("Регистрация завершена")
                if not event["team_registration_enabled"]:
                    raise ParticipationError("team registration is not enabled")
                await self._ensure_can_apply(
                    connection,
                    event_id=event_id,
                    user_id=captain_user_id,
                )
                application_status = await self._initial_status(
                    connection, event, requested_places=1
                )
                team_status = (
                    "approved" if application_status == "approved" else "submitted"
                )
                form = self._application_form(event["application_form"])
                normalized_answers = validate_application_answers(
                    form,
                    answers,
                    team_names=await self._team_names(connection, event_id),
                )
                try:
                    team_row = await connection.fetchrow(
                        """
                        INSERT INTO event_teams AS team (
                            event_id, name, captain_user_id, status
                        )
                        VALUES ($1, $2, $3, $4)
                        ON CONFLICT (event_id, name) DO UPDATE
                        SET status = EXCLUDED.status,
                            updated_at = CURRENT_TIMESTAMP
                        WHERE team.status = 'withdrawn'
                          AND team.captain_user_id = EXCLUDED.captain_user_id
                        RETURNING *
                        """,
                        event_id,
                        name,
                        captain_user_id,
                        team_status,
                    )
                    if team_row is None:
                        raise ParticipationError("team already exists")
                    # A new team application starts with its captain.
                    await connection.execute(
                        "DELETE FROM event_team_members WHERE team_id = $1",
                        team_row["id"],
                    )
                    await connection.execute(
                        """
                        INSERT INTO event_team_members (team_id, user_id)
                        VALUES ($1, $2)
                        """,
                        team_row["id"],
                        captain_user_id,
                    )
                    application = await self._save_application(
                        connection,
                        event_id=event_id,
                        user_id=captain_user_id,
                        team_id=team_row["id"],
                        status=application_status,
                        note=note,
                        answers=normalized_answers,
                        form=form,
                    )
                except asyncpg.UniqueViolationError as error:
                    raise ParticipationError(
                        "team or application already exists"
                    ) from error
        return (
            Team(
                **dict(team_row),
                member_user_ids=[captain_user_id],
            ),
            application,
        )

    @staticmethod
    async def _save_application(
        connection: asyncpg.Connection | asyncpg.pool.PoolConnectionProxy,
        *,
        event_id: int,
        user_id: int,
        team_id: int | None = None,
        status: ApplicationStatus,
        note: str,
        answers: dict[str, str],
        form: list[ApplicationFormField],
    ) -> Application:
        # A fresh ID keeps delayed edits, withdrawals and decisions on a
        # previous attempt from affecting the new application.
        row = await connection.fetchrow(
            """
            INSERT INTO event_applications AS application (
                event_id, user_id, team_id, application_type, status, note,
                form_answers, form_snapshot
            )
            VALUES ($1, $2, $3, $4, $5, $6, $7::jsonb, $8::jsonb)
            ON CONFLICT (event_id, user_id) DO UPDATE
            SET id = EXCLUDED.id,
                team_id = EXCLUDED.team_id,
                application_type = EXCLUDED.application_type,
                status = EXCLUDED.status,
                note = EXCLUDED.note,
                form_answers = EXCLUDED.form_answers,
                form_snapshot = EXCLUDED.form_snapshot,
                created_at = EXCLUDED.created_at,
                updated_at = EXCLUDED.updated_at,
                declined_by_participant = FALSE,
                reviewed_by = NULL,
                reviewed_at = NULL,
                review_message = ''
            WHERE application.status = 'withdrawn'
            RETURNING *
            """,
            event_id,
            user_id,
            team_id,
            "team" if team_id is not None else "individual",
            status,
            note,
            json.dumps(answers, ensure_ascii=False),
            json.dumps([field.model_dump() for field in form], ensure_ascii=False),
        )
        if row is None:
            raise ParticipationError("application already exists")
        return _application(row)

    async def update_application(
        self,
        *,
        application_id: int,
        user_id: int,
        note: str,
        answers: dict[str, str],
    ) -> Application | None:
        async with self.pool.acquire() as connection:
            async with connection.transaction():
                # Strict global lock order: events -> event_teams -> event_applications.
                event_id = await connection.fetchval(
                    """
                    SELECT event_id
                    FROM event_applications
                    WHERE id = $1
                      AND user_id = $2
                    """,
                    application_id,
                    user_id,
                )
                if event_id is None:
                    return None
                event = await connection.fetchrow(
                    """
                    SELECT id, application_form
                    FROM events
                    WHERE id = $1
                      AND status = 'published'
                      AND NOT hidden_from_public
                    FOR UPDATE
                    """,
                    event_id,
                )
                if event is None:
                    return None
                row = await connection.fetchrow(
                    """
                    SELECT *
                    FROM event_applications
                    WHERE id = $1
                      AND user_id = $2
                      AND event_id = $3
                    FOR UPDATE
                    """,
                    application_id,
                    user_id,
                    event_id,
                )
                if row is None:
                    return None
                if row["status"] not in {"submitted", "approved", "waitlisted"}:
                    raise ParticipationError("Эту заявку уже нельзя изменить")
                form = self._application_form(event["application_form"])
                normalized_answers = validate_application_answers(
                    form,
                    answers,
                    team_names=await self._team_names(connection, row["event_id"]),
                )
                updated = await connection.fetchrow(
                    """
                    UPDATE event_applications
                    SET note = $2,
                        form_answers = $3::jsonb,
                        form_snapshot = $4::jsonb,
                        updated_at = CURRENT_TIMESTAMP
                    WHERE id = $1
                    RETURNING *
                    """,
                    application_id,
                    note,
                    json.dumps(normalized_answers, ensure_ascii=False),
                    json.dumps(
                        [field.model_dump() for field in form],
                        ensure_ascii=False,
                    ),
                )
        assert updated is not None
        return _application(updated)

    async def _lock_event(
        self,
        connection: asyncpg.Connection | asyncpg.pool.PoolConnectionProxy,
        event_id: int,
    ) -> asyncpg.Record:
        event = await connection.fetchrow(
            """
            SELECT * FROM events
            WHERE id = $1
              AND status = 'published'
              AND NOT hidden_from_public
            FOR UPDATE
            """,
            event_id,
        )
        if event is None:
            raise ParticipationError("published event not found")
        return event

    @staticmethod
    async def _ensure_can_apply(
        connection: asyncpg.Connection | asyncpg.pool.PoolConnectionProxy,
        *,
        event_id: int,
        user_id: int,
    ) -> None:
        status = await connection.fetchval(
            """
            SELECT status
            FROM event_applications
            WHERE event_id = $1 AND user_id = $2
            """,
            event_id,
            user_id,
        )
        if status == "rejected":
            raise ParticipationError("Заявка отклонена. Повторно подать её нельзя")
        if status not in (None, "withdrawn"):
            raise ParticipationError("application already exists")
        if await connection.fetchval(
            """
            SELECT EXISTS (
                SELECT 1
                FROM event_applications AS application
                JOIN event_team_members AS member
                  ON member.team_id = application.team_id
                WHERE application.event_id = $1 AND member.user_id = $2
                  AND application.status IN ('submitted', 'approved', 'waitlisted')
            )
            """,
            event_id,
            user_id,
        ):
            raise ParticipationError("Вы уже зарегистрированы в составе команды")

    @staticmethod
    def _application_form(value: object) -> list[ApplicationFormField]:
        decoded = json.loads(value) if isinstance(value, str) else value
        return [ApplicationFormField.model_validate(item) for item in (decoded or [])]

    @staticmethod
    async def _team_names(
        connection: asyncpg.Connection | asyncpg.pool.PoolConnectionProxy,
        event_id: int,
    ) -> set[str]:
        rows = await connection.fetch(
            """
            SELECT name FROM event_teams
            WHERE event_id = $1
              AND status NOT IN ('rejected', 'withdrawn')
            """,
            event_id,
        )
        return {str(row["name"]) for row in rows}

    async def _initial_status(
        self,
        connection: asyncpg.Connection | asyncpg.pool.PoolConnectionProxy,
        event: asyncpg.Record,
        *,
        requested_places: int,
    ) -> ApplicationStatus:
        # Historical application events can still have the old false flag.
        if event["participation_policy"] == "application" or event["approval_required"]:
            return "submitted"
        approved = await self._used_capacity(connection, event)
        requested = 1 if event["capacity_unit"] == "teams" else requested_places
        if event["capacity"] is None or approved + requested <= event["capacity"]:
            return "approved"
        if event["waitlist_enabled"]:
            return "waitlisted"
        raise ParticipationError("event capacity has been reached")

    async def _used_capacity(
        self,
        connection: asyncpg.Connection | asyncpg.pool.PoolConnectionProxy,
        event: asyncpg.Record,
        *,
        exclude_application_id: int | None = None,
    ) -> int:
        return int(
            await connection.fetchval(
                """
            SELECT COALESCE(SUM(
                CASE
                    WHEN $2 = 'teams' THEN 1
                    WHEN application.team_id IS NULL THEN 1
                    ELSE (
                        SELECT count(*) FROM event_team_members AS member
                        WHERE member.team_id = application.team_id
                    )
                END
            ), 0)
            FROM event_applications AS application
            WHERE application.event_id = $1
              AND application.status = 'approved'
              AND ($3::bigint IS NULL OR application.id <> $3)
            """,
                event["id"],
                event["capacity_unit"],
                exclude_application_id,
            )
        )

    async def withdraw(
        self, *, application_id: int, user_id: int
    ) -> ApplicationWithdrawal | None:
        async with self.pool.acquire() as connection, connection.transaction():
            # Strict global lock order: events -> event_teams -> event_applications.
            ref = await connection.fetchrow(
                """
                SELECT event_id, team_id
                FROM event_applications
                WHERE id = $1 AND user_id = $2
                """,
                application_id,
                user_id,
            )
            if ref is None:
                return None
            await connection.fetchval(
                "SELECT id FROM events WHERE id = $1 FOR UPDATE",
                ref["event_id"],
            )
            team_id = await connection.fetchval(
                """
                SELECT team_id
                FROM event_applications
                WHERE id = $1 AND user_id = $2 AND event_id = $3
                """,
                application_id,
                user_id,
                ref["event_id"],
            )
            if team_id is not None:
                await connection.fetchval(
                    "SELECT id FROM event_teams WHERE id = $1 FOR UPDATE",
                    team_id,
                )
            return await self.withdraw_in_transaction(
                connection, application_id=application_id, user_id=user_id
            )

    @staticmethod
    async def withdraw_in_transaction(
        connection: asyncpg.Connection | asyncpg.pool.PoolConnectionProxy,
        *,
        application_id: int,
        user_id: int,
        declined_by_participant: bool = False,
    ) -> ApplicationWithdrawal | None:
        application = await connection.fetchrow(
            """
            SELECT event.community_id, application.event_id, application.team_id,
                   application.application_type, application.status
            FROM event_applications AS application
            JOIN events AS event ON event.id = application.event_id
            WHERE application.id = $1
              AND application.user_id = $2
              AND event.participation_policy <> 'open'
              AND (
                application.status = 'withdrawn'
                OR (
                    application.status IN ('submitted', 'approved', 'waitlisted')
                    AND event.status = 'published'
                    AND NOT event.hidden_from_public
                    AND EXISTS (
                        SELECT 1 FROM event_occurrences AS occurrence
                        WHERE occurrence.event_id = event.id
                          AND occurrence.status <> 'cancelled'
                          AND occurrence.starts_at > CURRENT_TIMESTAMP
                    )
                )
              )
            FOR UPDATE OF application
            """,
            application_id,
            user_id,
        )
        if application is None:
            return None
        if application["status"] != "withdrawn":
            await connection.execute(
                """
                UPDATE event_applications
                SET status = 'withdrawn', declined_by_participant = $2, updated_at = CURRENT_TIMESTAMP
                WHERE id = $1
                """,
                application_id,
                declined_by_participant,
            )
            if application["team_id"] is not None:
                await connection.execute(
                    """
                    UPDATE event_teams
                    SET status = 'withdrawn', updated_at = CURRENT_TIMESTAMP
                    WHERE id = $1 AND captain_user_id = $2
                    """,
                    application["team_id"],
                    user_id,
                )
        recipients = {user_id}
        if application["team_id"] is not None:
            members = await connection.fetch(
                "SELECT user_id FROM event_team_members WHERE team_id = $1",
                application["team_id"],
            )
            recipients.update(row["user_id"] for row in members)
        return ApplicationWithdrawal(
            community_id=application["community_id"], event_id=application["event_id"],
            recipients=sorted(recipients), is_team=application["application_type"] == "team",
            changed=application["status"] != "withdrawn",
        )



    async def list_user_applications(self, *, user_id: int) -> list[Application]:
        rows = await self.pool.fetch(
            """
            SELECT * FROM event_applications
            WHERE user_id = $1
            ORDER BY created_at DESC
            """,
            user_id,
        )
        return [_application(row) for row in rows]

    async def list_event_applications(self, *, event_id: int) -> list[Application]:
        rows = await self.pool.fetch(
            """
            SELECT application.*,
                   user_account.first_name AS user_first_name,
                   user_account.last_name AS user_last_name,
                   user_account.username AS user_username,
                   profile.fio AS user_profile_name,
                   profile.educational_group AS user_educational_group,
                   team.name AS team_name
            FROM event_applications AS application
            JOIN telegram_users AS user_account ON user_account.id = application.user_id
            LEFT JOIN profiles AS profile ON profile.user_id = application.user_id
            LEFT JOIN event_teams AS team ON team.id = application.team_id
            WHERE application.event_id = $1
            ORDER BY
                CASE application.status
                    WHEN 'submitted' THEN 0
                    WHEN 'waitlisted' THEN 1
                    ELSE 2
                END,
                application.created_at
            """,
            event_id,
        )
        return [_application(row) for row in rows]

    async def review_application(
        self,
        *,
        application_id: int,
        status: ApplicationStatus,
        reviewed_by: int,
        message: str | None,
    ) -> Application | None:
        async with self.pool.acquire() as connection:
            async with connection.transaction():
                # Strict global lock order: events -> event_teams -> event_applications.
                ref = await connection.fetchrow(
                    """
                    SELECT event_id, status
                    FROM event_applications
                    WHERE id = $1
                    """,
                    application_id,
                )
                if ref is None:
                    return None
                if ref["status"] == "withdrawn":
                    raise ParticipationError("Участник отозвал заявку")
                event = await self._lock_event(connection, ref["event_id"])
                team_id = await connection.fetchval(
                    """
                    SELECT team_id
                    FROM event_applications
                    WHERE id = $1 AND event_id = $2
                    """,
                    application_id,
                    ref["event_id"],
                )
                if team_id is not None:
                    await connection.fetchval(
                        "SELECT id FROM event_teams WHERE id = $1 FOR UPDATE",
                        team_id,
                    )
                application = await connection.fetchrow(
                    """
                    SELECT * FROM event_applications
                    WHERE id = $1 AND event_id = $2
                    FOR UPDATE
                    """,
                    application_id,
                    ref["event_id"],
                )
                if application is None:
                    return None
                if application["status"] == "withdrawn":
                    raise ParticipationError("Участник отозвал заявку")
                review_message = ""
                if status == "rejected":
                    review_message = (
                        message or event["rejection_message"] or ""
                    ).strip()
                if status == "approved":
                    requested_places = 1
                    if application["team_id"] is not None:
                        requested_places = await connection.fetchval(
                            "SELECT count(*) FROM event_team_members WHERE team_id = $1",
                            application["team_id"],
                        )
                    approved_places = await self._used_capacity(
                        connection,
                        event,
                        exclude_application_id=application_id,
                    )
                    requested_capacity = (
                        1 if event["capacity_unit"] == "teams" else requested_places
                    )
                    if (
                        event["capacity"] is not None
                        and approved_places + requested_capacity > event["capacity"]
                    ):
                        if event["waitlist_enabled"]:
                            status = "waitlisted"
                        else:
                            raise ParticipationError(
                                "approval would exceed event capacity"
                            )
                row = await connection.fetchrow(
                    """
                    UPDATE event_applications
                    SET status = $2, reviewed_by = $3,
                        review_message = $4,
                        reviewed_at = CURRENT_TIMESTAMP,
                        updated_at = CURRENT_TIMESTAMP
                    WHERE id = $1
                    RETURNING *
                    """,
                    application_id,
                    status,
                    reviewed_by,
                    review_message,
                )
                assert row is not None
                if row["team_id"] is not None:
                    team_status = {
                        "approved": "approved",
                        "rejected": "rejected",
                        "waitlisted": "submitted",
                    }.get(status, "submitted")
                    await connection.execute(
                        "UPDATE event_teams SET status = $2, updated_at = CURRENT_TIMESTAMP WHERE id = $1",
                        row["team_id"],
                        team_status,
                    )
        return _application(row)

    async def add_team_member(
        self,
        *,
        team_id: int,
        user_id: int,
        actor_id: int,
    ) -> Team | None:
        async with self.pool.acquire() as connection:
            async with connection.transaction():
                # Strict global lock order: events -> event_teams -> event_applications.
                event_id = await connection.fetchval(
                    "SELECT event_id FROM event_teams WHERE id = $1",
                    team_id,
                )
                if event_id is None:
                    return None
                event = await self._lock_event(connection, event_id)
                team = await connection.fetchrow(
                    """
                    SELECT * FROM event_teams
                    WHERE id = $1 AND event_id = $2
                    FOR UPDATE
                    """,
                    team_id,
                    event_id,
                )
                if team is None:
                    return None
                if team["status"] == "withdrawn":
                    raise ParticipationError("Командная заявка отозвана")
                already_member = await connection.fetchval(
                    """
                    SELECT EXISTS(
                        SELECT 1 FROM event_team_members
                        WHERE team_id = $1 AND user_id = $2
                    )
                    """,
                    team_id,
                    user_id,
                )
                if not already_member and team["status"] == "approved":
                    application_id = await connection.fetchval(
                        "SELECT id FROM event_applications WHERE team_id = $1",
                        team_id,
                    )
                    used = await self._used_capacity(
                        connection,
                        event,
                        exclude_application_id=application_id,
                    )
                    current_size = await connection.fetchval(
                        "SELECT count(*) FROM event_team_members WHERE team_id = $1",
                        team_id,
                    )
                    requested = (
                        1
                        if event["capacity_unit"] == "teams"
                        else int(current_size) + 1
                    )
                    if (
                        event["capacity"] is not None
                        and used + requested > event["capacity"]
                    ):
                        raise ParticipationError(
                            "adding this member would exceed event capacity"
                        )
                await connection.execute(
                    """
                    INSERT INTO event_team_members (team_id, user_id)
                    VALUES ($1, $2)
                    ON CONFLICT (team_id, user_id) DO NOTHING
                    """,
                    team_id,
                    user_id,
                )
                await connection.execute(
                    """
                    UPDATE event_applications
                    SET status = 'withdrawn', updated_at = CURRENT_TIMESTAMP
                    WHERE event_id = $1 AND user_id = $2
                      AND team_id IS NULL
                      AND status IN ('submitted', 'approved', 'waitlisted')
                    """,
                    team["event_id"],
                    user_id,
                )
                members = await connection.fetch(
                    "SELECT user_id FROM event_team_members WHERE team_id = $1 ORDER BY joined_at",
                    team_id,
                )
        return Team(
            **dict(team),
            member_user_ids=[row["user_id"] for row in members],
        )

    async def list_event_teams(self, *, event_id: int) -> list[Team]:
        rows = await self.pool.fetch(
            """
            SELECT
                team.*,
                COALESCE(
                    array_agg(member.user_id ORDER BY member.joined_at)
                        FILTER (WHERE member.user_id IS NOT NULL),
                    ARRAY[]::bigint[]
                ) AS member_user_ids
            FROM event_teams AS team
            LEFT JOIN event_team_members AS member
              ON member.team_id = team.id
            WHERE team.event_id = $1
            GROUP BY team.id
            ORDER BY team.created_at
            """,
            event_id,
        )
        return [
            Team(
                **{
                    **dict(row),
                    "member_user_ids": list(row["member_user_ids"] or []),
                }
            )
            for row in rows
        ]

    async def organizer_create_team(
        self,
        *,
        event_id: int,
        name: str,
        captain_user_id: int,
    ) -> tuple[Team, Application]:
        async with self.pool.acquire() as connection:
            async with connection.transaction():
                event = await self._lock_event(connection, event_id)
                if not event["team_registration_enabled"]:
                    raise ParticipationError("team registration is not enabled")
                application_status = await self._initial_status(
                    connection, event, requested_places=1
                )
                team_status = (
                    "approved" if application_status == "approved" else "submitted"
                )
                try:
                    team = await connection.fetchrow(
                        """
                        INSERT INTO event_teams (
                            event_id, name, captain_user_id, status
                        ) VALUES ($1, $2, $3, $4)
                        RETURNING *
                        """,
                        event_id,
                        name,
                        captain_user_id,
                        team_status,
                    )
                    assert team is not None
                    await connection.execute(
                        """
                        INSERT INTO event_team_members (team_id, user_id)
                        VALUES ($1, $2)
                        """,
                        team["id"],
                        captain_user_id,
                    )
                    application = await connection.fetchrow(
                        """
                        INSERT INTO event_applications (
                            event_id, user_id, team_id, application_type, status
                        ) VALUES ($1, $2, $3, 'team', $4)
                        ON CONFLICT (event_id, user_id) DO UPDATE SET
                            team_id = EXCLUDED.team_id,
                            application_type = 'team',
                            status = EXCLUDED.status,
                            declined_by_participant = FALSE,
                            updated_at = CURRENT_TIMESTAMP
                        RETURNING *
                        """,
                        event_id,
                        captain_user_id,
                        team["id"],
                        application_status,
                    )
                    assert application is not None
                except asyncpg.UniqueViolationError as error:
                    raise ParticipationError("team already exists") from error
        return (
            Team(**dict(team), member_user_ids=[captain_user_id]),
            _application(application),
        )

    async def get_event_scope(
        self,
        event_id: int,
    ) -> tuple[int, int | None, int | None, int | None] | None:
        row = await self.pool.fetchrow(
            """
            SELECT
                event.community_id,
                event.campaign_id,
                event.series_id,
                (
                    SELECT link.club_id
                    FROM activity_clubs AS link
                    WHERE link.entity_type = 'event'
                      AND link.entity_id = event.id
                      AND link.relationship = 'lead'
                    LIMIT 1
                ) AS lead_club_id
            FROM events AS event
            WHERE event.id = $1
            """,
            event_id,
        )
        if row is None:
            return None
        return (
            row["community_id"],
            row["campaign_id"],
            row["series_id"],
            row["lead_club_id"],
        )

    async def get_application_event_id(self, application_id: int) -> int | None:
        return await self.pool.fetchval(
            "SELECT event_id FROM event_applications WHERE id = $1",
            application_id,
        )

    async def get_team_event_id(self, team_id: int) -> int | None:
        return await self.pool.fetchval(
            "SELECT event_id FROM event_teams WHERE id = $1",
            team_id,
        )
