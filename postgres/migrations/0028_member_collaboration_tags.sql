-- Opt-in matching signals for the public member directory. Values are stable
-- keys; the API owns their human-readable labels.
ALTER TABLE profiles
    ADD COLUMN IF NOT EXISTS looking_for TEXT[] NOT NULL DEFAULT '{}',
    ADD COLUMN IF NOT EXISTS can_help_with TEXT[] NOT NULL DEFAULT '{}';

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'profiles_looking_for_ck'
    ) THEN
        ALTER TABLE profiles
            ADD CONSTRAINT profiles_looking_for_ck CHECK (
                cardinality(looking_for) <= 4
                AND looking_for <@ ARRAY[
                    'designer', 'motion_designer', 'developer',
                    'event_organizer', 'hackathon_team', 'project_partner',
                    'study_buddy', 'mentor'
                ]::TEXT[]
            );
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'profiles_can_help_with_ck'
    ) THEN
        ALTER TABLE profiles
            ADD CONSTRAINT profiles_can_help_with_ck CHECK (
                cardinality(can_help_with) <= 4
                AND can_help_with <@ ARRAY[
                    'ui_ux_design', 'motion_design', 'development', 'data_ml',
                    'event_organizing', 'hackathons', 'public_speaking', 'career'
                ]::TEXT[]
            );
    END IF;
END
$$;

CREATE INDEX IF NOT EXISTS profiles_looking_for_gin_idx
    ON profiles USING GIN (looking_for);
CREATE INDEX IF NOT EXISTS profiles_can_help_with_gin_idx
    ON profiles USING GIN (can_help_with);
