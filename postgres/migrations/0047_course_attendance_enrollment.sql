-- A confirmed check-in to a published course lesson also enrolls the attendee
-- in that course. Keep the insert in the same transaction as attendance, so a
-- failed enrollment cannot leave the two states inconsistent.
CREATE OR REPLACE FUNCTION enroll_course_attendee_on_checkin()
RETURNS trigger
LANGUAGE plpgsql
AS $$
DECLARE
    course_id BIGINT;
BEGIN
    IF NEW.status <> 'confirmed' THEN
        RETURN NEW;
    END IF;

    SELECT series.id INTO course_id
    FROM event_occurrences AS occurrence
    JOIN events AS event ON event.id = occurrence.event_id
    JOIN event_series AS series ON series.id = event.series_id
    WHERE occurrence.id = NEW.occurrence_id
      AND series.series_type = 'course'
      AND series.status = 'published';

    IF course_id IS NOT NULL THEN
        INSERT INTO content_subscriptions (user_id, target_type, target_id)
        VALUES (NEW.user_id, 'series', course_id)
        ON CONFLICT (user_id, target_type, target_id) DO NOTHING;
    END IF;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS attendance_course_enrollment ON attendance_records;
CREATE TRIGGER attendance_course_enrollment
AFTER INSERT ON attendance_records
FOR EACH ROW
EXECUTE FUNCTION enroll_course_attendee_on_checkin();
