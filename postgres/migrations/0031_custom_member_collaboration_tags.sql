-- Keep matching prompts optional while allowing each participant to add their
-- own short public labels. Preset keys remain stable for faceted filtering.
CREATE OR REPLACE FUNCTION collaboration_tags_are_valid(
    tags TEXT[],
    allowed_keys TEXT[]
)
RETURNS BOOLEAN
LANGUAGE SQL
IMMUTABLE
STRICT
PARALLEL SAFE
AS $$
    SELECT cardinality(tags) <= 4
       AND cardinality(tags) = cardinality(
            ARRAY(SELECT DISTINCT tag FROM unnest(tags) AS tag)
       )
       AND COALESCE((
            SELECT bool_and(
                tag = ANY(allowed_keys)
                OR (
                    tag LIKE 'custom:%'
                    AND substring(tag FROM 8) = btrim(substring(tag FROM 8))
                    AND char_length(substring(tag FROM 8)) BETWEEN 1 AND 64
                    AND substring(tag FROM 8) !~ '[[:cntrl:]]'
                    AND cardinality(regexp_split_to_array(
                        substring(tag FROM 8), '[[:space:]]+'
                    )) BETWEEN 1 AND 4
                )
            )
            FROM unnest(tags) AS tag
       ), TRUE);
$$;

ALTER TABLE profiles
    DROP CONSTRAINT IF EXISTS profiles_looking_for_ck,
    DROP CONSTRAINT IF EXISTS profiles_can_help_with_ck;

ALTER TABLE profiles
    ADD CONSTRAINT profiles_looking_for_ck_v2 CHECK (
        collaboration_tags_are_valid(
            looking_for,
            ARRAY[
                'designer', 'motion_designer', 'developer',
                'event_organizer', 'hackathon_team', 'project_partner',
                'study_buddy', 'mentor'
            ]::TEXT[]
        )
    ),
    ADD CONSTRAINT profiles_can_help_with_ck_v2 CHECK (
        collaboration_tags_are_valid(
            can_help_with,
            ARRAY[
                'ui_ux_design', 'motion_design', 'development', 'data_ml',
                'event_organizing', 'hackathons', 'public_speaking', 'career'
            ]::TEXT[]
        )
    );
