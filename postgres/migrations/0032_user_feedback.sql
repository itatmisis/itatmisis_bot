CREATE TABLE IF NOT EXISTS user_feedback (
    id BIGSERIAL PRIMARY KEY,
    community_id BIGINT NOT NULL DEFAULT 1
        REFERENCES communities(id) ON DELETE RESTRICT,
    user_id BIGINT NOT NULL REFERENCES telegram_users(id) ON DELETE CASCADE,
    feedback_type TEXT NOT NULL
        CHECK (feedback_type IN ('feedback', 'bug_report')),
    message TEXT NOT NULL
        CHECK (char_length(btrim(message)) BETWEEN 3 AND 4000),
    source TEXT NOT NULL DEFAULT 'mini_app_profile'
        CHECK (source IN ('mini_app_profile')),
    status TEXT NOT NULL DEFAULT 'new'
        CHECK (status IN ('new', 'in_progress', 'resolved', 'closed')),
    handled_by BIGINT REFERENCES telegram_users(id) ON DELETE SET NULL,
    resolution_note TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    resolved_at TIMESTAMP WITH TIME ZONE
);

CREATE INDEX IF NOT EXISTS user_feedback_status_created_idx
    ON user_feedback (status, created_at DESC);

CREATE INDEX IF NOT EXISTS user_feedback_user_created_idx
    ON user_feedback (user_id, created_at DESC);
