export type AcmCondition = 'pending' | 'passed' | 'failed';
export type AcmCheck = { version: number; participation: AcmCondition; attendance: AcmCondition; practice: AcmCondition; note: string; updated_by: number | null; updated_by_name: string | null; updated_at: string | null };
export type AcmEntry = { campaign_id: number; student_id: string; user_id: number | null; name: string; educational_group: string; telegram_username: string | null; can_edit: boolean; check: AcmCheck;
  participations: { id: string; title: string; result: string; status: string; version: number }[];
  subjects: { id: string; name: string; teacher: string; status: string }[];
};
export const acmConditions = [
  { key: 'participation', label: 'Участие в соревнованиях' },
  { key: 'attendance', label: 'Посещаемость' },
  { key: 'practice', label: 'Нарешка' },
] as const;
export function acmResult(check: Pick<AcmCheck, 'participation' | 'attendance' | 'practice'>): AcmCondition {
  const values = acmConditions.map(c => check[c.key]);
  return values.includes('failed') ? 'failed' : values.every(v => v === 'passed') ? 'passed' : 'pending';
}
export const acmResultLabel = { pending: 'Проверка не завершена', passed: 'Условия выполнены', failed: 'Есть невыполненные условия' };
