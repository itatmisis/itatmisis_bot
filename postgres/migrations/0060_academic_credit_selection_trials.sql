-- Private selection rehearsals are separate from academic records, reviews and exports.
CREATE TABLE IF NOT EXISTS ac_selection_trials (
    user_id BIGINT PRIMARY KEY REFERENCES telegram_users(id),
    campaign_id INTEGER NOT NULL REFERENCES ac_campaigns(id),
    generation INTEGER NOT NULL DEFAULT 1,
    choices JSONB NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(choices)='array'),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
