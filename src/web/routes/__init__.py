from .auth import router as auth_router
from .admin_attendance import router as admin_attendance_router
from .admin_achievements import router as admin_achievements_router
from .admin_analytics import router as admin_analytics_router
from .admin_attribution import router as admin_attribution_router
from .admin_broadcasts import router as admin_broadcasts_router
from .admin_coworking import router as admin_coworking_router
from .campaigns import admin_router as admin_campaigns_router
from .admin_events import router as admin_events_router
from .admin_knowledge import router as admin_knowledge_router
from .admin_occurrences import router as admin_occurrences_router
from .admin_participation import router as admin_participation_router
from .admin_roles import router as admin_roles_router
from .admin_series import router as admin_series_router
from .admin_showcase import router as admin_showcase_router
from .attendance import router as attendance_router
from .attendance_exports import router as attendance_exports_router
from .mentorship_exports import router as mentorship_exports_router
from .campaigns import router as campaigns_router
from .config import router as config_router
from .cms import router as cms_router
from .cms_auth import router as cms_auth_router
from .events import router as events_router
from .knowledge import router as knowledge_router
from .participation import router as participation_router
from .profiles import router as profiles_router
from .series import router as series_router
from .showcase import router as showcase_router
from .tracking import router as tracking_router
from .telemetry import router as telemetry_router
from .privacy import router as privacy_router
from .feedback import router as feedback_router
from .directory import router as directory_router
from .admin_clubs import router as admin_clubs_router
from .media import router as media_router
from .consents import router as personal_data_consent_router
from .legal import router as legal_router
from .onboarding import router as onboarding_router, admin_router as admin_onboarding_router

__all__ = [
    "admin_attendance_router",
    "admin_achievements_router",
    "admin_analytics_router",
    "admin_attribution_router",
    "admin_broadcasts_router",
    "admin_coworking_router",
    "admin_campaigns_router",
    "admin_events_router",
    "admin_knowledge_router",
    "admin_occurrences_router",
    "admin_participation_router",
    "admin_roles_router",
    "admin_series_router",
    "admin_showcase_router",
    "attendance_router",
    "attendance_exports_router",
    "mentorship_exports_router",
    "campaigns_router",
    "config_router",
    "cms_router",
    "cms_auth_router",
    "auth_router",
    "events_router",
    "knowledge_router",
    "participation_router",
    "profiles_router",
    "series_router",
    "showcase_router",
    "tracking_router",
    "telemetry_router",
    "privacy_router",
    "feedback_router",
    "directory_router",
    "admin_clubs_router",
    "media_router",
    "personal_data_consent_router",
    "legal_router",
    "onboarding_router",
    "admin_onboarding_router",
]
