CREATE TABLE IF NOT EXISTS achievement_levels (
    id BIGSERIAL PRIMARY KEY,
    achievement_id BIGINT NOT NULL
        REFERENCES achievement_definitions(id) ON DELETE CASCADE,
    level INTEGER NOT NULL CHECK (level > 0 AND level <= 100),
    label TEXT NOT NULL DEFAULT '',
    image_url TEXT,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (achievement_id, level)
);

INSERT INTO achievement_levels (achievement_id, level, label, image_url)
SELECT id, 1, 'Первый уровень', image_url
FROM achievement_definitions
ON CONFLICT (achievement_id, level) DO NOTHING;

ALTER TABLE achievement_awards
    ADD COLUMN IF NOT EXISTS current_level INTEGER NOT NULL DEFAULT 1;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conname = 'achievement_awards_current_level_ck'
          AND conrelid = 'achievement_awards'::regclass
    ) THEN
        ALTER TABLE achievement_awards
            ADD CONSTRAINT achievement_awards_current_level_ck
            CHECK (current_level > 0 AND current_level <= 100);
    END IF;
END $$;

CREATE TABLE IF NOT EXISTS achievement_award_history (
    id BIGSERIAL PRIMARY KEY,
    award_id BIGINT NOT NULL
        REFERENCES achievement_awards(id) ON DELETE CASCADE,
    action TEXT NOT NULL
        CHECK (action IN ('granted', 'promoted', 'revoked')),
    level INTEGER NOT NULL CHECK (level > 0 AND level <= 100),
    reason TEXT NOT NULL DEFAULT '',
    actor_id BIGINT REFERENCES telegram_users(id) ON DELETE SET NULL,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS achievement_award_history_award_time_idx
    ON achievement_award_history (award_id, created_at DESC, id DESC);

INSERT INTO achievement_award_history (
    award_id, action, level, reason, actor_id, created_at
)
SELECT award.id, 'granted', award.current_level, award.reason,
       award.awarded_by, award.awarded_at
FROM achievement_awards AS award
WHERE NOT EXISTS (
    SELECT 1
    FROM achievement_award_history AS history
    WHERE history.award_id = award.id
);
