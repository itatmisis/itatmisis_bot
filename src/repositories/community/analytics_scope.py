"""One scope and one definition of people for the two admin reports.

All fact timestamps use [from_at, to_at); $1 community, $2 from_at, $3 to_at,
$4 campaign, $5 surface. Surface is recorded on telemetry, not on check-ins.
"""

from datetime import UTC, datetime, timedelta

import asyncpg

from community.analytics import (
    AnalyticsDays,
    AnalyticsPeriod,
    MOSCOW,
    last_report_day,
    local_midnight,
)


from community.tracking import TRACKED_BOT_COMMANDS


# Trusted application constants only, never request data.
_TRACKED_COMMANDS_SQL = ", ".join(f"'{name}'" for name in sorted(TRACKED_BOT_COMMANDS))
PRODUCT_EVENT = (
    "event_name NOT IN ('mini_app_web_vital', 'mini_app_performance') "
    f"AND (event_name <> 'bot_command_used' OR action IN ({_TRACKED_COMMANDS_SQL}))"
)


def _entities(campaign: str, surface: str) -> str:
    # Only internal placeholder numbers; values always remain asyncpg parameters.
    return f"""
    selected_events AS NOT MATERIALIZED (
        SELECT id, title, activity_origin, activity_type_id, participation_policy, created_at
        FROM events WHERE community_id = $1 AND ({campaign}::bigint IS NULL OR campaign_id = {campaign})
    ), selected_occurrences AS NOT MATERIALIZED (
        SELECT o.id, o.event_id, o.starts_at FROM event_occurrences AS o
        JOIN selected_events AS e ON e.id = o.event_id
    ), scoped_analytics AS NOT MATERIALIZED (
        SELECT a.* FROM analytics_events AS a
        WHERE a.community_id = $1
          AND ({surface}::text IS NULL OR a.surface = {surface})
          AND ({campaign}::bigint IS NULL OR a.campaign_id = {campaign} OR (a.campaign_id IS NULL AND (
               (a.entity_type = 'event' AND EXISTS (
                   SELECT 1 FROM selected_events e WHERE e.id::text = a.entity_id
               )) OR EXISTS (SELECT 1 FROM selected_occurrences o WHERE o.id = a.occurrence_id))))
    ), scoped_plans AS NOT MATERIALIZED (
        SELECT p.*, o.event_id FROM event_plans p
        JOIN selected_occurrences o ON o.id = p.occurrence_id
    ), scoped_applications AS NOT MATERIALIZED (
        SELECT a.* FROM event_applications a JOIN selected_events e ON e.id = a.event_id
    ), scoped_attendance AS NOT MATERIALIZED (
        SELECT a.*, o.event_id FROM attendance_records a
        JOIN selected_occurrences o ON o.id = a.occurrence_id
    ), scoped_points AS NOT MATERIALIZED (
        SELECT p.* FROM points_ledger p JOIN selected_events e ON e.id = p.event_id
    ), scoped_mentorship AS NOT MATERIALIZED (
        SELECT r.* FROM mentorship_requests r LEFT JOIN mentors m ON m.id = r.mentor_id
        WHERE (m.community_id = $1 OR (r.mentor_id IS NULL AND $1 = 1))
    ), scoped_subscriptions AS NOT MATERIALIZED (
        SELECT s.* FROM content_subscriptions s WHERE ((s.target_type = 'club' AND EXISTS (
                   SELECT 1 FROM clubs c WHERE c.id = s.target_id AND c.community_id = $1))
            OR (s.target_type = 'series' AND EXISTS (
                   SELECT 1 FROM event_series e WHERE e.id = s.target_id AND e.community_id = $1))
            OR (s.target_type = 'article' AND EXISTS (
                   SELECT 1 FROM knowledge_articles a JOIN knowledge_sections k ON k.id = a.section_id
                   WHERE a.id = s.target_id AND k.community_id = $1)))
    )
"""


ENTITIES = _entities("$4", "$5")

WINDOW = f"""
    {ENTITIES},
    observations AS NOT MATERIALIZED (
        SELECT * FROM scoped_analytics WHERE occurred_at >= $2 AND occurred_at < $3
    ), product_actions AS NOT MATERIALIZED (
        SELECT * FROM observations WHERE {PRODUCT_EVENT}
    ), plans AS (
        SELECT * FROM scoped_plans WHERE created_at >= $2 AND created_at < $3
    ), applications AS (
        SELECT * FROM scoped_applications WHERE status <> 'withdrawn'
          AND created_at >= $2 AND created_at < $3
    ), attendance AS (
        SELECT * FROM scoped_attendance WHERE status = 'confirmed'
          AND checked_in_at >= $2 AND checked_in_at < $3
    ), points AS (
        SELECT * FROM scoped_points WHERE created_at >= $2 AND created_at < $3
    ), views AS (
        SELECT e.id AS event_id, a.user_id, a.occurred_at
        FROM product_actions a JOIN selected_events e ON e.id::text = a.entity_id
        WHERE a.entity_type = 'event' AND a.event_name = 'event_opened' AND a.user_id IS NOT NULL
    ), opened AS (
        SELECT DISTINCT user_id FROM product_actions
        WHERE event_name = 'mini_app_opened' AND user_id IS NOT NULL
    ), intent AS (
        SELECT user_id FROM plans UNION SELECT user_id FROM applications
    ), active AS (
        SELECT DISTINCT user_id FROM product_actions WHERE user_id IS NOT NULL
    ), known AS (
        SELECT user_id FROM observations WHERE user_id IS NOT NULL
        UNION SELECT user_id FROM intent UNION SELECT user_id FROM attendance
        -- The legacy registry belongs to the primary bot, not every campaign/community.
        UNION SELECT id FROM telegram_users WHERE $1 = 1 AND $4::bigint IS NULL
          AND $5::text IS NULL AND $2 <= timestamp AND timestamp < $3
    ), mentorship AS NOT MATERIALIZED (
        SELECT * FROM scoped_mentorship WHERE created_at >= $2 AND created_at < $3
    ), subscriptions AS NOT MATERIALIZED (
        SELECT * FROM scoped_subscriptions WHERE created_at >= $2 AND created_at < $3
    ), freshness AS (
        SELECT max(value) AS at FROM (
            SELECT max(occurred_at) AS value FROM observations
            UNION ALL SELECT max(created_at) FROM plans
            UNION ALL SELECT max(created_at) FROM scoped_applications WHERE created_at >= $2 AND created_at < $3
            UNION ALL SELECT max(updated_at) FROM scoped_applications WHERE updated_at >= $2 AND updated_at < $3
            UNION ALL SELECT max(checked_in_at) FROM scoped_attendance WHERE checked_in_at >= $2 AND checked_in_at < $3
            UNION ALL SELECT max(revoked_at) FROM scoped_attendance WHERE revoked_at >= $2 AND revoked_at < $3
            UNION ALL SELECT max(created_at) FROM points
        ) AS observed
    )
"""

# Counts of people, NOT check-in records; neither an open nor a plan is required
# to attend. Use these exact expressions in summary and usage (including funnel).
PEOPLE = """
    (SELECT count(*) FROM known)::integer AS known_users,
    (SELECT count(*) FROM active)::integer AS active_users,
    (SELECT count(DISTINCT user_id) FROM attendance)::integer AS attended,
    (SELECT at FROM freshness) AS freshness_at
"""

# The first occurrence of a (person, event, metric) in the window contributes
# exactly once to both the event and its day's series; sums reconcile for repeat visits.
EVENT_FACTS = """
    event_facts AS (
        SELECT event_id, user_id, 'view' AS kind, occurred_at AS at FROM views
        UNION ALL SELECT event_id, user_id, 'plan', created_at FROM plans
        UNION ALL SELECT event_id, user_id, 'application', created_at FROM applications
        UNION ALL SELECT event_id, user_id, 'attendance', checked_in_at FROM attendance
    ), people_per_event AS (
        SELECT event_id, user_id, kind, min(at) AS first_at FROM event_facts GROUP BY 1, 2, 3
    ), reporting_events AS (
        SELECT id FROM selected_events WHERE created_at >= $2 AND created_at < $3
        UNION SELECT event_id FROM selected_occurrences WHERE starts_at >= $2 AND starts_at < $3
        UNION SELECT event_id FROM event_facts
    )
"""


async def resolve_period(
    db: asyncpg.Connection | asyncpg.pool.PoolConnectionProxy,
    community_id: int,
    campaign_id: int | None,
    days: AnalyticsDays,
    from_at: datetime | None,
    to_at: datetime | None,
    surface: str | None,
) -> AnalyticsPeriod:
    end = to_at or datetime.now(UTC)
    last = last_report_day(end)
    if from_at is not None:
        count = (last - from_at.astimezone(MOSCOW).date()).days + 1
        return AnalyticsPeriod(days=count, from_at=from_at, to_at=end)
    if days == "all":
        # No arbitrary epoch, even for an empty tenant. Imported facts may pre-date
        # their catalogue entries. No global user list for a campaign or another tenant.
        first = await db.fetchval(
            f"""
            WITH {_entities("$2", "$4")}
            SELECT min(at) FROM (
                SELECT min(occurred_at) AS at FROM scoped_analytics WHERE occurred_at < $3
                UNION ALL SELECT min(created_at) FROM selected_events WHERE created_at < $3
                UNION ALL SELECT min(starts_at) FROM selected_occurrences WHERE starts_at < $3
                UNION ALL SELECT min(created_at) FROM scoped_plans WHERE created_at < $3
                UNION ALL SELECT min(created_at) FROM scoped_applications WHERE created_at < $3
                UNION ALL SELECT min(checked_in_at) FROM scoped_attendance WHERE checked_in_at < $3
                UNION ALL SELECT min(created_at) FROM scoped_points WHERE created_at < $3
                UNION ALL SELECT min(created_at) FROM scoped_mentorship WHERE $2::bigint IS NULL AND created_at < $3
                UNION ALL SELECT min(created_at) FROM scoped_subscriptions WHERE $2::bigint IS NULL AND created_at < $3
                UNION ALL SELECT min(timestamp) FROM telegram_users
                  WHERE $1 = 1 AND $2::bigint IS NULL AND $4::text IS NULL AND timestamp < $3
            ) t
            """,
            community_id,
            campaign_id,
            end,
            surface,
        )
        start_day = first.astimezone(MOSCOW).date() if first else last
    else:
        start_day = last - timedelta(days=days - 1)
    return AnalyticsPeriod(days=days, from_at=local_midnight(start_day), to_at=end)
