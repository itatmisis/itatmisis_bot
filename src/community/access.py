from __future__ import annotations

from dataclasses import dataclass

from .models import AuthenticatedUser, RoleAssignment


ROLE_PERMISSIONS: dict[str, frozenset[str]] = {
    "owner": frozenset({"*"}),
    "platform_admin": frozenset({"*"}),
    "community_manager": frozenset(
        {
            "events.read",
            "events.write",
            "attendance.manage",
            "points.manage",
            "content.write",
            "applications.manage",
            "analytics.read",
            "broadcasts.manage",
            "coworking.manage",
            "privacy.manage",
            "mentorship.manage",
            "onboarding.manage",
        }
    ),
    "content_editor": frozenset({"events.read", "events.write", "content.write"}),
    "media_editor": frozenset({"links.shorten"}),
    "event_organizer": frozenset(
        {"events.read", "attendance.manage", "points.manage", "applications.manage"}
    ),
    "course_editor": frozenset(
        {
            "events.read",
            "events.write",
            "attendance.manage",
            "points.manage",
            "content.write",
            "course.communicate",
        }
    ),
    "course_teacher": frozenset(
        {
            "events.read",
            "events.write",
            "attendance.manage",
            "points.manage",
            "course.communicate",
        }
    ),
    "course_admin": frozenset(
        {
            "events.read",
            "events.write",
            "attendance.manage",
            "points.manage",
            "content.write",
            "course.communicate",
        }
    ),
    "analyst": frozenset(
        {"analytics.read", "events.read", "audit.read", "consultant.dashboard.read"}
    ),
    "external_consultant": frozenset({"consultant.dashboard.read"}),
    "coworking_manager": frozenset({"coworking.manage"}),
    "mentorship_manager": frozenset({"mentorship.manage"}),
}


LEGACY_RIGHT_PERMISSIONS: dict[str, frozenset[str]] = {
    "itam_broadcast": frozenset({"broadcasts.manage"}),
    "digest": frozenset({"content.write"}),
    "coworking": frozenset({"coworking.manage"}),
}


@dataclass(frozen=True)
class ResourceScope:
    community_id: int | None = None
    campaign_id: int | None = None
    series_id: int | None = None
    event_id: int | None = None
    club_id: int | None = None


def assignment_matches_scope(
    assignment: RoleAssignment,
    scope: ResourceScope,
) -> bool:
    if assignment.scope_type == "platform":
        return assignment.scope_id is None
    expected_scope_id = {
        "community": scope.community_id,
        "campaign": scope.campaign_id,
        "series": scope.series_id,
        "event": scope.event_id,
        "club": scope.club_id,
    }.get(assignment.scope_type)
    return expected_scope_id is not None and assignment.scope_id == expected_scope_id


def is_external_consultant(user: AuthenticatedUser) -> bool:
    return any(assignment.role == "external_consultant" for assignment in user.roles)


def has_permission(
    user: AuthenticatedUser,
    permission: str,
    scope: ResourceScope,
) -> bool:
    if is_external_consultant(user) and permission != "consultant.dashboard.read":
        return False
    for assignment in user.roles:
        role_permissions = ROLE_PERMISSIONS.get(assignment.role, frozenset())
        if (
            "*" in role_permissions or permission in role_permissions
        ) and assignment_matches_scope(
            assignment,
            scope,
        ):
            return True

    if user.is_admin:
        for right in user.legacy_rights:
            if permission in LEGACY_RIGHT_PERMISSIONS.get(right, frozenset()):
                return True
    return False


def has_permission_in_any_scope(
    user: AuthenticatedUser,
    permission: str,
) -> bool:
    """Check a permission without granting access to a specific resource."""
    if is_external_consultant(user) and permission != "consultant.dashboard.read":
        return False
    for assignment in user.roles:
        role_permissions = ROLE_PERMISSIONS.get(assignment.role, frozenset())
        if "*" in role_permissions or permission in role_permissions:
            return True
    if user.is_admin:
        return any(
            permission in LEGACY_RIGHT_PERMISSIONS.get(right, frozenset())
            for right in user.legacy_rights
        )
    return False


def allowed_club_ids(
    user: AuthenticatedUser,
    permission: str,
    *,
    community_id: int,
) -> set[int] | None:
    """Return None for broad access, otherwise explicitly allowed clubs."""
    if is_external_consultant(user):
        return set()
    if has_permission(user, permission, ResourceScope(community_id=community_id)):
        return None
    result: set[int] = set()
    for assignment in user.roles:
        permissions = ROLE_PERMISSIONS.get(assignment.role, frozenset())
        if (
            assignment.scope_type == "club"
            and assignment.scope_id is not None
            and ("*" in permissions or permission in permissions)
        ):
            result.add(assignment.scope_id)
    return result


def can_use_club_attribution(
    user: AuthenticatedUser,
    permission: str,
    *,
    community_id: int,
    lead_club_id: int | None,
    participating_club_ids: list[int] | None = None,
) -> bool:
    allowed = allowed_club_ids(user, permission, community_id=community_id)
    if allowed is None:
        return True
    requested = {
        club_id
        for club_id in [lead_club_id, *(participating_club_ids or [])]
        if club_id is not None
    }
    return bool(requested) and requested.issubset(allowed)
