UPDATE onboarding_challenges
SET reward_title = 'стикеры ITAM',
    updated_at = CURRENT_TIMESTAMP
WHERE community_id = (
    SELECT id FROM communities WHERE slug = 'itam' LIMIT 1
)
  AND slug = 'first-day-2026'
  AND reward_title = 'Набор стикеров ITAM';
