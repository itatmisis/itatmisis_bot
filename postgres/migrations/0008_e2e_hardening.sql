-- Product hardening found during browser E2E: keep legacy bot identifiers as
-- slugs, but expose human-readable club titles and plain text in the Mini App.
UPDATE knowledge_articles
SET
    title = CASE
        WHEN title <> slug THEN title
        WHEN slug = 'hack_club' THEN 'Хакатон-клуб НИТУ МИСИС'
        WHEN slug = 'design_club' THEN 'Дизайн-клуб'
        WHEN slug = 'gamedev_club' THEN 'Геймдев-клуб'
        WHEN slug = 'ai_club' THEN 'AI Knowledge Club'
        WHEN slug = 'robot_club' THEN 'Клуб робототехники'
        WHEN slug = 'acm_club' THEN 'ACM MISIS'
        ELSE title
    END,
    summary = LEFT(TRIM(regexp_replace(summary, '<[^>]+>', '', 'g')), 500),
    body = TRIM(regexp_replace(body, '<[^>]+>', '', 'g')),
    updated_at = CURRENT_TIMESTAMP
WHERE entity_type = 'club'
  AND slug IN (
      'hack_club',
      'design_club',
      'gamedev_club',
      'ai_club',
      'robot_club',
      'acm_club'
  );
