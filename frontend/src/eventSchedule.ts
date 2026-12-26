import type { EventSummary } from "./types";

export type EventSortOrder = "upcoming_first" | "date_asc" | "date_desc" | "title_asc" | "title_desc";

export function isCurrentEvent(event: EventSummary, now = Date.now()): boolean {
  return Boolean(event.next_occurrence && event.next_occurrence.status !== "cancelled"
    && new Date(event.next_occurrence.ends_at).getTime() > now);
}

export type AdminEventPeriod = "all" | "active" | "upcoming" | "past" | "undated";

export function matchesAdminPeriod(event: EventSummary, period: AdminEventPeriod, now = Date.now()): boolean {
  switch (period) {
    case "all": return true;
    case "active":
      return event.status !== "cancelled" && (isCurrentEvent(event, now) || (event.status === "draft" && !event.next_occurrence));
    case "upcoming": return isCurrentEvent(event, now);
    case "past": return Boolean(event.next_occurrence) && !isCurrentEvent(event, now);
    case "undated": return !event.next_occurrence;
  }
}

export function compareAdminEvents(left: EventSummary, right: EventSummary, order: EventSortOrder, now: number): number {
  if (order === "upcoming_first") {
    const group = (event: EventSummary) => isCurrentEvent(event, now) ? 0 : event.next_occurrence ? 2 : 1;
    const difference = group(left) - group(right);
    if (difference) return difference;
    order = group(left) === 0 ? "date_asc" : "date_desc";
  }
  if (order === "title_asc" || order === "title_desc") {
    const difference = left.title.localeCompare(right.title, "ru-RU");
    return (order === "title_asc" ? difference : -difference) || right.id - left.id;
  }
  const leftTime = left.next_occurrence ? new Date(left.next_occurrence.starts_at).getTime() : Infinity;
  const rightTime = right.next_occurrence ? new Date(right.next_occurrence.starts_at).getTime() : Infinity;
  if (leftTime === rightTime) return right.id - left.id;
  if (!Number.isFinite(leftTime)) return 1;
  if (!Number.isFinite(rightTime)) return -1;
  return order === "date_asc" ? leftTime - rightTime : rightTime - leftTime;
}
