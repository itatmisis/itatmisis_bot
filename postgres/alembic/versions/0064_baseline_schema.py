"""Baseline schema applying legacy ordered SQL migrations 0001..0064.

Revision ID: 0064_baseline
Revises:
Create Date: 2026-12-19 18:00:00
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
import re

from alembic import context, op


revision: str = "0064_baseline"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

def _resolve_legacy_migrations_dir() -> Path:
    candidate = Path(__file__).resolve().parents[3] / "postgres" / "migrations"
    if candidate.is_dir():
        return candidate
    from scripts.migrate import MIGRATIONS_DIR

    return MIGRATIONS_DIR


LEGACY_MIGRATIONS_DIR = _resolve_legacy_migrations_dir()
MIGRATION_NAME = re.compile(r"^\d{4}_[a-z0-9_]+\.sql$")
BASELINE_MAX_PREFIX = 64


def discover_baseline_sql_files(
    directory: Path = LEGACY_MIGRATIONS_DIR,
) -> list[Path]:
    migrations = sorted(
        path
        for path in directory.iterdir()
        if path.is_file()
        and MIGRATION_NAME.fullmatch(path.name)
        and int(path.name.split("_", 1)[0]) <= BASELINE_MAX_PREFIX
    )
    if not migrations:
        raise RuntimeError(f"No legacy SQL migrations found in {directory}")

    versions = [path.name.split("_", 1)[0] for path in migrations]
    if len(versions) != len(set(versions)):
        raise RuntimeError("Migration version numbers must be unique")
    return migrations


def upgrade() -> None:
    migrations = discover_baseline_sql_files()
    if context.is_offline_mode():
        op.execute(
            """
            CREATE TABLE IF NOT EXISTS schema_migrations (
                version TEXT PRIMARY KEY,
                applied_at TIMESTAMP WITH TIME ZONE NOT NULL
                    DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        for path in migrations:
            op.execute(path.read_text(encoding="utf-8"))
            safe_version = path.name.replace("'", "''")
            op.execute(
                f"INSERT INTO schema_migrations (version) VALUES ('{safe_version}') "
                "ON CONFLICT (version) DO NOTHING"
            )
        return

    sa_connection = op.get_bind()
    dbapi_connection = sa_connection.connection.dbapi_connection
    assert dbapi_connection is not None

    with dbapi_connection.cursor() as cursor:
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS schema_migrations (
                version TEXT PRIMARY KEY,
                applied_at TIMESTAMP WITH TIME ZONE NOT NULL
                    DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        cursor.execute("SELECT version FROM schema_migrations")
        applied = {row[0] for row in cursor.fetchall()}

        for path in migrations:
            if path.name in applied:
                continue
            cursor.execute(path.read_text(encoding="utf-8"))
            cursor.execute(
                "INSERT INTO schema_migrations (version) VALUES (%s)",
                (path.name,),
            )


def downgrade() -> None:
    raise NotImplementedError(
        "Cannot downgrade past legacy 0001-0064 baseline schema"
    )
