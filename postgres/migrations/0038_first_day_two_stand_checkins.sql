UPDATE onboarding_challenges AS challenge
SET
    required_stand_checkins = 2,
    updated_at = CURRENT_TIMESTAMP
FROM communities AS community
WHERE challenge.community_id = community.id
  AND community.slug = 'itam'
  AND challenge.slug = 'first-day-2026';
