ALTER TABLE profiles
    ADD COLUMN IF NOT EXISTS is_alumni BOOLEAN NOT NULL DEFAULT FALSE;

ALTER TABLE events
    ADD COLUMN IF NOT EXISTS alumni_relevant BOOLEAN NOT NULL DEFAULT FALSE;

ALTER TABLE broadcasts
    ADD COLUMN IF NOT EXISTS alumni_relevant BOOLEAN NOT NULL DEFAULT FALSE;

COMMENT ON COLUMN profiles.is_alumni IS
    'The member identifies as an alumnus and should be excluded from student-only mass notifications.';

COMMENT ON COLUMN events.alumni_relevant IS
    'The event is explicitly suitable for alumni as well as current students.';

COMMENT ON COLUMN broadcasts.alumni_relevant IS
    'Alumni are included in this broad broadcast audience.';
