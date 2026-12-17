-- Course-scoped administrators can prepare schedules and communicate with
-- course members without receiving community-wide access.

ALTER TABLE community_role_assignments
    DROP CONSTRAINT IF EXISTS community_role_assignments_role_check;

ALTER TABLE community_role_assignments
    ADD CONSTRAINT community_role_assignments_role_check CHECK (role IN (
        'owner', 'platform_admin', 'community_manager', 'content_editor',
        'event_organizer', 'course_editor', 'course_teacher', 'course_admin',
        'analyst', 'coworking_manager', 'mentorship_manager'
    ));

