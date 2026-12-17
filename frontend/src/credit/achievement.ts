import type { Data } from './api';

export function isParticipation(data: Pick<Data, 'achievement_type'>): boolean {
  return data.achievement_type === 'participation';
}

export function achievementLabel(data: Pick<Data, 'achievement_type'>, source = 'student'): string {
  if (isParticipation(data)) return 'Участие в спортивном программировании — ACM MISIS';
  if (source === 'student') return 'Победа / призовое место';
  return source === 'acm' ? 'Активность ACM MISIS' : source === 'section' ? 'Активность в секции' : 'Утверждённый список';
}

export function acceptsCompetition(type: Data['achievement_type'], eventType?: string): boolean {
  return type !== 'participation' || eventType === 'sport';
}
