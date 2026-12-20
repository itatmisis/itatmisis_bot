-- Migration 0040 added the reusable application form to ShortHack, but the
-- legacy event itself still had the incompatible "open" participation policy.
-- Keep applications unlimited until organizers explicitly configure a quota.
UPDATE events
SET participation_policy = 'application',
    capacity = NULL,
    capacity_unit = 'people',
    approval_required = TRUE,
    team_registration_enabled = FALSE,
    waitlist_enabled = FALSE,
    updated_at = CURRENT_TIMESTAMP
WHERE (lower(title) IN ('шортхак', 'short hack', 'short hackathon')
       OR slug IN ('short-hack', 'short-hack-2026', 'shorthack'))
  AND participation_policy = 'open'
  AND jsonb_array_length(application_form) > 0;
