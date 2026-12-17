-- Guided first-day route for new ITAM participants. The route reuses the
-- existing profile, subscription, plans and attendance data instead of
-- duplicating those business entities.

CREATE TABLE IF NOT EXISTS onboarding_challenges (
    id BIGSERIAL PRIMARY KEY,
    community_id BIGINT NOT NULL REFERENCES communities(id) ON DELETE CASCADE,
    campaign_id BIGINT REFERENCES campaigns(id) ON DELETE SET NULL,
    slug TEXT NOT NULL,
    title TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    reward_title TEXT NOT NULL DEFAULT '',
    starts_at TIMESTAMP WITH TIME ZONE NOT NULL,
    ends_at TIMESTAMP WITH TIME ZONE NOT NULL,
    status TEXT NOT NULL DEFAULT 'draft'
        CHECK (status IN ('draft', 'active', 'finished', 'archived')),
    require_profile_completed BOOLEAN NOT NULL DEFAULT TRUE,
    required_club_subscriptions INTEGER NOT NULL DEFAULT 1
        CHECK (required_club_subscriptions >= 0),
    required_article_views INTEGER NOT NULL DEFAULT 2
        CHECK (required_article_views >= 0),
    required_event_plans INTEGER NOT NULL DEFAULT 1
        CHECK (required_event_plans >= 0),
    required_stand_checkins INTEGER NOT NULL DEFAULT 3
        CHECK (required_stand_checkins >= 0),
    created_by BIGINT REFERENCES telegram_users(id) ON DELETE SET NULL,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (community_id, slug),
    CHECK (ends_at > starts_at)
);

CREATE INDEX IF NOT EXISTS onboarding_challenges_active_idx
    ON onboarding_challenges (community_id, status, starts_at, ends_at);

CREATE TABLE IF NOT EXISTS onboarding_participants (
    challenge_id BIGINT NOT NULL REFERENCES onboarding_challenges(id) ON DELETE CASCADE,
    user_id BIGINT NOT NULL REFERENCES telegram_users(id) ON DELETE CASCADE,
    source TEXT NOT NULL DEFAULT 'mini_app'
        CHECK (source IN ('bot_start', 'mini_app', 'admin')),
    enrolled_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    completed_at TIMESTAMP WITH TIME ZONE,
    reward_issued_at TIMESTAMP WITH TIME ZONE,
    reward_issued_by BIGINT REFERENCES telegram_users(id) ON DELETE SET NULL,
    PRIMARY KEY (challenge_id, user_id)
);

CREATE INDEX IF NOT EXISTS onboarding_participants_status_idx
    ON onboarding_participants (challenge_id, completed_at, reward_issued_at, enrolled_at);

CREATE TABLE IF NOT EXISTS onboarding_article_views (
    challenge_id BIGINT NOT NULL REFERENCES onboarding_challenges(id) ON DELETE CASCADE,
    user_id BIGINT NOT NULL REFERENCES telegram_users(id) ON DELETE CASCADE,
    article_id BIGINT NOT NULL REFERENCES knowledge_articles(id) ON DELETE CASCADE,
    viewed_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (challenge_id, user_id, article_id)
);

CREATE TABLE IF NOT EXISTS onboarding_challenge_stands (
    challenge_id BIGINT NOT NULL REFERENCES onboarding_challenges(id) ON DELETE CASCADE,
    event_id BIGINT NOT NULL REFERENCES events(id) ON DELETE CASCADE,
    club_id BIGINT NOT NULL REFERENCES clubs(id) ON DELETE RESTRICT,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (challenge_id, club_id),
    UNIQUE (challenge_id, event_id)
);

INSERT INTO campaigns (
    community_id, slug, title, description, starts_at, ends_at,
    status, leaderboard_enabled
)
SELECT community.id, 'first-day-2026', 'Первый день в ITAM',
       'Маршрут знакомства первокурсников с клубами и ITAM Community.',
       TIMESTAMPTZ '2026-08-31 00:00:00+03',
       TIMESTAMPTZ '2026-09-02 03:00:00+03',
       'draft', FALSE
FROM communities AS community
WHERE community.slug = 'itam'
ON CONFLICT (community_id, slug) DO UPDATE SET
    title = EXCLUDED.title,
    description = EXCLUDED.description,
    starts_at = EXCLUDED.starts_at,
    ends_at = EXCLUDED.ends_at,
    leaderboard_enabled = FALSE,
    updated_at = CURRENT_TIMESTAMP;

INSERT INTO onboarding_challenges (
    community_id, campaign_id, slug, title, description, reward_title,
    starts_at, ends_at, status, require_profile_completed,
    required_club_subscriptions, required_article_views,
    required_event_plans, required_stand_checkins
)
SELECT community.id, campaign.id, 'first-day-2026', 'Первый день в ITAM',
       'Познакомься с возможностями ITAM и пообщайся с тремя клубами.',
       'стикеры ITAM',
       TIMESTAMPTZ '2026-08-31 00:00:00+03',
       TIMESTAMPTZ '2026-09-02 03:00:00+03',
       'active', TRUE, 1, 2, 1, 3
FROM communities AS community
JOIN campaigns AS campaign
  ON campaign.community_id = community.id
 AND campaign.slug = 'first-day-2026'
WHERE community.slug = 'itam'
ON CONFLICT (community_id, slug) DO UPDATE SET
    campaign_id = EXCLUDED.campaign_id,
    title = EXCLUDED.title,
    description = EXCLUDED.description,
    reward_title = EXCLUDED.reward_title,
    starts_at = EXCLUDED.starts_at,
    ends_at = EXCLUDED.ends_at,
    status = EXCLUDED.status,
    require_profile_completed = EXCLUDED.require_profile_completed,
    required_club_subscriptions = EXCLUDED.required_club_subscriptions,
    required_article_views = EXCLUDED.required_article_views,
    required_event_plans = EXCLUDED.required_event_plans,
    required_stand_checkins = EXCLUDED.required_stand_checkins,
    updated_at = CURRENT_TIMESTAMP;
