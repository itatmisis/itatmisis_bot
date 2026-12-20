-- August 2026 launch foundation: canonical activity attribution, analytics
-- attribution, safe broadcast previews and privacy governance.
--
-- The migration is additive. Existing published records deliberately retain
-- origin = 'unknown' until an editor completes the controlled backfill.

ALTER TABLE clubs
    ADD COLUMN IF NOT EXISTS title TEXT,
    ADD COLUMN IF NOT EXISTS unit_type TEXT NOT NULL DEFAULT 'club',
    ADD COLUMN IF NOT EXISTS lifecycle_status TEXT NOT NULL DEFAULT 'active',
    ADD COLUMN IF NOT EXISTS starts_on DATE,
    ADD COLUMN IF NOT EXISTS ends_on DATE,
    ADD COLUMN IF NOT EXISTS canonical_url TEXT,
    ADD COLUMN IF NOT EXISTS logo_url TEXT;

UPDATE clubs AS club
SET title = COALESCE(
    NULLIF(article.title, ''),
    CASE club.name
        WHEN 'hack_club' THEN 'Хакатон-клуб НИТУ МИСИС'
        WHEN 'design_club' THEN 'Дизайн-клуб'
        WHEN 'gamedev_club' THEN 'Геймдев-клуб'
        WHEN 'ai_club' THEN 'AI Knowledge Club'
        WHEN 'robot_club' THEN 'Клуб робототехники'
        WHEN 'acm_club' THEN 'ACM MISIS'
        ELSE club.name
    END
)
FROM knowledge_articles AS article
WHERE article.entity_type = 'club'
  AND article.entity_id = club.id
  AND club.title IS NULL;

UPDATE clubs SET title = name WHERE title IS NULL;

UPDATE clubs AS club
SET logo_url = article.cover_image_url
FROM knowledge_articles AS article
WHERE article.entity_type = 'club'
  AND article.entity_id = club.id
  AND club.logo_url IS NULL
  AND article.cover_image_url IS NOT NULL;

-- Legacy bot code creates a club with `name`, `description` and `chat_link`.
-- Preserve that contract while keeping the canonical title non-null.
CREATE OR REPLACE FUNCTION clubs_fill_title_from_name()
RETURNS TRIGGER AS $$
BEGIN
    IF NEW.title IS NULL OR btrim(NEW.title) = '' THEN
        NEW.title := NEW.name;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_trigger
        WHERE tgname = 'clubs_fill_title_from_name_trigger'
          AND tgrelid = 'clubs'::regclass
          AND NOT tgisinternal
    ) THEN
        CREATE TRIGGER clubs_fill_title_from_name_trigger
        BEFORE INSERT OR UPDATE OF name, title ON clubs
        FOR EACH ROW EXECUTE FUNCTION clubs_fill_title_from_name();
    END IF;
END
$$;

ALTER TABLE clubs ALTER COLUMN title SET NOT NULL;

-- Legacy installations may contain clubs inserted with explicit IDs while the
-- SERIAL sequence still points at 1. Advance it before inserting the platform
-- unit so PostgreSQL cannot select an already occupied primary key before the
-- slug conflict handler is reached.
SELECT setval(
    pg_get_serial_sequence('clubs', 'id'),
    COALESCE(max(id), 1),
    max(id) IS NOT NULL
)
FROM clubs;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'clubs_unit_type_ck'
          AND conrelid = 'clubs'::regclass
    ) THEN
        ALTER TABLE clubs ADD CONSTRAINT clubs_unit_type_ck
            CHECK (unit_type IN ('club', 'program', 'platform_unit'));
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'clubs_lifecycle_status_ck'
          AND conrelid = 'clubs'::regclass
    ) THEN
        ALTER TABLE clubs ADD CONSTRAINT clubs_lifecycle_status_ck
            CHECK (lifecycle_status IN ('draft', 'active', 'paused', 'archived'));
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'clubs_lifecycle_dates_ck'
          AND conrelid = 'clubs'::regclass
    ) THEN
        ALTER TABLE clubs ADD CONSTRAINT clubs_lifecycle_dates_ck
            CHECK (ends_on IS NULL OR starts_on IS NULL OR ends_on >= starts_on);
    END IF;
END
$$;

-- Canonical units already represented by the bot and the public landing.
-- `ON CONFLICT` upgrades legacy rows in place and therefore keeps their IDs,
-- subscriptions and public URLs stable.
INSERT INTO clubs (
    community_id, name, slug, title, description, chat_link, status,
    unit_type, lifecycle_status, canonical_url, logo_url
)
SELECT community.id, seed.slug, seed.slug, seed.title, '', '', 'published',
       seed.unit_type, 'active', seed.canonical_url, seed.logo_url
FROM communities AS community
CROSS JOIN (
    VALUES
        ('itam', 'ITAM', 'platform_unit', 'https://itatmisis.ru/', NULL),
        ('hack_club', 'Хакатон-клуб НИТУ МИСИС', 'club',
            'https://itatmisis.ru/', 'https://itatmisis.ru/images/hackClub.svg'),
        ('design_club', 'Дизайн-клуб', 'club',
            'https://itatmisis.ru/', 'https://itatmisis.ru/images/design.svg'),
        ('gamedev_club', 'Геймдев-клуб', 'club',
            'https://itatmisis.ru/', 'https://itatmisis.ru/images/gamedev.svg'),
        ('ai_club', 'AI Knowledge Club', 'club',
            'https://itatmisis.ru/', 'https://itatmisis.ru/images/AI.svg'),
        ('robot_club', 'Клуб робототехники', 'club',
            'https://itatmisis.ru/', 'https://itatmisis.ru/images/robo.svg'),
        ('acm_club', 'ACM MISIS', 'club',
            'https://itatmisis.ru/', 'https://itatmisis.ru/images/acm.svg')
) AS seed(slug, title, unit_type, canonical_url, logo_url)
WHERE community.slug = 'itam'
ON CONFLICT (community_id, slug) DO UPDATE SET
    title = EXCLUDED.title,
    unit_type = EXCLUDED.unit_type,
    lifecycle_status = 'active',
    canonical_url = EXCLUDED.canonical_url,
    logo_url = COALESCE(EXCLUDED.logo_url, clubs.logo_url),
    updated_at = CURRENT_TIMESTAMP;

CREATE TABLE IF NOT EXISTS club_responsibles (
    club_id BIGINT NOT NULL REFERENCES clubs(id) ON DELETE RESTRICT,
    user_id BIGINT NOT NULL REFERENCES telegram_users(id) ON DELETE RESTRICT,
    responsibility TEXT NOT NULL DEFAULT 'lead'
        CHECK (responsibility IN ('lead', 'coordinator', 'editor')),
    starts_on DATE NOT NULL DEFAULT CURRENT_DATE,
    ends_on DATE,
    public_visible BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (club_id, user_id, responsibility, starts_on),
    CHECK (ends_on IS NULL OR ends_on >= starts_on)
);

-- A club-scoped editor can manage their own unit without receiving
-- community-wide content access.
ALTER TABLE community_role_assignments
    DROP CONSTRAINT IF EXISTS community_role_assignments_scope_type_check;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'community_role_assignments_scope_type_ck_v2'
          AND conrelid = 'community_role_assignments'::regclass
    ) THEN
        ALTER TABLE community_role_assignments
            ADD CONSTRAINT community_role_assignments_scope_type_ck_v2
            CHECK (scope_type IN (
                'platform', 'community', 'campaign', 'series', 'event', 'club'
            ));
    END IF;
END
$$;

CREATE TABLE IF NOT EXISTS role_access_reviews (
    id BIGSERIAL PRIMARY KEY,
    community_id BIGINT NOT NULL REFERENCES communities(id) ON DELETE CASCADE,
    reviewed_by BIGINT NOT NULL REFERENCES telegram_users(id) ON DELETE RESTRICT,
    reviewed_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    active_assignment_count INTEGER NOT NULL CHECK (active_assignment_count >= 0),
    note TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS partners (
    id BIGSERIAL PRIMARY KEY,
    community_id BIGINT NOT NULL REFERENCES communities(id) ON DELETE CASCADE,
    slug TEXT NOT NULL,
    title TEXT NOT NULL,
    partner_type TEXT NOT NULL DEFAULT 'organization'
        CHECK (partner_type IN (
            'organization', 'university_unit', 'company', 'community', 'other'
        )),
    url TEXT,
    status TEXT NOT NULL DEFAULT 'active'
        CHECK (status IN ('draft', 'active', 'archived')),
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (community_id, slug)
);

CREATE TABLE IF NOT EXISTS semesters (
    id BIGSERIAL PRIMARY KEY,
    community_id BIGINT NOT NULL REFERENCES communities(id) ON DELETE CASCADE,
    slug TEXT NOT NULL,
    title TEXT NOT NULL,
    starts_on DATE NOT NULL,
    ends_on DATE NOT NULL,
    status TEXT NOT NULL DEFAULT 'draft'
        CHECK (status IN ('draft', 'active', 'finished', 'archived')),
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (community_id, slug),
    CHECK (ends_on >= starts_on)
);

INSERT INTO semesters (
    community_id, slug, title, starts_on, ends_on, status
)
SELECT community.id, '2026-autumn', 'Осенний семестр 2026',
       DATE '2026-08-25', DATE '2026-12-31', 'active'
FROM communities AS community
WHERE community.slug = 'itam'
ON CONFLICT (community_id, slug) DO NOTHING;

CREATE TABLE IF NOT EXISTS activity_types (
    id BIGSERIAL PRIMARY KEY,
    community_id BIGINT NOT NULL REFERENCES communities(id) ON DELETE CASCADE,
    slug TEXT NOT NULL,
    title TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active'
        CHECK (status IN ('active', 'archived')),
    sort_order INTEGER NOT NULL DEFAULT 0,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (community_id, slug)
);

INSERT INTO activity_types (community_id, slug, title, sort_order)
SELECT community.id, seed.slug, seed.title, seed.sort_order
FROM communities AS community
CROSS JOIN (
    VALUES
        ('event', 'Мероприятие', 10),
        ('regular-meeting', 'Регулярная встреча', 20),
        ('course', 'Курс', 30),
        ('project', 'Проект', 40),
        ('competition', 'Соревнование', 50),
        ('trip', 'Поездка', 60),
        ('mentorship', 'Консультация или менторство', 70),
        ('educational-material', 'Образовательный материал', 80),
        ('external-announcement', 'Внешний анонс', 90),
        ('team-recruitment', 'Набор команды', 100),
        ('participation-support', 'Поддержка участия', 110)
) AS seed(slug, title, sort_order)
WHERE community.slug = 'itam'
ON CONFLICT (community_id, slug) DO UPDATE
SET title = EXCLUDED.title, sort_order = EXCLUDED.sort_order;

ALTER TABLE events
    ADD COLUMN IF NOT EXISTS activity_origin TEXT NOT NULL DEFAULT 'unknown',
    ADD COLUMN IF NOT EXISTS activity_type_id BIGINT REFERENCES activity_types(id),
    ADD COLUMN IF NOT EXISTS semester_id BIGINT REFERENCES semesters(id),
    ADD COLUMN IF NOT EXISTS capacity_unit TEXT NOT NULL DEFAULT 'people';

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'events_capacity_unit_ck'
          AND conrelid = 'events'::regclass
    ) THEN
        ALTER TABLE events ADD CONSTRAINT events_capacity_unit_ck
            CHECK (capacity_unit IN ('people', 'teams'));
    END IF;
END
$$;

ALTER TABLE event_series
    ADD COLUMN IF NOT EXISTS activity_origin TEXT NOT NULL DEFAULT 'unknown',
    ADD COLUMN IF NOT EXISTS activity_type_id BIGINT REFERENCES activity_types(id),
    ADD COLUMN IF NOT EXISTS semester_id BIGINT REFERENCES semesters(id);

ALTER TABLE knowledge_articles
    ADD COLUMN IF NOT EXISTS activity_origin TEXT NOT NULL DEFAULT 'unknown',
    ADD COLUMN IF NOT EXISTS activity_type_id BIGINT REFERENCES activity_types(id),
    ADD COLUMN IF NOT EXISTS semester_id BIGINT REFERENCES semesters(id);

DO $$
DECLARE
    relation_name TEXT;
BEGIN
    FOREACH relation_name IN ARRAY ARRAY['events', 'event_series', 'knowledge_articles']
    LOOP
        IF NOT EXISTS (
            SELECT 1 FROM pg_constraint
            WHERE conname = relation_name || '_activity_origin_ck'
              AND conrelid = relation_name::regclass
        ) THEN
            EXECUTE format(
                'ALTER TABLE %I ADD CONSTRAINT %I CHECK (activity_origin IN (''unknown'', ''own'', ''partner'', ''external''))',
                relation_name,
                relation_name || '_activity_origin_ck'
            );
        END IF;
    END LOOP;
END
$$;

CREATE TABLE IF NOT EXISTS activity_clubs (
    entity_type TEXT NOT NULL
        CHECK (entity_type IN ('event', 'series', 'article')),
    entity_id BIGINT NOT NULL,
    club_id BIGINT NOT NULL REFERENCES clubs(id) ON DELETE RESTRICT,
    relationship TEXT NOT NULL DEFAULT 'participant'
        CHECK (relationship IN ('lead', 'participant')),
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (entity_type, entity_id, club_id)
);

CREATE UNIQUE INDEX IF NOT EXISTS activity_clubs_one_lead_uidx
    ON activity_clubs (entity_type, entity_id)
    WHERE relationship = 'lead';

CREATE INDEX IF NOT EXISTS activity_clubs_club_idx
    ON activity_clubs (club_id, entity_type, entity_id);

CREATE TABLE IF NOT EXISTS activity_partners (
    entity_type TEXT NOT NULL
        CHECK (entity_type IN ('event', 'series', 'article')),
    entity_id BIGINT NOT NULL,
    partner_id BIGINT NOT NULL REFERENCES partners(id) ON DELETE RESTRICT,
    relationship TEXT NOT NULL DEFAULT 'partner',
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (entity_type, entity_id, partner_id)
);

-- Existing native club cards become the first canonical attribution links.
INSERT INTO activity_clubs (entity_type, entity_id, club_id, relationship)
SELECT 'article', article.id, club.id, 'lead'
FROM knowledge_articles AS article
JOIN clubs AS club
  ON article.entity_type = 'club'
 AND article.entity_id = club.id
ON CONFLICT (entity_type, entity_id, club_id) DO UPDATE
SET relationship = 'lead';

-- Carry attribution from an attributed series to its events. Editors can
-- override this later without changing public URLs.
INSERT INTO activity_clubs (entity_type, entity_id, club_id, relationship)
SELECT 'event', event.id, link.club_id, link.relationship
FROM events AS event
JOIN activity_clubs AS link
  ON link.entity_type = 'series'
 AND link.entity_id = event.series_id
ON CONFLICT (entity_type, entity_id, club_id) DO NOTHING;

CREATE TABLE IF NOT EXISTS user_attributions (
    user_id BIGINT PRIMARY KEY REFERENCES telegram_users(id) ON DELETE CASCADE,
    first_source TEXT,
    first_medium TEXT,
    first_campaign TEXT,
    first_content TEXT,
    first_delivery_id TEXT,
    first_seen_at TIMESTAMP WITH TIME ZONE,
    current_source TEXT,
    current_medium TEXT,
    current_campaign TEXT,
    current_content TEXT,
    current_delivery_id TEXT,
    current_seen_at TIMESTAMP WITH TIME ZONE,
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP
);

ALTER TABLE analytics_events
    ADD COLUMN IF NOT EXISTS schema_version SMALLINT NOT NULL DEFAULT 1,
    ADD COLUMN IF NOT EXISTS source TEXT,
    ADD COLUMN IF NOT EXISTS medium TEXT,
    ADD COLUMN IF NOT EXISTS attribution_campaign TEXT,
    ADD COLUMN IF NOT EXISTS content TEXT,
    ADD COLUMN IF NOT EXISTS delivery_id TEXT;

ALTER TABLE analytics_events
    ADD COLUMN IF NOT EXISTS campaign_id BIGINT REFERENCES campaigns(id) ON DELETE SET NULL,
    ADD COLUMN IF NOT EXISTS occurrence_id BIGINT REFERENCES event_occurrences(id) ON DELETE SET NULL,
    ADD COLUMN IF NOT EXISTS series_id BIGINT REFERENCES event_series(id) ON DELETE SET NULL,
    ADD COLUMN IF NOT EXISTS club_id BIGINT REFERENCES clubs(id) ON DELETE SET NULL,
    ADD COLUMN IF NOT EXISTS article_id BIGINT REFERENCES knowledge_articles(id) ON DELETE SET NULL;

CREATE INDEX IF NOT EXISTS analytics_events_attribution_idx
    ON analytics_events (
        source, attribution_campaign, event_name, occurred_at DESC
    );

CREATE TABLE IF NOT EXISTS analytics_rejections (
    event_name TEXT NOT NULL,
    reason TEXT NOT NULL,
    rejected_on DATE NOT NULL DEFAULT CURRENT_DATE,
    rejected_count BIGINT NOT NULL DEFAULT 1,
    last_rejected_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (event_name, reason, rejected_on)
);

CREATE TABLE IF NOT EXISTS broadcast_test_groups (
    id BIGSERIAL PRIMARY KEY,
    community_id BIGINT NOT NULL REFERENCES communities(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    created_by BIGINT REFERENCES telegram_users(id) ON DELETE SET NULL,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (community_id, title)
);

CREATE TABLE IF NOT EXISTS broadcast_test_group_members (
    group_id BIGINT NOT NULL REFERENCES broadcast_test_groups(id) ON DELETE CASCADE,
    user_id BIGINT NOT NULL REFERENCES telegram_users(id) ON DELETE CASCADE,
    PRIMARY KEY (group_id, user_id)
);

CREATE TABLE IF NOT EXISTS broadcast_previews (
    id TEXT PRIMARY KEY,
    created_by BIGINT NOT NULL REFERENCES telegram_users(id) ON DELETE CASCADE,
    audience TEXT NOT NULL,
    filters JSONB NOT NULL DEFAULT '{}'::jsonb,
    filter_hash TEXT NOT NULL,
    recipient_count INTEGER NOT NULL CHECK (recipient_count >= 0),
    excluded_count INTEGER NOT NULL DEFAULT 0 CHECK (excluded_count >= 0),
    calculated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    expires_at TIMESTAMP WITH TIME ZONE NOT NULL,
    consumed_at TIMESTAMP WITH TIME ZONE,
    CHECK (expires_at > calculated_at)
);

CREATE INDEX IF NOT EXISTS broadcast_previews_actor_idx
    ON broadcast_previews (created_by, calculated_at DESC);

ALTER TABLE broadcasts
    ADD COLUMN IF NOT EXISTS preview_id TEXT REFERENCES broadcast_previews(id),
    ADD COLUMN IF NOT EXISTS idempotency_key TEXT,
    ADD COLUMN IF NOT EXISTS is_test BOOLEAN NOT NULL DEFAULT FALSE;

CREATE UNIQUE INDEX IF NOT EXISTS broadcasts_actor_idempotency_uidx
    ON broadcasts (created_by, idempotency_key)
    WHERE idempotency_key IS NOT NULL;

CREATE TABLE IF NOT EXISTS privacy_requests (
    id BIGSERIAL PRIMARY KEY,
    user_id BIGINT NOT NULL REFERENCES telegram_users(id) ON DELETE CASCADE,
    request_type TEXT NOT NULL CHECK (request_type IN (
        'access', 'correction', 'deletion', 'attendance_appeal'
    )),
    subject_id BIGINT,
    request_message TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'submitted'
        CHECK (status IN ('submitted', 'in_progress', 'completed', 'rejected')),
    handled_by BIGINT REFERENCES telegram_users(id) ON DELETE SET NULL,
    resolution_note TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    completed_at TIMESTAMP WITH TIME ZONE
);

CREATE UNIQUE INDEX IF NOT EXISTS privacy_requests_one_active_uidx
    ON privacy_requests (user_id, request_type, COALESCE(subject_id, 0))
    WHERE status IN ('submitted', 'in_progress');

CREATE TABLE IF NOT EXISTS retention_policies (
    data_class TEXT PRIMARY KEY,
    retention_days INTEGER CHECK (retention_days IS NULL OR retention_days > 0),
    legal_basis TEXT NOT NULL DEFAULT '',
    approved_by BIGINT REFERENCES telegram_users(id) ON DELETE SET NULL,
    approved_at TIMESTAMP WITH TIME ZONE,
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS retention_runs (
    id BIGSERIAL PRIMARY KEY,
    data_class TEXT NOT NULL REFERENCES retention_policies(data_class) ON DELETE RESTRICT,
    mode TEXT NOT NULL CHECK (mode IN ('dry_run', 'apply')),
    candidate_count INTEGER NOT NULL CHECK (candidate_count >= 0),
    affected_count INTEGER NOT NULL DEFAULT 0 CHECK (affected_count >= 0),
    status TEXT NOT NULL CHECK (status IN ('completed', 'blocked')),
    detail TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP
);

INSERT INTO retention_policies (data_class, retention_days, legal_basis)
VALUES
    ('analytics_events', NULL, 'Ожидает утверждения владельцем данных'),
    ('web_sessions', NULL, 'Ожидает утверждения владельцем данных'),
    ('broadcast_delivery_errors', NULL, 'Ожидает утверждения владельцем данных'),
    ('attendance_records', NULL, 'Не удалять до отдельного решения владельца'),
    ('points_ledger', NULL, 'Не удалять до отдельного решения владельца'),
    ('admin_audit_log', NULL, 'Не удалять до отдельного решения владельца')
ON CONFLICT (data_class) DO NOTHING;

INSERT INTO knowledge_articles (
    section_id, slug, article_type, title, summary, body,
    status, catalog_visible, published_at
)
SELECT section.id, 'privacy', 'help', 'Конфиденциальность и данные',
       'Какие данные хранит ITAM Community Platform и как запросить доступ, исправление или удаление.',
       E'# Конфиденциальность и данные\n\n## Что и зачем хранится\n\nITAM Community Platform использует ваш Telegram ID, имя и username для безопасного входа и связи функций приложения с ботом. По вашему действию сохраняются планы и заявки для организации участия, подписки для выбранных уведомлений, подтверждённые посещения и баллы для истории фестиваля, а также настройки профиля. Административные изменения записываются в журнал аудита для разбора ошибок и спорных решений.\n\nПродуктовая аналитика принимает только ограниченный словарь технических событий. Мы не отправляем туда Telegram initData, токен бота, тексты заявок или сообщений. Публичный профиль закрыт по умолчанию и включается только пользователем.\n\n## Кому доступны данные\n\nДоступ ограничен ролями команды: организатор видит только свои мероприятия и attendance, редактор — свой контент, аналитик — агрегированные показатели, а владелец и администратор платформы управляют доступами и запросами о данных. Назначения ролей и чувствительные действия проходят аудит и периодическую ревизию.\n\n## Срок хранения\n\nСроки web-сессий, технической аналитики и ошибок доставки задаются отдельной утверждённой политикой. Пока владелец данных не утвердил конкретный срок, автоматическое удаление для этого класса не запускается. Подтверждённые посещения, журнал баллов и административный аудит не удаляются автоматически без отдельного решения владельца данных.\n\n## Как обратиться\n\nВ разделе «Профиль» можно создать запрос на доступ к данным, исправление или удаление и видеть его статус. Также можно написать в [@itatmisis_bot](https://t.me/itatmisis_bot). Удаление выполняется после проверки запроса и с учётом данных, которые нужно сохранить для целостности посещений, баллов, аудита или законных обязательств.',
       'published', TRUE, CURRENT_TIMESTAMP
FROM knowledge_sections AS section
JOIN communities AS community ON community.id = section.community_id
WHERE community.slug = 'itam' AND section.slug = 'help'
ON CONFLICT (section_id, slug) DO UPDATE SET
    title = EXCLUDED.title,
    summary = EXCLUDED.summary,
    body = EXCLUDED.body,
    status = 'published',
    catalog_visible = TRUE,
    updated_at = CURRENT_TIMESTAMP;

UPDATE knowledge_articles AS article
SET body = article.body
        || E'\n\n## Спорное посещение или баллы\n\nВ профиле можно отправить апелляцию, указав ID занятия и описание ситуации. Ответственный сверит attendance, журнал баллов и аудит; решение и комментарий останутся в статусе запроса.',
    updated_at = CURRENT_TIMESTAMP
FROM knowledge_sections AS section
JOIN communities AS community ON community.id = section.community_id
WHERE article.section_id = section.id
  AND community.slug = 'itam'
  AND article.slug = 'privacy'
  AND article.body NOT LIKE '%## Спорное посещение или баллы%';
