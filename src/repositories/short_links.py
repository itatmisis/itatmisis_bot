from __future__ import annotations

import asyncpg


class MediaChatBindingConflict(ValueError):
    """The media-chat binding changed or needs explicit replacement approval."""

    def __init__(self, current_chat_id: int | None) -> None:
        super().__init__("Media chat replacement requires the current binding")
        self.current_chat_id = current_chat_id


def _telegram_id(value: int, *, negative: bool) -> None:
    if (
        isinstance(value, bool)
        or not isinstance(value, int)
        or not -(2**63) <= value < 2**63
        or (value >= 0 if negative else value <= 0)
    ):
        label = "chat_id" if negative else "actor_id"
        sign = "negative" if negative else "positive"
        raise ValueError(f"{label} must be a {sign} BIGINT")


class PostgresShortLinkChatRepository:
    def __init__(self, pool: asyncpg.Pool) -> None:
        self.pool = pool

    async def get_media_chat_id(self) -> int | None:
        return await self.pool.fetchval(
            "SELECT chat_id FROM bot_short_link_chats WHERE kind = 'media'"
        )

    async def set_media_chat(
        self,
        chat_id: int,
        actor_id: int,
        title: str,
        *,
        expected_current_chat_id: int | None = None,
    ) -> int | None:
        """Bind a chat and return its predecessor, preserving unconfirmed bindings.

        First registration and repeated registration of the same chat are safe
        without an expectation. Replacing another chat requires its current ID;
        the caller is responsible for owner authorization and confirmation.
        """
        _telegram_id(chat_id, negative=True)
        _telegram_id(actor_id, negative=False)
        if expected_current_chat_id is not None:
            _telegram_id(expected_current_chat_id, negative=True)
        if not isinstance(title, str) or len(title.strip()) > 255:
            raise ValueError("title must contain at most 255 characters")
        title = title.strip()

        async with self.pool.acquire() as connection:
            async with connection.transaction():
                # Row locks alone cannot serialize two first registrations when
                # the singleton row does not exist yet.
                await connection.execute(
                    "SELECT pg_advisory_xact_lock(hashtext('bot_short_link_chats.media'))"
                )
                previous_chat_id = await connection.fetchval(
                    """
                    SELECT chat_id FROM bot_short_link_chats
                    WHERE kind = 'media'
                    FOR UPDATE
                    """
                )
                if (
                    previous_chat_id != chat_id
                    and previous_chat_id != expected_current_chat_id
                ):
                    raise MediaChatBindingConflict(previous_chat_id)
                await connection.execute(
                    """
                    INSERT INTO bot_short_link_chats (
                        kind, chat_id, configured_by, title
                    )
                    VALUES ('media', $1, $2, $3)
                    ON CONFLICT (kind) DO UPDATE SET
                        chat_id = EXCLUDED.chat_id,
                        configured_by = EXCLUDED.configured_by,
                        configured_at = CURRENT_TIMESTAMP,
                        title = EXCLUDED.title
                    WHERE (
                        bot_short_link_chats.chat_id,
                        bot_short_link_chats.configured_by,
                        bot_short_link_chats.title
                    ) IS DISTINCT FROM (
                        EXCLUDED.chat_id, EXCLUDED.configured_by, EXCLUDED.title
                    )
                    """,
                    chat_id,
                    actor_id,
                    title,
                )
        return previous_chat_id
