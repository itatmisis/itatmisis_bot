-- A single media-chat binding is discovered explicitly by a platform owner.
-- The platform chat itself is configured separately through the environment.
CREATE TABLE bot_short_link_chats (
    kind TEXT PRIMARY KEY CHECK (kind = 'media'),
    chat_id BIGINT NOT NULL CHECK (chat_id < 0),
    configured_by BIGINT NOT NULL REFERENCES telegram_users(id),
    configured_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    title VARCHAR(255) NOT NULL
);
