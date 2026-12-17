export function normalizedGroup(value: string): string {
  return value.normalize('NFKC').toUpperCase().replace(/[‐‑‒–—−]/g, '-').replace(/\s+/g, '').replace(/^(\p{L}+)(?=\d)/u, '$1-');
}
export function groupDirection(value: string): string {
  return normalizedGroup(value).match(/^\p{L}+/u)?.[0] || '';
}
export type RegistryFilters = { student_ids: string[]; groups: string[]; directions: string[]; status: string; source: string };
type RegistryRecord = { student_id: string; educational_group: string; kind: string; status: string; source: string; data: { educational_group?: string } };
export function matchesRegistry(record: RegistryRecord, filters: RegistryFilters): boolean {
  const group = record.data.educational_group || record.educational_group;
  return record.kind === 'achievement'
    && (!filters.student_ids.length || filters.student_ids.includes(record.student_id))
    && (!filters.groups.length || filters.groups.map(normalizedGroup).includes(normalizedGroup(group)))
    && (!filters.directions.length || filters.directions.includes(groupDirection(group)))
    && (!filters.status || filters.status === record.status)
    && (!filters.source || filters.source === record.source);
}
