UPDATE knowledge_article_links AS link
SET url = 'https://l.itatmisis.ru/roboclub'
FROM knowledge_articles AS article
WHERE link.article_id = article.id
  AND article.slug = 'robot_club'
  AND link.link_type = 'chat';
