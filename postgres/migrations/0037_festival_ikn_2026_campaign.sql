INSERT INTO campaigns (
    community_id,
    slug,
    title,
    description,
    starts_at,
    ends_at,
    status,
    leaderboard_enabled
)
SELECT
    community.id,
    'festival-ikn-2026',
    'Фестиваль Института компьютерных наук',
    'Две недели встреч, митапов, интенсивов и соревнований клубов ITAM.',
    TIMESTAMPTZ '2026-09-07 00:00:00+03',
    TIMESTAMPTZ '2026-09-28 00:00:00+03',
    'published',
    TRUE
FROM communities AS community
WHERE community.slug = 'itam'
ON CONFLICT (community_id, slug) DO UPDATE SET
    title = EXCLUDED.title,
    description = EXCLUDED.description,
    starts_at = EXCLUDED.starts_at,
    ends_at = EXCLUDED.ends_at,
    status = EXCLUDED.status,
    leaderboard_enabled = EXCLUDED.leaderboard_enabled,
    updated_at = CURRENT_TIMESTAMP;

UPDATE events AS event
SET
    campaign_id = campaign.id,
    updated_at = CURRENT_TIMESTAMP
FROM campaigns AS campaign
JOIN communities AS community ON community.id = campaign.community_id
WHERE community.slug = 'itam'
  AND campaign.slug = 'festival-ikn-2026'
  AND event.community_id = community.id
  AND event.slug IN (
      'den-ikn-2026',
      'robo-movie-night-2026',
      'career-code-2026',
      'short-hack-2026',
      'acm-demo-day-2026',
      'aikc-meetup-2026',
      'design-day-2026',
      'ctf-meeting-2026',
      'cplusplus-intensive-2026',
      'course-opening-2026',
      'game-jam-2026'
  );
