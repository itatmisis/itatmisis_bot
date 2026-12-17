-- Media editors can shorten links in the bot without receiving content,
-- broadcast, or other administrator permissions. Existing grants stay intact.
ALTER TABLE community_role_assignments
    DROP CONSTRAINT IF EXISTS community_role_assignments_role_check;

ALTER TABLE community_role_assignments
    ADD CONSTRAINT community_role_assignments_role_check CHECK (role IN (
        'owner', 'platform_admin', 'community_manager', 'content_editor',
        'media_editor', 'event_organizer', 'course_editor', 'course_teacher',
        'course_admin', 'analyst', 'coworking_manager', 'mentorship_manager'
    ));

ALTER TABLE community_role_assignments
    ADD CONSTRAINT community_media_editor_scope_ck CHECK (
        role <> 'media_editor' OR scope_type = 'community'
    );
