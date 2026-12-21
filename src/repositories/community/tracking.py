from __future__ import annotations

import asyncio
import json
import logging

import asyncpg

from community.consents import PERSONAL_DATA_CONSENT_VERSION
from community.tracking import AnalyticsEventCreate, SERVER_OUTCOME_EVENTS, UnknownAnalyticsEventError


log = logging.getLogger(__name__)


class PostgresTrackingRepository:
    def __init__(self, pool: asyncpg.Pool) -> None:
        self.pool = pool

    async def record_outcome(self, user_id: int, event: AnalyticsEventCreate) -> None:
        """Best effort, after the response. A telemetry error is not an action error."""
        try:
            async with asyncio.timeout(2):
                await self.record(user_id=user_id, event=event)
        except Exception as error:
            log.warning("product_telemetry_write_failed event=%s error_type=%s",
                        event.event_name, type(error).__name__)

    async def record(self, *, user_id: int, event: AnalyticsEventCreate) -> None:
        try:
            event.ensure_known_event()
        except UnknownAnalyticsEventError:
            await self.pool.execute(
                """
                INSERT INTO analytics_rejections (event_name, reason)
                VALUES ($1, 'unknown_event')
                ON CONFLICT (event_name, reason, rejected_on) DO UPDATE SET
                    rejected_count = analytics_rejections.rejected_count + 1,
                    last_rejected_at = CURRENT_TIMESTAMP
                """,
                event.event_name,
            )
            raise
        encoded = json.dumps(event.properties, ensure_ascii=False)
        if len(encoded) > 4000:
            raise ValueError("analytics properties are too large")
        async with self.pool.acquire() as connection:
            async with connection.transaction():
                if event.event_name == "mini_app_opened":
                    source = event.source or "organic"
                    await connection.execute(
                        """
                        INSERT INTO user_attributions (
                            user_id,
                            first_source, first_medium, first_campaign, first_content,
                            first_delivery_id, first_seen_at,
                            current_source, current_medium, current_campaign,
                            current_content, current_delivery_id, current_seen_at
                        ) VALUES (
                            $1, $2, $3, $4, $5, $6, CURRENT_TIMESTAMP,
                            $2, $3, $4, $5, $6, CURRENT_TIMESTAMP
                        )
                        ON CONFLICT (user_id) DO UPDATE SET
                            current_source = EXCLUDED.current_source,
                            current_medium = EXCLUDED.current_medium,
                            current_campaign = EXCLUDED.current_campaign,
                            current_content = EXCLUDED.current_content,
                            current_delivery_id = EXCLUDED.current_delivery_id,
                            current_seen_at = CURRENT_TIMESTAMP,
                            updated_at = CURRENT_TIMESTAMP
                        """,
                        user_id,
                        source,
                        event.medium,
                        event.attribution_campaign,
                        event.content,
                        event.delivery_id,
                    )
                await connection.execute(
                    """
                    INSERT INTO analytics_events (
                        event_name, schema_version, user_id, community_id,
                        entity_type, entity_id, properties, source, medium,
                        attribution_campaign, content, delivery_id, campaign_id,
                        occurrence_id, series_id, club_id, article_id,
                        surface, action, telegram_update_id
                    )
                    SELECT $1, $2, $3, $4, $5, $6, $7::jsonb, $8, $9, $10,
                           $11, $12, $13, $14, $15, $16, $17, $18, $19, $20
                    WHERE $21::text IS NULL OR EXISTS (
                        SELECT 1 FROM personal_data_consents consent
                        WHERE consent.user_id = $3 AND consent.consent_version = $21
                          AND consent.revoked_at IS NULL
                    )
                    ON CONFLICT (telegram_update_id)
                        WHERE surface = 'bot' AND telegram_update_id IS NOT NULL
                    DO NOTHING
                    """,
                    event.event_name,
                    event.schema_version,
                    None if event.event_name == "admin_action_error" else user_id,
                    event.community_id,
                    event.entity_type,
                    event.entity_id,
                    encoded,
                    event.source,
                    event.medium,
                    event.attribution_campaign,
                    event.content,
                    event.delivery_id,
                    event.campaign_id,
                    event.occurrence_id,
                    event.series_id,
                    event.club_id,
                    event.article_id,
                    event.surface,
                    event.action,
                    event.telegram_update_id,
                    # Manual check-in is initiated by an organizer, not the attendee.
                    PERSONAL_DATA_CONSENT_VERSION if event.event_name in SERVER_OUTCOME_EVENTS else None,
                )
