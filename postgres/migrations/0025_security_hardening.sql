ALTER TABLE personal_data_consents
    ADD COLUMN IF NOT EXISTS document_sha256 TEXT;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conname = 'personal_data_consents_document_sha256_check'
    ) THEN
        ALTER TABLE personal_data_consents
            ADD CONSTRAINT personal_data_consents_document_sha256_check
            CHECK (
                document_sha256 IS NULL
                OR document_sha256 ~ '^[0-9a-f]{64}$'
            );
    END IF;
END
$$;

CREATE TABLE IF NOT EXISTS cms_login_challenges (
    id BIGSERIAL PRIMARY KEY,
    token_hash CHAR(64) NOT NULL UNIQUE,
    approved_by BIGINT REFERENCES telegram_users(id) ON DELETE RESTRICT,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    expires_at TIMESTAMP WITH TIME ZONE NOT NULL,
    approved_at TIMESTAMP WITH TIME ZONE,
    consumed_at TIMESTAMP WITH TIME ZONE,
    CHECK (expires_at > created_at),
    CHECK (approved_at IS NULL OR approved_by IS NOT NULL),
    CHECK (consumed_at IS NULL OR approved_at IS NOT NULL)
);

CREATE INDEX IF NOT EXISTS cms_login_challenges_expiry_idx
    ON cms_login_challenges (expires_at)
    WHERE consumed_at IS NULL;

ALTER TABLE broadcast_deliveries
    DROP CONSTRAINT IF EXISTS broadcast_deliveries_status_check;

ALTER TABLE broadcast_deliveries
    ADD CONSTRAINT broadcast_deliveries_status_check
    CHECK (status IN ('pending', 'sending', 'sent', 'failed', 'skipped'));
