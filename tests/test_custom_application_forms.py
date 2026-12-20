from __future__ import annotations

import unittest

from community.events import ApplicationFormField
from community.participation import (
    NO_TEAM_VALUE,
    ParticipationError,
    validate_application_answers,
)


class CustomApplicationFormTests(unittest.TestCase):
    def fields(self) -> list[ApplicationFormField]:
        return [
            ApplicationFormField(
                id="email",
                label="Почта МИСИС",
                type="email",
                email_domain="edu.misis.ru",
            ),
            ApplicationFormField(
                id="team",
                label="Команда",
                type="team_select",
            ),
            ApplicationFormField(
                id="role",
                label="Роль",
                type="select",
                options=["Разработка", "Дизайн"],
            ),
        ]

    def test_answers_are_normalized(self) -> None:
        answers = validate_application_answers(
            self.fields(),
            {
                "email": " Student@EDU.MISIS.RU ",
                "team": "Byte Force",
                "role": "Разработка",
            },
            team_names={"Byte Force"},
        )

        self.assertEqual(answers["email"], "student@edu.misis.ru")

    def test_no_team_is_a_valid_explicit_choice(self) -> None:
        answers = validate_application_answers(
            self.fields(),
            {
                "email": "student@edu.misis.ru",
                "team": NO_TEAM_VALUE,
                "role": "Дизайн",
            },
            team_names=set(),
        )

        self.assertEqual(answers["team"], NO_TEAM_VALUE)

    def test_custom_team_name_is_allowed(self) -> None:
        answers = validate_application_answers(
            self.fields(),
            {
                "email": "student@edu.misis.ru",
                "team": "Новая команда",
                "role": "Разработка",
            },
            team_names={"Byte Force"},
        )

        self.assertEqual(answers["team"], "Новая команда")

    def test_custom_team_name_must_have_at_least_two_characters(self) -> None:
        with self.assertRaises(ParticipationError):
            validate_application_answers(
                self.fields(),
                {
                    "email": "student@edu.misis.ru",
                    "team": "Я",
                    "role": "Разработка",
                },
                team_names=set(),
            )

    def test_foreign_email_domain_is_rejected(self) -> None:
        with self.assertRaises(ParticipationError):
            validate_application_answers(
                self.fields(),
                {
                    "email": "student@example.com",
                    "team": NO_TEAM_VALUE,
                    "role": "Дизайн",
                },
                team_names=set(),
            )

    def test_missing_required_answer_is_rejected(self) -> None:
        with self.assertRaises(ParticipationError):
            validate_application_answers(
                self.fields(),
                {"email": "student@edu.misis.ru", "team": "Unknown"},
                team_names={"Byte Force"},
            )
