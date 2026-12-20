-- Explicit profile visibility decisions, public member directory and club pages.
-- Existing visibility values are preserved, but a profile only appears in the
-- directory after the user explicitly confirms the choice in the bot or Mini App.

ALTER TABLE profiles
    ADD COLUMN IF NOT EXISTS public_profile_decided_at TIMESTAMP WITH TIME ZONE,
    ADD COLUMN IF NOT EXISTS public_profile_decision_source TEXT;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conname = 'profiles_public_profile_decision_source_ck'
          AND conrelid = 'profiles'::regclass
    ) THEN
        ALTER TABLE profiles
            ADD CONSTRAINT profiles_public_profile_decision_source_ck
            CHECK (
                public_profile_decision_source IS NULL
                OR public_profile_decision_source IN (
                    'mini_app_onboarding', 'mini_app_settings', 'bot_onboarding'
                )
            );
    END IF;
END
$$;

CREATE INDEX IF NOT EXISTS profiles_public_directory_idx
    ON profiles (educational_group, user_id)
    WHERE public_profile = TRUE
      AND public_profile_decided_at IS NOT NULL;

CREATE TABLE IF NOT EXISTS club_page_members (
    id BIGSERIAL PRIMARY KEY,
    club_id BIGINT NOT NULL REFERENCES clubs(id) ON DELETE CASCADE,
    user_id BIGINT NOT NULL REFERENCES telegram_users(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    sort_order INTEGER NOT NULL DEFAULT 100,
    created_by BIGINT REFERENCES telegram_users(id) ON DELETE SET NULL,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (club_id, user_id),
    CHECK (length(trim(title)) BETWEEN 2 AND 100),
    CHECK (sort_order BETWEEN 0 AND 10000)
);

CREATE INDEX IF NOT EXISTS club_page_members_user_idx
    ON club_page_members (user_id, sort_order, id);
CREATE INDEX IF NOT EXISTS club_page_members_club_idx
    ON club_page_members (club_id, sort_order, id);
