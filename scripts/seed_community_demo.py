#!/usr/bin/env python3
"""Create an idempotent local Community Platform demo dataset."""

from __future__ import annotations

import asyncio
import os
from datetime import UTC, datetime, timedelta

import asyncpg


def required(name: str) -> str:
    value = os.getenv(name)
    if not value:
        raise RuntimeError(f"{name} is required")
    return value


async def seed() -> None:
    if os.getenv("APP_ENVIRONMENT", "development") == "production":
        raise RuntimeError("demo seed is disabled in production")
    if os.getenv("ITAM_ALLOW_DEMO_SEED") != "1":
        raise RuntimeError("set ITAM_ALLOW_DEMO_SEED=1 to confirm demo seeding")
    owner_id = int(os.getenv("DEMO_OWNER_TELEGRAM_ID", "900001"))
    connection = await asyncpg.connect(
        host=required("POSTGRES_HOST"),
        port=int(os.getenv("POSTGRES_PORT", "5432")),
        database=required("POSTGRES_DB"),
        user=required("POSTGRES_USER"),
        password=required("POSTGRES_PASSWORD"),
    )
    now = datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
    try:
        async with connection.transaction():
            for user_id, first_name, username in (
                (owner_id, "Demo Organizer", "itam_demo_admin"),
                (900002, "Ada", "itam_demo_ada"),
                (900003, "Alan", "itam_demo_alan"),
            ):
                await connection.execute(
                    """
                    INSERT INTO telegram_users (id, first_name, username)
                    VALUES ($1, $2, $3)
                    ON CONFLICT (id) DO UPDATE SET
                        first_name = EXCLUDED.first_name,
                        username = EXCLUDED.username
                    """,
                    user_id,
                    first_name,
                    username,
                )
                await connection.execute(
                    "INSERT INTO subscriptions (id) VALUES ($1) ON CONFLICT DO NOTHING",
                    user_id,
                )
            await connection.execute(
                """
                INSERT INTO community_role_assignments (
                    user_id, role, scope_type, scope_id, granted_by
                ) VALUES ($1, 'owner', 'platform', NULL, $1)
                ON CONFLICT DO NOTHING
                """,
                owner_id,
            )
            for section_slug, section_title, sort_order in (
                ("clubs", "Клубы", 10),
                ("courses", "Курсы", 20),
                ("opportunities", "Возможности", 30),
                ("about", "Об ITAM", 40),
                ("help", "Справка", 50),
            ):
                await connection.execute(
                    """
                    INSERT INTO knowledge_sections (
                        community_id, slug, title, sort_order
                    )
                    VALUES (1, $1, $2, $3)
                    ON CONFLICT (community_id, slug) DO UPDATE SET
                        title = EXCLUDED.title,
                        sort_order = EXCLUDED.sort_order
                    """,
                    section_slug,
                    section_title,
                    sort_order,
                )
            community_id = await connection.fetchval(
                "SELECT id FROM communities WHERE slug = 'itam'"
            )
            campaign_id = await connection.fetchval(
                """
                INSERT INTO campaigns (
                    community_id, slug, title, description, starts_at, ends_at,
                    status, leaderboard_enabled
                ) VALUES (
                    $1, 'demo-festival', 'Фестиваль ИКН — демо',
                    'Двухнедельный демонстрационный марафон', $2, $3,
                    'active', TRUE
                )
                ON CONFLICT (community_id, slug) DO UPDATE SET
                    starts_at = EXCLUDED.starts_at,
                    ends_at = EXCLUDED.ends_at,
                    status = 'active'
                RETURNING id
                """,
                community_id,
                now,
                now + timedelta(days=14),
            )
            series_id = await connection.fetchval(
                """
                INSERT INTO event_series (
                    community_id, slug, title, summary, description,
                    series_type, status
                ) VALUES (
                    $1, 'demo-python', 'Python по средам',
                    'Регулярный курс', 'Демонстрационная серия занятий',
                    'course', 'published'
                )
                ON CONFLICT (community_id, slug) DO UPDATE SET status = 'published'
                RETURNING id
                """,
                community_id,
            )
            events = (
                (
                    "demo-opening",
                    "Открытие фестиваля",
                    "Можно прийти без регистрации",
                    "open",
                    None,
                    False,
                    False,
                    now + timedelta(days=1),
                    None,
                ),
                (
                    "demo-hackathon",
                    "Командный хакатон",
                    "Заявки, команды и лист ожидания",
                    "limited",
                    30,
                    True,
                    True,
                    now + timedelta(days=3),
                    None,
                ),
                (
                    "demo-python-lesson",
                    "Python: первое занятие",
                    "Занятие регулярного курса",
                    "open",
                    None,
                    False,
                    False,
                    now + timedelta(days=5),
                    series_id,
                ),
            )
            for (
                slug,
                title,
                summary,
                policy,
                capacity,
                approval,
                teams,
                starts_at,
                event_series_id,
            ) in events:
                event_id = await connection.fetchval(
                    """
                    INSERT INTO events (
                        community_id, campaign_id, series_id, slug, title,
                        summary, participation_policy, capacity,
                        approval_required, team_registration_enabled,
                        waitlist_enabled, base_points, bonus_points_limit,
                        status, published_at, created_by
                    ) VALUES (
                        $1, $2, $3, $4, $5, $6, $7, $8, $9, $10,
                        $10, 2, 5, 'published', CURRENT_TIMESTAMP, $11
                    )
                    ON CONFLICT (community_id, slug) DO UPDATE SET
                        title = EXCLUDED.title,
                        summary = EXCLUDED.summary,
                        status = 'published'
                    RETURNING id
                    """,
                    community_id,
                    campaign_id,
                    event_series_id,
                    slug,
                    title,
                    summary,
                    policy,
                    capacity,
                    approval,
                    teams,
                    owner_id,
                )
                exists = await connection.fetchval(
                    "SELECT EXISTS(SELECT 1 FROM event_occurrences WHERE event_id = $1)",
                    event_id,
                )
                if not exists:
                    await connection.execute(
                        """
                        INSERT INTO event_occurrences (
                            event_id, starts_at, ends_at, place_name
                        ) VALUES ($1, $2, $3, 'Главный корпус')
                        """,
                        event_id,
                        starts_at,
                        starts_at + timedelta(hours=2),
                    )
        print("Community demo seed is ready")
    finally:
        await connection.close()


if __name__ == "__main__":
    asyncio.run(seed())
