from __future__ import annotations

import asyncio
import io
import os
from pathlib import Path
import unittest
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from aiogram import Bot, Dispatcher
from aiogram.types import Chat, Document, Message, PhotoSize, Update, User

from bot.handlers.photo_checkin import photo_checkin_handler
from bot.handlers.profile_states import ProfileForm
from community.attendance import (
    AttendanceConflict,
    AttendanceDisplayLinkSigner,
    AttendanceResult,
    AttendanceService,
    AttendanceSession,
    QrChallengeError,
    QrChallengeSigner,
)
from services.photo_checkin import (
    LimitedPhotoBuffer,
    PhotoCheckinError,
    PhotoCheckinService,
    checkin_token,
    decode_photo_isolated,
)
from services.qr_photo_worker import MAX_PHOTO_BYTES


def result(duplicate: bool = False) -> AttendanceResult:
    return AttendanceResult(
        attendance_id=1,
        occurrence_id=7,
        user_id=42,
        source="self_qr",
        checked_in_at=datetime.now(UTC),
        awarded_points=0 if duplicate else 1,
        already_checked_in=duplicate,
    )


def challenge(now: datetime | None = None) -> tuple[QrChallengeSigner, str]:
    now = now or datetime.now(UTC)
    signer = QrChallengeSigner("test-only-secret", ttl_seconds=60)
    session = AttendanceSession(
        id=1,
        occurrence_id=7,
        event_id=2,
        community_id=1,
        status="open",
        challenge_version=1,
        challenge_nonce="test-only-nonce",
        opened_at=now - timedelta(minutes=1),
        closes_at=now + timedelta(hours=1),
    )
    return signer, signer.issue(session, now=now).token


class TokenTests(unittest.TestCase):
    def test_exact_display_format(self) -> None:
        self.assertEqual(checkin_token(["itam-checkin:abc.def"]), "abc.def")

    def test_rejects_other_qr_urls_and_malformed_tokens(self) -> None:
        for values, reason in [
            ([], "no_qr"),
            (["https://itatmisis.ru/display/anything"], "not_checkin"),
            (["https://evil.example/?checkin=abc.def"], "not_checkin"),
            (["itam-checkin:abc.def", "itam-checkin:another.token"], "multiple_qr"),
            (["itam-checkin:abc.def", "https://example.com"], "multiple_qr"),
            (["itam-checkin:a.b.c"], "not_checkin"),
            (["itam-checkin:" + "x" * 1025], "not_checkin"),
        ]:
            with self.subTest(reason=reason), self.assertRaisesRegex(
                PhotoCheckinError, reason
            ):
                checkin_token(values)

    def test_buffer_limits_even_when_telegram_size_is_missing(self) -> None:
        with LimitedPhotoBuffer() as buffer:
            buffer.write(b"a" * MAX_PHOTO_BYTES)
            with self.assertRaisesRegex(PhotoCheckinError, "too_large"):
                buffer.write(b"b")


class ServiceTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.attendance = SimpleNamespace(
            self_check_in=AsyncMock(return_value=result())
        )
        self.redis = SimpleNamespace(set=AsyncMock(return_value=True))
        self.service = PhotoCheckinService(self.attendance, self.redis)
        self.media = PhotoSize(
            file_id="photo", file_unique_id="u", width=600, height=600
        )

        async def download(path, *, destination, timeout):
            destination.write(b"fake image")

        self.bot = SimpleNamespace(
            get_file=AsyncMock(
                return_value=SimpleNamespace(file_path="photos/1.jpg", file_size=None)
            ),
            download_file=AsyncMock(side_effect=download),
        )

    async def test_uses_existing_attendance_service_and_sender_id(self) -> None:
        with patch(
            "services.photo_checkin.decode_photo_isolated",
            AsyncMock(return_value=["itam-checkin:abc.def"]),
        ):
            await self.service.check_in(self.bot, self.media, user_id=42)
        self.attendance.self_check_in.assert_awaited_once_with("abc.def", user_id=42)
        self.redis.set.assert_awaited_once_with("photo-checkin:42", "1", nx=True, ex=3)
        self.assertEqual(self.service._active, 0)

    async def test_expiry_is_checked_after_download_and_decode(self) -> None:
        signer, token = challenge(datetime.now(UTC) - timedelta(minutes=2))
        repository = SimpleNamespace(self_check_in=AsyncMock(return_value=result()))
        self.service.attendance = AttendanceService(
            repository, None, signer, AttendanceDisplayLinkSigner("test-only-secret")
        )
        with patch(
            "services.photo_checkin.decode_photo_isolated",
            AsyncMock(return_value=["itam-checkin:" + token]),
        ):
            with self.assertRaises(QrChallengeError):
                await self.service.check_in(self.bot, self.media, user_id=42)
        repository.self_check_in.assert_not_awaited()

    async def test_rate_limit_prevents_download(self) -> None:
        self.redis.set.return_value = False
        with self.assertRaisesRegex(PhotoCheckinError, "rate_limited"):
            await self.service.check_in(self.bot, self.media, user_id=42)
        self.bot.get_file.assert_not_awaited()
        self.assertEqual(self.service._active, 0)

    async def test_global_concurrency_is_bounded(self) -> None:
        self.service._active = 2
        with self.assertRaisesRegex(PhotoCheckinError, "busy"):
            await self.service.check_in(self.bot, self.media, user_id=42)
        self.bot.get_file.assert_not_awaited()

    async def test_download_size_and_failure_release_slot(self) -> None:
        self.bot.get_file.return_value.file_size = MAX_PHOTO_BYTES + 1
        with self.assertRaisesRegex(PhotoCheckinError, "too_large"):
            await self.service.check_in(self.bot, self.media, user_id=42)
        self.bot.download_file.assert_not_awaited()
        self.assertEqual(self.service._active, 0)

    async def test_metadata_size_rejected_before_any_requests(self) -> None:
        media = self.media.model_copy(update={"file_size": MAX_PHOTO_BYTES + 1})
        with self.assertRaisesRegex(PhotoCheckinError, "too_large"):
            await self.service.check_in(self.bot, media, user_id=42)
        self.redis.set.assert_not_awaited()

    async def test_invalid_or_multiple_codes_do_not_check_in(self) -> None:
        for codes in [
            [],
            ["https://example.com"],
            ["itam-checkin:a.b", "itam-checkin:c.d"],
        ]:
            with patch(
                "services.photo_checkin.decode_photo_isolated",
                AsyncMock(return_value=codes),
            ):
                with self.assertRaises(PhotoCheckinError):
                    await self.service.check_in(self.bot, self.media, user_id=42)
        self.attendance.self_check_in.assert_not_awaited()

    async def test_closed_session_is_not_bypassed(self) -> None:
        self.attendance.self_check_in.side_effect = AttendanceConflict("closed")
        with patch(
            "services.photo_checkin.decode_photo_isolated",
            AsyncMock(return_value=["itam-checkin:a.b"]),
        ):
            with self.assertRaises(AttendanceConflict):
                await self.service.check_in(self.bot, self.media, user_id=42)
        self.assertEqual(self.service._active, 0)

    async def test_cancellation_releases_slot(self) -> None:
        self.bot.get_file.side_effect = asyncio.CancelledError
        with self.assertRaises(asyncio.CancelledError):
            await self.service.check_in(self.bot, self.media, user_id=42)
        self.assertEqual(self.service._active, 0)


class HandlerTests(unittest.IsolatedAsyncioTestCase):
    async def test_replies_and_sender_identity(self) -> None:
        for outcome, expected in [
            (result(), "Чекин засчитан"),
            (result(True), "уже отмечен"),
            (QrChallengeError("QR challenge has expired"), "Срок действия"),
            (AttendanceConflict("closed"), "недоступен"),
            (PhotoCheckinError("no_qr"), "Не нашел"),
        ]:
            service = SimpleNamespace(check_in=AsyncMock())
            if isinstance(outcome, Exception):
                service.check_in.side_effect = outcome
            else:
                service.check_in.return_value = outcome
            message = SimpleNamespace(
                from_user=SimpleNamespace(id=42, is_bot=False),
                photo=["small", "large"],
                document=None,
                answer=AsyncMock(),
            )
            with patch("bot.handlers.photo_checkin._", side_effect=lambda text: text):
                await photo_checkin_handler(message, "bot", service)
            service.check_in.assert_awaited_once_with("bot", "large", user_id=42)
            self.assertIn(expected, message.answer.call_args.args[0])

    async def test_router_private_photos_and_image_documents_only_outside_fsm(
        self,
    ) -> None:
        # Register the actual handler's filters on a fresh router/dispatcher.
        from bot.handlers.photo_checkin import router

        dp = Dispatcher()
        spy = AsyncMock()

        async def callback(message: Message) -> None:
            await spy(message)

        dp.message.register(
            callback, *[f.callback for f in router.message.handlers[0].filters]
        )
        bot = Bot("123456:TEST_TOKEN_FOR_LOCAL_ROUTING")
        try:
            for index, (chat_type, media_type, state, accepted) in enumerate(
                [
                    ("private", "photo", None, True),
                    ("private", "photo", ProfileForm.editing, True),
                    ("group", "photo", None, False),
                    ("private", "image", None, True),
                    ("private", "pdf", None, False),
                    ("private", "photo", "broadcast:editing", False),
                ]
            ):
                context = dp.fsm.get_context(bot=bot, chat_id=42, user_id=42)
                await context.set_state(state)
                kwargs = (
                    {
                        "photo": [
                            PhotoSize(
                                file_id="p", file_unique_id="u", width=600, height=600
                            )
                        ]
                    }
                    if media_type == "photo"
                    else {
                        "document": Document(
                            file_id="d",
                            file_unique_id="u",
                            mime_type="image/png"
                            if media_type == "image"
                            else "application/pdf",
                        )
                    }
                )
                message = Message(
                    message_id=index + 1,
                    date=datetime.now(UTC),
                    chat=Chat(id=42, type=chat_type),
                    from_user=User(id=42, is_bot=False, first_name="Test"),
                    **kwargs,
                )
                spy.reset_mock()
                await dp.feed_update(bot, Update(update_id=index, message=message))
                self.assertEqual(
                    spy.await_count, int(accepted), (chat_type, media_type, state)
                )
        finally:
            await bot.session.close()
            await dp.storage.close()


class DecoderIsolationTests(unittest.IsolatedAsyncioTestCase):
    async def test_decoder_does_not_inherit_secrets(self) -> None:
        process = SimpleNamespace(
            communicate=AsyncMock(return_value=(b'{"codes": []}', b"")),
            returncode=0,
        )
        with patch.dict(
            os.environ,
            {"BOT_TOKEN": "do-not-inherit", "POSTGRES_PASSWORD": "do-not-inherit"},
        ):
            with patch(
                "asyncio.create_subprocess_exec", AsyncMock(return_value=process)
            ) as spawn:
                self.assertEqual(await decode_photo_isolated(b"image"), [])
        self.assertNotIn("BOT_TOKEN", spawn.call_args.kwargs["env"])
        self.assertNotIn("POSTGRES_PASSWORD", spawn.call_args.kwargs["env"])
        self.assertNotIn("PYTHONPATH", spawn.call_args.kwargs["env"])
        self.assertIn("-I", spawn.call_args.args)
        self.assertNotIn("-m", spawn.call_args.args)
        self.assertEqual(Path(spawn.call_args.args[-1]).name, "qr_photo_worker.py")

    async def test_timeout_kills_and_reaps_decoder(self) -> None:
        from unittest.mock import Mock

        process = SimpleNamespace(
            communicate=AsyncMock(side_effect=TimeoutError),
            returncode=None,
            kill=Mock(),
            wait=AsyncMock(),
        )
        with patch("asyncio.create_subprocess_exec", AsyncMock(return_value=process)):
            with self.assertRaisesRegex(PhotoCheckinError, "unreadable"):
                await decode_photo_isolated(b"image")
        process.kill.assert_called_once()
        process.wait.assert_awaited_once()

    async def test_crashed_decoder_does_not_crash_bot(self) -> None:
        process = SimpleNamespace(
            communicate=AsyncMock(return_value=(b"", b"")),
            returncode=-11,
        )
        with patch("asyncio.create_subprocess_exec", AsyncMock(return_value=process)):
            with self.assertRaisesRegex(PhotoCheckinError, "unreadable"):
                await decode_photo_isolated(b"image")


@unittest.skipUnless(
    os.environ.get("QR_NATIVE_TESTS") == "1",
    "Requires libzbar and qrcode; run in QR test container",
)
class NativeDecoderTests(unittest.IsolatedAsyncioTestCase):
    async def test_real_signed_qr_jpeg_png_rotated_and_scaled(self) -> None:
        import qrcode

        issued_at = datetime.now(UTC)
        signer, token = challenge(issued_at)
        image = qrcode.make("itam-checkin:" + token).convert("RGB")
        for format, candidate in [
            ("PNG", image),
            ("JPEG", image.rotate(90, expand=True)),
            ("JPEG", image.resize((900, 900))),
            ("WEBP", image),
        ]:
            with self.subTest(format=format):
                output = io.BytesIO()
                candidate.save(output, format=format)
                codes = await decode_photo_isolated(output.getvalue())
                self.assertEqual(checkin_token(codes), token)
                self.assertEqual(
                    signer.verify(token, now=issued_at).occurrence_id,
                    7,
                )

    async def test_blank_image_invalid_image_and_oversized_dimensions(self) -> None:
        from PIL import Image

        output = io.BytesIO()
        Image.new("RGB", (640, 480), "white").save(output, format="PNG")
        self.assertEqual(await decode_photo_isolated(output.getvalue()), [])
        for data in [b"not an image", b"", b"<svg></svg>"]:
            with self.assertRaises(PhotoCheckinError):
                await decode_photo_isolated(data)
        output = io.BytesIO()
        Image.new("1", (4000, 4000)).save(output, format="PNG")
        with self.assertRaises(PhotoCheckinError):
            await decode_photo_isolated(output.getvalue())

    async def test_real_multiple_codes_and_arbitrary_url(self) -> None:
        import qrcode
        from PIL import Image

        left = qrcode.make("itam-checkin:abc.def").convert("RGB")
        right = qrcode.make("https://example.com").convert("RGB")
        combined = Image.new(
            "RGB",
            (left.width + right.width + 40, max(left.height, right.height)),
            "white",
        )
        combined.paste(left, (0, 0))
        combined.paste(right, (left.width + 40, 0))
        output = io.BytesIO()
        combined.save(output, format="PNG")
        codes = await decode_photo_isolated(output.getvalue())
        with self.assertRaisesRegex(PhotoCheckinError, "multiple_qr"):
            checkin_token(codes)
