from __future__ import annotations

import asyncpg

from repositories.subscriptions import CLUB_SUBSCRIPTION_COLUMNS

from .base import ClubRepositoryBase
from .models import ButtonLinks, ClubInfo


class ClubRepositoryPostgres(ClubRepositoryBase):
    def __init__(self, pool: asyncpg.Pool) -> None:
        self.pool = pool

    @staticmethod
    def _validate_club(club: str) -> str:
        if club not in CLUB_SUBSCRIPTION_COLUMNS:
            raise ValueError(f"Unknown club: {club}")
        return club

    async def get_club_info(self, club: str) -> ClubInfo | None:
        async with self.pool.acquire() as connection:
            row = await connection.fetchrow(
                """
                SELECT id, name, description, chat_link
                FROM clubs
                WHERE name = $1
                """,
                club,
            )
            if row is None:
                return None
            links = await connection.fetch(
                """
                SELECT button_name, link
                FROM clubs_additional_links
                WHERE club_id = $1
                ORDER BY id
                """,
                row["id"],
            )
        return ClubInfo(
            key_name=row["name"],
            description=row["description"],
            link=row["chat_link"],
            additional_links=[
                ButtonLinks(link["button_name"], link["link"]) for link in links
            ],
        )

    async def set_club_notifications(
        self, tg_id: int, subscribed: bool, club: str
    ) -> None:
        column = self._validate_club(club)
        await self.pool.execute(
            f"UPDATE subscriptions SET {column} = $1 WHERE id = $2",
            subscribed,
            tg_id,
        )

    async def get_club_notifications(self, tg_id: int, club: str) -> bool:
        column = self._validate_club(club)
        value = await self.pool.fetchval(
            f"SELECT {column} FROM subscriptions WHERE id = $1", tg_id
        )
        if value is None:
            raise ValueError(f"Subscriptions not found for user {tg_id}")
        return value

    async def get_club_subscribed(self, club: str) -> list[int]:
        column = self._validate_club(club)
        rows = await self.pool.fetch(
            f"SELECT id FROM subscriptions WHERE {column} = TRUE"
        )
        return [row["id"] for row in rows]
