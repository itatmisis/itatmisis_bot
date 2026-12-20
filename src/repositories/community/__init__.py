from .auth import PostgresAuthRepository
from .analytics import PostgresAnalyticsRepository
from .achievements import PostgresAchievementRepository
from .attendance import PostgresAttendanceRepository
from .campaigns import PostgresCampaignRepository
from .events import PostgresEventRepository
from .knowledge import PostgresKnowledgeRepository
from .notifications import PostgresNotificationRepository
from .participation import PostgresParticipationRepository
from .profiles import PostgresProfileRepository
from .roles import PostgresRoleRepository
from .series import PostgresSeriesRepository
from .showcase import PostgresShowcaseRepository
from .tracking import PostgresTrackingRepository
from .attribution import PostgresAttributionRepository
from .privacy import PostgresPrivacyRepository
from .feedback import PostgresFeedbackRepository
from .directory import PostgresDirectoryRepository
from .consents import PostgresPersonalDataConsentRepository
from .cms_auth import PostgresCmsAuthRepository
from .onboarding import PostgresOnboardingRepository

__all__ = [
    "PostgresAttendanceRepository",
    "PostgresAnalyticsRepository",
    "PostgresAchievementRepository",
    "PostgresAuthRepository",
    "PostgresCampaignRepository",
    "PostgresEventRepository",
    "PostgresKnowledgeRepository",
    "PostgresNotificationRepository",
    "PostgresParticipationRepository",
    "PostgresProfileRepository",
    "PostgresRoleRepository",
    "PostgresSeriesRepository",
    "PostgresShowcaseRepository",
    "PostgresTrackingRepository",
    "PostgresAttributionRepository",
    "PostgresPrivacyRepository",
    "PostgresFeedbackRepository",
    "PostgresDirectoryRepository",
    "PostgresPersonalDataConsentRepository",
    "PostgresCmsAuthRepository",
    "PostgresOnboardingRepository",
]
