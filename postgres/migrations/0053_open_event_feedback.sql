-- Explicit opt-in for collecting retrospective feedback without check-in data.
ALTER TABLE events
    ADD COLUMN IF NOT EXISTS feedback_open BOOLEAN NOT NULL DEFAULT FALSE;

COMMENT ON COLUMN events.feedback_open IS
    'Allow authenticated users to leave feedback after an event date has ended; default attendance checks remain for other events.';
