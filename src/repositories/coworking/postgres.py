from __future__ import annotations

import datetime as dt
import typing as tp

import asyncpg

from .base import CoworkingRepositoryBase
from .models import COWORKING_STATUS, CoworkingStatus


class CoworkingRepositoryPostgres(CoworkingRepositoryBase):
    def __init__(self, pool: asyncpg.Pool) -> None:
        self.pool = pool

    async def get_status(self) -> CoworkingStatus | None:
        row = await self.pool.fetchrow(
            """
            SELECT
                tu.id,
                tu.first_name,
                tu.last_name,
                tu.username,
                cw.status,
                cw.duration,
                cw.created_at
            FROM coworking AS cw
            JOIN telegram_users AS tu ON cw.responsible_id = tu.id
            ORDER BY cw.created_at DESC
            LIMIT 1
            """
        )
        if row is None:
            return None
        mention = (
            f"@{row['username']}"
            if row["username"] is not None
            else f"[{row['first_name']}](tg://user?id={row['id']})"
        )
        return CoworkingStatus(
            responsible_mention=mention,
            status=row["status"],
            duration=row["duration"],
            time=row["created_at"],
            responsible_id=row["id"],
            responsible_name=(
                " ".join(
                    value for value in (row["first_name"], row["last_name"]) if value
                )
                or row["username"]
                or str(row["id"])
            ),
            responsible_username=row["username"],
        )

    async def set_status(
        self,
        tg_id: int,
        status: tp.Annotated[str, COWORKING_STATUS],
        duration: int | None = None,
    ) -> None:
        if status not in ("open", "close"):
            raise ValueError("Invalid status value (must be 'open' or 'close')")
        if duration is not None and duration < 0:
            raise ValueError("Invalid duration value (must be positive)")
        await self.pool.execute(
            """
            INSERT INTO coworking (responsible_id, status, duration, created_at)
            VALUES ($1, $2, $3, $4)
            """,
            tg_id,
            status,
            duration,
            dt.datetime.now(),
        )

    async def subscribe(self, tg_id: int) -> None:
        await self.set_coworking_notifications(tg_id, True)

    async def subscribed_users(self) -> list[int]:
        return await self.get_coworking_subscribed()

    async def set_coworking_notifications(self, tg_id: int, subscribed: bool) -> None:
        await self.pool.execute(
            "UPDATE subscriptions SET coworking = $1 WHERE id = $2",
            subscribed,
            tg_id,
        )

    async def get_coworking_notifications(self, tg_id: int) -> bool:
        value = await self.pool.fetchval(
            "SELECT coworking FROM subscriptions WHERE id = $1", tg_id
        )
        if value is None:
            raise ValueError(f"Subscriptions not found for user {tg_id}")
        return value

    async def get_coworking_subscribed(self) -> list[int]:
        rows = await self.pool.fetch(
            "SELECT id FROM subscriptions WHERE coworking = TRUE"
        )
        return [row["id"] for row in rows]
