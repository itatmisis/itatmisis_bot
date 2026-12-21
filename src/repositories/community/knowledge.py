from __future__ import annotations

import json

import asyncpg

from community.knowledge import (
    ArticleType,
    KnowledgeArticle,
    KnowledgeArticleCreate,
    KnowledgeArticleSummary,
    KnowledgeArticleUpdate,
    KnowledgeLink,
    KnowledgeSection,
    Subscription,
    SubscriptionTarget,
)
from community.attribution import ActivityAttribution, AttributionFields, OrganizationUnitSummary, PartnerSummary
from repositories.community.attribution import replace_attribution, validate_attribution_scope


ARTICLE_ATTRIBUTION_COLUMNS = """
                article.activity_origin,
                article.activity_type_id,
                activity_type.title AS activity_type_title,
                article.semester_id,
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
"""


ARTICLE_ATTRIBUTION_JOINS = """
            LEFT JOIN activity_types AS activity_type ON activity_type.id = article.activity_type_id
            LEFT JOIN semesters AS semester ON semester.id = article.semester_id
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
                WHERE link.entity_type = 'article' AND link.entity_id = article.id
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
                WHERE link.entity_type = 'article' AND link.entity_id = article.id
            ) AS partner_attribution ON TRUE
"""


def _article_values(row: asyncpg.Record) -> dict[str, object]:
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
    return values


class PostgresKnowledgeRepository:
    def __init__(self, pool: asyncpg.Pool) -> None:
        self.pool = pool

    async def list_sections(
        self, *, community_id: int, include_empty: bool = False
    ) -> list[KnowledgeSection]:
        rows = await self.pool.fetch(
            """
            SELECT section.id, section.slug, section.title, section.description, section.sort_order
            FROM knowledge_sections AS section
            WHERE section.community_id = $1 AND section.status = 'published'
              AND ($2::boolean OR EXISTS (
                  SELECT 1 FROM knowledge_articles AS article
                  WHERE article.section_id = section.id
                    AND article.status = 'published' AND article.catalog_visible
              ) OR (section.slug = 'courses' AND EXISTS (
                  -- The student catalog also renders published course series here.
                  SELECT 1 FROM event_series AS series
                  WHERE series.community_id = section.community_id
                    AND series.series_type = 'course' AND series.status = 'published'
              )))
            ORDER BY section.sort_order, section.id
            """,
            community_id,
            include_empty,
        )
        return [KnowledgeSection(**dict(row)) for row in rows]

    async def list_articles(
        self,
        *,
        user_id: int,
        community_id: int,
        section_slug: str | None,
        article_type: ArticleType | None,
        query: str | None,
        include_unpublished: bool = False,
    ) -> list[KnowledgeArticleSummary]:
        rows = await self.pool.fetch(
            """
            SELECT
                article.id,
                article.section_id,
                section.slug AS section_slug,
                article.slug,
                article.article_type,
                article.title,
                article.summary,
                article.updated_at,
                article.cover_image_url,
                article.catalog_visible,
                article.entity_type,
                article.entity_id,
                article.status,
                article.sort_order,
                """ + ARTICLE_ATTRIBUTION_COLUMNS + """
                EXISTS (
                    SELECT 1
                    FROM content_subscriptions AS subscription
                    WHERE subscription.user_id = $1
                      AND (
                          (article.entity_type = 'club'
                           AND subscription.target_type = 'club'
                           AND subscription.target_id = article.entity_id)
                          OR
                          (article.entity_type = 'series'
                           AND subscription.target_type = 'series'
                           AND subscription.target_id = article.entity_id)
                          OR
                          (subscription.target_type = 'article'
                           AND subscription.target_id = article.id)
                      )
                ) AS subscribed
            FROM knowledge_articles AS article
            JOIN knowledge_sections AS section ON section.id = article.section_id
            """ + ARTICLE_ATTRIBUTION_JOINS + """
            WHERE section.community_id = $2
              AND ($3::text IS NULL OR section.slug = $3)
              AND ($4::text IS NULL OR article.article_type = $4)
              AND (
                  $5::text IS NULL
                  OR article.title ILIKE '%' || $5 || '%'
                  OR article.summary ILIKE '%' || $5 || '%'
              )
              AND ($6 OR section.status = 'published')
              AND ($6 OR article.status = 'published')
              AND ($6 OR article.catalog_visible)
            ORDER BY section.sort_order, article.sort_order, article.title
            """,
            user_id,
            community_id,
            section_slug,
            article_type,
            query.strip() if query else None,
            include_unpublished,
        )
        return [
            KnowledgeArticleSummary.model_validate(_article_values(row))
            for row in rows
        ]

    async def get_article(
        self,
        *,
        article_id: int,
        user_id: int,
        include_unpublished: bool = False,
    ) -> KnowledgeArticle | None:
        row = await self.pool.fetchrow(
            """
            SELECT
                article.*,
                section.slug AS section_slug,
                """ + ARTICLE_ATTRIBUTION_COLUMNS + """
                EXISTS (
                    SELECT 1
                    FROM content_subscriptions AS subscription
                    WHERE subscription.user_id = $2
                      AND (
                          (article.entity_type = 'club'
                           AND subscription.target_type = 'club'
                           AND subscription.target_id = article.entity_id)
                          OR
                          (article.entity_type = 'series'
                           AND subscription.target_type = 'series'
                           AND subscription.target_id = article.entity_id)
                          OR
                          (subscription.target_type = 'article'
                           AND subscription.target_id = article.id)
                      )
                ) AS subscribed
            FROM knowledge_articles AS article
            JOIN knowledge_sections AS section ON section.id = article.section_id
            """ + ARTICLE_ATTRIBUTION_JOINS + """
            WHERE article.id = $1
              AND ($3 OR article.status = 'published')
            """,
            article_id,
            user_id,
            include_unpublished,
        )
        if row is None:
            return None
        link_rows = await self.pool.fetch(
            """
            SELECT id, label, url, link_type, sort_order
            FROM knowledge_article_links
            WHERE article_id = $1
            ORDER BY sort_order, id
            """,
            article_id,
        )
        return KnowledgeArticle.model_validate(
            {
                **_article_values(row),
                "links": [KnowledgeLink(**dict(link)) for link in link_rows],
            }
        )

    async def get_article_by_slug(
        self,
        *,
        article_slug: str,
        user_id: int,
        community_id: int,
        include_unpublished: bool = False,
    ) -> KnowledgeArticle | None:
        article_id = await self.pool.fetchval(
            """
            SELECT article.id
            FROM knowledge_articles AS article
            JOIN knowledge_sections AS section ON section.id = article.section_id
            WHERE article.slug = $1
              AND section.community_id = $2
              AND ($3 OR article.status = 'published')
            ORDER BY article.id
            LIMIT 1
            """,
            article_slug,
            community_id,
            include_unpublished,
        )
        if article_id is None:
            return None
        return await self.get_article(
            article_id=int(article_id),
            user_id=user_id,
            include_unpublished=include_unpublished,
        )

    async def create_article(
        self,
        payload: KnowledgeArticleCreate,
        *,
        actor_id: int,
    ) -> int:
        async with self.pool.acquire() as connection:
            async with connection.transaction():
                community_id = await connection.fetchval(
                    "SELECT community_id FROM knowledge_sections WHERE id = $1",
                    payload.section_id,
                )
                if community_id is None:
                    raise ValueError("knowledge section not found")
                await validate_attribution_scope(
                    connection, community_id=community_id, values=payload
                )
                article_id = await connection.fetchval(
                    """
                    INSERT INTO knowledge_articles (
                        section_id, slug, article_type, title, summary, body,
                        cover_image_url, catalog_visible, entity_type, entity_id,
                        status, sort_order, created_by, published_at,
                        activity_origin, activity_type_id, semester_id
                    )
                    VALUES (
                        $1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11,
                        $12, $13, CASE WHEN $11 = 'published' THEN CURRENT_TIMESTAMP END,
                        $14, $15, $16
                    )
                    RETURNING id
                    """,
                    payload.section_id,
                    payload.slug,
                    payload.article_type,
                    payload.title,
                    payload.summary,
                    payload.body,
                    payload.cover_image_url,
                    payload.catalog_visible,
                    payload.entity_type,
                    payload.entity_id,
                    payload.status,
                    payload.sort_order,
                    actor_id,
                    payload.activity_origin,
                    payload.activity_type_id,
                    payload.semester_id,
                )
                await replace_attribution(
                    connection,
                    entity_type="article",
                    entity_id=article_id,
                    values=payload,
                )
                await self._replace_links(connection, article_id, payload.links)
                await self._write_revision(connection, article_id, actor_id)
        return int(article_id)

    async def update_article(
        self,
        article_id: int,
        payload: KnowledgeArticleUpdate,
        *,
        actor_id: int,
    ) -> bool:
        fields = payload.model_dump(exclude_unset=True, exclude={"links"})
        relation_fields = {"lead_club_id", "participating_club_ids", "partner_ids"}
        scalar_fields = {key: value for key, value in fields.items() if key not in relation_fields}
        async with self.pool.acquire() as connection:
            async with connection.transaction():
                exists = await connection.fetchval(
                    "SELECT EXISTS(SELECT 1 FROM knowledge_articles WHERE id = $1)",
                    article_id,
                )
                if not exists:
                    return False
                community_id = await connection.fetchval(
                    """
                    SELECT section.community_id
                    FROM knowledge_articles AS article
                    JOIN knowledge_sections AS section ON section.id = article.section_id
                    WHERE article.id = $1
                    """,
                    article_id,
                )
                if "section_id" in scalar_fields:
                    target_community_id = await connection.fetchval(
                        "SELECT community_id FROM knowledge_sections WHERE id = $1",
                        scalar_fields["section_id"],
                    )
                    if target_community_id is None:
                        raise ValueError("section not found")
                    if target_community_id != community_id:
                        raise ValueError("cannot move content to another community")
                current = await connection.fetchrow(
                    "SELECT * FROM knowledge_articles WHERE id = $1 FOR UPDATE",
                    article_id,
                )
                if current is None:
                    return False
                unit_rows = await connection.fetch("SELECT club_id, relationship FROM activity_clubs WHERE entity_type = 'article' AND entity_id = $1", article_id)
                partner_rows = await connection.fetch("SELECT partner_id FROM activity_partners WHERE entity_type = 'article' AND entity_id = $1", article_id)
                merged = AttributionFields(
                    activity_origin=fields.get("activity_origin", current["activity_origin"]),
                    activity_type_id=fields.get("activity_type_id", current["activity_type_id"]),
                    semester_id=fields.get("semester_id", current["semester_id"]),
                    lead_club_id=fields.get("lead_club_id", next((row["club_id"] for row in unit_rows if row["relationship"] == "lead"), None)),
                    participating_club_ids=fields.get("participating_club_ids", [row["club_id"] for row in unit_rows if row["relationship"] == "participant"]),
                    partner_ids=fields.get("partner_ids", [row["partner_id"] for row in partner_rows]),
                )
                await validate_attribution_scope(connection, community_id=community_id, values=merged)
                assignments: list[str] = []
                values: list[object] = [article_id]
                for field, value in scalar_fields.items():
                    values.append(value)
                    assignments.append(f"{field} = ${len(values)}")
                if fields.get("status") == "published":
                    assignments.append(
                        "published_at = COALESCE(published_at, CURRENT_TIMESTAMP)"
                    )
                # Link-only and attribution-only edits change the article too.
                assignments.append("updated_at = CURRENT_TIMESTAMP")
                await connection.execute(
                    f"UPDATE knowledge_articles SET {', '.join(assignments)} WHERE id = $1",  # noqa: S608
                    *values,
                )
                if payload.links is not None:
                    await self._replace_links(connection, article_id, payload.links)
                if relation_fields.intersection(fields):
                    await replace_attribution(
                        connection,
                        entity_type="article",
                        entity_id=article_id,
                        values=merged,
                    )
                await self._write_revision(connection, article_id, actor_id)
                return True

    async def _replace_links(
        self,
        connection: asyncpg.Connection | asyncpg.pool.PoolConnectionProxy,
        article_id: int,
        links: list[KnowledgeLink],
    ) -> None:
        await connection.execute(
            "DELETE FROM knowledge_article_links WHERE article_id = $1",
            article_id,
        )
        if links:
            await connection.executemany(
                """
                INSERT INTO knowledge_article_links (
                    article_id, label, url, link_type, sort_order
                )
                VALUES ($1, $2, $3, $4, $5)
                """,
                [
                    (
                        article_id,
                        link.label,
                        link.url,
                        link.link_type,
                        link.sort_order,
                    )
                    for link in links
                ],
            )

    async def _write_revision(
        self,
        connection: asyncpg.Connection | asyncpg.pool.PoolConnectionProxy,
        article_id: int,
        actor_id: int,
    ) -> None:
        snapshot = await connection.fetchrow(
            "SELECT * FROM knowledge_articles WHERE id = $1",
            article_id,
        )
        assert snapshot is not None
        version = await connection.fetchval(
            """
            SELECT COALESCE(MAX(version), 0) + 1
            FROM knowledge_article_revisions
            WHERE article_id = $1
            """,
            article_id,
        )
        serializable = {
            key: value.isoformat() if hasattr(value, "isoformat") else value
            for key, value in dict(snapshot).items()
        }
        await connection.execute(
            """
            INSERT INTO knowledge_article_revisions (
                article_id, version, snapshot, created_by
            )
            VALUES ($1, $2, $3::jsonb, $4)
            """,
            article_id,
            version,
            json.dumps(serializable),
            actor_id,
        )

    async def get_article_community_id(self, article_id: int) -> int | None:
        return await self.pool.fetchval(
            """
            SELECT section.community_id
            FROM knowledge_articles article
            JOIN knowledge_sections section ON section.id = article.section_id
            WHERE article.id = $1
            """,
            article_id,
        )

    async def get_section_community_id(self, section_id: int) -> int | None:
        return await self.pool.fetchval(
            "SELECT community_id FROM knowledge_sections WHERE id = $1",
            section_id,
        )

    async def set_subscription(
        self,
        *,
        user_id: int,
        target_type: SubscriptionTarget,
        target_id: int,
        subscribed: bool,
    ) -> bool:
        table = {
            "club": "clubs",
            "series": "event_series",
            "article": "knowledge_articles",
        }[target_type]
        exists = await self.pool.fetchval(
            f"SELECT EXISTS(SELECT 1 FROM {table} WHERE id = $1)",  # noqa: S608
            target_id,
        )
        if not exists:
            return False
        if subscribed:
            await self.pool.execute(
                """
                INSERT INTO content_subscriptions (user_id, target_type, target_id)
                VALUES ($1, $2, $3)
                ON CONFLICT (user_id, target_type, target_id)
                DO UPDATE SET notifications_enabled = TRUE
                """,
                user_id,
                target_type,
                target_id,
            )
        else:
            await self.pool.execute(
                """
                DELETE FROM content_subscriptions
                WHERE user_id = $1 AND target_type = $2 AND target_id = $3
                """,
                user_id,
                target_type,
                target_id,
            )
        return True

    async def list_subscriptions(self, *, user_id: int) -> list[Subscription]:
        rows = await self.pool.fetch(
            """
            SELECT target_type, target_id, notifications_enabled
            FROM content_subscriptions
            WHERE user_id = $1
            ORDER BY target_type, target_id
            """,
            user_id,
        )
        return [Subscription(**dict(row)) for row in rows]
