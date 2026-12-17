import unittest

from pydantic import ValidationError

from community.achievements import (
    AchievementCreate,
    AchievementLevel,
    next_achievement_level,
)


class AchievementTests(unittest.TestCase):
    def test_levels_are_sorted_and_must_be_consecutive(self) -> None:
        payload = AchievementCreate(
            community_id=1,
            slug="community-helper",
            title="Помощник сообщества",
            levels=[
                AchievementLevel(level=2, label="Эксперт"),
                AchievementLevel(level=1, label="Участник"),
            ],
        )

        self.assertEqual([item.level for item in payload.levels], [1, 2])
        with self.assertRaises(ValidationError):
            AchievementCreate(
                community_id=1,
                slug="broken-levels",
                title="Сломанные уровни",
                levels=[AchievementLevel(level=2, label="Второй")],
            )

    def test_grant_starts_at_one_and_promotes_to_next_level(self) -> None:
        self.assertEqual(next_achievement_level(None, [1, 2, 3]), 1)
        self.assertEqual(next_achievement_level(1, [1, 2, 3]), 2)
        self.assertEqual(next_achievement_level(2, [1, 2, 3]), 3)

    def test_achievement_can_be_created_without_levels(self) -> None:
        payload = AchievementCreate(
            community_id=1,
            slug="one-off-award",
            title="Разовая ачивка",
            has_levels=False,
            levels=[],
        )

        self.assertFalse(payload.has_levels)
        self.assertEqual(payload.levels, [])
        with self.assertRaises(ValidationError):
            AchievementCreate(
                community_id=1,
                slug="invalid-one-off-award",
                title="Некорректная ачивка",
                has_levels=False,
                levels=[AchievementLevel(level=1, label="Первый")],
            )

    def test_maximum_level_cannot_be_promoted(self) -> None:
        with self.assertRaisesRegex(ValueError, "maximum"):
            next_achievement_level(3, [1, 2, 3])


if __name__ == "__main__":
    unittest.main()
