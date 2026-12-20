-- The Community Platform becomes the canonical CMS for both the Telegram Mini
-- App and info.itatmisis.ru. Notion remains a traceable import source during
-- the transition, never a second writable source of truth.

CREATE TABLE IF NOT EXISTS content_source_refs (
    id BIGSERIAL PRIMARY KEY,
    entity_type TEXT NOT NULL,
    entity_id BIGINT NOT NULL,
    provider TEXT NOT NULL CHECK (provider IN ('native', 'notion', 'legacy')),
    source_key TEXT NOT NULL,
    source_path TEXT NOT NULL DEFAULT '',
    source_url TEXT,
    source_updated_at TIMESTAMP WITH TIME ZONE,
    imported_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    checksum TEXT,
    UNIQUE (entity_type, entity_id, provider),
    UNIQUE (provider, source_key)
);

CREATE INDEX IF NOT EXISTS content_source_refs_path_idx
    ON content_source_refs (provider, source_path);

CREATE TABLE IF NOT EXISTS mentors (
    id BIGSERIAL PRIMARY KEY,
    community_id BIGINT NOT NULL REFERENCES communities(id) ON DELETE CASCADE,
    slug TEXT NOT NULL,
    display_name TEXT NOT NULL,
    headline TEXT NOT NULL DEFAULT '',
    bio TEXT NOT NULL DEFAULT '',
    work_experience TEXT NOT NULL DEFAULT '',
    help_topics TEXT NOT NULL DEFAULT '',
    audiences TEXT NOT NULL DEFAULT '',
    specialties TEXT[] NOT NULL DEFAULT '{}'::text[],
    formats TEXT[] NOT NULL DEFAULT '{}'::text[],
    links JSONB NOT NULL DEFAULT '[]'::jsonb,
    availability_status TEXT NOT NULL DEFAULT 'open'
        CHECK (availability_status IN ('open', 'limited', 'closed')),
    status TEXT NOT NULL DEFAULT 'draft'
        CHECK (status IN ('draft', 'published', 'archived')),
    photo_url TEXT,
    source_url TEXT,
    sort_order INTEGER NOT NULL DEFAULT 0,
    created_by BIGINT REFERENCES telegram_users(id) ON DELETE SET NULL,
    updated_by BIGINT REFERENCES telegram_users(id) ON DELETE SET NULL,
    published_at TIMESTAMP WITH TIME ZONE,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (community_id, slug)
);

CREATE INDEX IF NOT EXISTS mentors_public_idx
    ON mentors (community_id, status, availability_status, sort_order);
CREATE INDEX IF NOT EXISTS mentors_specialties_idx
    ON mentors USING GIN (specialties);

CREATE TABLE IF NOT EXISTS mentorship_requests (
    id BIGSERIAL PRIMARY KEY,
    mentor_id BIGINT REFERENCES mentors(id) ON DELETE SET NULL,
    user_id BIGINT NOT NULL REFERENCES telegram_users(id) ON DELETE CASCADE,
    goal TEXT NOT NULL,
    context TEXT NOT NULL DEFAULT '',
    preferred_format TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'submitted'
        CHECK (status IN (
            'submitted', 'matching', 'contacted', 'accepted',
            'completed', 'rejected', 'withdrawn'
        )),
    admin_note TEXT NOT NULL DEFAULT '',
    handled_by BIGINT REFERENCES telegram_users(id) ON DELETE SET NULL,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE UNIQUE INDEX IF NOT EXISTS mentorship_requests_active_unique_idx
    ON mentorship_requests (user_id, COALESCE(mentor_id, 0))
    WHERE status IN ('submitted', 'matching', 'contacted', 'accepted');
CREATE INDEX IF NOT EXISTS mentorship_requests_admin_idx
    ON mentorship_requests (status, updated_at DESC);

-- The old single card only linked back to the external site. Once native
-- cards exist it becomes a duplicate and must disappear from both clients.
UPDATE knowledge_articles AS article
SET status = 'archived', updated_at = CURRENT_TIMESTAMP
FROM knowledge_sections AS section, communities AS community
WHERE article.section_id = section.id
  AND section.community_id = community.id
  AND community.slug = 'itam'
  AND section.slug = 'opportunities'
  AND article.slug = 'itam-opportunity-showcase';

-- Native opportunity cards. Detailed legacy pages remain reachable while
-- editors progressively move their full text into knowledge_articles.body.
INSERT INTO knowledge_articles (
    section_id, slug, article_type, title, summary, body,
    status, sort_order, published_at
)
SELECT
    section.id,
    seed.slug,
    'opportunity',
    seed.title,
    seed.summary,
    seed.summary,
    'published',
    seed.sort_order,
    CURRENT_TIMESTAMP
FROM knowledge_sections AS section
JOIN communities AS community ON community.id = section.community_id
CROSS JOIN (
    VALUES
        ('programma-mentorstva', 'Программа менторства', 'Выбери специалиста, сформулируй запрос и развивайся вместе с ITAM.Alumni.', 10),
        ('gde-nas-nayti', 'Где нас найти?', 'Клубы, сообщества и пространства ITAM в Университете МИСИС.', 20),
        ('baza-znaniy-hakaton-kluba', 'База знаний Хакатон-клуба', 'Материалы для подготовки к хакатонам и командной работе.', 30),
        ('podderzhka-na-sorevnovaniyah', 'Поддержка на соревнованиях', 'Как получить поддержку сообщества для участия в соревнованиях.', 40),
        ('vyezdnye-poezdki', 'Выездные поездки', 'Возможности участвовать в профильных выездных мероприятиях.', 50),
        ('perezachet-predmetov', 'Перезачёт предметов', 'Справка о возможностях перезачёта результатов профильной активности.', 60),
        ('kovorking-itam', 'Коворкинг ITAM', 'Пространство для учёбы, проектов, встреч команд и клубов.', 70),
        ('obrazovanie', 'Образование', 'Курсы и образовательные программы ITAM.', 80),
        ('meropriyatiya', 'Мероприятия', 'Лекции, митапы, соревнования и встречи сообщества.', 90),
        ('podbor-komandy', 'Подбор команды', 'Найди участников для проекта, хакатона или соревнования.', 100)
) AS seed(slug, title, summary, sort_order)
WHERE community.slug = 'itam' AND section.slug = 'opportunities'
ON CONFLICT (section_id, slug) DO NOTHING;

INSERT INTO knowledge_article_links (article_id, label, url, link_type, sort_order)
SELECT
    article.id,
    'Открыть подробности на витрине',
    'https://info.itatmisis.ru/' || article.slug,
    'showcase',
    100
FROM knowledge_articles AS article
JOIN knowledge_sections AS section ON section.id = article.section_id
JOIN communities AS community ON community.id = section.community_id
WHERE community.slug = 'itam'
  AND section.slug = 'opportunities'
  AND article.slug IN (
      'programma-mentorstva', 'gde-nas-nayti',
      'baza-znaniy-hakaton-kluba', 'podderzhka-na-sorevnovaniyah',
      'vyezdnye-poezdki', 'perezachet-predmetov', 'kovorking-itam',
      'obrazovanie', 'meropriyatiya', 'podbor-komandy'
  )
ON CONFLICT (article_id, label, url) DO NOTHING;

INSERT INTO mentors (
    community_id, slug, display_name, headline, specialties,
    availability_status, status, source_url, sort_order, published_at
)
SELECT
    community.id,
    seed.slug,
    seed.display_name,
    array_to_string(seed.specialties, ' · '),
    seed.specialties,
    'open',
    'published',
    'https://info.itatmisis.ru/programma-mentorstva/' || seed.slug,
    seed.sort_order,
    CURRENT_TIMESTAMP
FROM communities AS community
CROSS JOIN (
    VALUES
        ('dariush-piskevich', 'Дариуш Пискевич', ARRAY['Backend', 'Алгоритмы']::text[], 10),
        ('danila-artamonov', 'Данила Артамонов', ARRAY['Backend', 'Golang']::text[], 20),
        ('maksim-merzhanov', 'Максим Мержанов', ARRAY['Backend', 'Golang']::text[], 30),
        ('peter-ibragimov', 'Петер Ибрагимов', ARRAY['Backend', 'Golang', 'Python']::text[], 40),
        ('daniil-kuznetsov', 'Даниил Кузнецов', ARRAY['Backend']::text[], 50),
        ('roman-merzlikin', 'Роман Мерзликин', ARRAY['БД', 'Backend', 'Распределённые системы']::text[], 60),
        ('stanislav-kiselev', 'Станислав Киселев', ARRAY['Робототехника', 'Backend', 'DevOps']::text[], 70),
        ('artem-luchnoy', 'Артем Лучной', ARRAY['Fullstack']::text[], 80),
        ('egor-tarasov', 'Егор Тарасов', ARRAY['Fullstack', 'Golang']::text[], 90),
        ('darya-petrova', 'Дарья Петрова', ARRAY['Data Analyst', 'Product Analyst', 'DS', 'AI']::text[], 100),
        ('nikita-krylov', 'Никита Крылов', ARRAY['Android', 'Kotlin', 'Compose']::text[], 110),
        ('gennadiy-alheev', 'Геннадий Альхеев', ARRAY['Mobile']::text[], 120),
        ('ivan-pleshakov', 'Иван Плешаков', ARRAY['AI']::text[], 130),
        ('daniil-volkov', 'Даниил Волков', ARRAY['AI']::text[], 140),
        ('nikolay-kalyazin', 'Николай Калязин', ARRAY['AI']::text[], 150),
        ('daniil-strizhakov', 'Даниил Стрижаков', ARRAY['AI']::text[], 160),
        ('maksim-afanasev', 'Максим Афанасьев', ARRAY['AI', 'NLP']::text[], 170),
        ('arseniy-ivanov', 'Арсений Иванов', ARRAY['AI']::text[], 180),
        ('kirill-kireev', 'Кирилл Киреев', ARRAY['Frontend']::text[], 190),
        ('timur-byazrov', 'Тимур Бязров', ARRAY['Frontend']::text[], 200),
        ('asya-diveha', 'Ася Дивеха', ARRAY['Design']::text[], 210),
        ('margarita-bolgar', 'Маргарита Болгар', ARRAY['Design']::text[], 220),
        ('ekaterina-hammatova', 'Екатерина Хамматова', ARRAY['Design']::text[], 230),
        ('arseniy-koveshnikov', 'Арсений Ковешников', ARRAY['Design']::text[], 240),
        ('aleksandr-surikov', 'Александр Суриков', ARRAY['Product Analyst']::text[], 250),
        ('vadim-porvatov', 'Вадим Порватов', ARRAY['Data Analyst']::text[], 260),
        ('dmitriy-din', 'Дмитрий Дин', ARRAY['Fullstack', 'TypeScript', 'Python']::text[], 270),
        ('egor-konovalov', 'Егор Коновалов', ARRAY['Research', 'Product Management', 'AI']::text[], 280),
        ('zahar-litvinchuk', 'Захар Литвинчук', ARRAY['iOS', 'UIKit', 'SwiftUI']::text[], 290)
) AS seed(slug, display_name, specialties, sort_order)
WHERE community.slug = 'itam'
ON CONFLICT (community_id, slug) DO NOTHING;

-- Preserve one already verified detailed profile; the remaining profiles can
-- be enriched in the native editor without breaking their existing URLs.
UPDATE mentors
SET
    bio = 'Окончила ПМ МИСИС и ШАД в 2021 году. Работает в аналитике и может помочь разобраться с машинным обучением.',
    work_experience = 'Работала аналитиком в Яндексе, Авито и VK; сейчас работает в VK Видео.',
    help_topics = 'Карьерная консультация; аналитика; машинное обучение; выбор профессионального трека.',
    audiences = 'Студенты 3 курса и старше.',
    formats = ARRAY['Разовая консультация', 'Длительное менторство']::text[],
    links = '[{"label":"LinkedIn","url":"https://ru.linkedin.com/in/indevem"}]'::jsonb,
    updated_at = CURRENT_TIMESTAMP
WHERE slug = 'darya-petrova' AND bio = '';

INSERT INTO content_source_refs (
    entity_type, entity_id, provider, source_key, source_path, source_url
)
SELECT
    'knowledge_article', article.id, 'notion', article.slug, article.slug,
    'https://info.itatmisis.ru/' || article.slug
FROM knowledge_articles AS article
JOIN knowledge_sections AS section ON section.id = article.section_id
JOIN communities AS community ON community.id = section.community_id
WHERE community.slug = 'itam' AND section.slug = 'opportunities'
  AND article.slug <> 'itam-opportunity-showcase'
ON CONFLICT (entity_type, entity_id, provider) DO NOTHING;

INSERT INTO content_source_refs (
    entity_type, entity_id, provider, source_key, source_path, source_url
)
SELECT
    'mentor', mentor.id, 'notion', mentor.slug,
    'programma-mentorstva/' || mentor.slug, mentor.source_url
FROM mentors AS mentor
JOIN communities AS community ON community.id = mentor.community_id
WHERE community.slug = 'itam'
ON CONFLICT (entity_type, entity_id, provider) DO NOTHING;
