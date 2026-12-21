from __future__ import annotations

from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

import asyncpg

from community.analytics import (
    AnalyticsDays,
    AnalyticsPeriod,
    AnalyticsSummary,
    MOSCOW,
    last_report_day,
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
from .analytics_scope import EVENT_FACTS, PEOPLE, PRODUCT_EVENT, WINDOW, resolve_period
from community.tracking import (
    ACLOGIN_ACTION_PREFIX,
    REDACTED_ACLOGIN_ACTION,
    REGCONF_KEY,
    TRACKED_BOT_COMMANDS,
)


# Trusted application constants only, never request data.
_TRACKED_COMMANDS_SQL = ", ".join(f"'{name}'" for name in sorted(TRACKED_BOT_COMMANDS))


# A single input for totals, days and both sides of the action comparison.
# NOT MATERIALIZED lets PostgreSQL use each consumer's date/community indexes.
_PRODUCT_EVENTS_CTE = f"""
    product_events AS NOT MATERIALIZED (
        SELECT community_id, user_id, occurred_at, surface, event_name,
               CASE WHEN lower(trim(action)) LIKE '{ACLOGIN_ACTION_PREFIX}%'
                    THEN '{REDACTED_ACLOGIN_ACTION}'
                    WHEN event_name = 'bot_button_clicked' AND action LIKE 'regconf:%'
                    THEN regexp_replace(action, '{REGCONF_KEY.pattern}', 'regconf:id:')
                    WHEN event_name = 'bot_button_clicked' AND substr(action, 1, 6) = 'pf_mj:'
                    THEN 'pf_mj'
                    WHEN event_name = 'feedback_submitted' AND action IS NULL AND entity_type = 'event'
                    THEN 'feedback'
                    ELSE action END AS action
        FROM analytics_events
        WHERE {PRODUCT_EVENT}
          AND (event_name <> 'bot_command_used' OR action IN ({_TRACKED_COMMANDS_SQL}))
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
        days: AnalyticsDays,
        surface: str | None = None,
        from_at: datetime | None = None,
        to_at: datetime | None = None,
    ) -> UsageAnalyticsDashboard:
        async with self.pool.acquire() as db, db.transaction(
            isolation="repeatable_read", readonly=True
        ):
            period = await resolve_period(
                db, community_id, None, days, from_at, to_at, surface
            )
            return await self._usage(db, community_id, surface, period)

    async def _usage(
        self,
        db: asyncpg.Connection | asyncpg.pool.PoolConnectionProxy,
        community_id: int,
        surface: str | None,
        period: AnalyticsPeriod,
    ) -> UsageAnalyticsDashboard:
        from_at, to_at = period.from_at, period.to_at
        previous_from_at = from_at - (to_at - from_at)
        totals = await db.fetchrow(
            f"""
            WITH {WINDOW}, {_PRODUCT_EVENTS_CTE}, previous_actions AS (
                SELECT user_id FROM product_events WHERE community_id = $1
                  AND occurred_at >= $6 AND occurred_at < $2 AND ($5::text IS NULL OR surface = $5)
            ), first_actions AS (
                SELECT user_id, min(occurred_at) AS first_seen_at FROM product_events
                WHERE community_id = $1 AND user_id IS NOT NULL AND ($5::text IS NULL OR surface = $5)
                GROUP BY user_id
            )
            SELECT {PEOPLE},
                (SELECT count(*) FROM opened)::integer AS opened,
                (SELECT count(*) FROM intent)::integer AS intent,
                (SELECT count(*) FROM product_actions)::integer AS total_actions,
                (SELECT count(*) FROM product_actions WHERE surface = 'bot')::integer AS bot_actions,
                (SELECT count(*) FROM product_actions WHERE surface = 'mini_app')::integer AS mini_app_actions,
                (SELECT count(*) FROM first_actions
                 WHERE first_seen_at >= $2 AND first_seen_at < $3)::integer AS new_users,
                (SELECT count(*) FROM plans)::integer AS planned,
                (SELECT count(*) FROM applications)::integer AS applications,
                (SELECT count(*) FROM mentorship WHERE status <> 'withdrawn')::integer AS mentorship_requests,
                (SELECT count(*) FROM subscriptions WHERE notifications_enabled)::integer AS subscriptions,
                (SELECT count(DISTINCT user_id) FROM previous_actions)::integer AS previous_active_users,
                (SELECT count(*) FROM previous_actions)::integer AS previous_total_actions,
                (SELECT count(*) FROM first_actions
                 WHERE first_seen_at >= $6 AND first_seen_at < $2)::integer AS previous_new_users,
                (SELECT min(occurred_at) FROM analytics_events
                 WHERE community_id = $1 AND surface = 'bot' AND occurred_at < $3) AS bot_tracking_started_at
            """,
            community_id,
            from_at,
            to_at,
            None,
            surface,
            previous_from_at,
        )
        if totals is None:
            raise RuntimeError("usage analytics query returned no totals")

        daily_rows = await db.fetch(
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
            from_at.astimezone(MOSCOW).date(),
            last_report_day(to_at),
            community_id,
            from_at,
            to_at,
            surface,
        )

        action_rows = await db.fetch(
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

        def percent_change(current: int, previous: int) -> float | None:
            return round((current - previous) * 100 / previous, 1) if previous else None

        totals_dict = dict(totals)
        previous_active_users = totals_dict.pop("previous_active_users")
        previous_total_actions = totals_dict.pop("previous_total_actions")
        previous_new_users = totals_dict.pop("previous_new_users")
        freshness_at = totals_dict.pop("freshness_at")
        bot_tracking_started_at = totals_dict.pop("bot_tracking_started_at")
        opened, intent = totals_dict.pop("opened"), totals_dict.pop("intent")
        usage_totals = UsageTotals(**totals_dict)
        return UsageAnalyticsDashboard(
            days=period.days,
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
                UsageFunnelStep(key="known", users=usage_totals.known_users),
                UsageFunnelStep(key="opened", users=opened),
                UsageFunnelStep(key="intent", users=intent),
                UsageFunnelStep(key="attended", users=usage_totals.attended),
            ],
        )

    async def summary(
        self,
        *,
        community_id: int,
        campaign_id: int | None,
        days: AnalyticsDays = "all",
        from_at: datetime | None = None,
        to_at: datetime | None = None,
    ) -> AnalyticsSummary:
        async with self.pool.acquire() as db, db.transaction(
            isolation="repeatable_read", readonly=True
        ):
            period = await resolve_period(
                db, community_id, campaign_id, days, from_at, to_at, None
            )
            return await self._summary(db, community_id, campaign_id, period)

    async def _summary(
        self,
        db: asyncpg.Connection | asyncpg.pool.PoolConnectionProxy,
        community_id: int,
        campaign_id: int | None,
        period: AnalyticsPeriod,
    ) -> AnalyticsSummary:
        args = (community_id, period.from_at, period.to_at, campaign_id, None)
        totals = await db.fetchrow(
            f"""
            WITH {WINDOW}, attended_applications AS (
                SELECT DISTINCT application.user_id, application.status
                FROM applications AS application JOIN attendance USING (event_id, user_id)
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
                    WHERE plan.created_at <= attendance.checked_in_at
                      AND plan.occurrence_id = attendance.occurrence_id
                      AND plan.user_id = attendance.user_id
                ) AND NOT EXISTS (
                    SELECT 1 FROM event_applications AS application
                    WHERE application.created_at <= attendance.checked_in_at
                      AND application.event_id = attendance.event_id
                      AND application.user_id = attendance.user_id
                      AND application.status = 'approved'
                )
            ), attendee_start AS (
                SELECT user_id, min(checked_in_at) AS first_attendance_at
                FROM attendance GROUP BY user_id
            ), meaningful_next_step AS (
                SELECT DISTINCT start.user_id
                FROM attendee_start AS start
                WHERE $4::bigint IS NOT NULL AND (
                    EXISTS (
                        SELECT 1 FROM subscriptions AS subscription
                        WHERE subscription.user_id = start.user_id
                          AND subscription.target_type IN ('club', 'series')
                          AND subscription.created_at > start.first_attendance_at
                          AND subscription.created_at <= start.first_attendance_at + INTERVAL '14 days'
                    ) OR EXISTS (
                        SELECT 1 FROM mentorship AS request
                        WHERE request.user_id = start.user_id
                          AND request.created_at > start.first_attendance_at
                          AND request.created_at <= start.first_attendance_at + INTERVAL '14 days'
                    ) OR EXISTS (
                        SELECT 1 FROM analytics_events AS analytics
                        WHERE analytics.community_id = $1 AND analytics.occurred_at < $3
                          AND analytics.user_id = start.user_id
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
                          AND later_event.community_id = $1 AND later.checked_in_at < $3
                          AND later_event.campaign_id IS DISTINCT FROM $4
                          AND later.checked_in_at > start.first_attendance_at
                          AND later.checked_in_at <= start.first_attendance_at + INTERVAL '14 days'
                    )
                )
            )
            SELECT {PEOPLE},
                (SELECT count(DISTINCT user_id) FROM plans)::integer AS planned,
                (SELECT count(DISTINCT user_id) FROM applications)::integer AS applications,
                (SELECT count(DISTINCT user_id) FROM applications
                 WHERE status = 'approved')::integer AS approved,
                (SELECT count(DISTINCT user_id) FROM attended_applications)::integer AS applicants_attended,
                (SELECT count(DISTINCT user_id) FROM attended_applications
                 WHERE status = 'approved')::integer AS approved_attended,
                (SELECT COALESCE(sum(delta), 0) FROM points)::integer AS awarded_points,
                (SELECT count(*) FROM opened)::integer AS unique_opens,
                (SELECT count(DISTINCT user_id) FROM views)::integer AS event_views,
                (SELECT count(*) FROM repeat_attendance)::integer AS participants_2_plus,
                (SELECT count(*) FROM spontaneous)::integer AS spontaneous_attendance,
                (SELECT count(*) FROM observations WHERE event_name = 'checkin_attempted')::integer AS checkin_attempts,
                (SELECT count(*) FROM observations WHERE event_name = 'checkin_attempted'
                 AND properties->>'result' = 'failure')::integer AS checkin_failures,
                (SELECT count(*) FROM meaningful_next_step)::integer AS meaningful_next_steps
            """,
            *args,
        )
        event_rows = await db.fetch(
            f"""
            WITH {WINDOW}, {EVENT_FACTS}, view_stats AS (
                SELECT event_id, count(DISTINCT user_id)::integer AS views FROM views GROUP BY event_id
            ), plan_stats AS (
                SELECT event_id, count(DISTINCT user_id)::integer AS planned FROM plans GROUP BY event_id
            ), application_stats AS (
                SELECT event_id, count(DISTINCT user_id)::integer AS applications,
                       count(DISTINCT user_id) FILTER (WHERE status = 'approved')::integer AS approved
                FROM applications GROUP BY event_id
            ), attendance_stats AS (
                SELECT event_id, count(DISTINCT user_id)::integer AS attended FROM attendance GROUP BY event_id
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
            WHERE event.id IN (SELECT id FROM reporting_events)
            ORDER BY event.id DESC
            """,
            *args,
        )
        source_rows = await db.fetch(
            f"""
            WITH {WINDOW}, interactions AS (
                SELECT user_id, CASE event_name WHEN 'mini_app_opened' THEN 'open'
                    WHEN 'club_followed' THEN 'next' WHEN 'course_followed' THEN 'next'
                    WHEN 'mentorship_requested' THEN 'next' WHEN 'team_interest_submitted' THEN 'next'
                    END AS kind FROM product_actions WHERE user_id IS NOT NULL
                UNION ALL SELECT user_id, 'view' FROM views
                UNION ALL SELECT user_id, 'plan' FROM plans
                UNION ALL SELECT user_id, 'apply' FROM applications
                UNION ALL SELECT user_id, 'attend' FROM attendance
            )
            SELECT COALESCE(a.first_source, 'organic') AS source, a.first_medium AS medium,
                   a.first_campaign AS attribution_campaign, a.first_content AS content,
                   count(DISTINCT i.user_id) FILTER (WHERE kind = 'open')::integer AS opens,
                   count(DISTINCT i.user_id) FILTER (WHERE kind = 'view')::integer AS event_views,
                   count(DISTINCT i.user_id) FILTER (WHERE kind = 'plan')::integer AS plans,
                   count(DISTINCT i.user_id) FILTER (WHERE kind = 'apply')::integer AS applications,
                   count(DISTINCT i.user_id) FILTER (WHERE kind = 'attend')::integer AS attendance,
                   count(DISTINCT i.user_id) FILTER (WHERE kind = 'next')::integer AS next_steps
            FROM interactions i LEFT JOIN user_attributions a ON a.user_id = i.user_id
            GROUP BY 1, 2, 3, 4 ORDER BY opens DESC, source
            """,
            *args,
        )
        origin_rows = await db.fetch(
            f"""
            WITH {WINDOW}, {EVENT_FACTS}
            SELECT e.activity_origin, count(DISTINCT e.id)::integer AS activities,
                   count(DISTINCT f.user_id) FILTER (WHERE kind = 'view')::integer AS views,
                   count(DISTINCT f.user_id) FILTER (WHERE kind = 'plan')::integer AS planned,
                   count(DISTINCT f.user_id) FILTER (WHERE kind = 'attendance')::integer AS attended
            FROM selected_events e JOIN reporting_events r USING (id)
            LEFT JOIN people_per_event f ON f.event_id = e.id GROUP BY 1 ORDER BY 1
            """,
            *args,
        )
        day_rows = await db.fetch(
            f"""
            WITH {WINDOW}, {EVENT_FACTS}, calendar AS (
                SELECT generate_series($6::date, $7::date, interval '1 day')::date AS day
            ), buckets AS (
                SELECT (first_at AT TIME ZONE 'Europe/Moscow')::date AS day,
                       count(*) FILTER (WHERE kind = 'view')::integer AS views,
                       count(*) FILTER (WHERE kind = 'plan')::integer AS plans,
                       count(*) FILTER (WHERE kind = 'application')::integer AS applications,
                       count(*) FILTER (WHERE kind = 'attendance')::integer AS attendance
                FROM people_per_event GROUP BY 1
            )
            SELECT day::text, COALESCE(views, 0) AS views, COALESCE(plans, 0) AS plans,
                   COALESCE(applications, 0) AS applications, COALESCE(attendance, 0) AS attendance
            FROM calendar LEFT JOIN buckets USING(day) ORDER BY calendar.day
            """,
            *args,
            period.from_at.astimezone(MOSCOW).date(),
            last_report_day(period.to_at),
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
            period=period,
            from_at=period.from_at,
            to_at=period.to_at,
            **values,
            plan_to_attendance_percent=(
                round(attended * 100 / planned, 1) if planned else None
            ),
            application_to_attendance_percent=(
                round(applicants_attended * 100 / applications, 1)
                if applications
                else None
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
