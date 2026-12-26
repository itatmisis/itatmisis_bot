"""Repair inherited club previews without overwriting authored summaries.

Revision ID: 0066_kb_word_safe_previews
Revises: 0065_session_analytics_indexes
"""

from alembic import op


revision = "0066_kb_word_safe_previews"
down_revision = "0065_session_analytics_indexes"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 0005 clipped the raw description *before* 0008 stripped its HTML. Match
    # that fingerprint (including summaries shorter than 500 after stripping)
    # and build a bounded preview from the current, possibly edited article.
    op.execute(
        """
        WITH inherited AS (
            SELECT a.id, a.title, a.body, left(a.body, 500) AS prefix
            FROM knowledge_articles AS a
            JOIN knowledge_sections AS s ON s.id = a.section_id
            JOIN clubs AS c ON c.id = a.entity_id AND c.community_id = s.community_id
            WHERE s.slug = 'clubs' AND a.entity_type = 'club' AND a.slug = c.slug
              AND a.body <> '' AND char_length(c.description) > 500
              AND a.summary = btrim(regexp_replace(left(c.description, 500), '<[^>]+>', '', 'g'))
        ), previews AS (
            SELECT id, coalesce(nullif(regexp_replace(
                CASE WHEN char_length(body) <= 500 OR substr(body, 501, 1) ~ '[[:space:]]'
                     THEN prefix ELSE regexp_replace(prefix, '[^[:space:]]+$', '') END,
                '[[:space:]]+$', ''
            ), ''), title) AS summary
            FROM inherited
        )
        UPDATE knowledge_articles AS article
        SET summary = previews.summary, updated_at = CURRENT_TIMESTAMP
        FROM previews
        WHERE article.id = previews.id AND article.summary IS DISTINCT FROM previews.summary
        """
    )


def downgrade() -> None:
    # A data-only copy repair. Never restore fragments over later editor changes.
    pass
