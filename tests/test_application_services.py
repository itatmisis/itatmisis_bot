import datetime as dt
import unittest
from unittest.mock import AsyncMock, patch

from community.participation import Application, ApplicationCreate, ParticipationService
from repositories.users.models import AdminRights, TelegramUser
from services.coworking import CoworkingService, InvalidCoworkingDuration
from services.profile import ProfileService


def admin_user() -> TelegramUser:
    return TelegramUser(
        tg_id=42,
        first_name="Ada",
        last_name="Lovelace",
        username="ada",
        is_premium=False,
        language_code="ru",
        is_admin=True,
        admin_rights=AdminRights(right_model={1: "coworking", 2: "profiles"}),
    )


class ApplicationServiceTests(unittest.IsolatedAsyncioTestCase):
    async def test_participant_can_update_their_existing_application(self) -> None:
        repository = AsyncMock()
        audit = AsyncMock()
        updated = Application(
            id=7,
            event_id=13,
            user_id=42,
            application_type="individual",
            status="submitted",
            note="",
            form_answers={"team": "Новая команда"},
            created_at=dt.datetime.now(dt.UTC),
        )
        repository.update_application.return_value = updated
        service = ParticipationService(repository, audit)

        result = await service.update_application(
            7,
            ApplicationCreate(answers={"team": "Новая команда"}),
            user_id=42,
        )

        self.assertEqual(result, updated)
        repository.update_application.assert_awaited_once_with(
            application_id=7,
            user_id=42,
            note="",
            answers={"team": "Новая команда"},
        )

    async def test_profile_invite_is_created_and_audited(self) -> None:
        users = AsyncMock()
        audit = AsyncMock()
        service = ProfileService(users, audit)

        with patch("services.profile.create_invite_code", return_value="safe-code"):
            code = await service.create_admin_invite(42, [1, 2])

        self.assertEqual(code, "safe-code")
        users.create_invite_code.assert_awaited_once_with("safe-code", 42, [1, 2])
        audit.record.assert_awaited_once_with(
            actor_id=42,
            action="admin_invite.created",
            entity_type="admin_invite",
            details={"rights_ids": [1, 2]},
        )

    async def test_coworking_open_is_one_audited_use_case(self) -> None:
        controller = AsyncMock()
        scheduler = AsyncMock()
        broadcasts = AsyncMock()
        audit = AsyncMock()
        service = CoworkingService(controller, scheduler, broadcasts, audit)
        actor = admin_user()

        await service.open(
            actor,
            notification_message="opened",
            autoclose_message="closed",
            autoclose_admin_message="admin closed",
        )

        controller.set_status.assert_awaited_once_with(42, "open")
        scheduler.schedule_coworking_status.assert_awaited_once()
        self.assertEqual(broadcasts.enqueue.await_count, 2)
        subscriber_calls = [call.kwargs for call in broadcasts.enqueue.await_args_list]
        self.assertEqual([call["audience"] for call in subscriber_calls], ["coworking", "coworking"])
        self.assertEqual([call["message"] for call in subscriber_calls], ["closed", "opened"])
        broadcasts.enqueue_to_users.assert_awaited_once()
        notice = broadcasts.enqueue_to_users.await_args.kwargs
        self.assertEqual(notice["user_ids"], [42])
        self.assertEqual(notice["message"], "admin closed")
        self.assertEqual(notice["run_at"], subscriber_calls[0]["run_at"])
        audit.record.assert_any_await(
            actor_id=42,
            action="coworking.opened",
            entity_type="coworking",
            entity_id="status",
        )

    async def test_coworking_gain_control_replaces_responsible_notice(self) -> None:
        controller, scheduler, broadcasts, audit = (AsyncMock() for _ in range(4))
        service = CoworkingService(controller, scheduler, broadcasts, audit)
        old_actor = admin_user()
        new_actor = admin_user()
        new_actor.tg_id = 99
        await service.open(
            old_actor,
            notification_message="opened",
            autoclose_message="closed",
            autoclose_admin_message="old responsible",
        )
        broadcasts.reset_mock()
        scheduler.reset_mock()

        await service.gain_control(
            new_actor,
            autoclose_message="closed",
            autoclose_admin_message="new responsible",
        )

        broadcasts.cancel_prefix.assert_awaited_once_with("cw_autoclose_", 99)
        scheduler.cancel.assert_awaited_once_with("coworking_autoclose")
        self.assertEqual(scheduler.schedule_coworking_status.await_args.kwargs["user_id"], 99)
        broadcasts.enqueue_to_users.assert_awaited_once()
        notice = broadcasts.enqueue_to_users.await_args.kwargs
        self.assertEqual(notice["user_ids"], [99])
        self.assertEqual(notice["message"], "new responsible")
        broadcasts.enqueue.assert_awaited_once()
        subscriber_notice = broadcasts.enqueue.await_args.kwargs
        self.assertEqual(subscriber_notice["audience"], "coworking")
        self.assertEqual(subscriber_notice["message"], "closed")

    def test_coworking_duration_validation_is_domain_logic(self) -> None:
        now = dt.datetime(2026, 8, 7, 18, 0)

        self.assertEqual(CoworkingService.validate_duration("30", now), 30)
        with self.assertRaisesRegex(InvalidCoworkingDuration, "after_20_00"):
            CoworkingService.validate_duration("121", now)
        with self.assertRaisesRegex(InvalidCoworkingDuration, "not_a_positive_integer"):
            CoworkingService.validate_duration("0", now)


if __name__ == "__main__":
    unittest.main()
