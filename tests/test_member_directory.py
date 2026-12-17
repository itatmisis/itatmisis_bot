from __future__ import annotations

import unittest
from unittest.mock import AsyncMock

from community.collaboration import LOOKING_FOR_OPTIONS, public_tags
from repositories.community.directory import PostgresDirectoryRepository
from community.profiles import ProfileUpdate
from repositories.community.profiles import PostgresProfileRepository


class MemberDirectoryRepositoryTests(unittest.IsolatedAsyncioTestCase):
    async def test_owner_can_see_achievements_without_public_profile(self) -> None:
        pool = AsyncMock()
        pool.fetch.return_value = [
            {
                "slug": "first-contribution",
                "title": "Первый вклад",
                "description": "За помощь сообществу",
                "image_url": "https://example.com/badge.png",
                "level": 1,
                "level_label": "Старт",
                "reason": "Помог на мероприятии",
                "awarded_at": "2026-09-09 12:00:00+03",
            }
        ]
        repository = PostgresProfileRepository(pool)

        achievements = await repository.list_achievements(42)

        self.assertEqual(achievements[0].title, "Первый вклад")
        query = pool.fetch.await_args.args[0]
        self.assertNotIn("profile.public_profile", query)
        self.assertNotIn("definition.visibility = 'public'", query)
        self.assertIn("definition.status = 'published'", query)

    def test_profile_can_store_alumni_status(self) -> None:
        payload = ProfileUpdate(is_alumni=True)

        self.assertTrue(payload.is_alumni)
        self.assertEqual(payload.model_dump(exclude_unset=True), {"is_alumni": True})

    async def test_search_only_uses_explicitly_public_profiles(self) -> None:
        pool = AsyncMock()
        pool.fetch.side_effect = [
            [
                {
                    "user_id": 42,
                    "display_name": "Ада Лавлейс",
                    "username": "ada",
                    "photo_url": None,
                    "educational_group": "БИВТ-24-1",
                    "bio": "Люблю алгоритмы",
                    "looking_for_keys": ["project_partner"],
                    "can_help_with_keys": ["development"],
                    "communication_topics": ["Python"],
                    "mentor": False,
                }
            ],
            [],
        ]
        repository = PostgresDirectoryRepository(pool)

        result = await repository.search_public(
            query="python", viewer_user_id=7, limit=30
        )

        self.assertEqual([item.user_id for item in result], [42])
        search_sql = pool.fetch.await_args_list[0].args[0]
        self.assertIn("profile.public_profile = TRUE", search_sql)
        self.assertIn("profile.public_profile_decided_at IS NOT NULL", search_sql)
        self.assertIn("COALESCE(profile.mentor, FALSE) AS mentor", search_sql)
        self.assertIn("user_account.id <> $2", search_sql)
        self.assertIn("profile.looking_for @> ARRAY[$4]::TEXT[]", search_sql)
        self.assertIn("profile.can_help_with @> ARRAY[$5]::TEXT[]", search_sql)
        self.assertIn("array_to_string(profile.looking_for, ' ')", search_sql)
        self.assertIn("array_to_string(profile.can_help_with, ' ')", search_sql)
        self.assertEqual(result[0].looking_for[0].label, "Соавтора проекта")
        self.assertEqual(result[0].can_help_with[0].label, "Разработкой")

    async def test_collaboration_facets_include_counts_and_empty_options(self) -> None:
        pool = AsyncMock()
        pool.fetch.return_value = [
            {"kind": "looking_for", "tag": "designer", "count": 3},
            {"kind": "can_help_with", "tag": "motion_design", "count": 2},
        ]
        repository = PostgresDirectoryRepository(pool)

        facets = await repository.collaboration_facets(7)

        self.assertEqual(facets.looking_for[0].key, "designer")
        self.assertEqual(facets.looking_for[0].count, 3)
        motion = next(item for item in facets.can_help_with if item.key == "motion_design")
        self.assertEqual(motion.label, "Моушен-дизайном")
        self.assertEqual(motion.count, 2)
        self.assertTrue(any(item.count == 0 for item in facets.can_help_with))

    async def test_private_club_members_are_not_returned_to_users(self) -> None:
        pool = AsyncMock()
        pool.fetch.return_value = []
        repository = PostgresDirectoryRepository(pool)

        self.assertEqual(await repository.list_public_club_members(3), [])

        query = pool.fetch.await_args.args[0]
        self.assertIn("profile.public_profile = TRUE", query)
        self.assertIn("profile.public_profile_decided_at IS NOT NULL", query)

    def test_profile_collaboration_tags_are_limited_and_normalized(self) -> None:
        payload = ProfileUpdate(
            looking_for=[
                " Designer ",
                "designer",
                "custom:  Моушен-дизайнера в команду  ",
            ],
            can_help_with=["motion_design"],
        )

        self.assertEqual(
            payload.looking_for,
            ["designer", "custom:Моушен-дизайнера в команду"],
        )
        self.assertEqual(payload.can_help_with, ["motion_design"])

    def test_profile_collaboration_tags_have_no_minimum(self) -> None:
        payload = ProfileUpdate(looking_for=[], can_help_with=[])

        self.assertEqual(payload.looking_for, [])
        self.assertEqual(payload.can_help_with, [])

    def test_custom_collaboration_tag_is_public_and_limited_to_four_words(self) -> None:
        tags = public_tags(
            ["custom:Ищу фотографа на мероприятия"], LOOKING_FOR_OPTIONS
        )

        self.assertEqual(tags[0].label, "Ищу фотографа на мероприятия")
        with self.assertRaises(ValueError):
            ProfileUpdate(
                looking_for=["custom:Это уже больше четырёх отдельных слов"]
            )


if __name__ == "__main__":
    unittest.main()
