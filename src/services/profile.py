from __future__ import annotations

from datetime import datetime

from repositories.users import UserRepositoryBase
from repositories.users.models import TelegramUser
from services.audit import AdminAuditService
from utils.code import create_invite_code


class ProfileService:
    """Profile and profile-administration use cases."""

    def __init__(self, users: UserRepositoryBase, audit: AdminAuditService) -> None:
        self.users = users
        self.audit = audit

    async def save(self, draft: TelegramUser) -> TelegramUser:
        await self.users.save_profile_data(draft.tg_id, **draft.profile.model_dump())
        return draft

    async def export_since(
        self, actor_id: int, timestamp: datetime
    ) -> list[TelegramUser]:
        users = await self.users.get_users_after_timestamp(timestamp)
        await self.audit.record(
            actor_id=actor_id,
            action="profiles.exported",
            entity_type="profile_export",
            details={"since": timestamp.isoformat(), "row_count": len(users)},
        )
        return users

    async def create_admin_invite(self, actor_id: int, rights_ids: list[int]) -> str:
        code = create_invite_code(actor_id)
        await self.users.create_invite_code(code, actor_id, rights_ids)
        await self.audit.record(
            actor_id=actor_id,
            action="admin_invite.created",
            entity_type="admin_invite",
            details={"rights_ids": rights_ids},
        )
        return code

    async def activate_admin_invite(self, user_id: int, code: str) -> int:
        creator_id = await self.users.use_invite_code(code, user_id)
        await self.audit.record(
            actor_id=creator_id,
            action="admin_invite.activated",
            entity_type="telegram_user",
            entity_id=str(user_id),
        )
        return creator_id
