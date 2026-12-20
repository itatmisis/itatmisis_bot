from __future__ import annotations

from dataclasses import dataclass
import hashlib
import logging
import re
from typing import Any

from aiogram import Router
from aiogram.enums import ChatType
from aiogram.filters import BaseFilter
from aiogram.types import LinkPreviewOptions, Message
from aiogram.utils.i18n import gettext as _
from redis.exceptions import RedisError

from bot.settings import Settings
from community.access import ResourceScope, has_permission
from repositories.community.auth import PostgresAuthRepository
from repositories.short_links import (
    MediaChatBindingConflict,
    PostgresShortLinkChatRepository,
)
from services.audit import AdminAuditService
from services.short_links import (
    InvalidShortLinkSlug,
    InvalidShortLinkUrl,
    ShlinkClient,
    ShortLinkConflict,
    ShortLinkUnavailable,
)


router = Router(name="short_links")
log = logging.getLogger(__name__)
_GROUP_TYPES = {ChatType.GROUP, ChatType.SUPERGROUP}
_NEGATIVE_CHAT_ID = re.compile(r"-[1-9][0-9]{0,18}$")


@dataclass(frozen=True)
class ShortLinkRequest:
    url: str = ""
    slug: str | None = None
    valid_arguments: bool = True


def _command(text: str, bot_name: str) -> tuple[str, list[str]] | None:
    parts = text.split()
    if not parts:
        return None
    name = bot_name.lstrip("@").casefold()
    token = parts[0].casefold()
    if token == "@" + name:
        return "shorten", parts[1:]
    if not token.startswith("/"):
        return None
    command, separator, mention = token[1:].partition("@")
    if separator and mention != name:
        return None
    if command not in {"shorten", "chatid", "mediachat"}:
        return None
    return command, parts[1:]


def parse_short_link_request(text: str, bot_name: str) -> ShortLinkRequest | None:
    parsed = _command(text, bot_name)
    if parsed is None or parsed[0] != "shorten":
        return None
    arguments = parsed[1]
    if len(arguments) not in {1, 2}:
        return ShortLinkRequest(valid_arguments=False)
    return ShortLinkRequest(arguments[0], arguments[1] if len(arguments) == 2 else None)


class ShortLinkRequestFilter(BaseFilter):
    async def __call__(
        self, message: Message, settings: Settings
    ) -> bool | dict[str, Any]:
        request = parse_short_link_request(message.text or "", settings.bot_name)
        return {"short_link_request": request} if request is not None else False


class ShortLinkChatCommandFilter(BaseFilter):
    async def __call__(
        self, message: Message, settings: Settings
    ) -> bool | dict[str, Any]:
        parsed = _command(message.text or "", settings.bot_name)
        if parsed is None or parsed[0] not in {"chatid", "mediachat"}:
            return False
        return {"short_link_chat_command": parsed}


async def _allowed_chat(
    message: Message, settings: Settings, repository: PostgresShortLinkChatRepository
) -> bool:
    if message.chat.type == ChatType.PRIVATE:
        return True
    if message.chat.type not in _GROUP_TYPES:
        return False
    if (
        settings.short_link_platform_chat_id
        and message.chat.id == settings.short_link_platform_chat_id
    ):
        return True
    return message.chat.id == await repository.get_media_chat_id()


async def _has_access(
    user_id: int,
    permission: str,
    settings: Settings,
    repository: PostgresAuthRepository,
) -> bool:
    if user_id in settings.owner_ids():
        return True
    user = await repository.get_user(user_id=user_id)
    return user is not None and has_permission(
        user, permission, ResourceScope(community_id=settings.short_link_community_id)
    )


async def _audit(
    audit: AdminAuditService,
    *,
    actor_id: int,
    action: str,
    entity_id: str,
    details: dict[str, Any],
) -> None:
    try:
        await audit.record(
            actor_id=actor_id,
            action=action,
            entity_type="short_link",
            entity_id=entity_id,
            details=details,
        )
    except Exception as error:
        log.warning(
            "event=short_link_audit outcome=failure error_type=%s", type(error).__name__
        )


@router.message(ShortLinkChatCommandFilter())
async def short_link_chat_command_handler(
    message: Message,
    settings: Settings,
    short_link_chat_command: tuple[str, list[str]],
    short_link_auth_repository: PostgresAuthRepository,
    short_link_chat_repository: PostgresShortLinkChatRepository,
    audit_service: AdminAuditService,
) -> None:
    sender = message.from_user
    if sender is None or sender.is_bot or message.sender_chat is not None:
        return
    if not await _has_access(
        sender.id, "links.manage_chats", settings, short_link_auth_repository
    ):
        return
    command, arguments = short_link_chat_command
    if command == "chatid":
        await message.reply(
            _("ID этого чата: {chat_id}").format(chat_id=message.chat.id)
        )
        return
    if message.chat.type not in _GROUP_TYPES:
        await message.reply(
            _("Отправьте /mediachat в чат медиа, который нужно подключить")
        )
        return
    if message.chat.id == settings.short_link_platform_chat_id:
        await message.reply(
            _(
                "Это чат платформы. Чтобы подключить медиа, отправьте /mediachat в чате медиа"
            )
        )
        return
    expected = None
    if arguments:
        if (
            len(arguments) != 2
            or arguments[0] != "replace"
            or not _NEGATIVE_CHAT_ID.fullmatch(arguments[1])
            or int(arguments[1]) < -(2**63)
        ):
            await message.reply(
                _("Чтобы подключить этот медиачат, отправьте /mediachat без параметров")
            )
            return
        expected = int(arguments[1])
    try:
        previous = await short_link_chat_repository.set_media_chat(
            message.chat.id,
            sender.id,
            message.chat.title or "",
            expected_current_chat_id=expected,
        )
    except MediaChatBindingConflict as error:
        if error.current_chat_id is None:
            await message.reply(
                _(
                    "Подключение медиачата изменилось. Повторите /mediachat без параметров"
                )
            )
            return
        await message.reply(
            _(
                "Уже подключён другой медиачат: {chat_id}. "
                "Чтобы заменить его этим чатом, отправьте /mediachat replace {chat_id}"
            ).format(chat_id=error.current_chat_id)
        )
        return
    await _audit(
        audit_service,
        actor_id=sender.id,
        action="short_link.media_chat_configured",
        entity_id=str(message.chat.id),
        details={"chat_id": message.chat.id, "previous_chat_id": previous},
    )
    await message.reply(
        _(
            "Медиачат подключён. ID: {chat_id}\n"
            "Все участники чата могут создавать ссылки: @{bot_name} https://example.com slug\n"
            "Последний параметр можно пропустить"
        ).format(chat_id=message.chat.id, bot_name=settings.bot_name.lstrip("@"))
    )


@router.message(ShortLinkRequestFilter())
async def short_link_handler(
    message: Message,
    settings: Settings,
    short_link_request: ShortLinkRequest,
    short_link_auth_repository: PostgresAuthRepository,
    short_link_chat_repository: PostgresShortLinkChatRepository,
    short_link_client: ShlinkClient | None,
    short_link_redis: Any,
    audit_service: AdminAuditService,
) -> None:
    sender = message.from_user
    if sender is None or sender.is_bot or message.sender_chat is not None:
        return
    if not await _allowed_chat(message, settings, short_link_chat_repository):
        return
    if message.chat.type == ChatType.PRIVATE and not await _has_access(
        sender.id, "links.shorten", settings, short_link_auth_repository
    ):
        await message.reply(
            _(
                "Для создания коротких ссылок в личке нужна роль «Медиаредактор». Её может выдать администратор в ITAM Community"
            )
        )
        return
    if not short_link_request.valid_arguments:
        await message.reply(
            _(
                "Отправьте @{bot_name} https://example.com slug\n"
                "Slug — адрес после l.itatmisis.ru/. Если его пропустить, бот использует заголовок страницы"
            ).format(bot_name=settings.bot_name.lstrip("@"))
        )
        return
    if not settings.short_links_enabled or short_link_client is None:
        await message.reply(
            _("Сервис коротких ссылок пока не подключён. Обратитесь к администратору")
        )
        return

    message_key = f"short-links:message:{message.chat.id}:{message.message_id}"
    try:
        acquired = await short_link_redis.set(
            message_key, "processing", nx=True, ex=180
        )
    except (RedisError, OSError, TimeoutError) as error:
        log.warning(
            "event=short_link_lock outcome=failure error_type=%s", type(error).__name__
        )
        await message.reply(
            _("Сервис коротких ссылок временно недоступен. Попробуйте позже")
        )
        return
    if not acquired:
        return
    completed = False
    try:
        try:
            within_limit = await short_link_redis.set(
                f"short-links:cooldown:{sender.id}", "1", nx=True, ex=5
            )
        except (RedisError, OSError, TimeoutError) as error:
            log.warning(
                "event=short_link_rate_limit outcome=failure error_type=%s",
                type(error).__name__,
            )
            await message.reply(
                _("Сервис коротких ссылок временно недоступен. Попробуйте позже")
            )
            return
        if not within_limit:
            await message.reply(_("Подождите 5 секунд перед следующей ссылкой"))
            return
        try:
            result = await short_link_client.create(
                short_link_request.url,
                short_link_request.slug,
                tags=("itam-bot", "media"),
            )
        except InvalidShortLinkUrl:
            await message.reply(
                _(
                    "Нужна полная ссылка, которая начинается с https:// или http:// и ведёт на публичный сайт"
                )
            )
            return
        except InvalidShortLinkSlug:
            await message.reply(
                _(
                    "Slug должен содержать от 1 до 40 латинских букв, цифр, дефисов или подчёркиваний и начинаться с буквы или цифры"
                )
            )
            return
        except ShortLinkConflict:
            await message.reply(
                _(
                    "Этот slug уже занят другой ссылкой. Укажите другой или пропустите его для автоматического выбора"
                )
            )
            return
        except ShortLinkUnavailable:
            await message.reply(
                _("Сервис коротких ссылок не ответил. Попробуйте позже")
            )
            return
        except Exception as error:
            log.warning(
                "event=short_link outcome=failure error_type=%s", type(error).__name__
            )
            await message.reply(
                _("Не удалось создать короткую ссылку. Попробуйте позже")
            )
            return
        await _audit(
            audit_service,
            actor_id=sender.id,
            action="short_link.reused" if result.reused else "short_link.created",
            entity_id=result.slug,
            details={
                "chat_id": message.chat.id,
                "message_id": message.message_id,
                "url_sha256": hashlib.sha256(
                    short_link_request.url.encode()
                ).hexdigest(),
            },
        )
        await message.reply(
            result.short_url,
            parse_mode=None,
            link_preview_options=LinkPreviewOptions(is_disabled=True),
        )
        completed = True
        try:
            await short_link_redis.set(message_key, "done", ex=86400)
        except (RedisError, OSError, TimeoutError) as error:
            log.warning(
                "event=short_link_deduplication outcome=failure error_type=%s",
                type(error).__name__,
            )
    finally:
        if not completed:
            try:
                await short_link_redis.delete(message_key)
            except (RedisError, OSError, TimeoutError) as error:
                log.warning(
                    "event=short_link_unlock outcome=failure error_type=%s",
                    type(error).__name__,
                )
