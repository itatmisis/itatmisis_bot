#!/usr/bin/env python3
"""Apply ordered PostgreSQL migrations via Alembic (with legacy baseline support)."""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import re

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
import psycopg2
from sqlalchemy import create_engine, pool, text
from sqlalchemy.engine import Connection, URL


PROJECT_ROOT = Path(__file__).resolve().parents[1]
MIGRATIONS_DIR = PROJECT_ROOT / "postgres" / "migrations"
ALEMBIC_INI = PROJECT_ROOT / "alembic.ini"
ALEMBIC_DIR = PROJECT_ROOT / "postgres" / "alembic"
MIGRATION_NAME = re.compile(r"^\d{4}_[a-z0-9_]+\.sql$")
ADVISORY_LOCK_ID = 48_544_260
BASELINE_REVISION = "0064_baseline"
BASELINE_MAX_PREFIX = 64


def discover_migrations(directory: Path = MIGRATIONS_DIR) -> list[Path]:
    migrations = sorted(
        path
        for path in directory.iterdir()
        if path.is_file() and MIGRATION_NAME.fullmatch(path.name)
    )
    if not migrations:
        raise RuntimeError(f"No migrations found in {directory}")

    versions = [path.name.split("_", 1)[0] for path in migrations]
    if len(versions) != len(set(versions)):
        raise RuntimeError("Migration version numbers must be unique")
    return migrations


def required_environment(name: str) -> str:
    value = os.getenv(name)
    if not value:
        raise RuntimeError(f"Required environment variable {name} is not set")
    return value


def build_database_url() -> URL:
    return URL.create(
        drivername="postgresql+psycopg2",
        username=required_environment("POSTGRES_USER"),
        password=required_environment("POSTGRES_PASSWORD"),
        host=required_environment("POSTGRES_HOST"),
        port=int(os.getenv("POSTGRES_PORT", "5432")),
        database=required_environment("POSTGRES_DB"),
    )


def connect() -> psycopg2.extensions.connection:
    return psycopg2.connect(
        host=required_environment("POSTGRES_HOST"),
        port=int(os.getenv("POSTGRES_PORT", "5432")),
        dbname=required_environment("POSTGRES_DB"),
        user=required_environment("POSTGRES_USER"),
        password=required_environment("POSTGRES_PASSWORD"),
    )


def build_alembic_config(
    *,
    alembic_ini: Path = ALEMBIC_INI,
    script_location: Path = ALEMBIC_DIR,
    connection: Connection | None = None,
) -> Config:
    cfg = Config(str(alembic_ini))
    cfg.set_main_option("script_location", str(script_location))
    if connection is not None:
        cfg.attributes["connection"] = connection
    return cfg


def _get_current_heads(connection: Connection) -> set[str]:
    context = MigrationContext.configure(connection)
    return set(context.get_current_heads())


def _legacy_baseline_status(
    connection: Connection,
    directory: Path = MIGRATIONS_DIR,
) -> tuple[bool, list[str]]:
    """Return (schema_migrations_exists, missing_baseline_filenames)."""
    exists = bool(
        connection.execute(
            text("SELECT to_regclass('public.schema_migrations') IS NOT NULL")
        ).scalar()
    )
    baseline_files = [
        path.name
        for path in discover_migrations(directory)
        if int(path.name.split("_", 1)[0]) <= BASELINE_MAX_PREFIX
    ]
    if not exists:
        return False, baseline_files

    applied = {
        row[0]
        for row in connection.execute(text("SELECT version FROM schema_migrations")).fetchall()
    }
    missing = [name for name in baseline_files if name not in applied]
    return True, missing


def _pending_revisions(cfg: Config, current_heads: set[str]) -> list[str]:
    script = ScriptDirectory.from_config(cfg)
    target_heads = set(script.get_heads())
    if current_heads == target_heads:
        return []
    revisions: list[str] = []
    for rev in script.walk_revisions():
        if rev.revision not in current_heads:
            revisions.append(rev.revision)
    revisions.reverse()
    if current_heads:
        # Filter out ancestors already reached by current_heads.
        reached: set[str] = set()
        for head in current_heads:
            for anc in script.iterate_revisions(head, "base"):
                reached.add(anc.revision)
        revisions = [r for r in revisions if r not in reached]
    return revisions


def apply_migrations(
    check_only: bool = False,
    *,
    show_current: bool = False,
    downgrade_target: str | None = None,
    alembic_ini: Path = ALEMBIC_INI,
    script_location: Path = ALEMBIC_DIR,
) -> int:
    engine = create_engine(build_database_url(), poolclass=pool.NullPool)
    try:
        with engine.connect() as connection:
            connection.execute(
                text("SELECT pg_advisory_lock(:lock_id)"),
                {"lock_id": ADVISORY_LOCK_ID},
            )
            connection.commit()
            try:
                cfg = build_alembic_config(
                    alembic_ini=alembic_ini,
                    script_location=script_location,
                    connection=connection,
                )
                current_heads = _get_current_heads(connection)
                legacy_exists, missing_legacy = _legacy_baseline_status(connection)
                connection.commit()

                if show_current:
                    if current_heads:
                        for rev in sorted(current_heads):
                            print(rev)
                    elif legacy_exists and not missing_legacy:
                        print(f"legacy:{BASELINE_REVISION} (unstamped)")
                    else:
                        print("none")
                    return 0

                if downgrade_target is not None:
                    command.downgrade(cfg, downgrade_target)
                    print(f"downgraded: {downgrade_target}")
                    return 0

                pending = _pending_revisions(cfg, current_heads)

                if check_only:
                    if not current_heads and legacy_exists and not missing_legacy:
                        print(f"pending: stamp {BASELINE_REVISION}")
                        for rev in pending:
                            if rev != BASELINE_REVISION:
                                print(f"pending: {rev}")
                        return 1
                    for rev in pending:
                        print(f"pending: {rev}")
                    if not pending:
                        print("database schema is up to date")
                    return 1 if pending else 0

                if not current_heads and legacy_exists and not missing_legacy:
                    command.stamp(cfg, BASELINE_REVISION)
                    print(f"stamped legacy baseline: {BASELINE_REVISION}")
                    current_heads = _get_current_heads(connection)
                    connection.commit()
                    pending = _pending_revisions(cfg, current_heads)

                if not pending:
                    print("database schema is up to date")
                    return 0

                command.upgrade(cfg, "head")
                for rev in pending:
                    print(f"applied: {rev}")
                return 0
            finally:
                try:
                    connection.rollback()
                except Exception:
                    pass
                connection.execute(
                    text("SELECT pg_advisory_unlock(:lock_id)"),
                    {"lock_id": ADVISORY_LOCK_ID},
                )
                connection.commit()
    finally:
        engine.dispose()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check",
        action="store_true",
        help="list pending migrations and return a non-zero status if any exist",
    )
    parser.add_argument(
        "--current",
        action="store_true",
        help="print current Alembic revision(s) applied to the database",
    )
    parser.add_argument(
        "--downgrade",
        metavar="REVISION",
        default=None,
        help="downgrade database schema to the specified Alembic revision (e.g. -1)",
    )
    arguments = parser.parse_args()
    return apply_migrations(
        check_only=arguments.check,
        show_current=arguments.current,
        downgrade_target=arguments.downgrade,
    )


if __name__ == "__main__":
    raise SystemExit(main())
