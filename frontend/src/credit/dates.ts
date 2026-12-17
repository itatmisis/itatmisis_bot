function validParts(year: number, month: number, day: number): boolean {
  const leap = year % 4 === 0 && (year % 100 !== 0 || year % 400 === 0);
  const days = [31, leap ? 29 : 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31];
  return year >= 1000 && year <= 9999 && month >= 1 && month <= 12 && day >= 1 && day <= days[month - 1];
}

export function isCalendarDate(value: string): boolean {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value);
  return !!match && validParts(Number(match[1]), Number(match[2]), Number(match[3]));
}

export function calendarDateLabel(value: string): string {
  return isCalendarDate(value) ? value.split('-').reverse().join('.') : value;
}

export function parseCalendarDate(text: string): string | null {
  const value = text.trim();
  const match = /^(\d{2})\.(\d{2})\.(\d{4})$/.exec(value) || /^(\d{2})(\d{2})(\d{4})$/.exec(value);
  if (!match || !validParts(Number(match[3]), Number(match[2]), Number(match[1]))) return null;
  return `${match[3]}-${match[2]}-${match[1]}`;
}

export function calendarDateError(text: string, min = '', max = '', required = false): string {
  if (!text.trim()) return required ? 'Укажите дату.' : '';
  const value = parseCalendarDate(text);
  if (!value) return 'Укажите существующую дату в формате ДД.ММ.ГГГГ, например 12.09.2026.';
  if (min && value < min) return `Дата должна быть не раньше ${calendarDateLabel(min)}.`;
  if (max && value > max) return `Дата должна быть не позже ${calendarDateLabel(max)}.`;
  return '';
}

export function moscowToday(now = new Date()): string {
  const parts = new Intl.DateTimeFormat('en', { timeZone: 'Europe/Moscow', year: 'numeric', month: '2-digit', day: '2-digit' }).formatToParts(now);
  return ['year', 'month', 'day'].map(type => parts.find(part => part.type === type)!.value).join('-');
}

export function competitionDate(value: string): string | null {
  return isCalendarDate(value) ? value : null;
}

export function competitionSelection(value?: { id: string; data: { held_on: string } }) {
  return { competition_id: value?.id || null, won_on: competitionDate(value?.data.held_on || '') };
}
