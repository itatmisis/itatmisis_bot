ALTER TABLE analytics_events
    ADD COLUMN IF NOT EXISTS surface TEXT NOT NULL DEFAULT 'mini_app'
        CHECK (surface IN ('mini_app', 'bot')),
    ADD COLUMN IF NOT EXISTS action TEXT,
    ADD COLUMN IF NOT EXISTS telegram_update_id BIGINT;

CREATE INDEX IF NOT EXISTS analytics_events_surface_time_idx
    ON analytics_events (surface, occurred_at DESC);

CREATE INDEX IF NOT EXISTS analytics_events_action_time_idx
    ON analytics_events (surface, event_name, action, occurred_at DESC);

CREATE INDEX IF NOT EXISTS analytics_events_user_time_idx
    ON analytics_events (user_id, occurred_at DESC);

CREATE UNIQUE INDEX IF NOT EXISTS analytics_events_bot_update_uidx
    ON analytics_events (telegram_update_id)
    WHERE surface = 'bot' AND telegram_update_id IS NOT NULL;
