-- Add a narrowly scoped coworking role and a durable idempotency guard for
-- status changes initiated from the Mini App.

ALTER TABLE community_role_assignments
    DROP CONSTRAINT IF EXISTS community_role_assignments_role_check;

ALTER TABLE community_role_assignments
    ADD CONSTRAINT community_role_assignments_role_check CHECK (role IN (
        'owner', 'platform_admin', 'community_manager', 'content_editor',
        'event_organizer', 'course_editor', 'analyst', 'coworking_manager'
    ));

CREATE TABLE IF NOT EXISTS coworking_admin_operations (
    idempotency_key TEXT PRIMARY KEY
        CHECK (char_length(idempotency_key) BETWEEN 8 AND 128),
    actor_id BIGINT NOT NULL REFERENCES telegram_users(id) ON DELETE RESTRICT,
    action TEXT NOT NULL CHECK (action IN ('open', 'close', 'gain_control')),
    request_fingerprint TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'completed', 'failed')),
    last_error TEXT,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    completed_at TIMESTAMP WITH TIME ZONE
);

CREATE INDEX IF NOT EXISTS coworking_admin_operations_actor_idx
    ON coworking_admin_operations (actor_id, created_at DESC);
