-- Production observability and indexes for the case-insensitive substring
-- searches used by the public directory and administration screens.
CREATE EXTENSION IF NOT EXISTS pg_stat_statements;
CREATE EXTENSION IF NOT EXISTS pg_trgm;

CREATE INDEX IF NOT EXISTS telegram_users_username_trgm_idx
    ON telegram_users USING GIN (COALESCE(username, '') gin_trgm_ops);
CREATE INDEX IF NOT EXISTS telegram_users_first_name_trgm_idx
    ON telegram_users USING GIN (COALESCE(first_name, '') gin_trgm_ops);
CREATE INDEX IF NOT EXISTS telegram_users_last_name_trgm_idx
    ON telegram_users USING GIN (COALESCE(last_name, '') gin_trgm_ops);

CREATE INDEX IF NOT EXISTS profiles_fio_trgm_idx
    ON profiles USING GIN (COALESCE(fio, '') gin_trgm_ops);
CREATE INDEX IF NOT EXISTS profiles_educational_group_trgm_idx
    ON profiles USING GIN (COALESCE(educational_group, '') gin_trgm_ops);
CREATE INDEX IF NOT EXISTS profiles_bio_trgm_idx
    ON profiles USING GIN (COALESCE(bio, '') gin_trgm_ops);

CREATE INDEX IF NOT EXISTS mentors_display_name_trgm_idx
    ON mentors USING GIN (display_name gin_trgm_ops);
CREATE INDEX IF NOT EXISTS mentors_headline_trgm_idx
    ON mentors USING GIN (headline gin_trgm_ops);

CREATE INDEX IF NOT EXISTS knowledge_articles_title_trgm_idx
    ON knowledge_articles USING GIN (title gin_trgm_ops);
CREATE INDEX IF NOT EXISTS knowledge_articles_summary_trgm_idx
    ON knowledge_articles USING GIN (summary gin_trgm_ops);

CREATE INDEX IF NOT EXISTS club_page_members_title_trgm_idx
    ON club_page_members USING GIN (title gin_trgm_ops);
CREATE INDEX IF NOT EXISTS clubs_name_trgm_idx
    ON clubs USING GIN (name gin_trgm_ops);

-- Existing originals remain available for rollback, while both the Mini App
-- and the public site start requesting compact, immutable variants.
UPDATE mentors
SET photo_url = regexp_replace(
        photo_url,
        '^https://info\.itatmisis\.ru/mentor-photos/([^/?]+)\.(webp|png|jpg)(\?.*)?$',
        'https://info.itatmisis.ru/mentor-photos/optimized/\1.webp'
    ),
    updated_at = CURRENT_TIMESTAMP
WHERE photo_url ~ '^https://info\.itatmisis\.ru/mentor-photos/[^/?]+\.(webp|png|jpg)(\?.*)?$';

UPDATE knowledge_articles
SET cover_image_url = regexp_replace(
        cover_image_url,
        '^https://info\.itatmisis\.ru/showcase-assets/([^/?]+)\.(webp|png|jpg)(\?.*)?$',
        'https://info.itatmisis.ru/showcase-assets/optimized/\1.webp'
    ),
    updated_at = CURRENT_TIMESTAMP
WHERE cover_image_url ~ '^https://info\.itatmisis\.ru/showcase-assets/[^/?]+\.(webp|png|jpg)(\?.*)?$';
