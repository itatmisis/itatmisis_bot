-- A prepared named screen is "ready". Only an explicit start makes it accept scans.
ALTER TABLE attendance_sessions
    DROP CONSTRAINT attendance_sessions_status_check,
    ADD CONSTRAINT attendance_sessions_status_check CHECK (
        status IN ('open', 'closed', 'scheduled') OR (status = 'ready' AND schedule_key IS NOT NULL)
    );

UPDATE attendance_sessions
SET status = 'ready', challenge_version = challenge_version + 1
WHERE status = 'scheduled';

DROP TRIGGER set_checkin_schedule_times ON attendance_sessions;
DROP FUNCTION set_checkin_schedule_times();

CREATE FUNCTION prepare_named_checkin() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    NEW.status := 'ready';
    NEW.opened_at := CURRENT_TIMESTAMP;
    NEW.closes_at := NEW.opened_at + make_interval(mins => NEW.duration_minutes);
    RETURN NEW;
END $$;
CREATE TRIGGER prepare_named_checkin BEFORE INSERT ON attendance_sessions
    FOR EACH ROW WHEN (NEW.schedule_key IS NOT NULL)
    EXECUTE FUNCTION prepare_named_checkin();

-- Moving a lesson must never start, stop or extend a running check-in.
CREATE OR REPLACE FUNCTION sync_lesson_checkins() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    PERFORM create_lesson_checkins(NEW);
    RETURN NULL;
END $$;
