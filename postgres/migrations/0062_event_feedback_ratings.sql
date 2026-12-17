SET LOCAL lock_timeout = '3s';

ALTER TABLE user_feedback
    ADD COLUMN IF NOT EXISTS overall_rating SMALLINT,
    ADD COLUMN IF NOT EXISTS organization_rating SMALLINT,
    ADD COLUMN IF NOT EXISTS usefulness_rating SMALLINT,
    DROP CONSTRAINT IF EXISTS user_feedback_message_check,
    DROP CONSTRAINT IF EXISTS user_feedback_ratings_check,
    ADD CONSTRAINT user_feedback_ratings_check CHECK (
        num_nonnulls(overall_rating, organization_rating, usefulness_rating) = 0
        OR (
            num_nonnulls(overall_rating, organization_rating, usefulness_rating) = 3
            AND source = 'mini_app_event'
            AND feedback_type = 'feedback'
            AND overall_rating BETWEEN 1 AND 5
            AND organization_rating BETWEEN 1 AND 5
            AND usefulness_rating BETWEEN 1 AND 5
        )
    ),
    ADD CONSTRAINT user_feedback_message_check CHECK (
        char_length(btrim(message)) BETWEEN 3 AND 4000
        OR (message = '' AND overall_rating IS NOT NULL)
    );
