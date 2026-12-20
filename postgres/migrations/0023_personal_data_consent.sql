CREATE TABLE IF NOT EXISTS personal_data_consents (
    id BIGSERIAL PRIMARY KEY,
    user_id BIGINT NOT NULL REFERENCES telegram_users(id) ON DELETE RESTRICT,
    consent_version TEXT NOT NULL,
    consent_text TEXT NOT NULL,
    document_url TEXT NOT NULL,
    source TEXT NOT NULL CHECK (
        source IN ('bot_onboarding', 'mini_app_onboarding')
    ),
    telegram_update_id BIGINT,
    accepted_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    revoked_at TIMESTAMP WITH TIME ZONE
);

CREATE UNIQUE INDEX IF NOT EXISTS personal_data_consents_active_version_uidx
    ON personal_data_consents (user_id, consent_version)
    WHERE revoked_at IS NULL;

CREATE INDEX IF NOT EXISTS personal_data_consents_user_time_idx
    ON personal_data_consents (user_id, accepted_at DESC);

CREATE UNIQUE INDEX IF NOT EXISTS personal_data_consents_bot_update_uidx
    ON personal_data_consents (telegram_update_id)
    WHERE telegram_update_id IS NOT NULL;
