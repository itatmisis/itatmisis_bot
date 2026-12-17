-- Backfill the native CMS content that predates mandatory attribution.
-- All imported showcase and knowledge-base materials belong to ITAM. Existing
-- club cards keep their club as the lead unit; other materials use the ITAM
-- platform unit. The migration is idempotent and does not touch user data.

WITH defaults AS (
    SELECT
        community.id AS community_id,
        semester.id AS semester_id
    FROM communities AS community
    JOIN LATERAL (
        SELECT id
        FROM semesters
        WHERE community_id = community.id AND status = 'active'
        ORDER BY starts_on DESC, id DESC
        LIMIT 1
    ) AS semester ON TRUE
    WHERE community.slug = 'itam'
)
UPDATE knowledge_articles AS article
SET activity_origin = CASE
        WHEN article.activity_origin = 'unknown' THEN 'own'
        ELSE article.activity_origin
    END,
    activity_type_id = COALESCE(
        article.activity_type_id,
        (
            SELECT activity_type.id
            FROM activity_types AS activity_type
            WHERE activity_type.community_id = defaults.community_id
              AND activity_type.slug = CASE
                  WHEN article.slug = 'programma-mentorstva' THEN 'mentorship'
                  WHEN article.slug = 'podderzhka-na-sorevnovaniyah' THEN 'participation-support'
                  WHEN article.slug = 'vyezdnye-poezdki' THEN 'trip'
                  WHEN article.slug = 'meropriyatiya' THEN 'event'
                  WHEN article.slug = 'podbor-komandy' THEN 'team-recruitment'
                  WHEN article.article_type = 'course' OR article.slug = 'obrazovanie' THEN 'course'
                  ELSE 'educational-material'
              END
            LIMIT 1
        )
    ),
    semester_id = COALESCE(article.semester_id, defaults.semester_id),
    updated_at = CURRENT_TIMESTAMP
FROM knowledge_sections AS section, defaults
WHERE article.section_id = section.id
  AND section.community_id = defaults.community_id;

INSERT INTO activity_clubs (entity_type, entity_id, club_id, relationship)
SELECT 'article', article.id, itam_unit.id, 'lead'
FROM knowledge_articles AS article
JOIN knowledge_sections AS section ON section.id = article.section_id
JOIN communities AS community ON community.id = section.community_id
JOIN clubs AS itam_unit
  ON itam_unit.community_id = community.id
 AND itam_unit.slug = 'itam'
WHERE community.slug = 'itam'
  AND NOT EXISTS (
      SELECT 1
      FROM activity_clubs AS existing
      WHERE existing.entity_type = 'article'
        AND existing.entity_id = article.id
        AND existing.relationship = 'lead'
  )
ON CONFLICT (entity_type, entity_id, club_id) DO NOTHING;
