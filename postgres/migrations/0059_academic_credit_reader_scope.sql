-- Additional read-only visibility is opt-in. Existing staff scopes and roles stay unchanged.
ALTER TABLE ac_access ADD COLUMN IF NOT EXISTS all_submissions BOOLEAN NOT NULL DEFAULT FALSE;
