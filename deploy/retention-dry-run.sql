-- Read-only retention rehearsal. NULL retention_days deliberately means that
-- no automatic deletion has been approved for that data class.
SELECT policy.data_class,
       policy.retention_days,
       policy.approved_at,
       CASE policy.data_class
           WHEN 'analytics_events' THEN (
               SELECT count(*) FROM analytics_events
               WHERE policy.retention_days IS NOT NULL
                 AND occurred_at < CURRENT_TIMESTAMP
                     - make_interval(days => policy.retention_days)
           )
           WHEN 'web_sessions' THEN (
               SELECT count(*) FROM web_sessions
               WHERE policy.retention_days IS NOT NULL
                 AND created_at < CURRENT_TIMESTAMP
                     - make_interval(days => policy.retention_days)
           )
           WHEN 'broadcast_delivery_errors' THEN (
               SELECT count(*)
               FROM broadcast_deliveries AS delivery
               JOIN broadcasts AS broadcast ON broadcast.id = delivery.broadcast_id
               WHERE policy.retention_days IS NOT NULL
                 AND delivery.last_error IS NOT NULL
                 AND broadcast.scheduled_at < CURRENT_TIMESTAMP
                     - make_interval(days => policy.retention_days)
           )
           ELSE 0
       END AS would_delete
FROM retention_policies AS policy
ORDER BY policy.data_class;
