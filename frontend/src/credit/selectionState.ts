import type { Campaign, RecordItem } from './api';

export const courseKey = (name: string) => name.trim().toLowerCase().replace(/ё/g, 'е').replace(/\s+/g, ' ');
export const selectionIsOpen = (campaign?: Campaign, at = Date.now()) => !!campaign?.selection_open && (!campaign.closes_at || new Date(campaign.closes_at).getTime() > at);
export function selectionRows(records: RecordItem[]) {
  return records.filter(r => r.kind === 'achievement').map(parent => ({
    parent, child: records.find(r => r.parent_id === parent.id && !['rejected', 'cancelled'].includes(r.status)),
  }));
}
export function usedCourseKeys(records: RecordItem[], exceptId?: string) {
  return records.filter(r => r.kind === 'subject' && r.id !== exceptId && !['rejected', 'cancelled'].includes(r.status)).map(r => courseKey(r.data.course?.name || ''));
}

export function canSelectBasis(record: RecordItem, campaign: Campaign) {
  return record.kind === 'achievement' && (record.status === 'approved' || record.status === 'review' && !!campaign.config.selection_before_review);
}
