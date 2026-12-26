from __future__ import annotations

import asyncio

import asyncpg

from community.attribution import (
    ActivityAttribution,
    ActivityTypeSummary,
    AttributionCatalog,
    AttributionBackfillItem,
    AttributionBackfillResult,
    AttributionFields,
    OrganizationUnitCreate,
    OrganizationUnitSummary,
    PartnerCreate,
    PartnerSummary,
    SemesterSummary,
)


ENTITY_TYPES = frozenset({"event", "series", "article"})


class PostgresAttributionRepository:
    def __init__(self, pool: asyncpg.Pool) -> None:
        self.pool = pool

    async def catalog(
        self,
        *,
        community_id: int,
        allowed_unit_ids: set[int] | None = None,
    ) -> AttributionCatalog:
        units, partners, activity_types, semesters = await asyncio.gather(
            self.pool.fetch(
                """
                SELECT id, slug, title, unit_type, lifecycle_status,
                       logo_url, canonical_url
                FROM clubs
                WHERE community_id = $1 AND lifecycle_status <> 'archived'
                  AND ($2::bigint[] IS NULL OR id = ANY($2::bigint[]))
                ORDER BY unit_type, title
                """,
                community_id,
                sorted(allowed_unit_ids) if allowed_unit_ids is not None else None,
            ),
            self.pool.fetch(
                """
                SELECT id, slug, title, partner_type, url, status
                FROM partners
                WHERE community_id = $1 AND status <> 'archived'
                ORDER BY title
                """,
                community_id,
            ),
            self.pool.fetch(
                """
                SELECT id, slug, title
                FROM activity_types
                WHERE community_id = $1 AND status = 'active'
                ORDER BY sort_order, title
                """,
                community_id,
            ),
            self.pool.fetch(
                """
                SELECT id, slug, title, status
                FROM semesters
                WHERE community_id = $1 AND status <> 'archived'
                ORDER BY starts_on DESC
                """,
                community_id,
            ),
        )
        return AttributionCatalog(
            units=[OrganizationUnitSummary(**dict(row)) for row in units],
            partners=[PartnerSummary(**dict(row)) for row in partners],
            activity_types=[ActivityTypeSummary(**dict(row)) for row in activity_types],
            semesters=[SemesterSummary(**dict(row)) for row in semesters],
        )

    async def create_unit(
        self, *, payload: OrganizationUnitCreate
    ) -> OrganizationUnitSummary:
        try:
            row = await self.pool.fetchrow(
                """
                INSERT INTO clubs (
                    community_id, name, slug, title, description, chat_link,
                    status, unit_type, lifecycle_status, starts_on, ends_on,
                    canonical_url, logo_url
                ) VALUES (
                    $1, $2, $2, $3, '', '', 'published', $4, $5, $6, $7, $8, $9
                )
                RETURNING id, slug, title, unit_type, lifecycle_status,
                          logo_url, canonical_url
                """,
                payload.community_id,
                payload.slug,
                payload.title,
                payload.unit_type,
                payload.lifecycle_status,
                payload.starts_on,
                payload.ends_on,
                payload.canonical_url,
                payload.logo_url,
            )
        except asyncpg.UniqueViolationError as error:
            raise ValueError("unit slug already exists in this community") from error
        assert row is not None
        return OrganizationUnitSummary(**dict(row))

    async def create_partner(self, *, payload: PartnerCreate) -> PartnerSummary:
        try:
            row = await self.pool.fetchrow(
                """
                INSERT INTO partners (
                    community_id, slug, title, partner_type, url, status
                ) VALUES ($1, $2, $3, $4, $5, $6)
                RETURNING id, slug, title, partner_type, url, status
                """,
                payload.community_id,
                payload.slug,
                payload.title,
                payload.partner_type,
                payload.url,
                payload.status,
            )
        except asyncpg.UniqueViolationError as error:
            raise ValueError("partner slug already exists in this community") from error
        assert row is not None
        return PartnerSummary(**dict(row))

    async def backfill(
        self,
        *,
        community_id: int,
        items: list[AttributionBackfillItem],
    ) -> AttributionBackfillResult:
        updated_ids: list[int] = []
        async with self.pool.acquire() as connection:
            async with connection.transaction():
                for item in items:
                    if item.entity_type == "event":
                        row = await connection.fetchrow(
                            """
                            SELECT community_id, status, campaign_id
                            FROM events WHERE id = $1 FOR UPDATE
                            """,
                            item.entity_id,
                        )
                    elif item.entity_type == "series":
                        row = await connection.fetchrow(
                            """
                            SELECT community_id, status, NULL::bigint AS campaign_id
                            FROM event_series WHERE id = $1 FOR UPDATE
                            """,
                            item.entity_id,
                        )
                    else:
                        row = await connection.fetchrow(
                            """
                            SELECT section.community_id, article.status,
                                   NULL::bigint AS campaign_id
                            FROM knowledge_articles AS article
                            JOIN knowledge_sections AS section
                              ON section.id = article.section_id
                            WHERE article.id = $1
                            FOR UPDATE OF article
                            """,
                            item.entity_id,
                        )
                    if row is None:
                        raise ValueError(
                            f"{item.entity_type} {item.entity_id} does not exist"
                        )
                    if row["community_id"] != community_id:
                        raise ValueError("activity is outside the requested community")
                    values = AttributionFields.model_validate(
                        item.model_dump(
                            exclude={"entity_type", "entity_id"}
                        )
                    )
                    await validate_attribution_scope(
                        connection,
                        community_id=community_id,
                        values=values,
                    )
                    if row["status"] == "published":
                        values.validate_for_publication(
                            has_campaign=row["campaign_id"] is not None
                        )
                    table = {
                        "event": "events",
                        "series": "event_series",
                        "article": "knowledge_articles",
                    }[item.entity_type]
                    await connection.execute(
                        f"""
                        UPDATE {table}
                        SET activity_origin = $2,
                            activity_type_id = $3,
                            semester_id = $4,
                            updated_at = CURRENT_TIMESTAMP
                        WHERE id = $1
                        """,  # noqa: S608 -- table comes from the closed mapping above.
                        item.entity_id,
                        values.activity_origin,
                        values.activity_type_id,
                        values.semester_id,
                    )
                    await replace_attribution(
                        connection,
                        entity_type=item.entity_type,
                        entity_id=item.entity_id,
                        values=values,
                    )
                    updated_ids.append(item.entity_id)
        return AttributionBackfillResult(
            updated=len(updated_ids), entity_ids=updated_ids
        )

    async def get(
        self,
        *,
        entity_type: str,
        entity_id: int,
        row: asyncpg.Record,
    ) -> ActivityAttribution:
        if entity_type not in ENTITY_TYPES:
            raise ValueError("unsupported attribution entity type")
        unit_rows = await self.pool.fetch(
            """
            SELECT club.id, club.slug, club.title, club.unit_type,
                   club.lifecycle_status, club.logo_url, club.canonical_url,
                   link.relationship
            FROM activity_clubs AS link
            JOIN clubs AS club ON club.id = link.club_id
            WHERE link.entity_type = $1 AND link.entity_id = $2
            ORDER BY (link.relationship = 'lead') DESC, club.title
            """,
            entity_type,
            entity_id,
        )
        partner_rows = await self.pool.fetch(
            """
            SELECT partner.id, partner.slug, partner.title,
                   partner.partner_type, partner.url, partner.status
            FROM activity_partners AS link
            JOIN partners AS partner ON partner.id = link.partner_id
            WHERE link.entity_type = $1 AND link.entity_id = $2
            ORDER BY partner.title
            """,
            entity_type,
            entity_id,
        )
        units = [OrganizationUnitSummary(**dict(item)) for item in unit_rows]
        return ActivityAttribution(
            activity_origin=row["activity_origin"],
            activity_type_id=row["activity_type_id"],
            activity_type_title=row.get("activity_type_title"),
            semester_id=row["semester_id"],
            semester_title=row.get("semester_title"),
            lead_club_id=next(
                (item["id"] for item in unit_rows if item["relationship"] == "lead"),
                None,
            ),
            participating_club_ids=[
                item["id"] for item in unit_rows if item["relationship"] == "participant"
            ],
            partner_ids=[item["id"] for item in partner_rows],
            units=units,
            partners=[PartnerSummary(**dict(item)) for item in partner_rows],
        )


async def validate_attribution_scope(
    connection: asyncpg.Connection | asyncpg.pool.PoolConnectionProxy,
    *,
    community_id: int,
    values: AttributionFields,
) -> None:
    club_ids = [
        club_id
        for club_id in [values.lead_club_id, *values.participating_club_ids]
        if club_id is not None
    ]
    if club_ids:
        count = await connection.fetchval(
            """
            SELECT count(*) FROM clubs
            WHERE community_id = $1
              AND lifecycle_status <> 'archived'
              AND id = ANY($2::bigint[])
            """,
            community_id,
            club_ids,
        )
        if count != len(set(club_ids)):
            raise ValueError("club attribution is outside the community or archived")
    if values.partner_ids:
        count = await connection.fetchval(
            """
            SELECT count(*) FROM partners
            WHERE community_id = $1 AND status <> 'archived'
              AND id = ANY($2::bigint[])
            """,
            community_id,
            values.partner_ids,
        )
        if count != len(values.partner_ids):
            raise ValueError("partner attribution is outside the community or archived")
    if values.activity_type_id is not None:
        exists = await connection.fetchval(
            """
            SELECT EXISTS(
                SELECT 1 FROM activity_types
                WHERE id = $1 AND community_id = $2 AND status = 'active'
            )
            """,
            values.activity_type_id,
            community_id,
        )
        if not exists:
            raise ValueError("activity type is outside the community or archived")
    if values.semester_id is not None:
        exists = await connection.fetchval(
            """
            SELECT EXISTS(
                SELECT 1 FROM semesters
                WHERE id = $1 AND community_id = $2 AND status <> 'archived'
            )
            """,
            values.semester_id,
            community_id,
        )
        if not exists:
            raise ValueError("semester is outside the community or archived")


async def replace_attribution(
    connection: asyncpg.Connection | asyncpg.pool.PoolConnectionProxy,
    *,
    entity_type: str,
    entity_id: int,
    values: AttributionFields,
) -> None:
    if entity_type not in ENTITY_TYPES:
        raise ValueError("unsupported attribution entity type")
    await connection.execute(
        "DELETE FROM activity_clubs WHERE entity_type = $1 AND entity_id = $2",
        entity_type,
        entity_id,
    )
    club_rows: list[tuple[str, int, int, str]] = []
    if values.lead_club_id is not None:
        club_rows.append((entity_type, entity_id, values.lead_club_id, "lead"))
    club_rows.extend(
        (entity_type, entity_id, club_id, "participant")
        for club_id in values.participating_club_ids
    )
    if club_rows:
        await connection.executemany(
            """
            INSERT INTO activity_clubs (
                entity_type, entity_id, club_id, relationship
            ) VALUES ($1, $2, $3, $4)
            """,
            club_rows,
        )
    await connection.execute(
        "DELETE FROM activity_partners WHERE entity_type = $1 AND entity_id = $2",
        entity_type,
        entity_id,
    )
    if values.partner_ids:
        await connection.executemany(
            """
            INSERT INTO activity_partners (entity_type, entity_id, partner_id)
            VALUES ($1, $2, $3)
            """,
            [(entity_type, entity_id, partner_id) for partner_id in values.partner_ids],
        )
