-- Reuse the canonical club logos already published by the ITAM landing page.
-- Knowledge articles are the club-selection surface in the Mini App, so the
-- shared URLs keep both products visually consistent without duplicating files.

UPDATE knowledge_articles AS article
SET cover_image_url = seed.logo_url,
    updated_at = CURRENT_TIMESTAMP
FROM (
    VALUES
        ('hack_club', 'https://itatmisis.ru/images/hackClub.svg'),
        ('design_club', 'https://itatmisis.ru/images/design.svg'),
        ('gamedev_club', 'https://itatmisis.ru/images/gamedev.svg'),
        ('ai_club', 'https://itatmisis.ru/images/AI.svg'),
        ('robot_club', 'https://itatmisis.ru/images/robo.svg'),
        ('acm_club', 'https://itatmisis.ru/images/acm.svg')
) AS seed(slug, logo_url)
WHERE article.slug = seed.slug
  AND article.article_type = 'club'
  AND EXISTS (
      SELECT 1
      FROM knowledge_sections AS section
      JOIN communities AS community ON community.id = section.community_id
      WHERE section.id = article.section_id
        AND community.slug = 'itam'
  );
