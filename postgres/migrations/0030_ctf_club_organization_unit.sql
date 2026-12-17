-- Register the CTF club as a canonical organization unit so it can own events,
-- be selected as a co-organizer and participate in activity attribution.
INSERT INTO clubs (
    community_id, name, slug, title, description, chat_link, status,
    unit_type, lifecycle_status, canonical_url, logo_url
)
SELECT community.id, 'ctf_club', 'ctf_club', 'CTF-клуб', '', '', 'published',
       'club', 'active', NULL, NULL
FROM communities AS community
WHERE community.slug = 'itam'
ON CONFLICT (community_id, slug) DO UPDATE SET
    title = EXCLUDED.title,
    unit_type = 'club',
    lifecycle_status = 'active',
    status = 'published',
    updated_at = CURRENT_TIMESTAMP;
