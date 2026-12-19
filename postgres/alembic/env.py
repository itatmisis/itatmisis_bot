"""Alembic environment for ITAM Community PostgreSQL schema."""

from __future__ import annotations

import os
from typing import Any

from alembic import context
from sqlalchemy import create_engine, pool, text
from sqlalchemy.engine import Connection, URL


ADVISORY_LOCK_ID = 48_544_260

config = context.config


def required_environment(name: str) -> str:
    value = os.getenv(name)
    if not value:
        raise RuntimeError(f"Required environment variable {name} is not set")
    return value


def build_database_url() -> URL:
    explicit_url = config.get_main_option("sqlalchemy.url")
    if explicit_url:
        return URL.create(explicit_url) if "://" not in explicit_url else _parse_url(explicit_url)
    return URL.create(
        drivername="postgresql+psycopg2",
        username=required_environment("POSTGRES_USER"),
        password=required_environment("POSTGRES_PASSWORD"),
        host=required_environment("POSTGRES_HOST"),
        port=int(os.getenv("POSTGRES_PORT", "5432")),
        database=required_environment("POSTGRES_DB"),
    )


def _parse_url(raw: str) -> URL:
    from sqlalchemy.engine import make_url

    return make_url(raw)


def run_migrations_offline() -> None:
    url = build_database_url()
    context.configure(
        url=url.render_as_string(hide_password=False),
        target_metadata=None,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def _run_with_connection(connection: Connection, *, acquire_lock: bool) -> None:
    if acquire_lock:
        connection.execute(text("SELECT pg_advisory_lock(:lock_id)"), {"lock_id": ADVISORY_LOCK_ID})
        connection.commit()
    try:
        context.configure(
            connection=connection,
            target_metadata=None,
            transaction_per_migration=True,
        )
        with context.begin_transaction():
            context.run_migrations()
    finally:
        if acquire_lock:
            try:
                connection.rollback()
            except Exception:
                pass
            connection.execute(
                text("SELECT pg_advisory_unlock(:lock_id)"),
                {"lock_id": ADVISORY_LOCK_ID},
            )
            connection.commit()


def run_migrations_online() -> None:
    provided: Any = config.attributes.get("connection")
    if provided is not None:
        _run_with_connection(provided, acquire_lock=False)
        return

    connectable = create_engine(
        build_database_url(),
        poolclass=pool.NullPool,
    )
    try:
        with connectable.connect() as connection:
            _run_with_connection(connection, acquire_lock=True)
    finally:
        connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
