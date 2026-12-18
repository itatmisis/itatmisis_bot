ALTER TABLE user_feedback ADD COLUMN recommendation_rating smallint CHECK (recommendation_rating BETWEEN 1 AND 10);
