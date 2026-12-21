import logging

from aiogram import Bot, F, Router
from aiogram.enums import ChatType
from aiogram.filters import StateFilter
from aiogram.types import Message
from aiogram.utils.i18n import gettext as _

from community.attendance import AttendanceError, QrChallengeError
from community.tracking_outcomes import OutcomeRecorder, checkin_succeeded
from services.photo_checkin import PhotoCheckinError, PhotoCheckinService

from .profile_states import ProfileForm

router = Router(name="photo_checkin")
log = logging.getLogger(__name__)

ERROR_MESSAGES = {
    "too_large": "Фото слишком большое. Отправь QR‑код как фото, а не как файл, или уменьши файл до 8 МБ",
    "no_qr": "Не нашел QR‑код на фото. Сними код целиком и поближе, без бликов, и отправь снова",
    "unreadable": "Не удалось прочитать фото. Сними QR‑код целиком, без бликов, и отправь как обычное фото, а не как файл",
    "multiple_qr": "На фото несколько QR‑кодов. Отправь отдельное фото одного кода мероприятия",
    "not_checkin": "Это не QR‑код для чекина ITAM. Сфотографируй QR‑код чекина на экране организатора",
    "busy": "Сейчас обрабатываю другие фото. Через несколько секунд отправь свежий снимок QR‑кода",
    "rate_limited": "Подожди несколько секунд перед отправкой следующего фото",
}


@router.message(
    StateFilter(None, ProfileForm.editing),
    F.chat.type == ChatType.PRIVATE,
    F.photo | F.document.mime_type.in_({"image/jpeg", "image/png", "image/webp"}),
)
async def photo_checkin_handler(
    message: Message, bot: Bot, photo_checkin_service: PhotoCheckinService,
    track_outcome: OutcomeRecorder | None = None,
) -> None:
    if message.from_user is None or message.from_user.is_bot:
        return
    media = message.photo[-1] if message.photo else message.document
    if media is None:
        return
    try:
        result = await photo_checkin_service.check_in(
            bot, media, user_id=message.from_user.id
        )
    except PhotoCheckinError as error:
        text = ERROR_MESSAGES.get(str(error))
        if text is None:
            log.warning("photo_checkin_unavailable reason=%s", type(error).__name__)
        text = (
            text
            or "Не удалось обработать фото. Попробуй еще раз или открой сканер чекина в приложении"
        )
    except QrChallengeError as error:
        text = (
            "Срок действия QR‑кода истек. Сфотографируй обновленный код на экране организатора и сразу отправь сюда"
            if "expired" in str(error)
            else "Этот QR‑код недействителен. Отправь фото текущего кода на экране организатора"
        )
    except AttendanceError:
        text = "Чекин по этому коду недоступен. Попроси организатора проверить, что чекин открыт, и показать текущий QR‑код"
    except Exception as error:
        # Exception messages from network clients can contain credentials.
        log.warning("photo_checkin_failed error_type=%s", type(error).__name__)
        text = "Не удалось подтвердить чекин. Попробуй еще раз: повторно баллы не начислятся"
    else:
        checkin_succeeded(track_outcome, result, "bot_photo")
        text = (
            "Ты уже отмечен по этому QR-коду"
            if result.already_checked_in
            else "Чекин засчитан. Твое посещение сохранено и видно в профиле"
        )
    await message.answer(_(text))
