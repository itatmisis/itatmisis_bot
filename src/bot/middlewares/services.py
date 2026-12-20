from __future__ import annotations

import typing as tp

from aiogram import BaseMiddleware, types

from services.broadcasts import BroadcastService
from services.coworking import CoworkingService
from services.profile import ProfileService
from repositories.community import (
    PostgresCmsAuthRepository,
    PostgresProfileRepository,
    PostgresShowcaseRepository,
    PostgresOnboardingRepository,
)
from services.audit import AdminAuditService
from community.event_registration import EventRegistrationService


class ServicesMiddleware(BaseMiddleware):
    def __init__(
        self,
        *,
        broadcasts: BroadcastService,
        coworking: CoworkingService,
        profiles: ProfileService,
        mentorship: PostgresShowcaseRepository,
        community_profiles: PostgresProfileRepository,
        event_registration: EventRegistrationService,
        audit: AdminAuditService,
        cms_auth: PostgresCmsAuthRepository,
        onboarding: PostgresOnboardingRepository,
    ) -> None:
        self.broadcasts = broadcasts
        self.coworking = coworking
        self.profiles = profiles
        self.mentorship = mentorship
        self.community_profiles = community_profiles
        self.event_registration = event_registration
        self.audit = audit
        self.cms_auth = cms_auth
        self.onboarding = onboarding

    async def __call__(
        self,
        handler: tp.Callable[
            [types.TelegramObject, dict[str, tp.Any]], tp.Awaitable[tp.Any]
        ],
        event: types.TelegramObject,
        data: dict[str, tp.Any],
    ) -> tp.Any:
        data["broadcast_service"] = self.broadcasts
        data["coworking_service"] = self.coworking
        data["profile_service"] = self.profiles
        data["mentorship_repository"] = self.mentorship
        data["community_profile_repository"] = self.community_profiles
        data["event_registration_service"] = self.event_registration
        data["audit_service"] = self.audit
        data["cms_login_repository"] = self.cms_auth
        data["onboarding_repository"] = self.onboarding
        return await handler(event, data)
