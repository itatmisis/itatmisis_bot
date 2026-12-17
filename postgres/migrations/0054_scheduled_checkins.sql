ALTER TABLE attendance_sessions
    DROP CONSTRAINT attendance_sessions_status_check,
    ADD CONSTRAINT attendance_sessions_status_check CHECK (status IN ('open','closed','scheduled')),
    ADD COLUMN schedule_key uuid UNIQUE,
    ADD COLUMN schedule_label text,
    ADD COLUMN schedule_anchor text,
    ADD COLUMN offset_minutes integer,
    ADD COLUMN duration_minutes integer,
    ADD CONSTRAINT attendance_schedule_valid CHECK (
        (schedule_key IS NULL AND status <> 'scheduled' AND schedule_anchor IS NULL AND schedule_label IS NULL
         AND offset_minutes IS NULL AND duration_minutes IS NULL) OR
        (schedule_key IS NOT NULL AND status <> 'open' AND schedule_anchor IS NOT NULL AND schedule_anchor IN ('start','end')
         AND schedule_label IS NOT NULL AND length(trim(schedule_label)) BETWEEN 1 AND 80
         AND offset_minutes IS NOT NULL AND offset_minutes BETWEEN -1440 AND 1440
         AND duration_minutes IS NOT NULL AND duration_minutes BETWEEN 1 AND 1440)
    );

CREATE INDEX attendance_sessions_schedule_idx ON attendance_sessions (occurrence_id)
    WHERE schedule_key IS NOT NULL;

CREATE TABLE attendance_session_marks (
    session_id bigint NOT NULL REFERENCES attendance_sessions(id) ON DELETE CASCADE,
    attendance_id bigint NOT NULL REFERENCES attendance_records(id) ON DELETE CASCADE,
    checked_in_at timestamptz NOT NULL,
    PRIMARY KEY (session_id, attendance_id)
);
CREATE INDEX attendance_session_marks_record_idx ON attendance_session_marks (attendance_id);

CREATE FUNCTION set_checkin_schedule_times() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    SELECT (CASE NEW.schedule_anchor WHEN 'start' THEN starts_at ELSE ends_at END)
               + make_interval(mins => NEW.offset_minutes)
      INTO NEW.opened_at FROM event_occurrences WHERE id = NEW.occurrence_id;
    NEW.closes_at := NEW.opened_at + make_interval(mins => NEW.duration_minutes);
    RETURN NEW;
END $$;
CREATE TRIGGER set_checkin_schedule_times BEFORE INSERT OR UPDATE OF
    schedule_anchor, offset_minutes, duration_minutes ON attendance_sessions
    FOR EACH ROW WHEN (NEW.schedule_key IS NOT NULL) EXECUTE FUNCTION set_checkin_schedule_times();

CREATE TABLE attendance_series_checkin_defaults (
    series_id bigint PRIMARY KEY REFERENCES event_series(id) ON DELETE CASCADE,
    effective_from timestamptz NOT NULL
);

CREATE FUNCTION create_lesson_checkins(lesson event_occurrences) RETURNS void LANGUAGE sql AS $$
    INSERT INTO attendance_sessions
        (occurrence_id, status, schedule_key, schedule_label, schedule_anchor, offset_minutes, duration_minutes, challenge_nonce)
    SELECT lesson.id, 'scheduled', gen_random_uuid(), slot.label, slot.anchor, slot.offset_mins, 10, gen_random_uuid()::text
    FROM events e JOIN attendance_series_checkin_defaults d ON d.series_id = e.series_id
    CROSS JOIN (VALUES ('Начало занятия', 'start', 0), ('Конец занятия', 'end', -10))
        AS slot(label, anchor, offset_mins)
    WHERE e.id = lesson.event_id AND lesson.starts_at >= d.effective_from
      AND lesson.status <> 'cancelled' AND e.status <> 'cancelled'
      AND NOT EXISTS (SELECT 1 FROM attendance_sessions s
                      WHERE s.occurrence_id = lesson.id AND s.schedule_key IS NOT NULL)
$$;

CREATE FUNCTION sync_lesson_checkins() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'UPDATE' AND (NEW.starts_at, NEW.ends_at) IS DISTINCT FROM (OLD.starts_at, OLD.ends_at) THEN
        UPDATE attendance_sessions SET offset_minutes = offset_minutes, challenge_version = challenge_version + 1
        WHERE occurrence_id = NEW.id AND status = 'scheduled';
    END IF;
    PERFORM create_lesson_checkins(NEW);
    RETURN NULL;
END $$;
CREATE TRIGGER sync_lesson_checkins AFTER INSERT OR UPDATE OF starts_at, ends_at, status ON event_occurrences
    FOR EACH ROW EXECUTE FUNCTION sync_lesson_checkins();

CREATE FUNCTION seed_checkins_on_series_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF EXISTS (SELECT 1 FROM attendance_series_checkin_defaults WHERE series_id = NEW.series_id) THEN
        PERFORM create_lesson_checkins(o) FROM event_occurrences o WHERE o.event_id = NEW.id;
    END IF;
    RETURN NULL;
END $$;
CREATE TRIGGER seed_checkins_on_series_change AFTER UPDATE OF series_id ON events
    FOR EACH ROW WHEN (NEW.series_id IS DISTINCT FROM OLD.series_id)
    EXECUTE FUNCTION seed_checkins_on_series_change();

INSERT INTO attendance_series_checkin_defaults(series_id, effective_from)
SELECT id, TIMESTAMPTZ '2026-12-01 00:00:00 Europe/Moscow' FROM event_series
WHERE slug = 'sekciya-acm-misis' AND series_type = 'course'
  AND community_id = (SELECT id FROM communities WHERE slug = 'itam');
SELECT create_lesson_checkins(o) FROM event_occurrences o
JOIN events e ON e.id = o.event_id
JOIN attendance_series_checkin_defaults d ON d.series_id = e.series_id
WHERE o.starts_at >= d.effective_from;
