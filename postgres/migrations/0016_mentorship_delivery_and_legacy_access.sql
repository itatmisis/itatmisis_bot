-- Bind public mentor profiles to existing Telegram users without exposing the
-- binding through public endpoints. Requests are delivered through a durable
-- outbox owned by the bot process.

ALTER TABLE mentors
    ADD COLUMN IF NOT EXISTS telegram_user_id BIGINT
        REFERENCES telegram_users(id) ON DELETE SET NULL;

CREATE UNIQUE INDEX IF NOT EXISTS mentors_telegram_user_unique_idx
    ON mentors (telegram_user_id)
    WHERE telegram_user_id IS NOT NULL;

ALTER TABLE community_role_assignments
    DROP CONSTRAINT IF EXISTS community_role_assignments_role_check;

ALTER TABLE community_role_assignments
    ADD CONSTRAINT community_role_assignments_role_check CHECK (role IN (
        'owner', 'platform_admin', 'community_manager', 'content_editor',
        'event_organizer', 'course_editor', 'analyst', 'coworking_manager',
        'mentorship_manager'
    ));

CREATE TABLE IF NOT EXISTS mentorship_program_settings (
    community_id BIGINT PRIMARY KEY
        REFERENCES communities(id) ON DELETE CASCADE,
    notification_chat_id BIGINT,
    notification_thread_id BIGINT CHECK (
        notification_thread_id IS NULL OR notification_thread_id > 0
    ),
    updated_by BIGINT REFERENCES telegram_users(id) ON DELETE SET NULL,
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CHECK (
        notification_chat_id IS NOT NULL
        OR notification_thread_id IS NULL
    )
);

CREATE TABLE IF NOT EXISTS mentorship_notification_outbox (
    id BIGSERIAL PRIMARY KEY,
    request_id BIGINT NOT NULL
        REFERENCES mentorship_requests(id) ON DELETE CASCADE,
    recipient_kind TEXT NOT NULL
        CHECK (recipient_kind IN ('mentor', 'manager', 'group')),
    recipient_chat_id BIGINT NOT NULL,
    message_thread_id BIGINT,
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'processing', 'sent', 'failed', 'cancelled')),
    attempts INTEGER NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    available_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    locked_at TIMESTAMP WITH TIME ZONE,
    sent_at TIMESTAMP WITH TIME ZONE,
    last_error TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS mentorship_notification_outbox_pending_idx
    ON mentorship_notification_outbox (status, available_at, id);

CREATE UNIQUE INDEX IF NOT EXISTS mentorship_notification_outbox_recipient_idx
    ON mentorship_notification_outbox (
        request_id, recipient_kind, recipient_chat_id,
        COALESCE(message_thread_id, 0)
    );
