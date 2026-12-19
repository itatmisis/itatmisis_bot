from __future__ import annotations

import os
from pathlib import Path
import shutil
import tempfile
import unittest

from sqlalchemy import create_engine, pool, text

from scripts import migrate


@unittest.skipUnless(
    os.getenv("ITAM_TEST_DATABASE") == "1",
    "integration database is not explicitly enabled",
)
class AlembicMigrationIntegrationTests(unittest.TestCase):
    def test_baseline_is_applied_and_idempotent(self) -> None:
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
            self.assertEqual(version, migrate.BASELINE_REVISION)
            self.assertEqual(legacy_count, 64)
        finally:
            engine.dispose()

    def test_legacy_unstamped_database_auto_stamps_without_reapplying_sql(self) -> None:
        engine = create_engine(migrate.build_database_url(), poolclass=pool.NullPool)
        try:
            with engine.begin() as conn:
                conn.execute(text("DROP TABLE IF EXISTS alembic_version"))

            self.assertEqual(migrate.apply_migrations(check_only=True), 1)
            self.assertEqual(migrate.apply_migrations(check_only=False), 0)
            self.assertEqual(migrate.apply_migrations(check_only=True), 0)

            with engine.connect() as conn:
                version = conn.execute(
                    text("SELECT version_num FROM alembic_version")
                ).scalar()
            self.assertEqual(version, migrate.BASELINE_REVISION)
        finally:
            engine.dispose()

    def test_upgrade_downgrade_and_concurrent_index_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            temp_alembic = Path(tmp) / "alembic"
            shutil.copytree(migrate.ALEMBIC_DIR, temp_alembic)
            (temp_alembic / "versions" / "0065_ci_roundtrip_test.py").write_text(
                '''"""CI roundtrip test revision."""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0065_ci_roundtrip"
down_revision = "0064_baseline"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "_alembic_ci_probe",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("code", sa.Text(), nullable=False),
    )
    with op.get_context().autocommit_block():
        op.execute(
            "CREATE INDEX CONCURRENTLY IF NOT EXISTS "
            "ix_alembic_ci_probe_code ON _alembic_ci_probe (code)"
        )


def downgrade() -> None:
    with op.get_context().autocommit_block():
        op.execute("DROP INDEX CONCURRENTLY IF EXISTS ix_alembic_ci_probe_code")
    op.drop_table("_alembic_ci_probe")
''',
                encoding="utf-8",
            )

            self.assertEqual(
                migrate.apply_migrations(check_only=True, script_location=temp_alembic),
                1,
            )
            self.assertEqual(
                migrate.apply_migrations(check_only=False, script_location=temp_alembic),
                0,
            )
            self.assertEqual(
                migrate.apply_migrations(check_only=True, script_location=temp_alembic),
                0,
            )

            engine = create_engine(migrate.build_database_url(), poolclass=pool.NullPool)
            try:
                with engine.connect() as conn:
                    self.assertEqual(
                        conn.execute(
                            text("SELECT version_num FROM alembic_version")
                        ).scalar(),
                        "0065_ci_roundtrip",
                    )
                    self.assertIsNotNone(
                        conn.execute(
                            text("SELECT to_regclass('public._alembic_ci_probe')")
                        ).scalar()
                    )
                    self.assertIsNotNone(
                        conn.execute(
                            text("SELECT to_regclass('public.ix_alembic_ci_probe_code')")
                        ).scalar()
                    )

                self.assertEqual(
                    migrate.apply_migrations(
                        downgrade_target=migrate.BASELINE_REVISION,
                        script_location=temp_alembic,
                    ),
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
                            text("SELECT to_regclass('public._alembic_ci_probe')")
                        ).scalar()
                    )
            finally:
                engine.dispose()


if __name__ == "__main__":
    unittest.main()
