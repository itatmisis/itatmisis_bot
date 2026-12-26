import typing as tp

from aiogram import BaseMiddleware, types
from aiogram.enums import ChatType

from repositories.users import UserRepositoryBase


def _private_contact(event: types.TelegramObject, user_id: int) -> bool:
    """Group activity and chat membership updates do not reopen a private chat."""
    if not isinstance(event, types.Update):
        return False
    message = event.callback_query.message if event.callback_query else event.message
    return (
        isinstance(message, types.Message)
        and message.chat.type == ChatType.PRIVATE
        and message.chat.id == user_id
    )


class UserMiddleware(BaseMiddleware):
    """
    Middleware для обработки пользователей.

    Обеспечивает:
    - Автоматическое сохранение информации о пользователях
    - Предоставление доступа к репозиторию пользователей
    - Управление профилями пользователей в обработчиках

    Attributes:
        user_repo: Репозиторий для работы с пользователями
    """

    def __init__(self, user_repo: UserRepositoryBase) -> None:
        """
        Инициализация middleware.

        Args:
            user_repo: Репозиторий для работы с пользователями
        """
        self.user_repo = user_repo

    async def __call__(
        self,
        handler: tp.Callable[
            [types.TelegramObject, tp.Dict[str, tp.Any]], tp.Awaitable[tp.Any]
        ],
        event: types.TelegramObject,
        data: tp.Dict[str, tp.Any],
    ) -> tp.Any:
        """
        Обработка каждого запроса.

        Сохраняет информацию о пользователе и добавляет в data:
        - user_repo: Репозиторий пользователей
        - tg_user: Профиль пользователя из базы данных

        Args:
            handler: Следующий обработчик в цепочке
            event: Объект события Telegram
            data: Данные для передачи между обработчиками

        Returns:
            Результат выполнения следующего обработчика
        """
        if data.get("skip_user_persistence"):
            return await handler(event, data)
        aiogram_user: tp.Optional[types.User] = data.get("event_from_user")
        if aiogram_user is None:
            return await handler(event, data)
        language_code = (aiogram_user.language_code or "ru").split("-", 1)[0]
        if language_code not in {"ru", "en"}:
            language_code = "ru"
        await self.user_repo.save_user(
            aiogram_user.id,
            aiogram_user.first_name,
            aiogram_user.last_name,
            aiogram_user.username,
            aiogram_user.is_premium or False,
            language_code,
            private_contact=_private_contact(event, aiogram_user.id),
        )
        data["user_repo"] = self.user_repo
        data["tg_user"] = await self.user_repo.get_user(aiogram_user.id, True)

        result = await handler(event, data)

        return result
