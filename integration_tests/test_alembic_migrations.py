from __future__ import annotations

import os
import unittest

from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, pool, text

from scripts import migrate


HEAD_REVISION = "0066_kb_word_safe_previews"


@unittest.skipUnless(
    os.getenv("ITAM_TEST_DATABASE") == "1",
    "integration database is not explicitly enabled",
)
class AlembicMigrationIntegrationTests(unittest.TestCase):
    def test_0066_repairs_only_inherited_previews_at_word_boundaries(self) -> None:
        engine = create_engine(migrate.build_database_url(), poolclass=pool.NullPool)
        revision = ScriptDirectory.from_config(
            migrate.build_alembic_config()
        ).get_revision("0066_kb_word_safe_previews")
        assert revision is not None
        try:
            with engine.begin() as conn:
                # Shadow the three tables so the data repair cannot change other tests' seed data.
                conn.exec_driver_sql("""
                    CREATE TEMP TABLE clubs (id int, slug text, community_id int, description text);
                    CREATE TEMP TABLE knowledge_sections (id int, slug text, community_id int);
                    CREATE TEMP TABLE knowledge_articles (
                        id int, section_id int, entity_type text, entity_id int, slug text,
                        title text, body text, summary text, updated_at timestamptz DEFAULT '2000-01-01'
                    );
                    INSERT INTO knowledge_sections VALUES (1, 'clubs', 1);
                """)
                prefix = "слово " * 82
                source = prefix + "информатика и дизайн"
                # Leading markup makes 0008's inherited preview shorter than 500.
                cases = [
                    (source, source, None, prefix.rstrip()),
                    ("<b>" + source + "</b>", source, None, prefix.rstrip()),
                    ("я" * 500 + " ещё", "я" * 500 + " ещё", None, "я" * 500),
                    ("я" * 550, "я" * 550, None, "Клуб"),  # no complete word fits
                    (source, source, "Авторский текст", "Авторский текст"),
                    (source, "Новый текст редактора.", None, "Новый текст редактора."),
                ]
                for i, (raw, body, custom, _) in enumerate(cases, 1):
                    conn.execute(
                        text("INSERT INTO clubs VALUES (:i, :slug, 1, :raw)"),
                        {"i": i, "slug": f"club-{i}", "raw": raw},
                    )
                    conn.execute(
                        text("""
                        INSERT INTO knowledge_articles
                            (id, section_id, entity_type, entity_id, slug, title, body, summary)
                        VALUES (:i, 1, 'club', :i, :slug, 'Клуб', :body,
                                coalesce(:custom, btrim(regexp_replace(left(:raw, 500), '<[^>]+>', '', 'g'))))
                    """),
                        {
                            "i": i,
                            "slug": f"club-{i}",
                            "raw": raw,
                            "custom": custom,
                            "body": body,
                        },
                    )
                with Operations.context(MigrationContext.configure(conn)):
                    revision.module.upgrade()
                    revision.module.upgrade()
                rows = conn.execute(
                    text("SELECT summary FROM knowledge_articles ORDER BY id")
                )
                self.assertEqual(
                    list(rows.scalars()), [expected for *_, expected in cases]
                )
                self.assertTrue(
                    conn.execute(
                        text("""
                    SELECT updated_at = '2000-01-01'::timestamptz
                    FROM knowledge_articles WHERE summary='Авторский текст'
                """)
                    ).scalar_one()
                )
        finally:
            engine.dispose()

    def test_head_is_applied_idempotently_with_concurrent_indexes(self) -> None:
        self.assertEqual(migrate.apply_migrations(check_only=True), 0)
        self.assertEqual(migrate.apply_migrations(check_only=False), 0)
        self.assertEqual(migrate.apply_migrations(check_only=True), 0)

        engine = create_engine(migrate.build_database_url(), poolclass=pool.NullPool)
        try:
            with engine.connect() as conn:
                version = conn.execute(
                    text("SELECT version_num FROM alembic_version")
                ).scalar()
                legacy_count = conn.execute(
                    text("SELECT count(*) FROM schema_migrations")
                ).scalar()
                analytics_idx = conn.execute(
                    text("SELECT to_regclass('public.analytics_events_session_id_idx')")
                ).scalar()
                sessions_idx = conn.execute(
                    text("SELECT to_regclass('public.web_sessions_expires_at_idx')")
                ).scalar()
            self.assertEqual(version, HEAD_REVISION)
            self.assertEqual(legacy_count, 64)
            self.assertIsNotNone(analytics_idx)
            self.assertIsNotNone(sessions_idx)
        finally:
            engine.dispose()

    def test_legacy_unstamped_database_auto_stamps_and_upgrades_to_head(self) -> None:
        engine = create_engine(migrate.build_database_url(), poolclass=pool.NullPool)
        try:
            with engine.begin() as conn:
                conn.execute(text("DROP INDEX IF EXISTS web_sessions_expires_at_idx"))
                conn.execute(text("DROP INDEX IF EXISTS analytics_events_session_id_idx"))
                conn.execute(text("DROP TABLE IF EXISTS alembic_version"))

            self.assertEqual(migrate.apply_migrations(check_only=True), 1)
            self.assertEqual(migrate.apply_migrations(check_only=False), 0)
            self.assertEqual(migrate.apply_migrations(check_only=True), 0)

            with engine.connect() as conn:
                version = conn.execute(
                    text("SELECT version_num FROM alembic_version")
                ).scalar()
                analytics_idx = conn.execute(
                    text("SELECT to_regclass('public.analytics_events_session_id_idx')")
                ).scalar()
                sessions_idx = conn.execute(
                    text("SELECT to_regclass('public.web_sessions_expires_at_idx')")
                ).scalar()
            self.assertEqual(version, HEAD_REVISION)
            self.assertIsNotNone(analytics_idx)
            self.assertIsNotNone(sessions_idx)
        finally:
            engine.dispose()

    def test_0065_downgrade_and_upgrade_roundtrip(self) -> None:
        engine = create_engine(migrate.build_database_url(), poolclass=pool.NullPool)
        try:
            self.assertEqual(
                migrate.apply_migrations(downgrade_target=migrate.BASELINE_REVISION),
                0,
            )
            with engine.connect() as conn:
                self.assertEqual(
                    conn.execute(
                        text("SELECT version_num FROM alembic_version")
                    ).scalar(),
                    migrate.BASELINE_REVISION,
                )
                self.assertIsNone(
                    conn.execute(
                        text("SELECT to_regclass('public.analytics_events_session_id_idx')")
                    ).scalar()
                )
                self.assertIsNone(
                    conn.execute(
                        text("SELECT to_regclass('public.web_sessions_expires_at_idx')")
                    ).scalar()
                )

            self.assertEqual(migrate.apply_migrations(check_only=True), 1)
            self.assertEqual(migrate.apply_migrations(check_only=False), 0)
            self.assertEqual(migrate.apply_migrations(check_only=True), 0)

            with engine.connect() as conn:
                self.assertEqual(
                    conn.execute(
                        text("SELECT version_num FROM alembic_version")
                    ).scalar(),
                    HEAD_REVISION,
                )
                self.assertIsNotNone(
                    conn.execute(
                        text("SELECT to_regclass('public.analytics_events_session_id_idx')")
                    ).scalar()
                )
                self.assertIsNotNone(
                    conn.execute(
                        text("SELECT to_regclass('public.web_sessions_expires_at_idx')")
                    ).scalar()
                )
        finally:
            migrate.apply_migrations(check_only=False)
            engine.dispose()

    def test_unknown_future_revision_does_not_fail_rollback_check(self) -> None:
        engine = create_engine(migrate.build_database_url(), poolclass=pool.NullPool)
        try:
            with engine.begin() as conn:
                conn.execute(
                    text("UPDATE alembic_version SET version_num = '0099_future_release'")
                )
            self.assertEqual(migrate.apply_migrations(check_only=True), 0)
            self.assertEqual(migrate.apply_migrations(check_only=False), 0)
        finally:
            with engine.begin() as conn:
                conn.execute(
                    text("UPDATE alembic_version SET version_num = :rev"),
                    {"rev": HEAD_REVISION},
                )
            engine.dispose()


if __name__ == "__main__":
    unittest.main()
