from __future__ import annotations

import unittest
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from aiogram import types
from fastapi import HTTPException
from pydantic import ValidationError

from bot.keyboards.menu import personal_data_consent_keyboard
from bot.middlewares.personal_data_consent import (
    PersonalDataConsentGateMiddleware,
)
from community.consents import (
    PERSONAL_DATA_CONSENT_DOCUMENT_SHA256,
    PERSONAL_DATA_CONSENT_TEXT,
    PERSONAL_DATA_CONSENT_URL,
    PERSONAL_DATA_CONSENT_VERSION,
    PersonalDataConsentDecision,
    PersonalDataConsentStatus,
)
from community.models import AuthenticatedUser, WebSession
from repositories.community.consents import (
    PostgresPersonalDataConsentRepository,
)
from web.dependencies import get_current_user
from web.routes.auth import TelegramAuthRequest, telegram_auth
from web.routes.consents import accept_consent


def private_update(text: str) -> types.Update:
    user = types.User(id=42, is_bot=False, first_name="Ada")
    return types.Update(
        update_id=11,
        message=types.Message(
            message_id=1,
            date=datetime.now(UTC),
            chat=types.Chat(id=42, type="private"),
            from_user=user,
            text=text,
        ),
    )


class PersonalDataConsentContractTests(unittest.TestCase):
    def test_negative_decision_cannot_be_accepted_by_api_model(self) -> None:
        with self.assertRaises(ValidationError):
            PersonalDataConsentDecision(accepted=False)  # type: ignore[arg-type]

    def test_bot_checkbox_is_unchecked_by_default(self) -> None:
        with patch("bot.keyboards.menu._", side_effect=lambda value: value):
            markup = personal_data_consent_keyboard()

        self.assertEqual(markup.inline_keyboard[0][0].url, PERSONAL_DATA_CONSENT_URL)
        self.assertEqual(markup.inline_keyboard[1][0].text, "👍 Даю согласие")
        self.assertIn(":0:", markup.inline_keyboard[1][0].callback_data or "")
        self.assertIn(":0:", markup.inline_keyboard[2][0].callback_data or "")

    def test_bot_consent_selected_state_uses_emoji(self) -> None:
        with patch("bot.keyboards.menu._", side_effect=lambda value: value):
            markup = personal_data_consent_keyboard(checked=True)

        self.assertEqual(
            markup.inline_keyboard[1][0].text,
            "✅ Согласие подтверждено",
        )


class PersonalDataConsentRepositoryTests(unittest.IsolatedAsyncioTestCase):
    async def test_accept_persists_server_owned_copy_and_version(self) -> None:
        pool = AsyncMock()
        pool.fetchrow.return_value = {
            "consent_version": PERSONAL_DATA_CONSENT_VERSION,
            "accepted_at": datetime(2026, 8, 26, 12, 0, tzinfo=UTC),
            "source": "mini_app_onboarding",
        }
        repository = PostgresPersonalDataConsentRepository(pool)

        status = await repository.accept(
            user_id=42,
            source="mini_app_onboarding",
        )

        arguments = pool.execute.await_args.args
        self.assertEqual(arguments[2], PERSONAL_DATA_CONSENT_VERSION)
        self.assertEqual(arguments[3], PERSONAL_DATA_CONSENT_TEXT)
        self.assertEqual(arguments[4], PERSONAL_DATA_CONSENT_URL)
        self.assertEqual(arguments[5], PERSONAL_DATA_CONSENT_DOCUMENT_SHA256)
        self.assertTrue(status.accepted)


class PersonalDataConsentGateMiddlewareTests(unittest.IsolatedAsyncioTestCase):
    async def test_user_without_consent_cannot_bypass_gate(self) -> None:
        repository = AsyncMock()
        repository.has_current.return_value = False
        middleware = PersonalDataConsentGateMiddleware(repository)
        update = private_update("/help")
        handler = AsyncMock(return_value="handled")

        with patch.object(
            types.Message, "answer", new=AsyncMock()
        ) as answer:
            result = await middleware(
                handler,
                update,
                {"event_from_user": update.message.from_user},
            )

        self.assertIsNone(result)
        handler.assert_not_awaited()
        answer.assert_awaited_once()

    async def test_deep_link_payload_is_preserved_on_gate_buttons(self) -> None:
        repository = AsyncMock()
        repository.has_current.return_value = False
        middleware = PersonalDataConsentGateMiddleware(repository)
        update = private_update("/start event_17")

        with patch.object(
            types.Message, "answer", new=AsyncMock()
        ) as answer:
            await middleware(
                AsyncMock(),
                update,
                {"event_from_user": update.message.from_user},
            )

        markup = answer.await_args.kwargs["reply_markup"]
        self.assertIn("event_17", markup.inline_keyboard[1][0].callback_data)

    async def test_cms_deep_link_can_show_gate_without_i18n_context(self) -> None:
        repository = AsyncMock()
        repository.has_current.return_value = False
        middleware = PersonalDataConsentGateMiddleware(repository)
        payload = "cms_0nyMZb0kI7JUKvwwzQp7309MWtCgd2oNWXFNIyf6Ee4"
        update = private_update(f"/start {payload}")

        with patch.object(
            types.Message, "answer", new=AsyncMock()
        ) as answer:
            await middleware(
                AsyncMock(),
                update,
                {"event_from_user": update.message.from_user},
            )

        markup = answer.await_args.kwargs["reply_markup"]
        self.assertIn(payload, markup.inline_keyboard[1][0].callback_data)

    async def test_consented_user_continues_to_handler(self) -> None:
        repository = AsyncMock()
        repository.has_current.return_value = True
        middleware = PersonalDataConsentGateMiddleware(repository)
        update = private_update("/help")
        handler = AsyncMock(return_value="handled")

        result = await middleware(
            handler,
            update,
            {"event_from_user": update.message.from_user},
        )

        self.assertEqual(result, "handled")
        handler.assert_awaited_once()


class PersonalDataConsentAuthenticationTests(unittest.IsolatedAsyncioTestCase):
    async def test_consent_only_session_cannot_access_regular_api_dependencies(self) -> None:
        user = AuthenticatedUser(id=42, first_name="Ada")

        with self.assertRaises(HTTPException) as raised:
            await get_current_user(user)

        self.assertEqual(raised.exception.status_code, 403)

    async def test_consent_only_session_can_accept_consent(self) -> None:
        user = AuthenticatedUser(id=42, first_name="Ada")
        repository = AsyncMock()
        repository.accept.return_value = PersonalDataConsentStatus(
            accepted=True,
            accepted_version=PERSONAL_DATA_CONSENT_VERSION,
            accepted_at=datetime.now(UTC),
            source="mini_app_onboarding",
        )

        result = await accept_consent(
            PersonalDataConsentDecision(accepted=True),
            user,
            repository,
        )

        self.assertTrue(result.accepted)
        repository.accept.assert_awaited_once_with(
            user_id=42,
            source="mini_app_onboarding",
        )

    async def test_authentication_creates_consent_only_session_without_bootstrap(self) -> None:
        auth_service = Mock()
        auth_service.authenticate = AsyncMock(
            return_value=WebSession(
                token="consent-only-session",
                expires_at=datetime.now(UTC) + timedelta(hours=1),
                user=AuthenticatedUser(id=42, first_name="Ada"),
            )
        )
        event_service = Mock()
        event_service.list_events = AsyncMock(return_value=[])
        participation = SimpleNamespace(
            repository=SimpleNamespace(
                list_user_applications=AsyncMock(return_value=[]),
            )
        )
        consent_repository = AsyncMock()

        session = await telegram_auth(
            TelegramAuthRequest(init_data="signed-init-data"),
            auth_service,
            event_service,
            participation,
            consent_repository,
        )

        self.assertEqual(session.token, "consent-only-session")
        self.assertFalse(session.user.personal_data_consent.accepted)
        self.assertEqual(session.events, [])
        self.assertEqual(session.applications, [])
        auth_service.authenticate.assert_awaited_once_with("signed-init-data")
        consent_repository.accept.assert_not_awaited()
        event_service.list_events.assert_not_awaited()
        participation.repository.list_user_applications.assert_not_awaited()

    async def test_affirmative_authentication_persists_consent_then_bootstraps(self) -> None:
        auth_service = Mock()
        auth_service.authenticate = AsyncMock(
            return_value=WebSession(
                token="opaque-session",
                expires_at=datetime.now(UTC) + timedelta(hours=1),
                user=AuthenticatedUser(id=42, first_name="Ada"),
            )
        )
        event_service = Mock()
        event_service.list_events = AsyncMock(return_value=[])
        participation = SimpleNamespace(
            repository=SimpleNamespace(
                list_user_applications=AsyncMock(return_value=[]),
            )
        )
        consent_repository = AsyncMock()
        consent_repository.accept.return_value = PersonalDataConsentStatus(
            accepted=True,
            accepted_version=PERSONAL_DATA_CONSENT_VERSION,
            accepted_at=datetime.now(UTC),
            source="mini_app_onboarding",
        )

        session = await telegram_auth(
            TelegramAuthRequest(
                init_data="signed-init-data",
                personal_data_consent=True,
            ),
            auth_service,
            event_service,
            participation,
            consent_repository,
        )

        self.assertTrue(session.user.personal_data_consent.accepted)
        consent_repository.accept.assert_awaited_once_with(
            user_id=42,
            source="mini_app_onboarding",
        )
        event_service.list_events.assert_awaited_once_with(user_id=42)


if __name__ == "__main__":
    unittest.main()
