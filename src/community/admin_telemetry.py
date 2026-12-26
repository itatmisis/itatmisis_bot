"""Closed allowlist for client-side admin HTTP error telemetry."""

from __future__ import annotations

from collections.abc import Mapping

_ADMIN_PREFIX = "/api/v1/admin/"
# Mirror the public route templates in frontend/src/admin/errorTelemetry.ts.
_ADMIN_ENDPOINTS = frozenset("""
achievements
achievements/awards/{award_id}
achievements/users
achievements/users/{user_id}/awards
achievements/{achievement_id}
achievements/{achievement_id}/awards
analytics/consultant
analytics/events.csv
analytics/summary
analytics/usage
applications/{application_id}
attendance-exports
attendance-sessions/{session_id}
attendance-sessions/{session_id}/challenge
attendance/{attendance_id}/revoke
attribution/backfill
attribution/catalog
attribution/partners
attribution/units
broadcasts
broadcasts/event/{event_id}
broadcasts/preflight
broadcasts/targets
broadcasts/test-groups
broadcasts/test-self
broadcasts/{broadcast_id}
campaigns
campaigns/{campaign_id}
campaigns/{campaign_id}/publish-program
clubs/users
clubs/{club_id}/members
clubs/{club_id}/members/{user_id}
coworking
coworking/status
events
events/{event_id}
events/{event_id}/achievement-awards
events/{event_id}/achievement-preview
events/{event_id}/applications
events/{event_id}/applications.csv
events/{event_id}/applications.xlsx
events/{event_id}/feedback
events/{event_id}/feedback-link
events/{event_id}/occurrences
events/{event_id}/plans
events/{event_id}/plans.csv
events/{event_id}/plans.xlsx
events/{event_id}/registration-confirmation
events/{event_id}/registration-export
events/{event_id}/registration-link
events/{event_id}/registrations
events/{event_id}/report.xlsx
events/{event_id}/teams
feedback
feedback/{feedback_id}
knowledge/articles
knowledge/articles/{article_id}
knowledge/sections
media/images
mentors
mentors.csv
mentors/export.csv
mentors/users
mentors/{mentor_id}
mentorship-exports
mentorship/events.csv
mentorship/exports
mentorship/requests
mentorship/requests.csv
mentorship/requests/export.csv
mentorship/requests/{request_id}
mentorship/settings
occurrences/{occurrence_id}
occurrences/{occurrence_id}/attendance
occurrences/{occurrence_id}/attendance-display-link
occurrences/{occurrence_id}/attendance-session
occurrences/{occurrence_id}/attendance-sessions
occurrences/{occurrence_id}/attendance.csv
occurrences/{occurrence_id}/bonus
occurrences/{occurrence_id}/manual-check-in
occurrences/{occurrence_id}/scheduled-checkins
occurrences/{occurrence_id}/scheduled-checkins/{key}
occurrences/{occurrence_id}/users
onboarding
onboarding/{challenge_id}
onboarding/{challenge_id}/participants/{user_id}/reward
onboarding/{challenge_id}/stands/prepare
privacy-requests
privacy-requests/{request_id}
roles
roles/export.csv
roles/reviews
roles/reviews/status
roles/users
roles/users/{user_id}/legacy-admin
roles/users/{user_id}/legacy-rights/{right_name}
roles/{assignment_id}
series
series/{series_id}
series/{series_id}/publish-program
teams/{team_id}/members
""".strip().splitlines())


def _section_for(template: str) -> str:
    resource = template.split("/", 1)[0].split(".", 1)[0]
    if resource == "occurrences":
        return "attendance" if template.count("/") > 1 else "events"
    return {
        "attendance-exports": "attendance",
        "attendance-sessions": "attendance",
        "mentors": "mentorship",
        "mentorship-exports": "mentorship",
        "applications": "events",
        "teams": "events",
    }.get(resource, resource)


def validate_admin_action_error(properties: Mapping[str, object]) -> None:
    if properties.keys() != {"section", "endpoint", "http_status"}:
        raise ValueError("admin action error has invalid properties")
    endpoint = properties["endpoint"]
    http_status = properties["http_status"]
    if not isinstance(endpoint, str) or not endpoint.startswith(_ADMIN_PREFIX):
        raise ValueError("admin action error requires a known endpoint template")
    template = endpoint[len(_ADMIN_PREFIX):]
    if template not in _ADMIN_ENDPOINTS:
        raise ValueError("admin action error requires a known endpoint template")
    if properties["section"] != _section_for(template):
        raise ValueError("admin action error has an invalid section")
    if http_status is not None and (type(http_status) is not int or not 400 <= http_status <= 599):
        raise ValueError("admin action error has an invalid HTTP status")
