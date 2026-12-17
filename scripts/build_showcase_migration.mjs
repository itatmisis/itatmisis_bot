import fs from "node:fs/promises";

const inputPath = process.argv[2];
if (!inputPath) {
  throw new Error("Usage: node scripts/build_showcase_migration.mjs <showcase-import.json>");
}

const imported = JSON.parse(await fs.readFile(inputPath, "utf8"));
const metadata = {
  "programma-mentorstva": ["Программа менторства", "Выбери специалиста, сформулируй запрос и развивайся вместе с ITAM.Alumni.", 10],
  "gde-nas-nayti": ["Где нас найти?", "Клубы, сообщества и пространства ITAM в Университете МИСИС.", 20],
  "baza-znaniy-hakaton-kluba": ["База знаний Хакатон-клуба", "Материалы для подготовки к хакатонам и командной работе.", 30],
  "podderzhka-na-sorevnovaniyah": ["Поддержка на соревнованиях", "Как получить поддержку сообщества для участия в соревнованиях.", 40],
  "vyezdnye-poezdki": ["Выездные поездки", "Возможности участвовать в профильных выездных мероприятиях.", 50],
  "perezachet-predmetov": ["Перезачёт предметов", "Справка о возможностях перезачёта результатов профильной активности.", 60],
  "trebovaniya-k-readme": ["Требования к ReadMe", "Как оформить ReadMe для перезачёта проектной работы.", 65],
  "kovorking-itam": ["Коворкинг ITAM", "Пространство для учёбы, проектов, встреч команд и клубов.", 70],
  "obrazovanie": ["Образование", "Курсы и образовательные программы ITAM.", 80],
  "meropriyatiya": ["Мероприятия", "Лекции, митапы, соревнования и встречи сообщества.", 90],
  "podbor-komandy": ["Подбор команды", "Найди участников для проекта, хакатона или соревнования.", 100]
};

const articles = imported.articles.map((article) => {
  const [title, summary, sortOrder] = metadata[article.slug] ?? [];
  if (!title) throw new Error(`Missing metadata for ${article.slug}`);
  return {
    slug: article.slug,
    title,
    summary,
    body: article.body,
    cover_image_url: article.coverImageUrl,
    catalog_visible: article.catalogVisible,
    sort_order: sortOrder
  };
});

const seed = JSON.stringify(articles);
process.stdout.write(`-- Full native copy of the former Notion opportunity showcase. The same
-- canonical records are rendered by the Telegram Mini App and info.itatmisis.ru.
ALTER TABLE knowledge_articles
    ADD COLUMN IF NOT EXISTS cover_image_url TEXT;

ALTER TABLE knowledge_articles
    ADD COLUMN IF NOT EXISTS catalog_visible BOOLEAN NOT NULL DEFAULT TRUE;

WITH seed AS (
    SELECT *
    FROM jsonb_to_recordset($showcase$${seed}$showcase$::jsonb) AS item(
        slug TEXT,
        title TEXT,
        summary TEXT,
        body TEXT,
        cover_image_url TEXT,
        catalog_visible BOOLEAN,
        sort_order INTEGER
    )
)
INSERT INTO knowledge_articles (
    section_id, slug, article_type, title, summary, body,
    cover_image_url, catalog_visible, status, sort_order, published_at
)
SELECT
    section.id,
    seed.slug,
    'opportunity',
    seed.title,
    seed.summary,
    seed.body,
    seed.cover_image_url,
    seed.catalog_visible,
    'published',
    seed.sort_order,
    CURRENT_TIMESTAMP
FROM seed
JOIN communities AS community ON community.slug = 'itam'
JOIN knowledge_sections AS section
  ON section.community_id = community.id
 AND section.slug = 'opportunities'
ON CONFLICT (section_id, slug) DO UPDATE SET
    title = EXCLUDED.title,
    summary = EXCLUDED.summary,
    body = EXCLUDED.body,
    cover_image_url = EXCLUDED.cover_image_url,
    catalog_visible = EXCLUDED.catalog_visible,
    status = 'published',
    sort_order = EXCLUDED.sort_order,
    published_at = COALESCE(knowledge_articles.published_at, CURRENT_TIMESTAMP),
    updated_at = CURRENT_TIMESTAMP;

DELETE FROM knowledge_article_links AS link
USING knowledge_articles AS article,
      knowledge_sections AS section,
      communities AS community
WHERE link.article_id = article.id
  AND article.section_id = section.id
  AND section.community_id = community.id
  AND community.slug = 'itam'
  AND section.slug = 'opportunities'
  AND link.label = 'Открыть подробности на витрине'
  AND link.link_type = 'showcase';

INSERT INTO content_source_refs (
    entity_type, entity_id, provider, source_key, source_path, source_url
)
SELECT
    'knowledge_article',
    article.id,
    'notion',
    article.slug,
    CASE
        WHEN article.slug = 'trebovaniya-k-readme'
            THEN 'perezachet-predmetov/trebovaniya-k-readme'
        ELSE article.slug
    END,
    'https://info.itatmisis.ru/' || CASE
        WHEN article.slug = 'trebovaniya-k-readme'
            THEN 'perezachet-predmetov/trebovaniya-k-readme'
        ELSE article.slug
    END
FROM knowledge_articles AS article
JOIN knowledge_sections AS section ON section.id = article.section_id
JOIN communities AS community ON community.id = section.community_id
WHERE community.slug = 'itam'
  AND section.slug = 'opportunities'
  AND article.slug IN (${articles.map((article) => `'${article.slug}'`).join(", ")})
ON CONFLICT (entity_type, entity_id, provider) DO UPDATE SET
    source_key = EXCLUDED.source_key,
    source_path = EXCLUDED.source_path,
    source_url = EXCLUDED.source_url,
    imported_at = CURRENT_TIMESTAMP;
`);
