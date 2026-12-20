import unittest

from scripts.migrate import MIGRATIONS_DIR, discover_migrations


class MigrationTests(unittest.TestCase):
    def test_migrations_are_ordered_and_have_unique_versions(self) -> None:
        migrations = discover_migrations()
        names = [migration.name for migration in migrations]
        versions = [name.split("_", 1)[0] for name in names]

        self.assertEqual(names, sorted(names))
        self.assertEqual(len(versions), len(set(versions)))

    def test_current_production_delta_is_represented(self) -> None:
        migration = MIGRATIONS_DIR / "0002_add_user_timestamp.sql"
        sql = migration.read_text(encoding="utf-8").lower()

        self.assertIn("add column if not exists timestamp", sql)

    def test_reliability_schema_is_migrated(self) -> None:
        migration = MIGRATIONS_DIR / "0003_reliable_state_and_jobs.sql"
        sql = migration.read_text(encoding="utf-8").lower()

        self.assertIn("create table if not exists scheduled_jobs", sql)
        self.assertIn("add column if not exists expires_at", sql)
        self.assertIn("add column if not exists acm_club", sql)

    def test_audit_and_idempotent_broadcast_schema_is_migrated(self) -> None:
        migration = MIGRATIONS_DIR / "0004_audit_and_idempotent_broadcasts.sql"
        sql = migration.read_text(encoding="utf-8").lower()

        self.assertIn("create table if not exists admin_audit_log", sql)
        self.assertIn("create table if not exists broadcasts", sql)
        self.assertIn("create table if not exists broadcast_deliveries", sql)

    def test_community_platform_core_schema_is_migrated(self) -> None:
        migration = MIGRATIONS_DIR / "0005_community_platform_core.sql"
        sql = migration.read_text(encoding="utf-8").lower()

        for table in (
            "communities",
            "campaigns",
            "events",
            "event_occurrences",
            "event_plans",
            "content_subscriptions",
            "attendance_sessions",
            "attendance_records",
            "points_ledger",
            "web_sessions",
            "knowledge_articles",
            "analytics_events",
        ):
            self.assertIn(f"create table if not exists {table}", sql)

        self.assertNotIn("drop table", sql)

    def test_event_covers_are_added_without_destructive_changes(self) -> None:
        migration = MIGRATIONS_DIR / "0024_event_covers.sql"
        sql = migration.read_text(encoding="utf-8").lower()

        self.assertIn("alter table events", sql)
        self.assertIn("add column if not exists cover_image_url", sql)
        self.assertNotIn("drop table", sql)

    def test_user_feedback_is_persisted_and_reviewable(self) -> None:
        migration = MIGRATIONS_DIR / "0032_user_feedback.sql"
        sql = migration.read_text(encoding="utf-8").lower()

        self.assertIn("create table if not exists user_feedback", sql)
        self.assertIn("'feedback', 'bug_report'", sql)
        self.assertIn("'new', 'in_progress', 'resolved', 'closed'", sql)
        self.assertIn("references telegram_users", sql)
        self.assertNotIn("drop table", sql)

    def test_event_visibility_is_independent_from_publication_status(self) -> None:
        migration = MIGRATIONS_DIR / "0033_event_public_visibility.sql"
        sql = migration.read_text(encoding="utf-8").lower()

        self.assertIn("alter table events", sql)
        self.assertIn("add column if not exists hidden_from_public", sql)
        self.assertIn("default false", sql)
        self.assertNotIn("drop table", sql)

    def test_achievement_levels_and_history_are_additive(self) -> None:
        migration = MIGRATIONS_DIR / "0043_achievement_levels.sql"
        sql = migration.read_text(encoding="utf-8").lower()

        self.assertIn("create table if not exists achievement_levels", sql)
        self.assertIn("add column if not exists current_level", sql)
        self.assertIn("create table if not exists achievement_award_history", sql)
        self.assertIn("'granted', 'promoted', 'revoked'", sql)
        self.assertNotIn("drop table", sql)

    def test_achievement_level_mode_is_additive(self) -> None:
        migration = MIGRATIONS_DIR / "0044_achievement_level_mode.sql"
        sql = migration.read_text(encoding="utf-8").lower()

        self.assertIn("add column if not exists has_levels", sql)
        self.assertIn("default true", sql)
        self.assertNotIn("drop table", sql)

    def test_platform_hardening_preserves_plan_history(self) -> None:
        migration = MIGRATIONS_DIR / "0006_platform_hardening.sql"
        sql = migration.read_text(encoding="utf-8").lower()

        self.assertIn("create table if not exists event_plan_actions", sql)
        self.assertIn("community_role_assignment_scope_ck", sql)
        self.assertNotIn("drop table", sql)

    def test_knowledge_showcase_links_to_existing_info_site(self) -> None:
        migration = MIGRATIONS_DIR / "0007_knowledge_showcase_seed.sql"
        sql = migration.read_text(encoding="utf-8").lower()

        self.assertIn("https://info.itatmisis.ru/", sql)
        self.assertIn("'showcase'", sql)
        self.assertIn("on conflict", sql)
        self.assertNotIn("drop table", sql)

    def test_e2e_hardening_keeps_legacy_ids_but_fixes_public_copy(self) -> None:
        migration = MIGRATIONS_DIR / "0008_e2e_hardening.sql"
        sql = migration.read_text(encoding="utf-8").lower()

        self.assertIn("update knowledge_articles", sql)
        self.assertIn("ai knowledge club", sql)
        self.assertIn("regexp_replace", sql)
        self.assertNotIn("update clubs", sql)
        self.assertNotIn("drop table", sql)

    def test_native_showcase_migration_replaces_notion_as_canonical_cms(self) -> None:
        migration = MIGRATIONS_DIR / "0009_native_showcase_and_mentoring.sql"
        sql = migration.read_text(encoding="utf-8").lower()

        for table in ("content_source_refs", "mentors", "mentorship_requests"):
            self.assertIn(f"create table if not exists {table}", sql)
        self.assertIn("programma-mentorstva", sql)
        self.assertIn("content_source_refs", sql)
        self.assertNotIn("drop table", sql)

    def test_mentor_photos_use_stable_showcase_assets(self) -> None:
        migration = MIGRATIONS_DIR / "0010_mentor_photos.sql"
        sql = migration.read_text(encoding="utf-8").lower()

        self.assertEqual(sql.count("https://info.itatmisis.ru/mentor-photos/"), 29)
        self.assertIn("update mentors", sql)
        self.assertNotIn("notion.so/image", sql)
        self.assertNotIn("drop table", sql)

    def test_full_showcase_content_is_native_and_keeps_hidden_subpages(self) -> None:
        migration = MIGRATIONS_DIR / "0011_full_showcase_content.sql"
        sql = migration.read_text(encoding="utf-8").lower()

        self.assertIn("add column if not exists cover_image_url", sql)
        self.assertIn("add column if not exists catalog_visible", sql)
        self.assertEqual(sql.count("showcase-assets/"), 12)
        self.assertIn('"trebovaniya-k-readme"', sql)
        self.assertIn('"catalog_visible":false', sql)
        self.assertIn("jsonb_to_recordset", sql)
        self.assertNotIn("drop table", sql)

    def test_club_selection_uses_landing_logos(self) -> None:
        migration = MIGRATIONS_DIR / "0012_club_logos.sql"
        sql = migration.read_text(encoding="utf-8")

        self.assertEqual(sql.count("https://itatmisis.ru/images/"), 6)
        for asset in (
            "hackClub.svg",
            "design.svg",
            "gamedev.svg",
            "AI.svg",
            "robo.svg",
            "acm.svg",
        ):
            self.assertIn(asset, sql)
        self.assertIn("article.article_type = 'club'", sql)
        self.assertNotIn("drop table", sql.lower())

    def test_coworking_admin_role_and_idempotency_are_migrated(self) -> None:
        migration = MIGRATIONS_DIR / "0013_coworking_admin.sql"
        sql = migration.read_text(encoding="utf-8").lower()

        self.assertIn("'coworking_manager'", sql)
        self.assertIn("create table if not exists coworking_admin_operations", sql)
        self.assertIn("idempotency_key", sql)

    def test_august_launch_foundation_contains_required_safe_contracts(self) -> None:
        migration = MIGRATIONS_DIR / "0014_august_launch_foundation.sql"
        sql = migration.read_text(encoding="utf-8").lower()

        for table in (
            "activity_clubs",
            "user_attributions",
            "broadcast_previews",
            "privacy_requests",
            "retention_policies",
        ):
            self.assertIn(f"create table if not exists {table}", sql)
        self.assertIn("on delete restrict", sql)
        self.assertIn("pg_get_serial_sequence('clubs', 'id')", sql)
        self.assertNotIn("drop table", sql)

    def test_telegram_avatars_are_stored_as_optional_https_urls(self) -> None:
        migration = MIGRATIONS_DIR / "0015_user_avatars.sql"
        sql = migration.read_text(encoding="utf-8").lower()

        self.assertIn("add column if not exists photo_url", sql)
        self.assertIn("telegram_users_photo_url_ck", sql)
        self.assertIn("https://", sql)
        self.assertNotIn("drop table", sql)

    def test_mentorship_delivery_has_binding_roles_and_durable_outbox(self) -> None:
        migration = MIGRATIONS_DIR / "0016_mentorship_delivery_and_legacy_access.sql"
        sql = migration.read_text(encoding="utf-8").lower()

        self.assertIn("telegram_user_id", sql)
        self.assertIn("mentorship_manager", sql)
        self.assertIn("mentorship_program_settings", sql)
        self.assertIn("notification_thread_id", sql)
        self.assertIn("mentorship_notification_outbox", sql)
        self.assertNotIn("drop table", sql)

    def test_all_legacy_mentor_profiles_are_fully_cut_over_to_postgres(self) -> None:
        migration = MIGRATIONS_DIR / "0017_native_mentor_profiles_and_cms_cutover.sql"
        sql = migration.read_text(encoding="utf-8").lower()

        self.assertEqual(sql.count('"slug":'), 30)
        for field in (
            '"bio":',
            '"work_experience":',
            '"help_topics":',
            '"audiences":',
            '"formats":',
            '"links":',
        ):
            self.assertEqual(sql.count(field), 30)
        self.assertIn("delete from content_source_refs where provider = 'notion'", sql)
        self.assertIn('"slug":"aydar-abdykayymov"', sql)

    def test_public_directory_requires_explicit_choice_and_club_roles_are_separate(self) -> None:
        migration = (
            MIGRATIONS_DIR / "0019_public_member_directory_and_club_teams.sql"
        )
        sql = migration.read_text(encoding="utf-8").lower()

        self.assertIn("public_profile_decided_at", sql)
        self.assertIn("create table if not exists club_page_members", sql)
        self.assertIn("unique (club_id, user_id)", sql)
        self.assertIn("mini_app_onboarding", sql)
        self.assertIn("bot_onboarding", sql)
        self.assertNotIn("drop table", sql)

    def test_course_roles_are_available_without_broadening_existing_roles(self) -> None:
        migration = MIGRATIONS_DIR / "0020_course_roles_and_editorial_workflow.sql"
        sql = migration.read_text(encoding="utf-8").lower()

        self.assertIn("'course_teacher'", sql)
        self.assertIn("'course_admin'", sql)
        self.assertIn("community_role_assignments_role_check", sql)
        self.assertNotIn("drop table", sql)

    def test_alumni_status_and_notification_relevance_are_additive(self) -> None:
        migration = MIGRATIONS_DIR / "0021_alumni_notification_preferences.sql"
        sql = migration.read_text(encoding="utf-8").lower()

        self.assertIn("profiles", sql)
        self.assertIn("is_alumni", sql)
        self.assertIn("events", sql)
        self.assertIn("broadcasts", sql)
        self.assertEqual(sql.count("alumni_relevant"), 4)
        self.assertNotIn("drop table", sql)

    def test_member_collaboration_tags_are_bounded_and_indexed(self) -> None:
        migration = MIGRATIONS_DIR / "0028_member_collaboration_tags.sql"
        sql = migration.read_text(encoding="utf-8").lower()

        self.assertIn("looking_for", sql)
        self.assertIn("can_help_with", sql)
        self.assertIn("cardinality(looking_for) <= 4", sql)
        self.assertIn("cardinality(can_help_with) <= 4", sql)
        self.assertEqual(sql.count("using gin"), 2)
        self.assertNotIn("drop table", sql)

    def test_personal_data_consent_is_separate_versioned_and_auditable(self) -> None:
        migration = MIGRATIONS_DIR / "0023_personal_data_consent.sql"
        sql = migration.read_text(encoding="utf-8").lower()

        self.assertIn("create table if not exists personal_data_consents", sql)
        self.assertIn("consent_version", sql)
        self.assertIn("consent_text", sql)
        self.assertIn("document_url", sql)
        self.assertIn("accepted_at", sql)
        self.assertIn("on delete restrict", sql)
        self.assertNotIn("drop table", sql)

    def test_bot_usage_analytics_is_idempotent_and_indexed(self) -> None:
        migration = MIGRATIONS_DIR / "0022_bot_usage_analytics.sql"
        sql = migration.read_text(encoding="utf-8").lower()

        self.assertIn("add column if not exists surface", sql)
        self.assertIn("add column if not exists action", sql)
        self.assertIn("telegram_update_id", sql)
        self.assertIn("create unique index if not exists", sql)
        self.assertNotIn("drop table", sql)

    def test_hack_club_recommends_teamfinder_without_obsolete_calendar(self) -> None:
        migration = MIGRATIONS_DIR / "0027_hack_club_teamfinder.sql"
        sql = migration.read_text(encoding="utf-8")

        self.assertIn("Хочешь пойти на хакатон, но нет команды?", sql)
        self.assertIn("https://t.me/teamfinder_hack_bot", sql)
        self.assertIn("DELETE FROM knowledge_article_links", sql)
        self.assertIn("📅 Календарь хакатонов", sql)
        self.assertIn("ON CONFLICT", sql)
        self.assertNotIn("DROP TABLE", sql.upper())

    def test_ctf_club_is_a_selectable_active_organization_unit(self) -> None:
        migration = MIGRATIONS_DIR / "0030_ctf_club_organization_unit.sql"
        sql = migration.read_text(encoding="utf-8").lower()

        self.assertIn("insert into clubs", sql)
        self.assertIn("'ctf_club'", sql)
        self.assertIn("'ctf-клуб'", sql)
        self.assertIn("'club', 'active'", sql)
        self.assertIn("on conflict (community_id, slug) do update", sql)
        self.assertNotIn("drop table", sql)

    def test_custom_collaboration_tags_are_optional_and_bounded(self) -> None:
        migration = MIGRATIONS_DIR / "0031_custom_member_collaboration_tags.sql"
        sql = migration.read_text(encoding="utf-8").lower()

        self.assertIn("cardinality(tags) <= 4", sql)
        self.assertIn("tag like 'custom:%'", sql)
        self.assertIn("between 1 and 4", sql)
        self.assertNotIn("cardinality(tags) >=", sql)
        self.assertNotIn("drop table", sql)


if __name__ == "__main__":
    unittest.main()
