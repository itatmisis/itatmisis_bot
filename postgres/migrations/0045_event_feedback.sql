ALTER TABLE user_feedback
    ADD COLUMN IF NOT EXISTS event_id BIGINT
        REFERENCES events(id) ON DELETE SET NULL;

ALTER TABLE user_feedback
    DROP CONSTRAINT IF EXISTS user_feedback_source_check;

ALTER TABLE user_feedback
    ADD CONSTRAINT user_feedback_source_check
    CHECK (source IN ('mini_app_profile', 'mini_app_event'));

CREATE INDEX IF NOT EXISTS user_feedback_event_created_idx
    ON user_feedback (event_id, created_at DESC)
    WHERE event_id IS NOT NULL;
