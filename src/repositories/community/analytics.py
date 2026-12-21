from __future__ import annotations

from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

import asyncpg

from community.analytics import (
    AnalyticsSummary,
    ConsultantDashboard,
    ConsultantIncidentWeek,
    ConsultantUsageWeek,
    DayMetric,
    EventMetric,
    OriginMetric,
    SourceMetric,
    UsageActionMetric,
    UsageAnalyticsDashboard,
    UsageDayMetric,
    UsageDelta,
    UsageFunnelStep,
    UsageTotals,
)
from community.tracking import ACLOGIN_ACTION_PREFIX, REDACTED_ACLOGIN_ACTION


# A single input for totals, days and both sides of the action comparison.
# NOT MATERIALIZED lets PostgreSQL use each consumer's date/community indexes.
_PRODUCT_EVENTS_CTE = f"""
    product_events AS NOT MATERIALIZED (
        SELECT community_id, user_id, occurred_at, surface, event_name,
               CASE WHEN lower(trim(action)) LIKE '{ACLOGIN_ACTION_PREFIX}%'
                    THEN '{REDACTED_ACLOGIN_ACTION}' ELSE action END AS action
        FROM analytics_events
        WHERE event_name NOT IN ('mini_app_web_vital', 'mini_app_performance')
    )
"""


class PostgresAnalyticsRepository:
    def __init__(self, pool: asyncpg.Pool) -> None:
        self.pool = pool

    async def consultant_dashboard(self) -> ConsultantDashboard:
        moscow = ZoneInfo("Europe/Moscow")
        today = datetime.now(moscow).date()
        end = datetime.combine(
            today - timedelta(days=today.weekday()), time.min, tzinfo=moscow
        )
        start = end - timedelta(weeks=4)
        async with self.pool.acquire() as connection:
            usage = await connection.fetch(
                """
                SELECT date_trunc('week', occurred_at AT TIME ZONE 'Europe/Moscow')::date AS week,
                       surface, count(DISTINCT user_id) AS active_users, count(*) AS actions
                FROM analytics_events
                WHERE community_id = 1 AND occurred_at >= $1 AND occurred_at < $2
                  AND user_id IS NOT NULL AND surface IN ('bot', 'mini_app')
                GROUP BY week, surface
                HAVING count(DISTINCT user_id) >= 10
                ORDER BY week DESC, surface
                """,
                start,
                end,
            )
            incidents = await connection.fetch(
                """
                WITH failures AS (
                    SELECT updated_at, 'deliveries' AS category
                    FROM broadcasts
                    WHERE updated_at >= $1 AND updated_at < $2
                      AND status IN ('failed', 'completed_with_errors') AND NOT is_test
                    UNION ALL
                    SELECT updated_at, 'background_jobs' AS category
                    FROM scheduled_jobs
                    WHERE updated_at >= $1 AND updated_at < $2
                      AND status = 'failed' AND kind <> 'broadcast'
                )
                SELECT date_trunc('week', updated_at AT TIME ZONE 'Europe/Moscow')::date AS week,
                       category, count(*) AS failures
                FROM failures
                GROUP BY week, category
                HAVING count(*) >= 5
                ORDER BY week DESC, category
                """,
                start,
                end,
            )
        return ConsultantDashboard(
            usage=[ConsultantUsageWeek(**dict(row)) for row in usage],
            incidents=[ConsultantIncidentWeek(**dict(row)) for row in incidents],
        )

    async def usage_dashboard(
        self,
        *,
        community_id: int,
        days: int,
        surface: str | None = None,
    ) -> UsageAnalyticsDashboard:
        moscow = ZoneInfo("Europe/Moscow")
        to_at = datetime.now(timezone.utc)
        local_today = to_at.astimezone(moscow).date()
        from_at = datetime.combine(
            local_today - timedelta(days=days - 1),
            time.min,
            tzinfo=moscow,
        ).astimezone(timezone.utc)
        previous_from_at = from_at - (to_at - from_at)

        totals = await self.pool.fetchrow(
            f"""
            WITH {_PRODUCT_EVENTS_CTE}, current_actions AS (
                SELECT user_id, surface
                FROM product_events
                WHERE community_id = $1
                  AND occurred_at >= $2 AND occurred_at < $3
                  AND ($5::text IS NULL OR surface = $5)
            ), previous_actions AS (
                SELECT user_id
                FROM product_events
                WHERE community_id = $1
                  AND occurred_at >= $4 AND occurred_at < $2
                  AND ($5::text IS NULL OR surface = $5)
            ), first_actions AS (
                SELECT user_id, min(occurred_at) AS first_seen_at
                FROM product_events
                WHERE community_id = $1
                  AND user_id IS NOT NULL
                  AND ($5::text IS NULL OR surface = $5)
                GROUP BY user_id
            )
            SELECT
                (SELECT count(*) FROM telegram_users)::integer AS known_users,
                (SELECT count(DISTINCT user_id) FROM current_actions
                 WHERE user_id IS NOT NULL)::integer AS active_users,
                (SELECT count(*) FROM current_actions)::integer AS total_actions,
                (SELECT count(*) FROM current_actions
                 WHERE surface = 'bot')::integer AS bot_actions,
                (SELECT count(*) FROM current_actions
                 WHERE surface = 'mini_app')::integer AS mini_app_actions,
                (SELECT count(*) FROM first_actions
                 WHERE first_seen_at >= $2 AND first_seen_at < $3)::integer AS new_users,
                (SELECT count(*) FROM event_plans
                 WHERE created_at >= $2 AND created_at < $3)::integer AS planned,
                (SELECT count(*) FROM event_applications
                 WHERE created_at >= $2 AND created_at < $3
                   AND status <> 'withdrawn')::integer AS applications,
                (SELECT count(*) FROM attendance_records
                 WHERE checked_in_at >= $2 AND checked_in_at < $3
                   AND status = 'confirmed')::integer AS attended,
                (SELECT count(*) FROM mentorship_requests
                 WHERE created_at >= $2 AND created_at < $3
                   AND status <> 'withdrawn')::integer AS mentorship_requests,
                (SELECT count(*) FROM content_subscriptions
                 WHERE created_at >= $2 AND created_at < $3
                   AND notifications_enabled)::integer AS subscriptions,
                (SELECT count(DISTINCT user_id) FROM previous_actions
                 WHERE user_id IS NOT NULL)::integer AS previous_active_users,
                (SELECT count(*) FROM previous_actions)::integer AS previous_total_actions,
                (SELECT count(*) FROM first_actions
                 WHERE first_seen_at >= $4 AND first_seen_at < $2)::integer AS previous_new_users,
                (SELECT max(occurred_at) FROM analytics_events
                 WHERE community_id = $1) AS freshness_at,
                (SELECT min(occurred_at) FROM analytics_events
                 WHERE community_id = $1 AND surface = 'bot') AS bot_tracking_started_at
            """,
            community_id,
            from_at,
            to_at,
            previous_from_at,
            surface,
        )
        if totals is None:
            raise RuntimeError("usage analytics query returned no totals")

        daily_rows = await self.pool.fetch(
            f"""
            WITH {_PRODUCT_EVENTS_CTE}, dates AS (
                SELECT generate_series($1::date, $2::date, interval '1 day')::date AS day
            ), action_days AS (
                SELECT (occurred_at AT TIME ZONE 'Europe/Moscow')::date AS day,
                       count(*)::integer AS actions,
                       count(DISTINCT user_id)::integer AS unique_users,
                       count(*) FILTER (WHERE surface = 'bot')::integer AS bot_actions,
                       count(*) FILTER (WHERE surface = 'mini_app')::integer AS mini_app_actions
                FROM product_events
                WHERE community_id = $3
                  AND occurred_at >= $4 AND occurred_at < $5
                  AND ($6::text IS NULL OR surface = $6)
                GROUP BY 1
            ), user_first_actions AS (
                SELECT user_id, min(occurred_at) AS first_seen_at
                FROM product_events
                WHERE community_id = $3
                  AND user_id IS NOT NULL
                  AND ($6::text IS NULL OR surface = $6)
                GROUP BY user_id
            ), user_days AS (
                SELECT (first_seen_at AT TIME ZONE 'Europe/Moscow')::date AS day,
                       count(*)::integer AS new_users
                FROM user_first_actions
                WHERE first_seen_at >= $4 AND first_seen_at < $5
                GROUP BY 1
            )
            SELECT dates.day::text AS day,
                   COALESCE(action_days.actions, 0)::integer AS actions,
                   COALESCE(action_days.unique_users, 0)::integer AS unique_users,
                   COALESCE(action_days.bot_actions, 0)::integer AS bot_actions,
                   COALESCE(action_days.mini_app_actions, 0)::integer AS mini_app_actions,
                   COALESCE(user_days.new_users, 0)::integer AS new_users
            FROM dates
            LEFT JOIN action_days USING (day)
            LEFT JOIN user_days USING (day)
            ORDER BY dates.day
            """,
            from_at.astimezone(moscow).date(),
            to_at.astimezone(moscow).date(),
            community_id,
            from_at,
            to_at,
            surface,
        )

        action_rows = await self.pool.fetch(
            f"""
            WITH {_PRODUCT_EVENTS_CTE}, current_period AS (
                SELECT surface, event_name, action,
                       count(*)::integer AS actions,
                       count(DISTINCT user_id)::integer AS unique_users
                FROM product_events
                WHERE community_id = $1
                  AND occurred_at >= $2 AND occurred_at < $3
                  AND ($5::text IS NULL OR surface = $5)
                GROUP BY surface, event_name, action
            ), previous_period AS (
                SELECT surface, event_name, action, count(*)::integer AS actions
                FROM product_events
                WHERE community_id = $1
                  AND occurred_at >= $4 AND occurred_at < $2
                  AND ($5::text IS NULL OR surface = $5)
                GROUP BY surface, event_name, action
            )
            SELECT current_period.surface, current_period.event_name,
                   current_period.action, current_period.actions,
                   current_period.unique_users,
                   COALESCE(previous_period.actions, 0)::integer AS previous_actions,
                   CASE WHEN COALESCE(previous_period.actions, 0) = 0 THEN NULL
                        ELSE round(
                            (current_period.actions - previous_period.actions) * 100.0
                            / previous_period.actions,
                            1
                        )::double precision
                   END AS change_percent
            FROM current_period
            LEFT JOIN previous_period
              ON previous_period.surface = current_period.surface
             AND previous_period.event_name = current_period.event_name
             AND previous_period.action IS NOT DISTINCT FROM current_period.action
            ORDER BY current_period.actions DESC, current_period.event_name,
                     current_period.action
            """,
            community_id,
            from_at,
            to_at,
            previous_from_at,
            surface,
        )

        funnel = await self.pool.fetchrow(
            """
            WITH opened AS (
                SELECT DISTINCT user_id
                FROM analytics_events
                WHERE community_id = $1 AND event_name = 'mini_app_opened'
                  AND user_id IS NOT NULL
            ), intent AS (
                SELECT opened.user_id FROM opened
                WHERE EXISTS (
                    SELECT 1 FROM event_plans WHERE event_plans.user_id = opened.user_id
                ) OR EXISTS (
                    SELECT 1 FROM event_applications
                    WHERE event_applications.user_id = opened.user_id
                      AND event_applications.status <> 'withdrawn'
                )
            ), attended AS (
                SELECT intent.user_id FROM intent
                WHERE EXISTS (
                    SELECT 1 FROM attendance_records
                    WHERE attendance_records.user_id = intent.user_id
                      AND attendance_records.status = 'confirmed'
                )
            )
            SELECT (SELECT count(*) FROM telegram_users)::integer AS known,
                   (SELECT count(*) FROM opened)::integer AS opened,
                   (SELECT count(*) FROM intent)::integer AS intent,
                   (SELECT count(*) FROM attended)::integer AS attended
            """,
            community_id,
        )

        def percent_change(current: int, previous: int) -> float | None:
            return round((current - previous) * 100 / previous, 1) if previous else None

        totals_dict = dict(totals)
        previous_active_users = totals_dict.pop("previous_active_users")
        previous_total_actions = totals_dict.pop("previous_total_actions")
        previous_new_users = totals_dict.pop("previous_new_users")
        freshness_at = totals_dict.pop("freshness_at")
        bot_tracking_started_at = totals_dict.pop("bot_tracking_started_at")
        usage_totals = UsageTotals(**totals_dict)
        funnel_values = dict(funnel) if funnel is not None else {}
        return UsageAnalyticsDashboard(
            days=days,
            from_at=from_at,
            to_at=to_at,
            freshness_at=freshness_at,
            bot_tracking_started_at=bot_tracking_started_at,
            totals=usage_totals,
            deltas=UsageDelta(
                active_users_percent=percent_change(
                    usage_totals.active_users, previous_active_users
                ),
                total_actions_percent=percent_change(
                    usage_totals.total_actions, previous_total_actions
                ),
                new_users_percent=percent_change(
                    usage_totals.new_users, previous_new_users
                ),
            ),
            daily=[UsageDayMetric(**dict(row)) for row in daily_rows],
            actions=[UsageActionMetric(**dict(row)) for row in action_rows],
            funnel=[
                UsageFunnelStep(key="known", users=funnel_values.get("known", 0)),
                UsageFunnelStep(key="opened", users=funnel_values.get("opened", 0)),
                UsageFunnelStep(key="intent", users=funnel_values.get("intent", 0)),
                UsageFunnelStep(key="attended", users=funnel_values.get("attended", 0)),
            ],
        )

    async def summary(
        self,
        *,
        community_id: int,
        campaign_id: int | None,
    ) -> AnalyticsSummary:
        totals = await self.pool.fetchrow(
            """
            WITH selected_events AS (
                SELECT id FROM events
                WHERE community_id = $1
                  AND ($2::bigint IS NULL OR campaign_id = $2)
            ), selected_occurrences AS (
                SELECT occurrence.id, occurrence.event_id
                FROM event_occurrences AS occurrence
                JOIN selected_events AS event ON event.id = occurrence.event_id
            ), views AS (
                SELECT DISTINCT analytics.user_id
                FROM analytics_events AS analytics
                JOIN selected_events AS event
                  ON analytics.entity_type = 'event'
                 AND analytics.entity_id = event.id::text
                WHERE analytics.event_name = 'event_opened'
                  AND analytics.user_id IS NOT NULL
            ), plans AS (
                SELECT DISTINCT plan.user_id
                FROM event_plans AS plan
                JOIN selected_occurrences AS occurrence
                  ON occurrence.id = plan.occurrence_id
            ), applications AS (
                -- Keep event identity until check-ins are matched; both public
                -- denominators remain distinct people in the selected scope.
                SELECT application.event_id, application.user_id, application.status
                FROM event_applications AS application
                JOIN selected_events AS event ON event.id = application.event_id
                WHERE application.status <> 'withdrawn'
            ), attendance AS (
                SELECT attendance.user_id, attendance.occurrence_id,
                       attendance.checked_in_at, occurrence.event_id
                FROM attendance_records AS attendance
                JOIN selected_occurrences AS occurrence
                  ON occurrence.id = attendance.occurrence_id
                WHERE attendance.status = 'confirmed'
            ), attended_applications AS (
                SELECT DISTINCT application.user_id, application.status
                FROM applications AS application
                JOIN attendance USING (event_id, user_id)
            ), active AS (
                SELECT user_id FROM plans
                UNION SELECT user_id FROM applications
                UNION SELECT user_id FROM attendance
            ), repeat_attendance AS (
                SELECT user_id
                FROM attendance
                GROUP BY user_id
                HAVING count(DISTINCT occurrence_id) >= 2
            ), spontaneous AS (
                SELECT DISTINCT attendance.user_id
                FROM attendance
                WHERE NOT EXISTS (
                    SELECT 1 FROM event_plans AS plan
                    WHERE plan.occurrence_id = attendance.occurrence_id
                      AND plan.user_id = attendance.user_id
                ) AND NOT EXISTS (
                    SELECT 1 FROM event_applications AS application
                    WHERE application.event_id = attendance.event_id
                      AND application.user_id = attendance.user_id
                      AND application.status = 'approved'
                )
            ), attendee_start AS (
                SELECT user_id, min(checked_in_at) AS first_attendance_at
                FROM attendance GROUP BY user_id
            ), meaningful_next_step AS (
                SELECT DISTINCT start.user_id
                FROM attendee_start AS start
                WHERE $2::bigint IS NOT NULL AND (
                    EXISTS (
                        SELECT 1 FROM content_subscriptions AS subscription
                        WHERE subscription.user_id = start.user_id
                          AND subscription.target_type IN ('club', 'series')
                          AND subscription.created_at > start.first_attendance_at
                          AND subscription.created_at <= start.first_attendance_at + INTERVAL '14 days'
                    ) OR EXISTS (
                        SELECT 1 FROM mentorship_requests AS request
                        WHERE request.user_id = start.user_id
                          AND request.created_at > start.first_attendance_at
                          AND request.created_at <= start.first_attendance_at + INTERVAL '14 days'
                    ) OR EXISTS (
                        SELECT 1 FROM analytics_events AS analytics
                        WHERE analytics.user_id = start.user_id
                          AND analytics.event_name IN (
                              'club_followed', 'course_followed',
                              'mentorship_requested', 'team_interest_submitted'
                          )
                          AND analytics.occurred_at > start.first_attendance_at
                          AND analytics.occurred_at <= start.first_attendance_at + INTERVAL '14 days'
                    ) OR EXISTS (
                        SELECT 1
                        FROM attendance_records AS later
                        JOIN event_occurrences AS later_occurrence
                          ON later_occurrence.id = later.occurrence_id
                        JOIN events AS later_event ON later_event.id = later_occurrence.event_id
                        WHERE later.user_id = start.user_id
                          AND later.status = 'confirmed'
                          AND later_event.campaign_id IS DISTINCT FROM $2
                          AND later.checked_in_at > start.first_attendance_at
                          AND later.checked_in_at <= start.first_attendance_at + INTERVAL '14 days'
                    )
                )
            ), freshness AS (
                SELECT max(value) AS value FROM (
                    SELECT max(occurred_at) AS value FROM analytics_events
                    UNION ALL SELECT max(created_at) FROM event_plans
                    UNION ALL SELECT max(updated_at) FROM event_applications
                    UNION ALL SELECT max(COALESCE(revoked_at, checked_in_at)) FROM attendance_records
                ) AS timestamps
            )
            SELECT
                (SELECT count(*) FROM telegram_users)::integer AS known_users,
                (SELECT count(*) FROM active)::integer AS active_users,
                (SELECT count(*) FROM plans)::integer AS planned,
                (SELECT count(DISTINCT user_id) FROM applications)::integer AS applications,
                (SELECT count(DISTINCT user_id) FROM applications
                 WHERE status = 'approved')::integer AS approved,
                (SELECT count(DISTINCT user_id) FROM attended_applications)::integer AS applicants_attended,
                (SELECT count(DISTINCT user_id) FROM attended_applications
                 WHERE status = 'approved')::integer AS approved_attended,
                (SELECT count(DISTINCT user_id) FROM attendance)::integer AS attended,
                (SELECT COALESCE(sum(points.delta), 0) FROM points_ledger AS points
                 JOIN selected_events AS event ON event.id = points.event_id)::integer AS awarded_points,
                (SELECT count(DISTINCT user_id) FROM analytics_events
                 WHERE event_name = 'mini_app_opened'
                   AND ($2::bigint IS NULL OR campaign_id = $2))::integer AS unique_opens,
                (SELECT count(*) FROM views)::integer AS event_views,
                (SELECT count(*) FROM repeat_attendance)::integer AS participants_2_plus,
                (SELECT count(*) FROM spontaneous)::integer AS spontaneous_attendance,
                (SELECT count(*) FROM analytics_events AS analytics
                 WHERE analytics.event_name = 'checkin_attempted'
                   AND ($2::bigint IS NULL OR analytics.occurrence_id IN (
                       SELECT id FROM selected_occurrences
                   )))::integer AS checkin_attempts,
                (SELECT count(*) FROM analytics_events AS analytics
                 WHERE analytics.event_name = 'checkin_attempted'
                   AND analytics.properties->>'result' = 'failure'
                   AND ($2::bigint IS NULL OR analytics.campaign_id = $2))::integer
                    AS checkin_failures,
                (SELECT count(*) FROM meaningful_next_step)::integer AS meaningful_next_steps,
                (SELECT value FROM freshness) AS freshness_at
            """,
            community_id,
            campaign_id,
        )
        event_rows = await self.pool.fetch(
            """
            WITH selected_events AS (
                SELECT id, title, activity_origin, activity_type_id,
                       participation_policy
                FROM events
                WHERE community_id = $1
                  AND ($2::bigint IS NULL OR campaign_id = $2)
            ), selected_occurrences AS (
                SELECT occurrence.id, occurrence.event_id
                FROM event_occurrences AS occurrence
                JOIN selected_events AS event ON event.id = occurrence.event_id
            ), view_stats AS (
                SELECT event.id AS event_id,
                       count(DISTINCT analytics.user_id)::integer AS views
                FROM selected_events AS event
                JOIN analytics_events AS analytics
                  ON analytics.entity_type = 'event'
                 AND analytics.entity_id = event.id::text
                WHERE analytics.event_name = 'event_opened'
                GROUP BY event.id
            ), plan_stats AS (
                SELECT occurrence.event_id,
                       count(DISTINCT plan.user_id)::integer AS planned
                FROM event_plans AS plan
                JOIN selected_occurrences AS occurrence
                  ON occurrence.id = plan.occurrence_id
                GROUP BY occurrence.event_id
            ), application_stats AS (
                SELECT application.event_id,
                       count(DISTINCT application.user_id) FILTER (
                           WHERE application.status <> 'withdrawn'
                       )::integer AS applications,
                       count(DISTINCT application.user_id) FILTER (
                           WHERE application.status = 'approved'
                       )::integer AS approved
                FROM event_applications AS application
                JOIN selected_events AS event
                  ON event.id = application.event_id
                GROUP BY application.event_id
            ), attendance_stats AS (
                SELECT occurrence.event_id,
                       count(DISTINCT attendance.user_id)::integer AS attended
                FROM attendance_records AS attendance
                JOIN selected_occurrences AS occurrence
                  ON occurrence.id = attendance.occurrence_id
                WHERE attendance.status = 'confirmed'
                GROUP BY occurrence.event_id
            ), lead_clubs AS (
                SELECT DISTINCT ON (link.entity_id)
                       link.entity_id AS event_id,
                       club.id AS lead_club_id,
                       club.title AS lead_club
                FROM activity_clubs AS link
                JOIN selected_events AS event ON event.id = link.entity_id
                JOIN clubs AS club ON club.id = link.club_id
                WHERE link.entity_type = 'event'
                  AND link.relationship = 'lead'
                ORDER BY link.entity_id, club.id
            ), participating_clubs AS (
                SELECT link.entity_id AS event_id,
                       array_agg(link.club_id ORDER BY link.club_id)
                           AS participating_club_ids
                FROM activity_clubs AS link
                JOIN selected_events AS event ON event.id = link.entity_id
                WHERE link.entity_type = 'event'
                  AND link.relationship = 'participant'
                GROUP BY link.entity_id
            ), event_partners AS (
                SELECT link.entity_id AS event_id,
                       array_agg(link.partner_id ORDER BY link.partner_id)
                           AS partner_ids
                FROM activity_partners AS link
                JOIN selected_events AS event ON event.id = link.entity_id
                WHERE link.entity_type = 'event'
                GROUP BY link.entity_id
            )
            SELECT event.id AS event_id,
                   event.title,
                   event.activity_origin,
                   event.activity_type_id,
                   activity_type.title AS activity_type,
                   lead_club.lead_club_id,
                   lead_club.lead_club,
                   COALESCE(
                       participating.participating_club_ids,
                       ARRAY[]::bigint[]
                   ) AS participating_club_ids,
                   COALESCE(
                       partners.partner_ids,
                       ARRAY[]::bigint[]
                   ) AS partner_ids,
                   COALESCE(views.views, 0)::integer AS views,
                   COALESCE(plans.planned, 0)::integer AS planned,
                   COALESCE(applications.applications, 0)::integer AS applications,
                   COALESCE(applications.approved, 0)::integer AS approved,
                   COALESCE(attendance.attended, 0)::integer AS attended,
                   GREATEST(
                       CASE
                           WHEN event.participation_policy = 'open'
                               THEN COALESCE(plans.planned, 0)
                           ELSE COALESCE(applications.approved, 0)
                       END - COALESCE(attendance.attended, 0),
                       0
                   )::integer AS no_show
            FROM selected_events AS event
            LEFT JOIN activity_types AS activity_type
              ON activity_type.id = event.activity_type_id
            LEFT JOIN lead_clubs AS lead_club
              ON lead_club.event_id = event.id
            LEFT JOIN participating_clubs AS participating
              ON participating.event_id = event.id
            LEFT JOIN event_partners AS partners
              ON partners.event_id = event.id
            LEFT JOIN view_stats AS views
              ON views.event_id = event.id
            LEFT JOIN plan_stats AS plans
              ON plans.event_id = event.id
            LEFT JOIN application_stats AS applications
              ON applications.event_id = event.id
            LEFT JOIN attendance_stats AS attendance
              ON attendance.event_id = event.id
            ORDER BY event.id DESC
            """,
            community_id,
            campaign_id,
        )
        source_rows = await self.pool.fetch(
            """
            WITH selected_events AS (
                SELECT id FROM events
                WHERE community_id = $1
                  AND ($2::bigint IS NULL OR campaign_id = $2)
            ), selected_people AS (
                SELECT analytics.user_id
                FROM analytics_events AS analytics
                WHERE analytics.user_id IS NOT NULL
                  AND analytics.community_id = $1
                  AND ($2::bigint IS NULL OR analytics.campaign_id = $2)
                UNION
                SELECT plan.user_id FROM event_plans AS plan
                JOIN event_occurrences AS occurrence ON occurrence.id = plan.occurrence_id
                JOIN selected_events AS event ON event.id = occurrence.event_id
                UNION
                SELECT application.user_id FROM event_applications AS application
                JOIN selected_events AS event ON event.id = application.event_id
                UNION
                SELECT attendance.user_id FROM attendance_records AS attendance
                JOIN event_occurrences AS occurrence ON occurrence.id = attendance.occurrence_id
                JOIN selected_events AS event ON event.id = occurrence.event_id
            ), people AS (
                SELECT selected.user_id,
                       COALESCE(attribution.first_source, 'organic') AS source,
                       attribution.first_medium AS medium,
                       attribution.first_campaign AS attribution_campaign,
                       attribution.first_content AS content
                FROM selected_people AS selected
                LEFT JOIN user_attributions AS attribution
                  ON attribution.user_id = selected.user_id
            ), activity AS (
                SELECT person.source, person.medium,
                       person.attribution_campaign, person.content,
                       person.user_id,
                       EXISTS (
                           SELECT 1 FROM analytics_events AS analytics
                           WHERE analytics.user_id = person.user_id
                             AND analytics.event_name = 'mini_app_opened'
                       ) AS opened,
                       EXISTS (
                           SELECT 1 FROM analytics_events AS analytics
                           JOIN selected_events AS event
                             ON analytics.entity_type = 'event'
                            AND analytics.entity_id = event.id::text
                           WHERE analytics.user_id = person.user_id
                             AND analytics.event_name = 'event_opened'
                       ) AS viewed,
                       EXISTS (
                           SELECT 1 FROM event_plans AS plan
                           JOIN event_occurrences AS occurrence
                             ON occurrence.id = plan.occurrence_id
                           JOIN selected_events AS event ON event.id = occurrence.event_id
                           WHERE plan.user_id = person.user_id
                       ) AS planned,
                       EXISTS (
                           SELECT 1 FROM event_applications AS application
                           JOIN selected_events AS event ON event.id = application.event_id
                           WHERE application.user_id = person.user_id
                             AND application.status <> 'withdrawn'
                       ) AS applied,
                       EXISTS (
                           SELECT 1 FROM attendance_records AS attendance
                           JOIN event_occurrences AS occurrence
                             ON occurrence.id = attendance.occurrence_id
                           JOIN selected_events AS event ON event.id = occurrence.event_id
                           WHERE attendance.user_id = person.user_id
                             AND attendance.status = 'confirmed'
                       ) AS attended,
                       EXISTS (
                           SELECT 1 FROM analytics_events AS analytics
                           WHERE analytics.user_id = person.user_id
                             AND analytics.event_name IN (
                                 'club_followed', 'course_followed',
                                 'mentorship_requested', 'team_interest_submitted'
                             )
                       ) AS next_step
                FROM people AS person
            )
            SELECT source, medium, attribution_campaign, content,
                   count(*) FILTER (WHERE opened)::integer AS opens,
                   count(*) FILTER (WHERE viewed)::integer AS event_views,
                   count(*) FILTER (WHERE planned)::integer AS plans,
                   count(*) FILTER (WHERE applied)::integer AS applications,
                   count(*) FILTER (WHERE attended)::integer AS attendance,
                   count(*) FILTER (WHERE next_step)::integer AS next_steps
            FROM activity
            GROUP BY source, medium, attribution_campaign, content
            ORDER BY opens DESC, source
            """,
            community_id,
            campaign_id,
        )
        origin_rows = await self.pool.fetch(
            """
            WITH selected_events AS (
                SELECT id, activity_origin FROM events
                WHERE community_id = $1
                  AND ($2::bigint IS NULL OR campaign_id = $2)
            ), activity AS (
                SELECT activity_origin, id AS event_id,
                       NULL::bigint AS user_id, 'activity'::text AS kind
                FROM selected_events
                UNION ALL
                SELECT event.activity_origin, event.id, analytics.user_id, 'view'
                FROM selected_events AS event
                JOIN analytics_events AS analytics
                  ON analytics.entity_id = event.id::text
                 AND analytics.event_name = 'event_opened'
                 AND analytics.entity_type = 'event'
                UNION ALL
                SELECT event.activity_origin, event.id, plan.user_id, 'plan'
                FROM selected_events AS event
                JOIN event_occurrences AS occurrence ON occurrence.event_id = event.id
                JOIN event_plans AS plan ON plan.occurrence_id = occurrence.id
                UNION ALL
                SELECT event.activity_origin, event.id, attendance.user_id, 'attendance'
                FROM selected_events AS event
                JOIN event_occurrences AS occurrence ON occurrence.event_id = event.id
                JOIN attendance_records AS attendance
                  ON attendance.occurrence_id = occurrence.id
                 AND attendance.status = 'confirmed'
            )
            SELECT activity_origin,
                   count(DISTINCT event_id) FILTER (WHERE kind = 'activity')::integer
                       AS activities,
                   count(DISTINCT user_id) FILTER (WHERE kind = 'view')::integer AS views,
                   count(DISTINCT user_id) FILTER (WHERE kind = 'plan')::integer AS planned,
                   count(DISTINCT user_id) FILTER (WHERE kind = 'attendance')::integer
                       AS attended
            FROM activity
            GROUP BY activity_origin
            ORDER BY activity_origin
            """,
            community_id,
            campaign_id,
        )
        day_rows = await self.pool.fetch(
            """
            WITH selected_events AS (
                SELECT id FROM events
                WHERE community_id = $1
                  AND ($2::bigint IS NULL OR campaign_id = $2)
            ), values_by_day AS (
                SELECT (analytics.occurred_at AT TIME ZONE 'Europe/Moscow')::date AS day,
                       count(DISTINCT analytics.user_id) AS views,
                       0::bigint AS plans, 0::bigint AS applications,
                       0::bigint AS attendance
                FROM analytics_events AS analytics
                JOIN selected_events AS event
                  ON analytics.entity_type = 'event'
                 AND analytics.entity_id = event.id::text
                WHERE analytics.event_name = 'event_opened'
                GROUP BY day
                UNION ALL
                SELECT (plan.created_at AT TIME ZONE 'Europe/Moscow')::date,
                       0, count(DISTINCT plan.user_id), 0, 0
                FROM event_plans AS plan
                JOIN event_occurrences AS occurrence ON occurrence.id = plan.occurrence_id
                JOIN selected_events AS event ON event.id = occurrence.event_id
                GROUP BY 1
                UNION ALL
                SELECT (application.created_at AT TIME ZONE 'Europe/Moscow')::date,
                       0, 0, count(DISTINCT application.user_id), 0
                FROM event_applications AS application
                JOIN selected_events AS event ON event.id = application.event_id
                WHERE application.status <> 'withdrawn'
                GROUP BY 1
                UNION ALL
                SELECT (attendance.checked_in_at AT TIME ZONE 'Europe/Moscow')::date,
                       0, 0, 0, count(DISTINCT attendance.user_id)
                FROM attendance_records AS attendance
                JOIN event_occurrences AS occurrence ON occurrence.id = attendance.occurrence_id
                JOIN selected_events AS event ON event.id = occurrence.event_id
                WHERE attendance.status = 'confirmed'
                GROUP BY 1
            )
            SELECT day::text AS day, sum(views)::integer AS views,
                   sum(plans)::integer AS plans,
                   sum(applications)::integer AS applications,
                   sum(attendance)::integer AS attendance
            FROM values_by_day
            GROUP BY day
            ORDER BY day
            """,
            community_id,
            campaign_id,
        )
        assert totals is not None
        values = dict(totals)
        meaningful = values.pop("meaningful_next_steps")
        planned = values["planned"]
        applications = values["applications"]
        approved = values["approved"]
        applicants_attended = values.pop("applicants_attended")
        approved_attended = values.pop("approved_attended")
        attended = values["attended"]
        views = values["event_views"]
        return AnalyticsSummary(
            campaign_id=campaign_id,
            **values,
            plan_to_attendance_percent=(round(attended * 100 / planned, 1) if planned else None),
            application_to_attendance_percent=(
                round(applicants_attended * 100 / applications, 1) if applications else None
            ),
            view_to_plan_percent=(round(planned * 100 / views, 1) if views else None),
            confirmed_to_attendance_percent=(
                round(approved_attended * 100 / approved, 1) if approved else None
            ),
            festival_to_semester_14d_percent=(
                round(meaningful * 100 / attended, 1)
                if campaign_id is not None and attended
                else None
            ),
            events=[EventMetric(**dict(row)) for row in event_rows],
            sources=[SourceMetric(**dict(row)) for row in source_rows],
            origins=[OriginMetric(**dict(row)) for row in origin_rows],
            days=[DayMetric(**dict(row)) for row in day_rows],
        )
