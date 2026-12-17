ALTER TABLE subscriptions
    ADD COLUMN IF NOT EXISTS acm_club BOOLEAN DEFAULT FALSE;

ALTER TABLE admin_invite_codes
    ADD COLUMN IF NOT EXISTS expires_at TIMESTAMP WITH TIME ZONE;

UPDATE admin_invite_codes
SET expires_at = created_at + INTERVAL '30 minutes'
WHERE expires_at IS NULL;

ALTER TABLE admin_invite_codes
    ALTER COLUMN expires_at
        SET DEFAULT (CURRENT_TIMESTAMP + INTERVAL '30 minutes'),
    ALTER COLUMN expires_at SET NOT NULL;

CREATE TABLE IF NOT EXISTS scheduled_jobs (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    run_at TIMESTAMP WITH TIME ZONE NOT NULL,
    payload JSONB NOT NULL DEFAULT '{}'::jsonb,
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'running', 'failed')),
    attempts INTEGER NOT NULL DEFAULT 0,
    locked_at TIMESTAMP WITH TIME ZONE,
    last_error TEXT,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS scheduled_jobs_due_idx
    ON scheduled_jobs (run_at)
    WHERE status = 'pending';
