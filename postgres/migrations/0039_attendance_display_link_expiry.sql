ALTER TABLE attendance_display_links
    ADD COLUMN IF NOT EXISTS expires_at TIMESTAMP WITH TIME ZONE;

-- Previously issued links had no expiry. Give operators a short transition
-- window instead of retaining permanent public display credentials.
UPDATE attendance_display_links
SET expires_at = CURRENT_TIMESTAMP + INTERVAL '24 hours'
WHERE expires_at IS NULL;

ALTER TABLE attendance_display_links
    ALTER COLUMN expires_at SET NOT NULL;

ALTER TABLE attendance_display_links
    DROP CONSTRAINT IF EXISTS attendance_display_links_expiry_check;

ALTER TABLE attendance_display_links
    ADD CONSTRAINT attendance_display_links_expiry_check
    CHECK (expires_at > created_at);

DROP INDEX IF EXISTS attendance_display_links_active_idx;
CREATE INDEX attendance_display_links_active_idx
    ON attendance_display_links (occurrence_id, expires_at)
    WHERE revoked_at IS NULL;
