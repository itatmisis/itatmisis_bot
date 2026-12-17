import type { EventSummary, RoleAssignment } from "./types";

export function roleAppliesToEvent(role: RoleAssignment, event: EventSummary): boolean {
  if (role.scope_type === "platform") return role.scope_id === null;
  const scopeId = {
    community: event.community_id,
    campaign: event.campaign_id,
    series: event.series_id,
    event: event.id,
    club: event.attribution.lead_club_id,
  }[role.scope_type];
  return scopeId != null && role.scope_id === scopeId;
}
