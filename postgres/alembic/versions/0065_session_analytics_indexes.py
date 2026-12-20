"""Add non-blocking indexes for analytics_events(session_id) and web_sessions(expires_at, id).

Revision ID: 0065_session_analytics_indexes
Revises: 0064_baseline
Create Date: 2026-12-19 20:00:00
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op


revision: str = "0065_session_analytics_indexes"
down_revision: str | Sequence[str] | None = "0064_baseline"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.get_context().autocommit_block():
        op.execute(
            "CREATE INDEX CONCURRENTLY IF NOT EXISTS "
            "analytics_events_session_id_idx "
            "ON analytics_events (session_id) "
            "WHERE session_id IS NOT NULL"
        )
        op.execute(
            "CREATE INDEX CONCURRENTLY IF NOT EXISTS "
            "web_sessions_expires_at_idx "
            "ON web_sessions (expires_at, id)"
        )


def downgrade() -> None:
    with op.get_context().autocommit_block():
        op.execute(
            "DROP INDEX CONCURRENTLY IF EXISTS web_sessions_expires_at_idx"
        )
        op.execute(
            "DROP INDEX CONCURRENTLY IF EXISTS analytics_events_session_id_idx"
        )
