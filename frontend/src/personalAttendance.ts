import type { EventSummary } from './types';

export type AttendanceLocation = { kind: 'events' } | { kind: 'courses' } | { kind: 'course'; courseId: number };
export const attendanceHistoryKey = 'itamProfileAttendance';

export function attendanceLocationFromState(state: unknown): AttendanceLocation | undefined {
  if (!state || typeof state !== 'object') return;
  const record = state as Record<string, unknown>;
  if (record.itamTab !== 'profile' || !record[attendanceHistoryKey] || typeof record[attendanceHistoryKey] !== 'object') return;
  const location = record[attendanceHistoryKey] as Record<string, unknown>;
  if (location.kind === 'events' || location.kind === 'courses') return { kind: location.kind };
  if (location.kind === 'course' && Number.isSafeInteger(location.courseId) && Number(location.courseId) > 0) return { kind: 'course', courseId: Number(location.courseId) };
}

export function attendanceHistoryState(state: unknown, location: AttendanceLocation) {
  return { ...(state && typeof state === 'object' ? state : {}), itamTab: 'profile', [attendanceHistoryKey]: location };
}

export interface AttendedCourse { id: number; title: string; visits: EventSummary[] }

export function groupPersonalAttendance(attended: EventSummary[]): { events: EventSummary[]; courses: AttendedCourse[] } {
  const events: EventSummary[] = [], courses = new Map<number, AttendedCourse>(), seen = new Set<number>();
  const ordered = [...attended].sort((a, b) => (Date.parse(b.next_occurrence?.starts_at || '') || 0) - (Date.parse(a.next_occurrence?.starts_at || '') || 0) || (b.next_occurrence?.id || 0) - (a.next_occurrence?.id || 0));
  for (const event of ordered) {
    const occurrence = event.next_occurrence;
    if (!occurrence?.attended || occurrence.status === 'cancelled' || event.status === 'cancelled' || seen.has(occurrence.id)) continue;
    seen.add(occurrence.id);
    if (event.series_id !== null && event.series_type === 'course') {
      let course = courses.get(event.series_id);
      if (!course) {
        course = { id: event.series_id, title: event.series_title?.trim() || event.title, visits: [] };
        courses.set(event.series_id, course);
      }
      course.visits.push(event);
    } else events.push(event);
  }
  return { events, courses: [...courses.values()] };
}

export function attendanceDate(value: string): string {
  return new Intl.DateTimeFormat('ru-RU', { timeZone: 'Europe/Moscow', day: 'numeric', month: 'long', year: 'numeric' }).format(new Date(value));
}

export function attendanceTime(value: string): string {
  return new Intl.DateTimeFormat('ru-RU', { timeZone: 'Europe/Moscow', hour: '2-digit', minute: '2-digit' }).format(new Date(value));
}
