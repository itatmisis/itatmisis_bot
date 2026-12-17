-- Replace the obsolete Notion hackathon calendar with the native Teamfinder
-- recommendation on the Hackathon Club page.
WITH target_article AS (
    SELECT article.id
    FROM knowledge_articles AS article
    JOIN knowledge_sections AS section ON section.id = article.section_id
    JOIN communities AS community ON community.id = section.community_id
    WHERE community.slug = 'itam'
      AND article.slug = 'hack_club'
)
UPDATE knowledge_articles AS article
SET body = RTRIM(
        regexp_replace(
            article.body,
            E'\\n*Узнать про ближайшие хакатоны ты можешь в нашем календаре\\s*$',
            '',
            'i'
        )
    ) || CASE
        WHEN article.body LIKE '%### 💻 Хочешь пойти на хакатон, но нет команды?%'
            THEN ''
        ELSE E'\n\n> ### 💻 Хочешь пойти на хакатон, но нет команды?\n>\n> **Teamfinder** помогает находить команду и участников по ролям.\n>\n> Что уже можно сделать:\n>\n> - Создать свою анкету\n> - Посмотреть, какие команды и участники уже ищут друг друга\n> - Найти состав под ближайший хакатон'
    END,
    updated_at = CURRENT_TIMESTAMP
WHERE article.id IN (SELECT id FROM target_article);

DELETE FROM knowledge_article_links AS link
USING knowledge_articles AS article,
      knowledge_sections AS section,
      communities AS community
WHERE link.article_id = article.id
  AND article.section_id = section.id
  AND section.community_id = community.id
  AND community.slug = 'itam'
  AND article.slug = 'hack_club'
  AND (
      link.label = '📅 Календарь хакатонов'
      OR link.url = 'https://itatmisis.notion.site/03056e64a0e24db5b8d46f4f1017be68'
  );

INSERT INTO knowledge_article_links (
    article_id,
    label,
    url,
    link_type,
    sort_order
)
SELECT
    article.id,
    'Открыть Teamfinder',
    'https://t.me/teamfinder_hack_bot',
    'chat',
    1
FROM knowledge_articles AS article
JOIN knowledge_sections AS section ON section.id = article.section_id
JOIN communities AS community ON community.id = section.community_id
WHERE community.slug = 'itam'
  AND article.slug = 'hack_club'
ON CONFLICT (article_id, label, url) DO UPDATE SET
    link_type = EXCLUDED.link_type,
    sort_order = EXCLUDED.sort_order;
