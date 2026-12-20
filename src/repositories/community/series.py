from __future__ import annotations

import asyncpg

from community.series import SeriesCreate, SeriesType, SeriesUpdate, SeriesView
from community.attribution import (
    ActivityAttribution,
    AttributionFields,
    OrganizationUnitSummary,
    PartnerSummary,
)
from repositories.community.attribution import (
    replace_attribution,
    validate_attribution_scope,
)


SERIES_SELECT = """
    SELECT
        series.*,
        activity_type.title AS activity_type_title,
        semester.title AS semester_title,
        unit_attribution.lead_club_id,
        COALESCE(unit_attribution.participating_club_ids, ARRAY[]::bigint[]) AS participating_club_ids,
        COALESCE(unit_attribution.unit_ids, ARRAY[]::bigint[]) AS unit_ids,
        COALESCE(unit_attribution.unit_slugs, ARRAY[]::text[]) AS unit_slugs,
        COALESCE(unit_attribution.unit_titles, ARRAY[]::text[]) AS unit_titles,
        COALESCE(unit_attribution.unit_types, ARRAY[]::text[]) AS unit_types,
        COALESCE(unit_attribution.unit_statuses, ARRAY[]::text[]) AS unit_statuses,
        COALESCE(unit_attribution.unit_logo_urls, ARRAY[]::text[]) AS unit_logo_urls,
        COALESCE(unit_attribution.unit_canonical_urls, ARRAY[]::text[]) AS unit_canonical_urls,
        COALESCE(partner_attribution.partner_ids, ARRAY[]::bigint[]) AS partner_ids,
        COALESCE(partner_attribution.partner_slugs, ARRAY[]::text[]) AS partner_slugs,
        COALESCE(partner_attribution.partner_titles, ARRAY[]::text[]) AS partner_titles,
        COALESCE(partner_attribution.partner_types, ARRAY[]::text[]) AS partner_types,
        COALESCE(partner_attribution.partner_urls, ARRAY[]::text[]) AS partner_urls,
        COALESCE(partner_attribution.partner_statuses, ARRAY[]::text[]) AS partner_statuses,
        COALESCE(NULLIF(btrim(profile.public_name), ''),
                 NULLIF(btrim(concat_ws(' ', teacher.first_name, teacher.last_name)), ''),
                 teacher.username) AS teacher_name,
        EXISTS (
            SELECT 1 FROM content_subscriptions AS subscription
            WHERE subscription.user_id = $1
              AND subscription.target_type = 'series'
              AND subscription.target_id = series.id
        ) AS subscribed,
        (
            SELECT count(*)
            FROM events AS event
            JOIN event_occurrences AS occurrence ON occurrence.event_id = event.id
            WHERE event.series_id = series.id
              AND event.status = 'published'
              AND NOT event.hidden_from_public
              AND occurrence.status <> 'cancelled'
              AND occurrence.starts_at >= CURRENT_TIMESTAMP
        )::int AS upcoming_occurrences
    FROM event_series AS series
    LEFT JOIN activity_types AS activity_type ON activity_type.id = series.activity_type_id
    LEFT JOIN semesters AS semester ON semester.id = series.semester_id
    LEFT JOIN LATERAL (
        SELECT
            max(link.club_id) FILTER (WHERE link.relationship = 'lead') AS lead_club_id,
            array_agg(link.club_id ORDER BY club.title) FILTER (WHERE link.relationship = 'participant') AS participating_club_ids,
            array_agg(club.id ORDER BY (link.relationship = 'lead') DESC, club.title) AS unit_ids,
            array_agg(club.slug ORDER BY (link.relationship = 'lead') DESC, club.title) AS unit_slugs,
            array_agg(club.title ORDER BY (link.relationship = 'lead') DESC, club.title) AS unit_titles,
            array_agg(club.unit_type ORDER BY (link.relationship = 'lead') DESC, club.title) AS unit_types,
            array_agg(club.lifecycle_status ORDER BY (link.relationship = 'lead') DESC, club.title) AS unit_statuses,
            array_agg(club.logo_url ORDER BY (link.relationship = 'lead') DESC, club.title) AS unit_logo_urls,
            array_agg(club.canonical_url ORDER BY (link.relationship = 'lead') DESC, club.title) AS unit_canonical_urls
        FROM activity_clubs AS link
        JOIN clubs AS club ON club.id = link.club_id
        WHERE link.entity_type = 'series' AND link.entity_id = series.id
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
        WHERE link.entity_type = 'series' AND link.entity_id = series.id
    ) AS partner_attribution ON TRUE
    LEFT JOIN telegram_users AS teacher ON teacher.id = series.teacher_user_id
    LEFT JOIN profiles AS profile ON profile.user_id = teacher.id
"""


def _series(row: asyncpg.Record) -> SeriesView:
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
        for index, unit_id in enumerate(row["unit_ids"] or [])
    ]
    partners = [
        PartnerSummary(
            id=partner_id,
            slug=row["partner_slugs"][index],
            title=row["partner_titles"][index],
            partner_type=row["partner_types"][index],
            url=row["partner_urls"][index],
            status=row["partner_statuses"][index],
        )
        for index, partner_id in enumerate(row["partner_ids"] or [])
    ]
    values = dict(row)
    values["attribution"] = ActivityAttribution(
        activity_origin=row["activity_origin"],
        activity_type_id=row["activity_type_id"],
        activity_type_title=row["activity_type_title"],
        semester_id=row["semester_id"],
        semester_title=row["semester_title"],
        lead_club_id=row["lead_club_id"],
        participating_club_ids=row["participating_club_ids"] or [],
        partner_ids=row["partner_ids"] or [],
        units=units,
        partners=partners,
    )
    return SeriesView(**values)


class PostgresSeriesRepository:
    def __init__(self, pool: asyncpg.Pool) -> None:
        self.pool = pool

    async def list_series(
        self,
        *,
        user_id: int,
        community_id: int,
        series_type: SeriesType | None,
        include_unpublished: bool = False,
    ) -> list[SeriesView]:
        rows = await self.pool.fetch(
            SERIES_SELECT
            + """
            WHERE series.community_id = $2
              AND ($3::text IS NULL OR series.series_type = $3)
              AND ($4 OR series.status = 'published')
            ORDER BY series.title
            """,
            user_id,
            community_id,
            series_type,
            include_unpublished,
        )
        return [_series(row) for row in rows]

    async def get_series(
        self,
        *,
        series_id: int,
        user_id: int,
        include_unpublished: bool = False,
    ) -> SeriesView | None:
        row = await self.pool.fetchrow(
            SERIES_SELECT
            + """
            WHERE series.id = $2
              AND ($3 OR series.status = 'published')
            """,
            user_id,
            series_id,
            include_unpublished,
        )
        return _series(row) if row else None

    async def create_series(self, payload: SeriesCreate) -> int:
        async with self.pool.acquire() as connection:
            async with connection.transaction():
                await validate_attribution_scope(
                    connection, community_id=payload.community_id, values=payload
                )
                series_id = await connection.fetchval(
                    """
                    INSERT INTO event_series (
                        community_id, slug, title, summary, description, series_type,
                        status, teacher_user_id, chat_url, activity_origin,
                        activity_type_id, semester_id
                    )
                    VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12)
                    RETURNING id
                    """,
                    payload.community_id,
                    payload.slug,
                    payload.title,
                    payload.summary,
                    payload.description,
                    payload.series_type,
                    payload.status,
                    payload.teacher_user_id,
                    payload.chat_url,
                    payload.activity_origin,
                    payload.activity_type_id,
                    payload.semester_id,
                )
                await replace_attribution(
                    connection,
                    entity_type="series",
                    entity_id=series_id,
                    values=payload,
                )
                return int(series_id)

    async def update_series(self, series_id: int, payload: SeriesUpdate) -> bool:
        fields = payload.model_dump(exclude_unset=True)
        if not fields:
            return False
        relation_fields = {"lead_club_id", "participating_club_ids", "partner_ids"}
        scalar_fields = {
            key: value for key, value in fields.items() if key not in relation_fields
        }
        assignments: list[str] = []
        values: list[object] = [series_id]
        for field, value in scalar_fields.items():
            values.append(value)
            assignments.append(f"{field} = ${len(values)}")
        assignments.append("updated_at = CURRENT_TIMESTAMP")
        async with self.pool.acquire() as connection:
            async with connection.transaction():
                current = await connection.fetchrow(
                    "SELECT * FROM event_series WHERE id = $1 FOR UPDATE", series_id
                )
                if current is None:
                    return False
                unit_rows = await connection.fetch(
                    "SELECT club_id, relationship FROM activity_clubs WHERE entity_type = 'series' AND entity_id = $1",
                    series_id,
                )
                partner_rows = await connection.fetch(
                    "SELECT partner_id FROM activity_partners WHERE entity_type = 'series' AND entity_id = $1",
                    series_id,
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
                                for row in unit_rows
                                if row["relationship"] == "lead"
                            ),
                            None,
                        ),
                    ),
                    participating_club_ids=fields.get(
                        "participating_club_ids",
                        [
                            row["club_id"]
                            for row in unit_rows
                            if row["relationship"] == "participant"
                        ],
                    ),
                    partner_ids=fields.get(
                        "partner_ids", [row["partner_id"] for row in partner_rows]
                    ),
                )
                await validate_attribution_scope(
                    connection, community_id=current["community_id"], values=merged
                )
                result = await connection.execute(
                    f"UPDATE event_series SET {', '.join(assignments)} WHERE id = $1",  # noqa: S608
                    *values,
                )
                if relation_fields.intersection(fields):
                    await replace_attribution(
                        connection,
                        entity_type="series",
                        entity_id=series_id,
                        values=merged,
                    )
                return result == "UPDATE 1"

    async def get_series_community_id(self, series_id: int) -> int | None:
        return await self.pool.fetchval(
            "SELECT community_id FROM event_series WHERE id = $1",
            series_id,
        )

    async def publish_program(self, series_id: int) -> tuple[list[int], list[int]]:
        async with self.pool.acquire() as connection:
            async with connection.transaction():
                series = await connection.fetchrow(
                    "SELECT * FROM event_series WHERE id = $1 FOR UPDATE",
                    series_id,
                )
                if series is None:
                    raise ValueError("series not found")
                if series["status"] == "archived":
                    raise ValueError("archived course cannot be published")
                has_lead = await connection.fetchval(
                    """
                    SELECT EXISTS (
                        SELECT 1 FROM activity_clubs
                        WHERE entity_type = 'series' AND entity_id = $1
                          AND relationship = 'lead'
                    )
                    """,
                    series_id,
                )
                has_partner = await connection.fetchval(
                    """
                    SELECT EXISTS (
                        SELECT 1 FROM activity_partners
                        WHERE entity_type = 'series' AND entity_id = $1
                    )
                    """,
                    series_id,
                )
                if (
                    series["activity_origin"] == "unknown"
                    or series["activity_type_id"] is None
                    or series["semester_id"] is None
                    or not has_lead
                    or (series["activity_origin"] == "partner" and not has_partner)
                ):
                    raise ValueError("course details are not ready for publication")
                event_count = await connection.fetchval(
                    """
                    SELECT count(*) FROM events
                    WHERE series_id = $1
                      AND NOT hidden_from_public
                      AND status IN ('draft', 'published')
                    """,
                    series_id,
                )
                if not event_count:
                    raise ValueError("course has no lessons visible to participants")
                invalid_rows = await connection.fetch(
                    """
                    SELECT event.id, event.title
                    FROM events AS event
                    WHERE event.series_id = $1
                      AND event.status = 'draft'
                      AND NOT event.hidden_from_public
                      AND (
                          event.activity_origin = 'unknown'
                          OR event.activity_type_id IS NULL
                          OR (event.campaign_id IS NULL AND event.semester_id IS NULL)
                          OR NOT EXISTS (
                              SELECT 1 FROM activity_clubs AS link
                              WHERE link.entity_type = 'event'
                                AND link.entity_id = event.id
                                AND link.relationship = 'lead'
                          )
                          OR NOT EXISTS (
                              SELECT 1 FROM event_occurrences AS occurrence
                              WHERE occurrence.event_id = event.id
                          )
                          OR (
                              event.activity_origin = 'partner'
                              AND NOT EXISTS (
                                  SELECT 1 FROM activity_partners AS partner
                                  WHERE partner.entity_type = 'event'
                                    AND partner.entity_id = event.id
                              )
                          )
                      )
                    ORDER BY event.id
                    """,
                    series_id,
                )
                if invalid_rows:
                    titles = ", ".join(str(row["title"]) for row in invalid_rows[:5])
                    raise ValueError(f"lessons are not ready for publication: {titles}")
                event_rows = await connection.fetch(
                    """
                    UPDATE events
                    SET status = 'published',
                        published_at = COALESCE(published_at, CURRENT_TIMESTAMP),
                        updated_at = CURRENT_TIMESTAMP
                    WHERE series_id = $1
                      AND status = 'draft'
                      AND NOT hidden_from_public
                    RETURNING id
                    """,
                    series_id,
                )
                article_rows = await connection.fetch(
                    """
                    UPDATE knowledge_articles
                    SET status = 'published',
                        published_at = COALESCE(published_at, CURRENT_TIMESTAMP),
                        updated_at = CURRENT_TIMESTAMP
                    WHERE entity_type = 'series' AND entity_id = $1
                      AND status = 'draft'
                    RETURNING id
                    """,
                    series_id,
                )
                await connection.execute(
                    """
                    UPDATE event_series
                    SET status = 'published', updated_at = CURRENT_TIMESTAMP
                    WHERE id = $1
                    """,
                    series_id,
                )
                return (
                    [int(row["id"]) for row in event_rows],
                    [int(row["id"]) for row in article_rows],
                )
