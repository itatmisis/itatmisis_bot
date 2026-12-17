-- Keep the existing opportunity showcase reachable from the Mini App while
-- critical summaries and native actions remain available inside the product.
INSERT INTO knowledge_articles (
    section_id,
    slug,
    article_type,
    title,
    summary,
    body,
    status,
    sort_order,
    published_at
)
SELECT
    section.id,
    'itam-opportunity-showcase',
    'opportunity',
    'Витрина возможностей ITAM',
    'Проекты, клубы, курсы и другие способы включиться в сообщество.',
    'Откройте полную витрину возможностей ITAM. Основные клубы, курсы, '
        'уведомления и действия также доступны прямо в этом приложении.',
    'published',
    0,
    CURRENT_TIMESTAMP
FROM knowledge_sections section
JOIN communities community ON community.id = section.community_id
WHERE community.slug = 'itam'
  AND section.slug = 'opportunities'
ON CONFLICT (section_id, slug) DO NOTHING;

INSERT INTO knowledge_article_links (
    article_id,
    label,
    url,
    link_type,
    sort_order
)
SELECT
    article.id,
    'Открыть витрину',
    'https://info.itatmisis.ru/',
    'showcase',
    0
FROM knowledge_articles article
JOIN knowledge_sections section ON section.id = article.section_id
JOIN communities community ON community.id = section.community_id
WHERE community.slug = 'itam'
  AND section.slug = 'opportunities'
  AND article.slug = 'itam-opportunity-showcase'
ON CONFLICT (article_id, label, url) DO NOTHING;
