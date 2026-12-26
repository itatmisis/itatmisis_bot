-- Credentials supplement existing staff access; no user or role is created.
CREATE TABLE IF NOT EXISTS ac_password_accounts (
    user_id BIGINT PRIMARY KEY REFERENCES telegram_users(id),
    login TEXT NOT NULL UNIQUE CHECK (login ~ '^[a-z0-9_][a-z0-9_.-]{2,63}$'),
    password_hash TEXT,
    setup_hash TEXT UNIQUE,
    setup_expires_at TIMESTAMPTZ,
    created_by BIGINT NOT NULL REFERENCES telegram_users(id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK ((setup_hash IS NULL) = (setup_expires_at IS NULL))
);

CREATE TABLE IF NOT EXISTS ac_password_sessions (
    token_hash TEXT PRIMARY KEY REFERENCES web_sessions(token_hash) ON DELETE CASCADE,
    user_id BIGINT NOT NULL REFERENCES ac_password_accounts(user_id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ac_password_sessions_user_idx ON ac_password_sessions(user_id);
