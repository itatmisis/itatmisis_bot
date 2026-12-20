ALTER TABLE events
    ADD COLUMN IF NOT EXISTS hidden_from_public BOOLEAN NOT NULL DEFAULT FALSE;

CREATE INDEX IF NOT EXISTS events_public_visibility_idx
    ON events (community_id, status, hidden_from_public);
