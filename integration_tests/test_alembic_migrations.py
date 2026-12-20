from __future__ import annotations

import os
import unittest

from sqlalchemy import create_engine, pool, text

from scripts import migrate


HEAD_REVISION = "0065_session_analytics_indexes"


@unittest.skipUnless(
    os.getenv("ITAM_TEST_DATABASE") == "1",
    "integration database is not explicitly enabled",
)
class AlembicMigrationIntegrationTests(unittest.TestCase):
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

    def test_legacy_unstamped_database_auto_stamps_and_upgrades_to_0065(self) -> None:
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
