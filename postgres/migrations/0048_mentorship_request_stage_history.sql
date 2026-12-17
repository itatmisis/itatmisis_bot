-- Record every transition, including returns to an earlier stage. Existing
-- requests are intentionally not backfilled: their past stage times are unknown.
CREATE TABLE IF NOT EXISTS mentorship_request_stage_history (
    id BIGSERIAL PRIMARY KEY,
    request_id BIGINT NOT NULL REFERENCES mentorship_requests(id) ON DELETE CASCADE,
    from_status TEXT,
    to_status TEXT NOT NULL,
    entered_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS mentorship_request_stage_history_request_idx
    ON mentorship_request_stage_history (request_id, entered_at, id);

CREATE OR REPLACE FUNCTION record_mentorship_request_stage() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'INSERT' THEN
        INSERT INTO mentorship_request_stage_history
            (request_id, from_status, to_status, entered_at)
        VALUES (NEW.id, NULL, NEW.status, NEW.created_at);
    ELSIF NEW.status IS DISTINCT FROM OLD.status THEN
        INSERT INTO mentorship_request_stage_history
            (request_id, from_status, to_status, entered_at)
        VALUES (NEW.id, OLD.status, NEW.status, CURRENT_TIMESTAMP);
    END IF;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS mentorship_request_stage_trigger ON mentorship_requests;
CREATE TRIGGER mentorship_request_stage_trigger
AFTER INSERT OR UPDATE OF status ON mentorship_requests
FOR EACH ROW EXECUTE FUNCTION record_mentorship_request_stage();
