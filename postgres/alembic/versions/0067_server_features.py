"""Adopt the parallel legacy SQL migrations without replaying delivery history."""
from pathlib import Path

from alembic import op

revision = "0067_server_features"
down_revision = "0066_kb_word_safe_previews"
branch_labels = None
depends_on = None

_LEGACY_FILES = (
    "0065_academic_credit_acm_checks.sql",
    "0066_academic_credit_password_login.sql",
    "0067_coworking_delivery_state.sql",
)


def upgrade() -> None:
    directory = Path(__file__).resolve().parents[2] / "migrations"
    for name in _LEGACY_FILES:
        # Exact filenames distinguish the legacy SQL series from Alembic IDs.
        # Run the same conditional block online and in offline SQL output.
        sql = (directory / name).read_text(encoding="utf-8")
        op.execute(f"""
            DO $adopt$
            BEGIN
                IF NOT EXISTS (SELECT FROM schema_migrations WHERE version = '{name}') THEN
                    {sql}
                    INSERT INTO schema_migrations (version) VALUES ('{name}');
                END IF;
            END
            $adopt$;
        """)


def downgrade() -> None:
    # Existing accounts, decisions and delivery state may predate Alembic.
    # Keep both the additive schema and its legacy markers for a safe re-upgrade.
    pass
