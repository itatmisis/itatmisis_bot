-- Advisory checks belong to a submitted version. They never cast commission votes.
CREATE TABLE IF NOT EXISTS ac_ai_recommendations (
    record_id UUID NOT NULL,
    version INTEGER NOT NULL,
    verdict TEXT NOT NULL CHECK (verdict IN ('match','check','issue')),
    conclusion TEXT NOT NULL CHECK (length(conclusion) BETWEEN 1 AND 4000),
    details JSONB NOT NULL CHECK (jsonb_typeof(details)='object'),
    input_sha256 TEXT NOT NULL CHECK (input_sha256 ~ '^[0-9a-f]{64}$'),
    generated_by TEXT NOT NULL,
    created_by BIGINT NOT NULL REFERENCES telegram_users(id),
    checked_at TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (record_id,version),
    FOREIGN KEY (record_id,version) REFERENCES ac_versions(record_id,version)
);
