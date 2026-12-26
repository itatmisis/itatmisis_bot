-- Delivery failures must never overwrite the member's subscription preference.
ALTER TABLE subscriptions
    ADD COLUMN IF NOT EXISTS coworking_unavailable_reason TEXT
        CHECK (coworking_unavailable_reason IN ('blocked', 'deactivated')),
    ADD COLUMN IF NOT EXISTS coworking_delivery_updated_at TIMESTAMPTZ;

-- Only trust the latest real coworking run. A subsequent contact or successful
-- send is stronger evidence than the old rejection. Do not replay old history.
WITH latest AS (
    SELECT id, started_at, completed_at
    FROM broadcasts
    WHERE audience = 'coworking' AND NOT is_test
      AND status IN ('completed', 'completed_with_errors')
      AND completed_at >= CURRENT_TIMESTAMP - INTERVAL '30 days'
      AND started_at IS NOT NULL
    ORDER BY completed_at DESC, id DESC
    LIMIT 1
)
UPDATE subscriptions AS s
SET coworking_unavailable_reason = split_part(d.last_error, ':', 3),
    coworking_delivery_updated_at = b.completed_at
FROM latest AS b JOIN broadcast_deliveries AS d ON d.broadcast_id = b.id
WHERE s.id = d.user_id AND s.coworking
  AND s.coworking_delivery_updated_at IS NULL
  AND d.status = 'failed'
  AND d.last_error IN ('terminal:recipient_unavailable:blocked',
                       'terminal:recipient_unavailable:deactivated')
  AND NOT EXISTS (
      SELECT FROM broadcast_deliveries AS sent
      WHERE sent.user_id = d.user_id AND sent.sent_at >= b.started_at
  )
  AND NOT EXISTS (
      SELECT FROM analytics_events AS a
      WHERE a.user_id = d.user_id AND a.surface = 'bot'
        AND a.occurred_at >= b.started_at
  )
  AND NOT EXISTS (
      SELECT FROM mentorship_notification_outbox AS m
      WHERE m.recipient_chat_id = d.user_id AND m.sent_at >= b.started_at
  )
  AND NOT EXISTS (
      SELECT FROM ac_outbox AS ac
      WHERE ac.user_id = d.user_id AND ac.state = 'sent'
        AND ac.created_at >= b.started_at
  );
