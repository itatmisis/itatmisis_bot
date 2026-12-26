export function queueNavigation(ids: string[], selected: string) {
  const index = ids.indexOf(selected);
  return { index, total: ids.length, previous: index > 0 ? ids[index - 1] : undefined, next: index >= 0 ? ids[index + 1] : undefined };
}

type Reviewable = { basis_pending?: boolean; acm_approval?: { blocked: boolean } | null; version: number; current_version: number; status: string; can_review: boolean; reviews: { reviewer_id: number; decision: string }[] };
export function canReviewCurrent(record: Reviewable | undefined, readOnly: boolean): boolean {
  return !!record && !readOnly && record.can_review && record.status === 'review' && record.version === record.current_version;
}
export function canQuickApprove(record: Reviewable | undefined, readOnly: boolean, reviewerId?: number, approvedVersion?: number): boolean {
  return !!record && canReviewCurrent(record, readOnly) && record.version !== approvedVersion
    && !record.reviews.some(r => r.reviewer_id === reviewerId && r.decision === 'approve');
}
