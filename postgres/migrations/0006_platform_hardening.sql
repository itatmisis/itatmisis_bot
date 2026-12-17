-- Preserve product-history events that would otherwise disappear when a user
-- removes an occurrence from their plans.
CREATE TABLE IF NOT EXISTS event_plan_actions (
    id BIGSERIAL PRIMARY KEY,
    occurrence_id BIGINT NOT NULL REFERENCES event_occurrences(id) ON DELETE CASCADE,
    user_id BIGINT NOT NULL REFERENCES telegram_users(id) ON DELETE CASCADE,
    action TEXT NOT NULL CHECK (action IN ('planned', 'unplanned')),
    source TEXT NOT NULL DEFAULT 'mini_app'
        CHECK (source IN ('mini_app', 'bot', 'admin', 'migration')),
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS event_plan_actions_user_idx
    ON event_plan_actions (user_id, created_at DESC);

CREATE INDEX IF NOT EXISTS event_plan_actions_occurrence_idx
    ON event_plan_actions (occurrence_id, created_at DESC);

-- Enforce well-formed role scopes in the database as well as in the API.
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conname = 'community_role_assignment_scope_ck'
          AND conrelid = 'community_role_assignments'::regclass
    ) THEN
        ALTER TABLE community_role_assignments
            ADD CONSTRAINT community_role_assignment_scope_ck CHECK (
                (scope_type = 'platform' AND scope_id IS NULL)
                OR (scope_type <> 'platform' AND scope_id IS NOT NULL)
            );
    END IF;
END
$$;
