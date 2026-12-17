-- Community Platform core schema.
-- This migration is intentionally additive: legacy bot tables remain available
-- during the bot-to-Mini-App compatibility period.

CREATE TABLE IF NOT EXISTS communities (
    id BIGSERIAL PRIMARY KEY,
    slug TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    timezone TEXT NOT NULL DEFAULT 'Europe/Moscow',
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP
);

INSERT INTO communities (slug, name)
VALUES ('itam', 'ITAM')
ON CONFLICT (slug) DO NOTHING;

ALTER TABLE clubs
    ADD COLUMN IF NOT EXISTS community_id BIGINT REFERENCES communities(id),
    ADD COLUMN IF NOT EXISTS slug TEXT,
    ADD COLUMN IF NOT EXISTS status TEXT NOT NULL DEFAULT 'published',
    ADD COLUMN IF NOT EXISTS updated_at TIMESTAMP WITH TIME ZONE
        NOT NULL DEFAULT CURRENT_TIMESTAMP;

UPDATE clubs
SET community_id = (SELECT id FROM communities WHERE slug = 'itam')
WHERE community_id IS NULL;

UPDATE clubs
SET slug = name
WHERE slug IS NULL;

ALTER TABLE clubs ALTER COLUMN community_id SET NOT NULL;
ALTER TABLE clubs ALTER COLUMN slug SET NOT NULL;
ALTER TABLE clubs ALTER COLUMN community_id SET DEFAULT 1;

CREATE OR REPLACE FUNCTION set_legacy_club_defaults()
RETURNS TRIGGER AS $$
BEGIN
    IF NEW.slug IS NULL OR NEW.slug = '' THEN
        NEW.slug := NEW.name;
    END IF;
    IF NEW.community_id IS NULL THEN
        SELECT id INTO NEW.community_id
        FROM communities
        WHERE slug = 'itam';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS clubs_legacy_defaults_trigger ON clubs;
CREATE TRIGGER clubs_legacy_defaults_trigger
BEFORE INSERT ON clubs
FOR EACH ROW
EXECUTE FUNCTION set_legacy_club_defaults();

CREATE UNIQUE INDEX IF NOT EXISTS clubs_community_slug_uidx
    ON clubs (community_id, slug);

CREATE TABLE IF NOT EXISTS campaigns (
    id BIGSERIAL PRIMARY KEY,
    community_id BIGINT NOT NULL REFERENCES communities(id) ON DELETE CASCADE,
    slug TEXT NOT NULL,
    title TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    starts_at TIMESTAMP WITH TIME ZONE NOT NULL,
    ends_at TIMESTAMP WITH TIME ZONE NOT NULL,
    status TEXT NOT NULL DEFAULT 'draft'
        CHECK (status IN ('draft', 'published', 'active', 'finished', 'archived')),
    leaderboard_enabled BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (community_id, slug),
    CHECK (ends_at > starts_at)
);

CREATE TABLE IF NOT EXISTS event_series (
    id BIGSERIAL PRIMARY KEY,
    community_id BIGINT NOT NULL REFERENCES communities(id) ON DELETE CASCADE,
    slug TEXT NOT NULL,
    title TEXT NOT NULL,
    summary TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL DEFAULT '',
    series_type TEXT NOT NULL DEFAULT 'course'
        CHECK (series_type IN ('course', 'club', 'program')),
    status TEXT NOT NULL DEFAULT 'draft'
        CHECK (status IN ('draft', 'published', 'archived')),
    teacher_user_id BIGINT REFERENCES telegram_users(id) ON DELETE SET NULL,
    chat_url TEXT,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (community_id, slug)
);

CREATE TABLE IF NOT EXISTS events (
    id BIGSERIAL PRIMARY KEY,
    community_id BIGINT NOT NULL REFERENCES communities(id) ON DELETE CASCADE,
    campaign_id BIGINT REFERENCES campaigns(id) ON DELETE SET NULL,
    series_id BIGINT REFERENCES event_series(id) ON DELETE SET NULL,
    slug TEXT NOT NULL,
    title TEXT NOT NULL,
    summary TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL DEFAULT '',
    event_type TEXT NOT NULL DEFAULT 'event',
    participation_policy TEXT NOT NULL DEFAULT 'open'
        CHECK (participation_policy IN ('open', 'application', 'limited')),
    capacity INTEGER CHECK (capacity IS NULL OR capacity > 0),
    approval_required BOOLEAN NOT NULL DEFAULT FALSE,
    team_registration_enabled BOOLEAN NOT NULL DEFAULT FALSE,
    waitlist_enabled BOOLEAN NOT NULL DEFAULT FALSE,
    base_points INTEGER NOT NULL DEFAULT 1 CHECK (base_points >= 0),
    bonus_points_limit INTEGER NOT NULL DEFAULT 0 CHECK (bonus_points_limit >= 0),
    status TEXT NOT NULL DEFAULT 'draft'
        CHECK (status IN ('draft', 'published', 'cancelled', 'archived')),
    published_at TIMESTAMP WITH TIME ZONE,
    created_by BIGINT REFERENCES telegram_users(id) ON DELETE SET NULL,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (community_id, slug)
);

CREATE INDEX IF NOT EXISTS events_campaign_status_idx
    ON events (campaign_id, status);
CREATE INDEX IF NOT EXISTS events_series_status_idx
    ON events (series_id, status);

CREATE TABLE IF NOT EXISTS event_occurrences (
    id BIGSERIAL PRIMARY KEY,
    event_id BIGINT NOT NULL REFERENCES events(id) ON DELETE CASCADE,
    starts_at TIMESTAMP WITH TIME ZONE NOT NULL,
    ends_at TIMESTAMP WITH TIME ZONE NOT NULL,
    place_name TEXT NOT NULL DEFAULT '',
    place_details TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'scheduled'
        CHECK (status IN ('scheduled', 'moved', 'cancelled', 'completed')),
    change_note TEXT,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CHECK (ends_at > starts_at)
);

CREATE INDEX IF NOT EXISTS event_occurrences_schedule_idx
    ON event_occurrences (starts_at, status);

ALTER TABLE profiles
    ADD COLUMN IF NOT EXISTS bio TEXT,
    ADD COLUMN IF NOT EXISTS communication_topics TEXT[] NOT NULL DEFAULT '{}',
    ADD COLUMN IF NOT EXISTS public_profile BOOLEAN NOT NULL DEFAULT FALSE,
    ADD COLUMN IF NOT EXISTS public_achievements BOOLEAN NOT NULL DEFAULT TRUE;

CREATE TABLE IF NOT EXISTS community_role_assignments (
    id BIGSERIAL PRIMARY KEY,
    user_id BIGINT NOT NULL REFERENCES telegram_users(id) ON DELETE CASCADE,
    role TEXT NOT NULL CHECK (role IN (
        'owner', 'platform_admin', 'community_manager', 'content_editor',
        'event_organizer', 'course_editor', 'analyst'
    )),
    scope_type TEXT NOT NULL DEFAULT 'community'
        CHECK (scope_type IN ('platform', 'community', 'campaign', 'series', 'event')),
    scope_id BIGINT,
    granted_by BIGINT REFERENCES telegram_users(id) ON DELETE SET NULL,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE UNIQUE INDEX IF NOT EXISTS community_role_assignment_uidx
    ON community_role_assignments (
        user_id,
        role,
        scope_type,
        COALESCE(scope_id, 0)
    );

CREATE INDEX IF NOT EXISTS community_role_assignment_user_idx
    ON community_role_assignments (user_id, scope_type, scope_id);

CREATE TABLE IF NOT EXISTS event_plans (
    occurrence_id BIGINT NOT NULL REFERENCES event_occurrences(id) ON DELETE CASCADE,
    user_id BIGINT NOT NULL REFERENCES telegram_users(id) ON DELETE CASCADE,
    reminder_enabled BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (occurrence_id, user_id)
);

CREATE INDEX IF NOT EXISTS event_plans_user_idx
    ON event_plans (user_id, created_at DESC);

CREATE TABLE IF NOT EXISTS content_subscriptions (
    user_id BIGINT NOT NULL REFERENCES telegram_users(id) ON DELETE CASCADE,
    target_type TEXT NOT NULL CHECK (target_type IN ('club', 'series', 'article')),
    target_id BIGINT NOT NULL,
    notifications_enabled BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (user_id, target_type, target_id)
);

INSERT INTO content_subscriptions (user_id, target_type, target_id)
SELECT subscriptions.id, 'club', clubs.id
FROM subscriptions
JOIN LATERAL (
    VALUES
        ('hack_club', subscriptions.hack_club),
        ('design_club', subscriptions.design_club),
        ('gamedev_club', subscriptions.gamedev_club),
        ('ai_club', subscriptions.ai_club),
        ('robot_club', subscriptions.robot_club),
        ('acm_club', subscriptions.acm_club)
) AS legacy_subscription(club_name, subscribed) ON legacy_subscription.subscribed
JOIN clubs ON clubs.name = legacy_subscription.club_name
ON CONFLICT DO NOTHING;

CREATE TABLE IF NOT EXISTS event_teams (
    id BIGSERIAL PRIMARY KEY,
    event_id BIGINT NOT NULL REFERENCES events(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    captain_user_id BIGINT NOT NULL REFERENCES telegram_users(id) ON DELETE RESTRICT,
    status TEXT NOT NULL DEFAULT 'forming'
        CHECK (status IN ('forming', 'submitted', 'approved', 'rejected', 'withdrawn')),
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (event_id, name)
);

CREATE TABLE IF NOT EXISTS event_team_members (
    team_id BIGINT NOT NULL REFERENCES event_teams(id) ON DELETE CASCADE,
    user_id BIGINT NOT NULL REFERENCES telegram_users(id) ON DELETE CASCADE,
    joined_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (team_id, user_id)
);

CREATE TABLE IF NOT EXISTS event_applications (
    id BIGSERIAL PRIMARY KEY,
    event_id BIGINT NOT NULL REFERENCES events(id) ON DELETE CASCADE,
    user_id BIGINT NOT NULL REFERENCES telegram_users(id) ON DELETE CASCADE,
    team_id BIGINT REFERENCES event_teams(id) ON DELETE SET NULL,
    application_type TEXT NOT NULL DEFAULT 'individual'
        CHECK (application_type IN ('individual', 'team')),
    status TEXT NOT NULL DEFAULT 'submitted'
        CHECK (status IN (
            'submitted', 'approved', 'waitlisted', 'rejected', 'withdrawn'
        )),
    note TEXT NOT NULL DEFAULT '',
    reviewed_by BIGINT REFERENCES telegram_users(id) ON DELETE SET NULL,
    reviewed_at TIMESTAMP WITH TIME ZONE,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (event_id, user_id)
);

CREATE INDEX IF NOT EXISTS event_applications_review_idx
    ON event_applications (event_id, status, created_at);

CREATE TABLE IF NOT EXISTS attendance_sessions (
    id BIGSERIAL PRIMARY KEY,
    occurrence_id BIGINT NOT NULL REFERENCES event_occurrences(id) ON DELETE CASCADE,
    status TEXT NOT NULL DEFAULT 'open'
        CHECK (status IN ('open', 'closed')),
    challenge_version INTEGER NOT NULL DEFAULT 1,
    challenge_nonce TEXT NOT NULL,
    opened_by BIGINT REFERENCES telegram_users(id) ON DELETE SET NULL,
    opened_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    closes_at TIMESTAMP WITH TIME ZONE NOT NULL,
    closed_at TIMESTAMP WITH TIME ZONE,
    CHECK (closes_at > opened_at)
);

CREATE UNIQUE INDEX IF NOT EXISTS attendance_sessions_one_open_uidx
    ON attendance_sessions (occurrence_id)
    WHERE status = 'open';

CREATE TABLE IF NOT EXISTS attendance_records (
    id BIGSERIAL PRIMARY KEY,
    occurrence_id BIGINT NOT NULL REFERENCES event_occurrences(id) ON DELETE CASCADE,
    user_id BIGINT NOT NULL REFERENCES telegram_users(id) ON DELETE CASCADE,
    session_id BIGINT REFERENCES attendance_sessions(id) ON DELETE SET NULL,
    source TEXT NOT NULL CHECK (source IN ('self_qr', 'manual', 'import')),
    status TEXT NOT NULL DEFAULT 'confirmed'
        CHECK (status IN ('confirmed', 'revoked')),
    checked_in_by BIGINT REFERENCES telegram_users(id) ON DELETE SET NULL,
    checked_in_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    revoked_by BIGINT REFERENCES telegram_users(id) ON DELETE SET NULL,
    revoked_at TIMESTAMP WITH TIME ZONE,
    revoke_reason TEXT,
    UNIQUE (occurrence_id, user_id)
);

CREATE INDEX IF NOT EXISTS attendance_records_user_idx
    ON attendance_records (user_id, checked_in_at DESC);

CREATE TABLE IF NOT EXISTS points_ledger (
    id BIGSERIAL PRIMARY KEY,
    user_id BIGINT NOT NULL REFERENCES telegram_users(id) ON DELETE CASCADE,
    campaign_id BIGINT REFERENCES campaigns(id) ON DELETE SET NULL,
    event_id BIGINT REFERENCES events(id) ON DELETE SET NULL,
    occurrence_id BIGINT REFERENCES event_occurrences(id) ON DELETE SET NULL,
    delta INTEGER NOT NULL CHECK (delta <> 0),
    reason TEXT NOT NULL,
    source_type TEXT NOT NULL CHECK (source_type IN (
        'attendance', 'event_bonus', 'achievement', 'reversal', 'manual_adjustment'
    )),
    source_id TEXT NOT NULL,
    created_by BIGINT REFERENCES telegram_users(id) ON DELETE SET NULL,
    reversed_entry_id BIGINT REFERENCES points_ledger(id) ON DELETE SET NULL,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (user_id, source_type, source_id)
);

CREATE INDEX IF NOT EXISTS points_ledger_campaign_rank_idx
    ON points_ledger (campaign_id, user_id);
CREATE INDEX IF NOT EXISTS points_ledger_user_created_idx
    ON points_ledger (user_id, created_at DESC);

CREATE TABLE IF NOT EXISTS web_sessions (
    id BIGSERIAL PRIMARY KEY,
    token_hash TEXT NOT NULL UNIQUE,
    user_id BIGINT NOT NULL REFERENCES telegram_users(id) ON DELETE CASCADE,
    expires_at TIMESTAMP WITH TIME ZONE NOT NULL,
    last_seen_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    revoked_at TIMESTAMP WITH TIME ZONE,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS web_sessions_user_active_idx
    ON web_sessions (user_id, expires_at)
    WHERE revoked_at IS NULL;

CREATE TABLE IF NOT EXISTS knowledge_sections (
    id BIGSERIAL PRIMARY KEY,
    community_id BIGINT NOT NULL REFERENCES communities(id) ON DELETE CASCADE,
    slug TEXT NOT NULL,
    title TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    sort_order INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'published'
        CHECK (status IN ('draft', 'published', 'archived')),
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (community_id, slug)
);

CREATE TABLE IF NOT EXISTS knowledge_articles (
    id BIGSERIAL PRIMARY KEY,
    section_id BIGINT NOT NULL REFERENCES knowledge_sections(id) ON DELETE CASCADE,
    slug TEXT NOT NULL,
    article_type TEXT NOT NULL DEFAULT 'help'
        CHECK (article_type IN ('club', 'course', 'opportunity', 'about', 'help')),
    title TEXT NOT NULL,
    summary TEXT NOT NULL DEFAULT '',
    body TEXT NOT NULL DEFAULT '',
    entity_type TEXT,
    entity_id BIGINT,
    status TEXT NOT NULL DEFAULT 'draft'
        CHECK (status IN ('draft', 'published', 'archived')),
    sort_order INTEGER NOT NULL DEFAULT 0,
    created_by BIGINT REFERENCES telegram_users(id) ON DELETE SET NULL,
    published_at TIMESTAMP WITH TIME ZONE,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (section_id, slug)
);

CREATE INDEX IF NOT EXISTS knowledge_articles_public_idx
    ON knowledge_articles (section_id, status, sort_order);

CREATE TABLE IF NOT EXISTS knowledge_article_links (
    id BIGSERIAL PRIMARY KEY,
    article_id BIGINT NOT NULL REFERENCES knowledge_articles(id) ON DELETE CASCADE,
    label TEXT NOT NULL,
    url TEXT NOT NULL,
    link_type TEXT NOT NULL DEFAULT 'external'
        CHECK (link_type IN ('external', 'chat', 'internal', 'showcase')),
    sort_order INTEGER NOT NULL DEFAULT 0,
    last_checked_at TIMESTAMP WITH TIME ZONE,
    last_status_code INTEGER,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (article_id, label, url)
);

INSERT INTO knowledge_sections (
    community_id, slug, title, description, sort_order, status
)
SELECT community.id, seed.slug, seed.title, seed.description, seed.sort_order, 'published'
FROM communities AS community
CROSS JOIN (
    VALUES
        ('clubs', 'Клубы', 'Сообщества и клубы ITAM', 10),
        ('courses', 'Курсы', 'Регулярные образовательные программы', 20),
        ('opportunities', 'Возможности', 'Проекты, стажировки и другие возможности', 30),
        ('about', 'О нас', 'Информация об ITAM и контакты', 40),
        ('help', 'Справка', 'Ответы на частые вопросы', 50)
) AS seed(slug, title, description, sort_order)
WHERE community.slug = 'itam'
ON CONFLICT (community_id, slug) DO NOTHING;

INSERT INTO knowledge_articles (
    section_id,
    slug,
    article_type,
    title,
    summary,
    body,
    entity_type,
    entity_id,
    status,
    published_at
)
SELECT
    section.id,
    club.slug,
    'club',
    club.name,
    LEFT(club.description, 500),
    club.description,
    'club',
    club.id,
    club.status,
    CURRENT_TIMESTAMP
FROM clubs AS club
JOIN knowledge_sections AS section
  ON section.community_id = club.community_id
 AND section.slug = 'clubs'
ON CONFLICT (section_id, slug) DO NOTHING;

INSERT INTO knowledge_article_links (article_id, label, url, link_type, sort_order)
SELECT article.id, 'Чат клуба', club.chat_link, 'chat', 0
FROM clubs AS club
JOIN knowledge_sections AS section
  ON section.community_id = club.community_id
 AND section.slug = 'clubs'
JOIN knowledge_articles AS article
  ON article.section_id = section.id
 AND article.entity_type = 'club'
 AND article.entity_id = club.id
WHERE club.chat_link <> ''
ON CONFLICT (article_id, label, url) DO NOTHING;

INSERT INTO knowledge_article_links (article_id, label, url, link_type, sort_order)
SELECT article.id, additional.button_name, additional.link, 'external', additional.id
FROM clubs_additional_links AS additional
JOIN clubs AS club ON club.id = additional.club_id
JOIN knowledge_sections AS section
  ON section.community_id = club.community_id
 AND section.slug = 'clubs'
JOIN knowledge_articles AS article
  ON article.section_id = section.id
 AND article.entity_type = 'club'
 AND article.entity_id = club.id
ON CONFLICT (article_id, label, url) DO NOTHING;

CREATE TABLE IF NOT EXISTS knowledge_article_revisions (
    id BIGSERIAL PRIMARY KEY,
    article_id BIGINT NOT NULL REFERENCES knowledge_articles(id) ON DELETE CASCADE,
    version INTEGER NOT NULL,
    snapshot JSONB NOT NULL,
    created_by BIGINT REFERENCES telegram_users(id) ON DELETE SET NULL,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (article_id, version)
);

CREATE TABLE IF NOT EXISTS analytics_events (
    id BIGSERIAL PRIMARY KEY,
    event_name TEXT NOT NULL,
    user_id BIGINT REFERENCES telegram_users(id) ON DELETE SET NULL,
    session_id BIGINT REFERENCES web_sessions(id) ON DELETE SET NULL,
    community_id BIGINT REFERENCES communities(id) ON DELETE SET NULL,
    entity_type TEXT,
    entity_id TEXT,
    properties JSONB NOT NULL DEFAULT '{}'::jsonb,
    occurred_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS analytics_events_name_time_idx
    ON analytics_events (event_name, occurred_at DESC);

CREATE TABLE IF NOT EXISTS achievement_definitions (
    id BIGSERIAL PRIMARY KEY,
    community_id BIGINT NOT NULL REFERENCES communities(id) ON DELETE CASCADE,
    slug TEXT NOT NULL,
    title TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    image_url TEXT,
    visibility TEXT NOT NULL DEFAULT 'public'
        CHECK (visibility IN ('public', 'private')),
    award_mode TEXT NOT NULL DEFAULT 'manual'
        CHECK (award_mode IN ('manual', 'automatic')),
    rule JSONB NOT NULL DEFAULT '{}'::jsonb,
    status TEXT NOT NULL DEFAULT 'draft'
        CHECK (status IN ('draft', 'published', 'archived')),
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (community_id, slug)
);

CREATE TABLE IF NOT EXISTS achievement_awards (
    id BIGSERIAL PRIMARY KEY,
    achievement_id BIGINT NOT NULL
        REFERENCES achievement_definitions(id) ON DELETE CASCADE,
    user_id BIGINT NOT NULL REFERENCES telegram_users(id) ON DELETE CASCADE,
    awarded_by BIGINT REFERENCES telegram_users(id) ON DELETE SET NULL,
    reason TEXT NOT NULL DEFAULT '',
    awarded_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    revoked_at TIMESTAMP WITH TIME ZONE,
    revoked_by BIGINT REFERENCES telegram_users(id) ON DELETE SET NULL,
    UNIQUE (achievement_id, user_id)
);
