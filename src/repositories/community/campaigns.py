from __future__ import annotations

import asyncpg

from community.campaigns import CampaignCreate, CampaignUpdate, CampaignView


class PostgresCampaignRepository:
    def __init__(self, pool: asyncpg.Pool) -> None:
        self.pool = pool

    async def list_campaigns(
        self,
        *,
        community_id: int,
        include_unpublished: bool,
    ) -> list[CampaignView]:
        rows = await self.pool.fetch(
            """
            SELECT id, community_id, slug, title, description, starts_at, ends_at,
                   status, leaderboard_enabled
            FROM campaigns
            WHERE community_id = $1
              AND ($2 OR status IN ('published', 'active', 'finished'))
            ORDER BY starts_at DESC, id DESC
            """,
            community_id,
            include_unpublished,
        )
        return [CampaignView(**dict(row)) for row in rows]

    async def get_campaign(self, campaign_id: int) -> CampaignView | None:
        row = await self.pool.fetchrow(
            """
            SELECT id, community_id, slug, title, description, starts_at, ends_at,
                   status, leaderboard_enabled
            FROM campaigns WHERE id = $1
            """,
            campaign_id,
        )
        return CampaignView(**dict(row)) if row is not None else None

    async def create_campaign(self, payload: CampaignCreate) -> int:
        return int(
            await self.pool.fetchval(
                """
                INSERT INTO campaigns (
                    community_id, slug, title, description, starts_at, ends_at,
                    status, leaderboard_enabled
                )
                VALUES ($1, $2, $3, $4, $5, $6, $7, $8)
                RETURNING id
                """,
                payload.community_id,
                payload.slug,
                payload.title,
                payload.description,
                payload.starts_at,
                payload.ends_at,
                payload.status,
                payload.leaderboard_enabled,
            )
        )

    async def update_campaign(
        self,
        campaign_id: int,
        payload: CampaignUpdate,
    ) -> bool:
        fields = payload.model_dump(exclude_unset=True)
        allowed = {
            "title",
            "description",
            "starts_at",
            "ends_at",
            "status",
            "leaderboard_enabled",
        }
        values: list[object] = [campaign_id]
        assignments: list[str] = []
        for field, value in fields.items():
            if field not in allowed:
                continue
            values.append(value)
            assignments.append(f"{field} = ${len(values)}")
        assignments.append("updated_at = CURRENT_TIMESTAMP")
        result = await self.pool.execute(
            f"UPDATE campaigns SET {', '.join(assignments)} WHERE id = $1",  # noqa: S608
            *values,
        )
        return result == "UPDATE 1"

    async def publish_program(self, campaign_id: int) -> list[int]:
        async with self.pool.acquire() as connection:
            async with connection.transaction():
                campaign = await connection.fetchrow(
                    "SELECT id, status FROM campaigns WHERE id = $1 FOR UPDATE",
                    campaign_id,
                )
                if campaign is None:
                    raise ValueError("campaign not found")
                if campaign["status"] == "archived":
                    raise ValueError("archived campaign cannot be published")
                event_count = await connection.fetchval(
                    """
                    SELECT count(*) FROM events
                    WHERE campaign_id = $1
                      AND NOT hidden_from_public
                      AND status IN ('draft', 'published')
                    """,
                    campaign_id,
                )
                if not event_count:
                    raise ValueError("campaign has no events visible to participants")
                invalid_rows = await connection.fetch(
                    """
                    SELECT event.id, event.title
                    FROM events AS event
                    WHERE event.campaign_id = $1
                      AND event.status = 'draft'
                      AND NOT event.hidden_from_public
                      AND (
                          event.activity_origin = 'unknown'
                          OR event.activity_type_id IS NULL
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
                    campaign_id,
                )
                if invalid_rows:
                    titles = ", ".join(str(row["title"]) for row in invalid_rows[:5])
                    raise ValueError(f"events are not ready for publication: {titles}")
                rows = await connection.fetch(
                    """
                    UPDATE events
                    SET status = 'published',
                        published_at = COALESCE(published_at, CURRENT_TIMESTAMP),
                        updated_at = CURRENT_TIMESTAMP
                    WHERE campaign_id = $1
                      AND status = 'draft'
                      AND NOT hidden_from_public
                    RETURNING id
                    """,
                    campaign_id,
                )
                await connection.execute(
                    """
                    UPDATE campaigns
                    SET status = 'published', updated_at = CURRENT_TIMESTAMP
                    WHERE id = $1
                    """,
                    campaign_id,
                )
                return [int(row["id"]) for row in rows]
