import datetime as dt
from html import escape

from repositories.coworking import CoworkingRepositoryBase
from repositories.users import UserRepositoryBase
from repositories.users.models import TelegramUser
from repositories.coworking.models import CoworkingStatus


class CoworkingController:
    def __init__(
        self, coworking_repo: CoworkingRepositoryBase, user_repo: UserRepositoryBase
    ) -> None:
        self.coworking_repo = coworking_repo
        self.user_repo = user_repo

    async def get_status(self) -> CoworkingStatus | None:
        return await self.coworking_repo.get_status()

    async def set_status(
        self, tg_id: int, status: str, duration: int | None = None
    ) -> CoworkingStatus:
        user = await self.user_repo.get_user(tg_id)

        if (
            user is None
            or not user.is_admin
            or "coworking" not in user.admin_rights.right_model.values()
        ):
            raise PermissionError(f"user {tg_id} cannot manage coworking")

        return await self.set_status_for_authorized_actor(user, status, duration)

    async def set_status_for_authorized_actor(
        self,
        user: TelegramUser,
        status: str,
        duration: int | None = None,
    ) -> CoworkingStatus:
        """Persist after authorization has been enforced by the calling transport."""

        await self.coworking_repo.set_status(user.tg_id, status, duration)
        display_name = escape(user.first_name or "администратор")
        mention = (
            f"@{escape(user.username)}"
            if user.username is not None
            else f'<a href="tg://user?id={user.tg_id}">{display_name}</a>'
        )
        return CoworkingStatus(
            responsible_mention=mention,
            status=status,
            duration=duration,
            time=dt.datetime.now(),
            responsible_id=user.tg_id,
            responsible_name=" ".join(
                value for value in (user.first_name, user.last_name) if value
            ),
            responsible_username=user.username,
        )

    async def is_subscribed(self, tg_id: int) -> bool:
        return await self.coworking_repo.get_coworking_notifications(tg_id)

    async def subscribe_user(self, tg_id: int, subscribed: bool) -> None:
        await self.coworking_repo.set_coworking_notifications(tg_id, subscribed)

    async def get_subscribed_ids(self) -> list[int]:
        return await self.coworking_repo.get_coworking_subscribed()
