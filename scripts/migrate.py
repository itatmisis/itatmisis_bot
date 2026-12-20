#!/usr/bin/env python3
"""Apply ordered PostgreSQL migrations exactly once."""

from __future__ import annotations

import argparse
import os
import re
from pathlib import Path

import psycopg2


PROJECT_ROOT = Path(__file__).resolve().parents[1]
MIGRATIONS_DIR = PROJECT_ROOT / "postgres" / "migrations"
MIGRATION_NAME = re.compile(r"^\d{4}_[a-z0-9_]+\.sql$")
ADVISORY_LOCK_ID = 48_544_260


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


def connect() -> psycopg2.extensions.connection:
    return psycopg2.connect(
        host=required_environment("POSTGRES_HOST"),
        port=int(os.getenv("POSTGRES_PORT", "5432")),
        dbname=required_environment("POSTGRES_DB"),
        user=required_environment("POSTGRES_USER"),
        password=required_environment("POSTGRES_PASSWORD"),
    )


def apply_migrations(check_only: bool = False) -> int:
    migrations = discover_migrations()
    connection = connect()
    try:
        with connection:
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_advisory_xact_lock(%s)", (ADVISORY_LOCK_ID,))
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
                pending = [path for path in migrations if path.name not in applied]

                if check_only:
                    connection.rollback()
                    for path in pending:
                        print(f"pending: {path.name}")
                    return 1 if pending else 0

                for path in pending:
                    cursor.execute(path.read_text(encoding="utf-8"))
                    cursor.execute(
                        "INSERT INTO schema_migrations (version) VALUES (%s)",
                        (path.name,),
                    )
                    print(f"applied: {path.name}")

                if not pending:
                    print("database schema is up to date")
        return 0
    finally:
        connection.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check",
        action="store_true",
        help="list pending migrations and return a non-zero status if any exist",
    )
    arguments = parser.parse_args()
    return apply_migrations(check_only=arguments.check)


if __name__ == "__main__":
    raise SystemExit(main())
