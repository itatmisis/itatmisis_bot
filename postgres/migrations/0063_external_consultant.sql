ALTER TABLE community_role_assignments
    DROP CONSTRAINT community_role_assignments_role_check,
    ADD CONSTRAINT community_role_assignments_role_check CHECK (role IN (
        'owner', 'platform_admin', 'community_manager', 'content_editor',
        'media_editor', 'event_organizer', 'course_editor', 'course_teacher',
        'course_admin', 'analyst', 'coworking_manager', 'mentorship_manager',
        'external_consultant'
    )),
    ADD CONSTRAINT community_external_consultant_scope_ck CHECK (
        role <> 'external_consultant' OR (scope_type = 'community' AND scope_id IS NOT DISTINCT FROM 1)
    );
