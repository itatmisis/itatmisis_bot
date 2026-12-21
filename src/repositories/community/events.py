from __future__ import annotations

from datetime import UTC, datetime
import json
from typing import Literal

import asyncpg

from community.application_identity import with_registration_identity
from community.events import (
    ApplicationFormField,
    EventCreate,
    EventDeletionBlocked,
    EventDetails,
    EventPlanView,
    EventSummary,
    EventUpdate,
    MyActivity,
    OccurrenceCreate,
    OccurrenceUpdate,
    OccurrenceView,
    validate_moderation,
)
from community.attribution import (
    ActivityAttribution,
    AttributionFields,
    OrganizationUnitSummary,
    PartnerSummary,
)
from repositories.community.event_registration import SCHEDULE_STATE_SQL, schedule_is_closed
from repositories.community.attribution import (
    replace_attribution,
    validate_attribution_scope,
)


def _occurrence(row: asyncpg.Record, prefix: str = "") -> OccurrenceView | None:
    occurrence_id = row[f"{prefix}occurrence_id"]
    if occurrence_id is None:
        return None
    return OccurrenceView(
        id=occurrence_id,
        starts_at=row[f"{prefix}starts_at"],
        ends_at=row[f"{prefix}ends_at"],
        place_name=row[f"{prefix}place_name"],
        place_details=row[f"{prefix}place_details"],
        status=row[f"{prefix}occurrence_status"],
        change_note=row[f"{prefix}change_note"],
        planned=bool(row[f"{prefix}planned"]),
        attended=bool(row[f"{prefix}attended"]),
    )


def _summary(row: asyncpg.Record) -> EventSummary:
    return EventSummary(
        id=row["id"],
        community_id=row["community_id"],
        campaign_id=row["campaign_id"],
        series_id=row["series_id"],
        series_type=row["series_type"],
        series_title=row["series_title"],
        slug=row["slug"],
        title=row["title"],
        summary=row["summary"],
        cover_image_url=row["cover_image_url"],
        event_type=row["event_type"].strip(),
        participation_policy=row["participation_policy"],
        capacity=row["capacity"],
        capacity_unit=row["capacity_unit"],
        approved_places=row["approved_places"],
        remaining_capacity=row["remaining_capacity"],
        approval_required=row["approval_required"],
        waitlist_enabled=row["waitlist_enabled"],
        registration_open=row["registration_open"],
        alumni_relevant=bool(row["alumni_relevant"]),
        hidden_from_public=bool(row["hidden_from_public"]),
        status=row["status"],
        attribution=_attribution(row),
        next_occurrence=_occurrence(row),
    )


def _application_form(value: object) -> list[ApplicationFormField]:
    decoded = json.loads(value) if isinstance(value, str) else value
    return [ApplicationFormField.model_validate(item) for item in (decoded or [])]


def _attribution(row: asyncpg.Record) -> ActivityAttribution:
    unit_ids = row["unit_ids"] or []
    units = [
        OrganizationUnitSummary(
            id=unit_id,
            slug=row["unit_slugs"][index],
            title=row["unit_titles"][index],
            unit_type=row["unit_types"][index],
            lifecycle_status=row["unit_statuses"][index],
            logo_url=row["unit_logo_urls"][index],
            canonical_url=row["unit_canonical_urls"][index],
        )
        for index, unit_id in enumerate(unit_ids)
    ]
    partner_ids = row["partner_ids"] or []
    partners = [
        PartnerSummary(
            id=partner_id,
            slug=row["partner_slugs"][index],
            title=row["partner_titles"][index],
            partner_type=row["partner_types"][index],
            url=row["partner_urls"][index],
            status=row["partner_statuses"][index],
        )
        for index, partner_id in enumerate(partner_ids)
    ]
    return ActivityAttribution(
        activity_origin=row["activity_origin"],
        activity_type_id=row["activity_type_id"],
        activity_type_title=row["activity_type_title"],
        semester_id=row["semester_id"],
        semester_title=row["semester_title"],
        lead_club_id=row["lead_club_id"],
        participating_club_ids=row["participating_club_ids"] or [],
        partner_ids=partner_ids,
        units=units,
        partners=partners,
    )


ATTRIBUTION_COLUMNS = """
        series.series_type, series.title AS series_title,
        (e.participation_policy = 'application' OR e.approval_required) AS approval_required,
        (e.registration_open AND e.status NOT IN ('cancelled', 'archived')
         AND NOT COALESCE(schedule.closed, FALSE)) AS registration_open,
        e.capacity_unit,
        COALESCE(capacity_stats.approved_places, 0)::int AS approved_places,
        CASE
            WHEN e.capacity IS NULL THEN NULL
            ELSE GREATEST(e.capacity - COALESCE(capacity_stats.approved_places, 0), 0)::int
        END AS remaining_capacity,
        e.activity_origin,
        e.activity_type_id,
        activity_type.title AS activity_type_title,
        e.semester_id,
        semester.title AS semester_title,
        unit_attribution.lead_club_id,
        COALESCE(unit_attribution.participating_club_ids, ARRAY[]::bigint[])
            AS participating_club_ids,
        COALESCE(unit_attribution.unit_ids, ARRAY[]::bigint[]) AS unit_ids,
        COALESCE(unit_attribution.unit_slugs, ARRAY[]::text[]) AS unit_slugs,
        COALESCE(unit_attribution.unit_titles, ARRAY[]::text[]) AS unit_titles,
        COALESCE(unit_attribution.unit_types, ARRAY[]::text[]) AS unit_types,
        COALESCE(unit_attribution.unit_statuses, ARRAY[]::text[]) AS unit_statuses,
        COALESCE(unit_attribution.unit_logo_urls, ARRAY[]::text[]) AS unit_logo_urls,
        COALESCE(unit_attribution.unit_canonical_urls, ARRAY[]::text[])
            AS unit_canonical_urls,
        COALESCE(partner_attribution.partner_ids, ARRAY[]::bigint[]) AS partner_ids,
        COALESCE(partner_attribution.partner_slugs, ARRAY[]::text[]) AS partner_slugs,
        COALESCE(partner_attribution.partner_titles, ARRAY[]::text[]) AS partner_titles,
        COALESCE(partner_attribution.partner_types, ARRAY[]::text[]) AS partner_types,
        COALESCE(partner_attribution.partner_urls, ARRAY[]::text[]) AS partner_urls,
        COALESCE(partner_attribution.partner_statuses, ARRAY[]::text[])
            AS partner_statuses,
"""


ATTRIBUTION_JOINS = """
    LEFT JOIN event_series series ON series.id = e.series_id AND series.community_id = e.community_id
    LEFT JOIN (""" + SCHEDULE_STATE_SQL + """) schedule ON schedule.event_id = e.id
    LEFT JOIN LATERAL (
        SELECT COALESCE(SUM(
            CASE
                WHEN e.capacity_unit = 'teams' THEN 1
                WHEN application.team_id IS NULL THEN 1
                ELSE (
                    SELECT count(*) FROM event_team_members AS member
                    WHERE member.team_id = application.team_id
                )
            END
        ), 0) AS approved_places
        FROM event_applications AS application
        WHERE application.event_id = e.id
          AND application.status = 'approved'
    ) AS capacity_stats ON TRUE
    LEFT JOIN activity_types AS activity_type ON activity_type.id = e.activity_type_id
    LEFT JOIN semesters AS semester ON semester.id = e.semester_id
    LEFT JOIN LATERAL (
        SELECT
            max(link.club_id) FILTER (WHERE link.relationship = 'lead') AS lead_club_id,
            array_agg(link.club_id ORDER BY club.title)
                FILTER (WHERE link.relationship = 'participant') AS participating_club_ids,
            array_agg(club.id ORDER BY (link.relationship = 'lead') DESC, club.title)
                AS unit_ids,
            array_agg(club.slug ORDER BY (link.relationship = 'lead') DESC, club.title)
                AS unit_slugs,
            array_agg(club.title ORDER BY (link.relationship = 'lead') DESC, club.title)
                AS unit_titles,
            array_agg(club.unit_type ORDER BY (link.relationship = 'lead') DESC, club.title)
                AS unit_types,
            array_agg(club.lifecycle_status ORDER BY (link.relationship = 'lead') DESC, club.title)
                AS unit_statuses,
            array_agg(club.logo_url ORDER BY (link.relationship = 'lead') DESC, club.title)
                AS unit_logo_urls,
            array_agg(club.canonical_url ORDER BY (link.relationship = 'lead') DESC, club.title)
                AS unit_canonical_urls
        FROM activity_clubs AS link
        JOIN clubs AS club ON club.id = link.club_id
        WHERE link.entity_type = 'event' AND link.entity_id = e.id
    ) AS unit_attribution ON TRUE
    LEFT JOIN LATERAL (
        SELECT
            array_agg(partner.id ORDER BY partner.title) AS partner_ids,
            array_agg(partner.slug ORDER BY partner.title) AS partner_slugs,
            array_agg(partner.title ORDER BY partner.title) AS partner_titles,
            array_agg(partner.partner_type ORDER BY partner.title) AS partner_types,
            array_agg(partner.url ORDER BY partner.title) AS partner_urls,
            array_agg(partner.status ORDER BY partner.title) AS partner_statuses
        FROM activity_partners AS link
        JOIN partners AS partner ON partner.id = link.partner_id
        WHERE link.entity_type = 'event' AND link.entity_id = e.id
    ) AS partner_attribution ON TRUE
"""


EVENT_LIST_SQL = (
    """
    SELECT
        e.id,
        e.community_id,
        e.campaign_id,
        e.series_id,
        e.slug,
        e.title,
        e.summary,
        e.cover_image_url,
        e.event_type,
        e.participation_policy,
        e.capacity,
        e.waitlist_enabled,
        e.alumni_relevant,
        e.hidden_from_public,
        e.status,
        """
    + ATTRIBUTION_COLUMNS
    + """
        occurrence.id AS occurrence_id,
        occurrence.starts_at,
        occurrence.ends_at,
        occurrence.place_name,
        occurrence.place_details,
        occurrence.status AS occurrence_status,
        occurrence.change_note,
        EXISTS (
            SELECT 1 FROM event_plans AS plan
            WHERE plan.occurrence_id = occurrence.id AND plan.user_id = $1
        ) AS planned,
        EXISTS (
            SELECT 1 FROM attendance_records AS attendance
            WHERE attendance.occurrence_id = occurrence.id
              AND attendance.user_id = $1
              AND attendance.status = 'confirmed'
        ) AS attended
    FROM events AS e
    """
    + ATTRIBUTION_JOINS
    + """
    JOIN LATERAL (
        SELECT occurrence.*
        FROM event_occurrences AS occurrence
        WHERE occurrence.event_id = e.id
          AND occurrence.status <> 'cancelled'
          AND occurrence.ends_at > CURRENT_TIMESTAMP
        ORDER BY occurrence.starts_at, occurrence.id
        LIMIT 1
    ) AS occurrence ON TRUE
    WHERE e.status = 'published'
      AND NOT e.hidden_from_public
      AND ($2::timestamptz IS NULL OR occurrence.starts_at >= $2)
      AND ($3::timestamptz IS NULL OR occurrence.starts_at < $3)
      AND ($4::bigint IS NULL OR e.campaign_id = $4)
      AND ($5::bigint IS NULL OR e.series_id = $5)
    ORDER BY occurrence.starts_at, e.id
"""
)


class PostgresEventRepository:
    def __init__(self, pool: asyncpg.Pool) -> None:
        self.pool = pool

    async def list_event_plans(self, *, event_id: int) -> list[EventPlanView]:
        rows = await self.pool.fetch(
            """
            SELECT plan.user_id, plan.occurrence_id, plan.created_at AS planned_at,
                   occurrence.starts_at,
                   COALESCE(NULLIF(btrim(profile.fio), ''),
                            NULLIF(btrim(concat_ws(' ', account.first_name, account.last_name)), ''),
                            NULLIF(account.username, ''), account.id::text) AS display_name,
                   account.username, profile.educational_group,
                   application.form_answers, application.form_snapshot
            FROM event_plans AS plan
            JOIN event_occurrences AS occurrence ON occurrence.id = plan.occurrence_id
            JOIN telegram_users AS account ON account.id = plan.user_id
            LEFT JOIN profiles AS profile ON profile.user_id = plan.user_id
            LEFT JOIN event_applications AS application
              ON application.event_id = occurrence.event_id
             AND application.user_id = plan.user_id
            WHERE occurrence.event_id = $1
            ORDER BY occurrence.starts_at, plan.created_at DESC, plan.user_id
            """,
            event_id,
        )
        return [EventPlanView(**with_registration_identity(row)) for row in rows]

    async def list_events(
        self,
        *,
        user_id: int,
        starts_from: datetime | None = None,
        starts_to: datetime | None = None,
        campaign_id: int | None = None,
        series_id: int | None = None,
    ) -> list[EventSummary]:
        rows = await self.pool.fetch(
            EVENT_LIST_SQL,
            user_id,
            starts_from,
            starts_to,
            campaign_id,
            series_id,
        )
        return [_summary(row) for row in rows]

    async def list_admin_events(
        self,
        *,
        user_id: int,
        community_id: int,
    ) -> list[EventSummary]:
        rows = await self.pool.fetch(
            """
            SELECT e.id, e.community_id, e.campaign_id, e.series_id, e.slug,
                   e.title, e.summary, e.cover_image_url, e.event_type,
                   e.participation_policy,
                   e.capacity, e.waitlist_enabled,
                   e.alumni_relevant, e.hidden_from_public, e.status,
                   """
            + ATTRIBUTION_COLUMNS
            + """
                   occurrence.id AS occurrence_id, occurrence.starts_at,
                   occurrence.ends_at, occurrence.place_name,
                   occurrence.place_details,
                   occurrence.status AS occurrence_status,
                   occurrence.change_note,
                   EXISTS (
                       SELECT 1 FROM event_plans plan
                       WHERE plan.occurrence_id = occurrence.id
                         AND plan.user_id = $1
                   ) AS planned,
                   EXISTS (
                       SELECT 1 FROM attendance_records attendance
                       WHERE attendance.occurrence_id = occurrence.id
                         AND attendance.user_id = $1
                         AND attendance.status = 'confirmed'
                   ) AS attended
            FROM events e
            """
            + ATTRIBUTION_JOINS
            + """
            LEFT JOIN LATERAL (
                SELECT item.* FROM event_occurrences item
                WHERE item.event_id = e.id
                ORDER BY
                    CASE WHEN item.status <> 'cancelled' AND item.ends_at > CURRENT_TIMESTAMP
                        THEN 0 ELSE 1 END,
                    CASE WHEN item.status <> 'cancelled' AND item.ends_at > CURRENT_TIMESTAMP
                        THEN item.starts_at END,
                    item.starts_at DESC
                LIMIT 1
            ) occurrence ON TRUE
            WHERE e.community_id = $2
            ORDER BY
                CASE
                    WHEN occurrence.status <> 'cancelled' AND occurrence.ends_at > CURRENT_TIMESTAMP THEN 0
                    WHEN occurrence.id IS NULL THEN 1
                    ELSE 2
                END,
                CASE WHEN occurrence.status <> 'cancelled' AND occurrence.ends_at > CURRENT_TIMESTAMP
                    THEN occurrence.starts_at END,
                occurrence.starts_at DESC NULLS LAST, e.id DESC
            """,
            user_id,
            community_id,
        )
        return [_summary(row) for row in rows]

    async def get_event(
        self,
        *,
        event_id: int,
        user_id: int,
        include_unpublished: bool = False,
    ) -> EventDetails | None:
        event = await self.pool.fetchrow(
            """
            SELECT e.id, e.community_id, e.campaign_id, e.series_id, e.slug, e.title,
                   e.summary, e.description, e.cover_image_url, e.event_type, e.participation_policy,
                   e.capacity, e.team_registration_enabled, e.waitlist_enabled, e.feedback_open,
                   e.application_form, e.rejection_message, e.alumni_relevant, e.hidden_from_public,
                   e.base_points, e.bonus_points_limit, e.status, """
            + ATTRIBUTION_COLUMNS
            + """ TRUE AS attribution_loaded
            FROM events AS e
            """
            + ATTRIBUTION_JOINS
            + """
            WHERE e.id = $1
              AND (
                  $3
                  OR (e.status = 'published' AND NOT e.hidden_from_public)
                  OR e.created_by = $2
              )
            """,
            event_id,
            user_id,
            include_unpublished,
        )
        if event is None:
            return None
        occurrence_rows = await self.pool.fetch(
            """
            SELECT
                occurrence.id AS occurrence_id,
                occurrence.starts_at,
                occurrence.ends_at,
                occurrence.place_name,
                occurrence.place_details,
                occurrence.status AS occurrence_status,
                occurrence.change_note,
                EXISTS (
                    SELECT 1 FROM event_plans AS plan
                    WHERE plan.occurrence_id = occurrence.id AND plan.user_id = $2
                ) AS planned,
                EXISTS (
                    SELECT 1 FROM attendance_records AS attendance
                    WHERE attendance.occurrence_id = occurrence.id
                      AND attendance.user_id = $2
                      AND attendance.status = 'confirmed'
                ) AS attended
            FROM event_occurrences AS occurrence
            WHERE occurrence.event_id = $1
            ORDER BY occurrence.starts_at
            """,
            event_id,
            user_id,
        )
        occurrences = [item for row in occurrence_rows if (item := _occurrence(row))]
        now = datetime.now(UTC)
        active_occurrences = [
            item for item in occurrences if item.status != "cancelled"
        ]
        next_occurrence = next(
            (item for item in active_occurrences if item.ends_at > now),
            active_occurrences[-1] if active_occurrences else None,
        )
        return EventDetails(
            id=event["id"],
            community_id=event["community_id"],
            campaign_id=event["campaign_id"],
            series_id=event["series_id"],
            series_type=event["series_type"],
            series_title=event["series_title"],
            slug=event["slug"],
            title=event["title"],
            summary=event["summary"],
            description=event["description"],
            cover_image_url=event["cover_image_url"],
            event_type=event["event_type"].strip(),
            participation_policy=event["participation_policy"],
            capacity=event["capacity"],
            capacity_unit=event["capacity_unit"],
            approved_places=event["approved_places"],
            remaining_capacity=event["remaining_capacity"],
            approval_required=event["approval_required"],
            team_registration_enabled=event["team_registration_enabled"],
            waitlist_enabled=event["waitlist_enabled"],
            registration_open=event["registration_open"],
            feedback_open=bool(event.get("feedback_open", False)),
            application_form=_application_form(event["application_form"]),
            rejection_message=event["rejection_message"],
            alumni_relevant=bool(event["alumni_relevant"]),
            hidden_from_public=bool(event["hidden_from_public"]),
            base_points=event["base_points"],
            bonus_points_limit=event["bonus_points_limit"],
            status=event["status"],
            attribution=_attribution(event),
            next_occurrence=next_occurrence,
            occurrences=occurrences,
        )

    async def create_event(self, *, payload: EventCreate, actor_id: int) -> int:
        async with self.pool.acquire() as connection:
            async with connection.transaction():
                await validate_attribution_scope(
                    connection,
                    community_id=payload.community_id,
                    values=payload,
                )
                await self._validate_series_scope(connection, payload.series_id, payload.community_id)
                event_id = await connection.fetchval(
                    """
                    INSERT INTO events (
                        community_id,
                        campaign_id,
                        series_id,
                        slug,
                        title,
                        summary,
                        description,
                        cover_image_url,
                        event_type,
                        participation_policy,
                        capacity,
                        capacity_unit,
                        approval_required,
                        team_registration_enabled,
                        waitlist_enabled,
                        registration_open,
                        rejection_message,
                        application_form,
                        base_points,
                        bonus_points_limit,
                        alumni_relevant,
                        hidden_from_public,
                        activity_origin,
                        activity_type_id,
                        semester_id,
                        created_by,
                        feedback_open
                    )
                    VALUES (
                        $1, $2, $3, $4, $5, $6, $7, $8,
                        $9, $10, $11, $12, $13, $14, $15, $16,
                        $17, $18::jsonb, $19, $20, $21, $22, $23, $24,
                        $25, $26, $27
                    )
                    RETURNING id
                    """,
                    payload.community_id,
                    payload.campaign_id,
                    payload.series_id,
                    payload.slug,
                    payload.title,
                    payload.summary,
                    payload.description,
                    payload.cover_image_url,
                    payload.event_type,
                    payload.participation_policy,
                    payload.capacity,
                    payload.capacity_unit,
                    payload.approval_required,
                    payload.team_registration_enabled,
                    payload.waitlist_enabled,
                    payload.registration_open,
                    payload.rejection_message,
                    json.dumps(
                        [field.model_dump() for field in payload.application_form],
                        ensure_ascii=False,
                    ),
                    payload.base_points,
                    payload.bonus_points_limit,
                    payload.alumni_relevant,
                    payload.hidden_from_public,
                    payload.activity_origin,
                    payload.activity_type_id,
                    payload.semester_id,
                    actor_id,
                    payload.feedback_open,
                )
                await replace_attribution(
                    connection,
                    entity_type="event",
                    entity_id=event_id,
                    values=payload,
                )
                await connection.executemany(
                    """
                    INSERT INTO event_occurrences (
                        event_id,
                        starts_at,
                        ends_at,
                        place_name,
                        place_details
                    )
                    VALUES ($1, $2, $3, $4, $5)
                    """,
                    [
                        (
                            event_id,
                            occurrence.starts_at,
                            occurrence.ends_at,
                            occurrence.place_name,
                            occurrence.place_details,
                        )
                        for occurrence in payload.occurrences
                    ],
                )
        return int(event_id)

    @staticmethod
    async def _validate_series_scope(
        connection: asyncpg.Connection | asyncpg.pool.PoolConnectionProxy,
        series_id: int | None,
        community_id: int,
    ) -> None:
        if series_id is not None and not await connection.fetchval(
            "SELECT EXISTS(SELECT 1 FROM event_series WHERE id = $1 AND community_id = $2)",
            series_id, community_id,
        ):
            raise ValueError("series is outside the event community")

    async def update_event(self, *, event_id: int, payload: EventUpdate) -> bool:
        fields = payload.model_dump(exclude_unset=True)
        if not fields:
            return False
        # Status-only PATCH is used by the archive/cancel buttons. Close admission
        # along with the status; never override a contradictory explicit request.
        if fields.get("status") in {"cancelled", "archived"}:
            fields.setdefault("registration_open", False)
        allowed = {
            "campaign_id",
            "series_id",
            "slug",
            "title",
            "summary",
            "description",
            "cover_image_url",
            "event_type",
            "participation_policy",
            "capacity",
            "capacity_unit",
            "approval_required",
            "team_registration_enabled",
            "waitlist_enabled",
            "registration_open",
            "feedback_open",
            "rejection_message",
            "application_form",
            "base_points",
            "bonus_points_limit",
            "alumni_relevant",
            "hidden_from_public",
            "status",
            "activity_origin",
            "activity_type_id",
            "semester_id",
        }
        assignments: list[str] = []
        values: list[object] = [event_id]
        for field, value in fields.items():
            if field not in allowed:
                continue
            if field == "application_form":
                value = json.dumps(value, ensure_ascii=False)
            values.append(value)
            cast = "::jsonb" if field == "application_form" else ""
            assignments.append(f"{field} = ${len(values)}{cast}")
        if "status" in fields and fields["status"] == "published":
            assignments.append(
                "published_at = COALESCE(published_at, CURRENT_TIMESTAMP)"
            )
        assignments.append("updated_at = CURRENT_TIMESTAMP")
        relation_fields = {"lead_club_id", "participating_club_ids", "partner_ids"}
        async with self.pool.acquire() as connection:
            async with connection.transaction():
                current = await connection.fetchrow(
                    "SELECT * FROM events WHERE id = $1 FOR UPDATE", event_id
                )
                if current is None:
                    return False
                # Validate the merged state under the same lock as the write: a
                # simultaneous PATCH may have changed the other half of the pair.
                if {"participation_policy", "approval_required"}.intersection(fields):
                    validate_moderation(
                        fields.get("participation_policy", current["participation_policy"]),
                        fields.get("approval_required", current["approval_required"]),
                    )
                if fields.get("registration_open") is True and (
                    fields.get("status", current["status"]) in {"cancelled", "archived"}
                    or await schedule_is_closed(connection, event_id)
                ):
                    raise ValueError("cannot open registration for a cancelled, archived or completed event")
                resulting_campaign_id = fields.get(
                    "campaign_id", current["campaign_id"]
                )
                if resulting_campaign_id is not None and not await connection.fetchval(
                    "SELECT EXISTS(SELECT 1 FROM campaigns WHERE id = $1 AND community_id = $2)",
                    resulting_campaign_id,
                    current["community_id"],
                ):
                    raise ValueError("campaign is outside the event community")
                resulting_series_id = fields.get("series_id", current["series_id"])
                await self._validate_series_scope(connection, resulting_series_id, current["community_id"])
                current_units = await connection.fetch(
                    """
                    SELECT club_id, relationship FROM activity_clubs
                    WHERE entity_type = 'event' AND entity_id = $1
                    """,
                    event_id,
                )
                current_partners = await connection.fetch(
                    """
                    SELECT partner_id FROM activity_partners
                    WHERE entity_type = 'event' AND entity_id = $1
                    """,
                    event_id,
                )
                merged = AttributionFields(
                    activity_origin=fields.get(
                        "activity_origin", current["activity_origin"]
                    ),
                    activity_type_id=fields.get(
                        "activity_type_id", current["activity_type_id"]
                    ),
                    semester_id=fields.get("semester_id", current["semester_id"]),
                    lead_club_id=fields.get(
                        "lead_club_id",
                        next(
                            (
                                row["club_id"]
                                for row in current_units
                                if row["relationship"] == "lead"
                            ),
                            None,
                        ),
                    ),
                    participating_club_ids=fields.get(
                        "participating_club_ids",
                        [
                            row["club_id"]
                            for row in current_units
                            if row["relationship"] == "participant"
                        ],
                    ),
                    partner_ids=fields.get(
                        "partner_ids", [row["partner_id"] for row in current_partners]
                    ),
                )
                await validate_attribution_scope(
                    connection, community_id=current["community_id"], values=merged
                )
                result = "UPDATE 1"
                if assignments:
                    try:
                        result = await connection.execute(
                            f"UPDATE events SET {', '.join(assignments)} WHERE id = $1",  # noqa: S608
                            *values,
                        )
                    except asyncpg.UniqueViolationError as error:
                        raise ValueError(
                            "event address is already used in this community"
                        ) from error
                if relation_fields.intersection(fields):
                    await replace_attribution(
                        connection,
                        entity_type="event",
                        entity_id=event_id,
                        values=merged,
                    )
                return result == "UPDATE 1"

    async def delete_event(self, *, event_id: int) -> bool:
        async with self.pool.acquire() as connection:
            async with connection.transaction():
                event = await connection.fetchrow(
                    "SELECT id FROM events WHERE id = $1 FOR UPDATE",
                    event_id,
                )
                if event is None:
                    return False
                activity = await connection.fetchrow(
                    """
                    SELECT
                        (SELECT count(*)
                         FROM event_plans AS plan
                         JOIN event_occurrences AS occurrence
                           ON occurrence.id = plan.occurrence_id
                         WHERE occurrence.event_id = $1) AS plans,
                        (SELECT count(*)
                         FROM event_plan_actions AS action
                         JOIN event_occurrences AS occurrence
                           ON occurrence.id = action.occurrence_id
                         WHERE occurrence.event_id = $1) AS plan_actions,
                        (SELECT count(*) FROM event_applications
                         WHERE event_id = $1) AS applications,
                        (SELECT count(*) FROM event_teams
                         WHERE event_id = $1) AS teams,
                        (SELECT count(*)
                         FROM attendance_records AS attendance
                         JOIN event_occurrences AS occurrence
                           ON occurrence.id = attendance.occurrence_id
                         WHERE occurrence.event_id = $1) AS attendance,
                        (SELECT count(*) FROM points_ledger
                         WHERE event_id = $1
                            OR occurrence_id IN (
                                SELECT id FROM event_occurrences
                                WHERE event_id = $1
                            )) AS points,
                        (SELECT count(*) FROM community_role_assignments
                         WHERE scope_type = 'event' AND scope_id = $1) AS roles
                    """,
                    event_id,
                )
                assert activity is not None
                blockers = {
                    key: int(activity[key])
                    for key in (
                        "plans",
                        "plan_actions",
                        "applications",
                        "teams",
                        "attendance",
                        "points",
                        "roles",
                    )
                    if int(activity[key]) > 0
                }
                if blockers:
                    raise EventDeletionBlocked(
                        "Нельзя удалить мероприятие, с которым уже связаны действия "
                        "участников, баллы или назначенные роли. Отмените его либо "
                        "переведите в архив — история и аналитика сохранятся."
                    )
                await connection.execute(
                    "DELETE FROM activity_clubs "
                    "WHERE entity_type = 'event' AND entity_id = $1",
                    event_id,
                )
                await connection.execute(
                    "DELETE FROM activity_partners "
                    "WHERE entity_type = 'event' AND entity_id = $1",
                    event_id,
                )
                result = await connection.execute(
                    "DELETE FROM events WHERE id = $1",
                    event_id,
                )
                return result == "DELETE 1"

    async def create_occurrence(
        self,
        *,
        event_id: int,
        payload: OccurrenceCreate,
    ) -> OccurrenceView | None:
        row = await self.pool.fetchrow(
            """
            INSERT INTO event_occurrences (
                event_id, starts_at, ends_at, place_name, place_details
            )
            SELECT id, $2, $3, $4, $5
            FROM events
            WHERE id = $1
            RETURNING id AS occurrence_id, starts_at, ends_at,
                      place_name, place_details,
                      status AS occurrence_status, change_note,
                      FALSE AS planned, FALSE AS attended
            """,
            event_id,
            payload.starts_at,
            payload.ends_at,
            payload.place_name,
            payload.place_details,
        )
        return _occurrence(row) if row is not None else None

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

    async def get_approved_places(self, event_id: int) -> int:
        return int(
            await self.pool.fetchval(
                """
                SELECT COALESCE(SUM(
                    CASE
                        WHEN event.capacity_unit = 'teams' THEN 1
                        WHEN application.team_id IS NULL THEN 1
                        ELSE (
                            SELECT count(*) FROM event_team_members member
                            WHERE member.team_id = application.team_id
                        )
                    END
                ), 0)
                FROM event_applications application
                JOIN events event ON event.id = application.event_id
                WHERE application.event_id = $1
                  AND application.status = 'approved'
                """,
                event_id,
            )
        )

    async def set_plan(
        self,
        *,
        occurrence_id: int,
        user_id: int,
        planned: bool,
        source: Literal["mini_app", "bot", "admin", "migration"] = "mini_app",
    ) -> bool:
        if planned:
            async with self.pool.acquire() as connection:
                async with connection.transaction():
                    exists = await connection.fetchval(
                        """
                        SELECT EXISTS (
                            SELECT 1
                            FROM event_occurrences AS occurrence
                            JOIN events AS event ON event.id = occurrence.event_id
                            WHERE occurrence.id = $1
                              AND event.status = 'published'
                              AND NOT event.hidden_from_public
                              AND occurrence.status <> 'cancelled'
                        )
                        """,
                        occurrence_id,
                    )
                    if not exists:
                        return False
                    inserted = await connection.fetchval(
                        """
                        INSERT INTO event_plans (occurrence_id, user_id)
                        VALUES ($1, $2)
                        ON CONFLICT (occurrence_id, user_id) DO NOTHING
                        RETURNING 1
                        """,
                        occurrence_id,
                        user_id,
                    )
                    if inserted is not None:
                        await connection.execute(
                            """
                            INSERT INTO event_plan_actions (
                                occurrence_id, user_id, action, source
                            )
                            VALUES ($1, $2, 'planned', $3)
                            """,
                            occurrence_id,
                            user_id,
                            source,
                        )
                    return True
        async with self.pool.acquire() as connection:
            async with connection.transaction():
                removed = await connection.fetchval(
                    """
                    DELETE FROM event_plans
                    WHERE occurrence_id = $1 AND user_id = $2
                    RETURNING 1
                    """,
                    occurrence_id,
                    user_id,
                )
                if removed is not None:
                    await connection.execute(
                        """
                        INSERT INTO event_plan_actions (
                            occurrence_id, user_id, action, source
                        )
                        VALUES ($1, $2, 'unplanned', $3)
                        """,
                        occurrence_id,
                        user_id,
                        source,
                    )
        return True

    async def get_my_activity(self, *, user_id: int) -> MyActivity:
        planned_rows = await self.pool.fetch(
            self._activity_sql("event_plans", "planned"),
            user_id,
        )
        attended_rows = await self.pool.fetch(
            self._activity_sql("attendance_records", "attended"),
            user_id,
        )
        return MyActivity(
            planned=[_summary(row) for row in planned_rows],
            attended=[_summary(row) for row in attended_rows],
        )

    async def list_past_appeal_occurrences(
        self,
        *,
        user_id: int,
        days: int = 60,
        limit: int = 100,
    ) -> list[EventSummary]:
        safe_days = max(1, min(int(days), 180))
        safe_limit = max(1, min(int(limit), 200))
        rows = await self.pool.fetch(
            self._past_appeal_occurrences_sql(),
            user_id,
            safe_days,
            safe_limit,
        )
        return [_summary(row) for row in rows]

    @staticmethod
    def _past_appeal_occurrences_sql() -> str:
        return (
            """
            SELECT
                e.id, e.community_id, e.campaign_id, e.series_id, e.slug,
                e.title, e.summary, e.cover_image_url, e.event_type,
                e.participation_policy,
                e.capacity, e.waitlist_enabled,
                e.alumni_relevant, e.hidden_from_public, e.status,
            """
            + ATTRIBUTION_COLUMNS
            + """
                occurrence.id AS occurrence_id,
                occurrence.starts_at, occurrence.ends_at,
                occurrence.place_name, occurrence.place_details,
                occurrence.status AS occurrence_status,
                occurrence.change_note,
                EXISTS (
                    SELECT 1 FROM event_plans plan
                    WHERE plan.occurrence_id = occurrence.id AND plan.user_id = $1
                ) AS planned,
                FALSE AS attended
            FROM event_occurrences occurrence
            JOIN events e ON e.id = occurrence.event_id
            """
            + ATTRIBUTION_JOINS
            + """
            WHERE occurrence.status <> 'cancelled'
              AND e.status IN ('published', 'archived')
              AND occurrence.ends_at < CURRENT_TIMESTAMP
              AND occurrence.starts_at >= CURRENT_TIMESTAMP - make_interval(days => $2::int)
              AND NOT EXISTS (
                  SELECT 1
                  FROM attendance_records attendance
                  WHERE attendance.occurrence_id = occurrence.id
                    AND attendance.user_id = $1
                    AND attendance.status = 'confirmed'
              )
              AND (
                  EXISTS (
                      SELECT 1
                      FROM event_plans plan
                      WHERE plan.occurrence_id = occurrence.id
                        AND plan.user_id = $1
                  )
                  OR EXISTS (
                      SELECT 1
                      FROM event_applications application
                      WHERE application.event_id = e.id
                        AND application.user_id = $1
                        AND application.status IN ('submitted', 'approved', 'waitlisted')
                  )
                  OR (
                      e.series_id IS NOT NULL
                      AND NOT e.hidden_from_public
                      AND EXISTS (
                          SELECT 1
                          FROM content_subscriptions subscription
                          WHERE subscription.user_id = $1
                            AND subscription.target_type = 'series'
                            AND subscription.target_id = e.series_id
                      )
                  )
                  OR EXISTS (
                      SELECT 1
                      FROM attendance_records revoked_attendance
                      WHERE revoked_attendance.occurrence_id = occurrence.id
                        AND revoked_attendance.user_id = $1
                        AND revoked_attendance.status = 'revoked'
                  )
                  OR (
                      e.series_id IS NULL
                      AND e.participation_policy = 'open'
                      AND NOT e.hidden_from_public
                      AND e.event_type <> 'club_stand'
                  )
              )
            ORDER BY occurrence.starts_at DESC, occurrence.id DESC
            LIMIT $3
            """
        )

    @staticmethod
    def _activity_sql(table: str, activity: str) -> str:
        if (table, activity) not in {
            ("event_plans", "planned"),
            ("attendance_records", "attended"),
        }:
            raise ValueError("unsupported activity query")
        if activity == "attended":
            activity_filter = """
              AND selected.status = 'confirmed'
              AND e.status <> 'cancelled'
              AND occurrence.status <> 'cancelled'
            """
            sort_direction = "DESC"
        else:
            activity_filter = """
              AND e.status = 'published'
              AND NOT e.hidden_from_public
              AND occurrence.status <> 'cancelled'
              AND occurrence.ends_at >= CURRENT_TIMESTAMP
              AND NOT EXISTS (
                  SELECT 1
                  FROM attendance_records attendance
                  WHERE attendance.occurrence_id = occurrence.id
                    AND attendance.user_id = $1
                    AND attendance.status = 'confirmed'
              )
            """
            sort_direction = "ASC"
        return (
            """
            SELECT
                e.id, e.community_id, e.campaign_id, e.series_id, e.slug,
                e.title, e.summary, e.cover_image_url, e.event_type,
                e.participation_policy,
                e.capacity, e.waitlist_enabled,
                e.alumni_relevant, e.hidden_from_public, e.status,
            """
            + ATTRIBUTION_COLUMNS
            + f"""
                occurrence.id AS occurrence_id,
                occurrence.starts_at, occurrence.ends_at,
                occurrence.place_name, occurrence.place_details,
                occurrence.status AS occurrence_status,
                occurrence.change_note,
                EXISTS (
                    SELECT 1 FROM event_plans plan
                    WHERE plan.occurrence_id = occurrence.id AND plan.user_id = $1
                ) AS planned,
                EXISTS (
                    SELECT 1 FROM attendance_records attendance
                    WHERE attendance.occurrence_id = occurrence.id
                      AND attendance.user_id = $1
                      AND attendance.status = 'confirmed'
                ) AS attended
            FROM {table} selected
            JOIN event_occurrences occurrence
              ON occurrence.id = selected.occurrence_id
            JOIN events e ON e.id = occurrence.event_id
            """
            + ATTRIBUTION_JOINS
            + f"""
            WHERE selected.user_id = $1
              {activity_filter}
            ORDER BY occurrence.starts_at {sort_direction}, e.id
            """
        )  # noqa: S608

    async def update_occurrence(
        self,
        *,
        occurrence_id: int,
        payload: OccurrenceUpdate,
    ) -> OccurrenceView | None:
        fields = payload.model_dump(exclude_unset=True)
        assignments: list[str] = []
        values: list[object] = [occurrence_id]
        for field, value in fields.items():
            values.append(value)
            assignments.append(f"{field} = ${len(values)}")
        assignments.append("updated_at = CURRENT_TIMESTAMP")
        async with self.pool.acquire() as connection, connection.transaction():
            # Parent first, as for registration and event edits. Concurrent edits
            # to different dates cannot each miss the other's terminal transition.
            event_id = await connection.fetchval(
                """SELECT e.id FROM events e JOIN event_occurrences slot ON slot.event_id = e.id
                   WHERE slot.id = $1 FOR UPDATE OF e""",
                occurrence_id,
            )
            if event_id is None:
                return None
            row = await connection.fetchrow(
                f"""
                UPDATE event_occurrences SET {', '.join(assignments)} WHERE id = $1
                RETURNING id AS occurrence_id, starts_at, ends_at, place_name, place_details,
                          status AS occurrence_status, change_note, FALSE AS planned, FALSE AS attended
                """,  # noqa: S608
                *values,
            )
            if payload.status in {"cancelled", "completed"} and await schedule_is_closed(connection, event_id):
                await connection.execute(
                    """UPDATE events SET registration_open = FALSE, updated_at = CURRENT_TIMESTAMP
                       WHERE id = $1 AND registration_open""",
                    event_id,
                )
        return _occurrence(row) if row else None

    async def get_occurrence_scope(
        self,
        occurrence_id: int,
    ) -> tuple[int, int, int | None, int | None, int | None] | None:
        row = await self.pool.fetchrow(
            """
            SELECT
                event.community_id,
                event.id AS event_id,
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
            FROM event_occurrences AS occurrence
            JOIN events AS event ON event.id = occurrence.event_id
            WHERE occurrence.id = $1
            """,
            occurrence_id,
        )
        if row is None:
            return None
        return (
            row["community_id"],
            row["event_id"],
            row["campaign_id"],
            row["series_id"],
            row["lead_club_id"],
        )
