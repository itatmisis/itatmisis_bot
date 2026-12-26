import type { Campaign, RecordItem } from './api';

export const courseKey = (name: string) => name.trim().toLowerCase().replace(/ё/g, 'е').replace(/\s+/g, ' ');
export const selectionIsOpen = (campaign?: Campaign, at = Date.now()) => !!campaign?.selection_open && (!campaign.closes_at || new Date(campaign.closes_at).getTime() > at);
export function selectionRows(records: RecordItem[]) {
  return records.filter(r => r.kind === 'achievement').map(parent => ({
    parent, child: records.find(r => r.parent_id === parent.id && !['rejected', 'cancelled'].includes(r.status)),
  }));
}
export const isAcmParticipation = (record: RecordItem) => record.kind === 'achievement' && record.source === 'student' && record.data?.achievement_type === 'participation';

export const isAcmBasis = (record: RecordItem) => isAcmParticipation(record) || record.kind === 'achievement' && record.source === 'acm';

export type SelectionGroup = { id: string; acm: boolean; parents: RecordItem[]; children: RecordItem[] };
export function selectionGroups(records: RecordItem[]): SelectionGroup[] {
  const groups = new Map<string, SelectionGroup>();
  for (const parent of records.filter(r => r.kind === 'achievement')) {
    const acm = isAcmParticipation(parent);
    const id = acm ? `acm:${parent.campaign_id}:${parent.student_id}` : parent.id;
    const group = groups.get(id) || { id, acm, parents: [], children: [] };
    group.parents.push(parent);
    groups.set(id, group);
  }
  for (const group of groups.values()) {
    const ids = new Set(group.parents.map(r => r.id));
    group.children = records.filter(r => r.kind === 'subject' && r.campaign_id === group.parents[0].campaign_id && ids.has(r.parent_id || '') && !['rejected', 'cancelled'].includes(r.status));
  }
  return [...groups.values()];
}

// Used by both the dashboard and achievement links: the choice belongs to the ACM group.
export function subjectChoice(records: RecordItem[], parent: RecordItem) {
  const group = selectionGroups(records).find(g => g.parents.some(r => r.id === parent.id));
  if (group && group.children.length > 1) return { conflict: true, parent };
  const item = group?.children[0];
  return { conflict: false, parent: group?.parents.find(r => r.id === item?.parent_id) || parent, item };
}
export function usedCourseKeys(records: RecordItem[], exceptId?: string) {
  return records.filter(r => r.kind === 'subject' && r.id !== exceptId && !['rejected', 'cancelled'].includes(r.status)).map(r => courseKey(r.data.course?.name || ''));
}

export function canSelectBasis(record: RecordItem, campaign: Campaign) {
  return record.kind === 'achievement' && (record.status === 'approved' || record.status === 'review' && !!campaign.config.selection_before_review);
}
