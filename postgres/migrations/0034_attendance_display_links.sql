CREATE TABLE IF NOT EXISTS attendance_display_links (
    id BIGSERIAL PRIMARY KEY,
    occurrence_id BIGINT NOT NULL UNIQUE
        REFERENCES event_occurrences(id) ON DELETE CASCADE,
    token_nonce TEXT NOT NULL UNIQUE,
    created_by BIGINT REFERENCES telegram_users(id) ON DELETE SET NULL,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    revoked_by BIGINT REFERENCES telegram_users(id) ON DELETE SET NULL,
    revoked_at TIMESTAMP WITH TIME ZONE,
    CHECK (length(token_nonce) BETWEEN 20 AND 128)
);

CREATE INDEX IF NOT EXISTS attendance_display_links_active_idx
    ON attendance_display_links (occurrence_id)
    WHERE revoked_at IS NULL;
