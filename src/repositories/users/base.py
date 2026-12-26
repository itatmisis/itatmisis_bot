from abc import ABC, abstractmethod
from .models import TelegramUser, AdminRights
from datetime import datetime


class UserRepositoryBase(ABC):
    @abstractmethod
    async def get_user(
        self, tg_id: int, include_profile: bool = False
    ) -> TelegramUser | None:
        """Получение данных пользователя

        Args:
            tg_id (int): id пользователя в телеграм
            include_profile (bool, optional): флаг, для получение данных профиля


        Returns:
            TelegramUser | None: Данные пользователя
        """
        raise NotImplementedError

    @abstractmethod
    async def get_user_admin_rights(self, tg_id: int) -> AdminRights | None:
        """Получение прав администратора пользователя

        Args:
            tg_id (int): id пользователя в телеграме

        Returns:
            AdminRights | None: права администратора
        """
        raise NotImplementedError

    @abstractmethod
    async def get_users(self, limit: int = 10, offset: int = 0) -> list[TelegramUser]:
        """Получения информации пользователей для сбора статистики"""
        raise NotImplementedError

    @abstractmethod
    async def get_users_after_timestamp(
        self, timestamp_bound: datetime
    ) -> list[TelegramUser]:
        """Получение пользователей, которые были зарегестрированы после опредленной даты/времени"""
        raise NotImplementedError

    @abstractmethod
    async def save_user(
        self,
        tg_id: int,
        first_name: str,
        last_name: str | None,
        username: str | None,
        is_premium: bool = False,
        language_code: str = "ru",
        *,
        private_contact: bool = False,
    ) -> None:
        """Сохранение данных пользователя из телеграма

        используется для определения language_code, хранения информации о правах доступа

        Args:
            tg_id (int): id пользователя в телеграме
            first_name (str): имя пользователя
            last_name (str | None): фамилия пользователя
            username (str | None): имя профиля в телеграме
            is_premium (bool, optional): является ли пользователь премиумом. Defaults to False.
            language_code (str, optional): код языка пользователя из телеграма. Defaults to "ru".
            private_contact: пользователь написал боту или нажал кнопку в личном чате.


        Raises:
            NotImplementedError: _description_
        """
        raise NotImplementedError

    @abstractmethod
    async def is_admin(self, tg_id: int) -> bool:
        """Получение статуса пользователя"""
        raise NotImplementedError

    @abstractmethod
    async def get_admins(self) -> list[int]:
        """Получение списка администраторов, для уведомлений

        Returns:
            list[int]: список id администраторов
        """
        raise NotImplementedError

    @abstractmethod
    async def create_invite_code(
        self, code: str, admin_id: int, rights_ids: list[int]
    ) -> None:
        """Сохранение кода для активации получения прав администратора

        Args:
            code (str): код для активации прав администратора
            admin_id (int): id создателя кода
            rights_ids (list): лист id прав администратора
        """
        raise NotImplementedError

    @abstractmethod
    async def use_invite_code(self, code: str, user_id: int) -> int:
        """Активация пригласительного кода
        гарантирует, что код можно использовать только один раз иначе кидает


        Raises:
            Exception(f"Code already activated by {used_by}") used_by - id пользователя, кто активировал код
        иначе фиксирует время активации кода и id пользователя, который его активировал

        Args:
            code (str): код для активации прав администратора
            user_id (int): id пользователя который активирует код
        """
        raise NotImplementedError

    @abstractmethod
    async def save_profile_data(
        self,
        tg_id: int,
        fio: str | None = None,
        email: str | None = None,
        educational_group: str | None = None,
        portfolio_link: str | None = None,
        majors: list[str] | None = None,
        external_links: list[str] | None = None,
        skills: list[str] | None = None,
        mentor_status: bool = False,
        company: str | None = None,
        is_alumni: bool = False,
        public_name: str | None = None,
    ) -> None:
        """Обновления дополнительной ифнормации профиля"""
        raise NotImplementedError

    async def get_broadcast_users(
        self, auditory: str, *, include_alumni: bool = False
    ) -> list[int]:
        """Получение списка подписчиков для рассылки"""
        raise NotImplementedError

    async def filter_broadcast_users(self, user_ids: list[int]) -> list[int]:
        """Оставить только пользователей с актуальным согласием."""
        raise NotImplementedError
