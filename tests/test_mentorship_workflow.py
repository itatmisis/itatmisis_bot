from __future__ import annotations

import unittest
from unittest.mock import AsyncMock, patch

from fastapi import HTTPException
from pydantic import ValidationError
from aiogram.exceptions import TelegramBadRequest
from aiogram.methods import SendMessage

from community.models import AuthenticatedUser, RoleAssignment
from community.access import ResourceScope, has_permission
from community.roles import RoleGrant
from community.showcase import (
    MentorCreate,
    MentorUpdate,
    MentorshipNotification,
    MentorshipProgramSettingsUpdate,
    MentorshipRequestCreate,
)
from services.mentorship import (
    MentorshipNotificationWorker,
    mentorship_notification_text,
)
from repositories.community.showcase import (
    PostgresShowcaseRepository,
    mentorship_request_limit_message,
)
from web.routes.admin_roles import revoke_legacy_admin
from web.routes.admin_showcase import (
    create_mentor as admin_create_mentor,
    get_mentor as admin_get_mentor,
    list_mentors as admin_list_mentors,
    require_mentor_profiles,
    search_mentor_users,
    update_mentor as admin_update_mentor,
)
from web.routes.cms import search_mentor_users as cms_search_mentor_users
from web.routes.media import upload_admin_image


def owner(user_id: int = 42) -> AuthenticatedUser:
    return AuthenticatedUser(
        id=user_id,
        first_name="Owner",
        roles=[RoleAssignment(role="owner", scope_type="platform")],
    )


def mentorship_manager(user_id: int = 100) -> AuthenticatedUser:
    return AuthenticatedUser(
        id=user_id,
        first_name="Manager",
        roles=[
            RoleAssignment(
                role="mentorship_manager",
                scope_type="community",
                scope_id=1,
            )
        ],
    )


def notification(kind: str = "mentor") -> MentorshipNotification:
    return MentorshipNotification(
        notification_id=7,
        request_id=12,
        recipient_kind=kind,
        recipient_chat_id=100,
        message_thread_id=55 if kind == "group" else None,
        mentor_name="Ada & Grace",
        mentor_telegram_user_id=300,
        mentor_telegram_username="mentor",
        user_id=200,
        user_name="Mentee <script>",
        user_username="mentee",
        goal="Разобраться с backend",
        context="Пишу на Python",
        preferred_format="Созвон",
    )


class AsyncContext:
    def __init__(self, value: object) -> None:
        self.value = value

    async def __aenter__(self) -> object:
        return self.value

    async def __aexit__(self, *_args: object) -> None:
        return None


class MentorshipLimitConnection:
    def __init__(self, blocking_status: str | None = None) -> None:
        self.blocking_status = blocking_status
        self.queries: list[str] = []

    def transaction(self) -> AsyncContext:
        return AsyncContext(self)

    async def execute(self, query: str, *_args: object) -> str:
        self.queries.append(query)
        return "UPDATE 1"

    async def fetchrow(self, query: str, *_args: object) -> dict[str, object] | None:
        self.queries.append(query)
        if self.blocking_status is None:
            return None
        return {"id": 12, "status": self.blocking_status}


class MentorshipLimitPool:
    def __init__(self, connection: MentorshipLimitConnection) -> None:
        self.connection = connection

    def acquire(self) -> AsyncContext:
        return AsyncContext(self.connection)


class MentorshipRoleTests(unittest.TestCase):
    def test_active_request_limit_copy_explains_focus_and_withdrawal(self) -> None:
        text = mentorship_request_limit_message("contacted")

        self.assertIn("одном диалоге", text)
        self.assertIn("обратную связь", text)
        self.assertIn("отзови текущую заявку", text)

    def test_recent_request_limit_copy_explains_seven_day_pause(self) -> None:
        text = mentorship_request_limit_message("completed")

        self.assertIn("через 7 дней", text)
        self.assertIn("осмыслить рекомендации", text)

    def test_mentor_slug_accepts_telegram_username(self) -> None:
        created = MentorCreate(
            slug=" @Parkiev_XDU ",
            display_name="Новый ментор",
        )
        updated = MentorUpdate(slug="@Another_Mentor")

        self.assertEqual(created.slug, "parkiev-xdu")
        self.assertEqual(updated.slug, "another-mentor")

    def test_manager_role_is_limited_to_community_scope(self) -> None:
        role = RoleGrant(
            user_id=100,
            role="mentorship_manager",
            scope_type="community",
            scope_id=1,
        )
        self.assertEqual(role.role, "mentorship_manager")
        with self.assertRaises(ValidationError):
            RoleGrant(
                user_id=100,
                role="mentorship_manager",
                scope_type="platform",
            )

    def test_manager_can_manage_mentorship_but_not_event_applications(self) -> None:
        user = mentorship_manager()
        scope = ResourceScope(community_id=1)
        self.assertTrue(has_permission(user, "mentorship.manage", scope))
        self.assertFalse(has_permission(user, "applications.manage", scope))

    def test_manager_can_manage_mentor_profiles_without_general_content_access(self) -> None:
        user = mentorship_manager()

        require_mentor_profiles(user)

        self.assertFalse(
            has_permission(user, "content.write", ResourceScope(community_id=1))
        )

    def test_group_topic_requires_chat(self) -> None:
        with self.assertRaises(ValidationError):
            MentorshipProgramSettingsUpdate(notification_thread_id=42)


class MentorshipRequestLimitTests(unittest.IsolatedAsyncioTestCase):
    async def test_active_request_blocks_submission_before_insert(self) -> None:
        connection = MentorshipLimitConnection("submitted")
        repository = PostgresShowcaseRepository(MentorshipLimitPool(connection))  # type: ignore[arg-type]

        with self.assertRaisesRegex(ValueError, "одном диалоге"):
            await repository.submit_request(
                MentorshipRequestCreate(goal="Разобраться с карьерным треком"),
                user_id=200,
            )

        self.assertIn("pg_advisory_xact_lock", connection.queries[0])
        self.assertIn("INTERVAL '7 days'", connection.queries[1])
        self.assertFalse(
            any("INSERT INTO mentorship_requests" in query for query in connection.queries)
        )

    async def test_accepted_request_can_be_withdrawn(self) -> None:
        connection = MentorshipLimitConnection()
        repository = PostgresShowcaseRepository(MentorshipLimitPool(connection))  # type: ignore[arg-type]

        withdrawn = await repository.withdraw_request(12, user_id=200)

        self.assertTrue(withdrawn)
        self.assertIn("'accepted'", connection.queries[0])


class MentorshipDeliveryTests(unittest.IsolatedAsyncioTestCase):
    async def test_mentor_delivery_has_decision_keyboard_and_escaped_copy(self) -> None:
        repository = AsyncMock()
        bot = AsyncMock()
        worker = MentorshipNotificationWorker(repository, bot)
        item = notification("mentor")

        await worker._deliver(item)

        sent = bot.send_message.await_args
        self.assertEqual(sent.args[0], 100)
        self.assertIn("Mentee &lt;script&gt;", sent.args[1])
        self.assertIn("@mentee", sent.args[1])
        self.assertIn("@mentor", sent.args[1])
        self.assertIsNotNone(sent.kwargs["reply_markup"])
        repository.mark_notification_sent.assert_awaited_once_with(7)
        repository.mark_notification_failed.assert_not_awaited()

    async def test_group_delivery_targets_exact_thread_without_decision_buttons(self) -> None:
        repository = AsyncMock()
        bot = AsyncMock()
        worker = MentorshipNotificationWorker(repository, bot)

        await worker._deliver(notification("group"))

        sent = bot.send_message.await_args
        self.assertEqual(sent.kwargs["message_thread_id"], 55)
        self.assertIsNone(sent.kwargs["reply_markup"])

    async def test_delivery_failure_is_retried_without_real_telegram_call(self) -> None:
        repository = AsyncMock()
        bot = AsyncMock()
        bot.send_message.side_effect = RuntimeError("offline")
        worker = MentorshipNotificationWorker(repository, bot)

        await worker._deliver(notification())

        repository.mark_notification_failed.assert_awaited_once_with(
            7,
            "RuntimeError",
            max_attempts=5,
        )
        repository.mark_notification_sent.assert_not_awaited()

    async def test_custom_emoji_rejection_falls_back_to_plain_emoji(self) -> None:
        repository = AsyncMock()
        bot = AsyncMock()
        bot.send_message.side_effect = [
            TelegramBadRequest(
                method=SendMessage(chat_id=100, text="test"),
                message="Bad Request: custom emoji is not allowed",
            ),
            None,
        ]
        worker = MentorshipNotificationWorker(repository, bot)

        await worker._deliver(notification("mentor"))

        first, second = bot.send_message.await_args_list
        self.assertIn("<tg-emoji", first.args[1])
        self.assertNotIn("<tg-emoji", second.args[1])
        self.assertIn("<b>Запрос</b>", second.args[1])
        self.assertEqual(first.kwargs, second.kwargs)
        repository.mark_notification_sent.assert_awaited_once_with(7)
        repository.mark_notification_failed.assert_not_awaited()

        bot.send_message.reset_mock(side_effect=True)
        repository.mark_notification_sent.reset_mock()
        await worker._deliver(notification("mentor"))
        self.assertNotIn("<tg-emoji", bot.send_message.await_args.args[1])
        repository.mark_notification_sent.assert_awaited_once_with(7)

    def test_structured_form_answers_have_bold_labels_and_block_spacing(self) -> None:
        item = notification("group").model_copy(
            update={
                "goal": "Результат после работы с ментором: Выбор между вариантами\n\nМежду чем выбираешь?\nGo или Java & Python",
                "context": "Курс: 2 курс\n\nОпыт:\nПисал <бота>",
            }
        )

        text = mentorship_notification_text(item)

        self.assertIn('<tg-emoji emoji-id="5204328188867536697">📎</tg-emoji>', text)
        self.assertIn("<b>Участники</b>", text)
        self.assertIn("<b>Результат после работы с ментором:</b> Выбор между вариантами", text)
        self.assertIn("<b>Между чем выбираешь?</b>\nGo или Java &amp; Python", text)
        self.assertIn("<b>Курс:</b> 2 курс\n\n<b>Опыт:</b>\nПисал &lt;бота&gt;", text)
        self.assertIn("\n\n<tg-emoji", text)
        self.assertIn("\n\n<b>Между чем выбираешь?</b>", text)
        self.assertNotIn("<бота>", text)

    def test_manager_copy_is_informational(self) -> None:
        text = mentorship_notification_text(notification("manager"))
        self.assertIn("Новая заявка", text)
        self.assertIn("<b>Telegram ментора:</b> @mentor", text)
        self.assertNotIn("Принять запрос", text)

    def test_mentor_contact_falls_back_to_telegram_id_link(self) -> None:
        item = notification("group").model_copy(
            update={"mentor_telegram_username": None}
        )

        text = mentorship_notification_text(item)

        self.assertIn('href="tg://user?id=300"', text)

    def test_missing_mentor_binding_is_explicit(self) -> None:
        item = notification("group").model_copy(
            update={
                "mentor_telegram_user_id": None,
                "mentor_telegram_username": None,
            }
        )

        text = mentorship_notification_text(item)

        self.assertIn("<b>Telegram ментора:</b> не привязан", text)


class MentorshipManagerApiTests(unittest.IsolatedAsyncioTestCase):
    async def test_cms_manager_can_search_users_for_mentor_binding(self) -> None:
        service = AsyncMock()
        service.repository.search_users.return_value = []

        result = await cms_search_mentor_users(100, service, query="@mentor")

        self.assertEqual(result, [])
        service.repository.search_users.assert_awaited_once_with("@mentor", limit=20)

    async def test_manager_can_list_create_open_update_and_bind_mentors(self) -> None:
        user = mentorship_manager()
        service = AsyncMock()
        service.repository.list_admin_mentors.return_value = []
        service.repository.search_users.return_value = []
        service.repository.get_admin_mentor.return_value = object()
        service.create_mentor.return_value = object()
        service.update_mentor.return_value = object()

        await admin_list_mentors(user, service)
        await search_mentor_users(user, service, query="mentor")
        await admin_get_mentor(1, user, service)
        await admin_create_mentor(
            MentorCreate(slug="new-mentor", display_name="Новый ментор"),
            user,
            service,
        )
        await admin_update_mentor(
            1,
            MentorUpdate(headline="Backend"),
            user,
            service,
        )

        service.repository.list_admin_mentors.assert_awaited_once_with(community_id=1)
        service.repository.search_users.assert_awaited_once_with("mentor", limit=20)
        service.repository.get_admin_mentor.assert_awaited_once_with(mentor_id=1)
        service.create_mentor.assert_awaited_once()
        service.update_mentor.assert_awaited_once()

    @patch("web.routes.media.save_uploaded_image", new_callable=AsyncMock)
    async def test_manager_can_upload_mentor_photo(self, save: AsyncMock) -> None:
        save.return_value = object()

        result = await upload_admin_image(
            AsyncMock(),
            mentorship_manager(),
            AsyncMock(),
        )

        self.assertIs(result, save.return_value)
        save.assert_awaited_once()


class LegacyAccessSafetyTests(unittest.IsolatedAsyncioTestCase):
    async def test_owner_cannot_revoke_own_legacy_admin(self) -> None:
        repository = AsyncMock()
        audit = AsyncMock()
        with self.assertRaises(HTTPException) as context:
            await revoke_legacy_admin(42, owner(), repository, audit)
        self.assertEqual(context.exception.status_code, 409)
        repository.revoke_legacy_admin.assert_not_awaited()
        audit.record.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
