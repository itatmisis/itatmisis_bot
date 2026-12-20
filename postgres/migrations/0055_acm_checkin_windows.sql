ALTER TABLE attendance_series_checkin_defaults
    ADD COLUMN window_padding_minutes integer NOT NULL DEFAULT 0
    CHECK (window_padding_minutes BETWEEN 0 AND 715);

UPDATE attendance_series_checkin_defaults d
SET window_padding_minutes = 15
FROM event_series s JOIN communities c ON c.id = s.community_id
WHERE s.id = d.series_id AND c.slug = 'itam'
  AND s.slug = 'sekciya-acm-misis' AND s.series_type = 'course';

CREATE OR REPLACE FUNCTION create_lesson_checkins(lesson event_occurrences) RETURNS void LANGUAGE sql AS $$
    INSERT INTO attendance_sessions
        (occurrence_id, status, schedule_key, schedule_label, schedule_anchor,
         offset_minutes, duration_minutes, challenge_nonce)
    SELECT lesson.id, 'scheduled', gen_random_uuid(), slot.label, slot.anchor,
           slot.offset_mins - d.window_padding_minutes, 10 + 2 * d.window_padding_minutes,
           gen_random_uuid()::text
    FROM events e JOIN attendance_series_checkin_defaults d ON d.series_id = e.series_id
    CROSS JOIN (VALUES ('Начало занятия', 'start', 0), ('Конец занятия', 'end', -10))
        AS slot(label, anchor, offset_mins)
    WHERE e.id = lesson.event_id AND lesson.starts_at >= d.effective_from
      AND lesson.status <> 'cancelled' AND e.status <> 'cancelled'
      AND NOT EXISTS (SELECT 1 FROM attendance_sessions s
                      WHERE s.occurrence_id = lesson.id AND s.schedule_key IS NOT NULL)
$$;

-- Apply the new default to the original ACM windows, retaining each screen's URL.
UPDATE attendance_sessions s
SET offset_minutes = s.offset_minutes - d.window_padding_minutes,
    duration_minutes = s.duration_minutes + 2 * d.window_padding_minutes,
    challenge_version = s.challenge_version + 1
FROM event_occurrences o
JOIN events e ON e.id = o.event_id
JOIN attendance_series_checkin_defaults d ON d.series_id = e.series_id
WHERE s.occurrence_id = o.id AND d.window_padding_minutes = 15
  AND o.starts_at >= d.effective_from AND o.status <> 'cancelled' AND e.status <> 'cancelled'
  AND s.status = 'scheduled' AND s.duration_minutes = 10
  AND (s.schedule_label, s.schedule_anchor, s.offset_minutes) IN
      (('Начало занятия', 'start', 0), ('Конец занятия', 'end', -10));
