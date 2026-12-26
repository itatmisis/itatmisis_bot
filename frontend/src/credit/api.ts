import { calendarDateLabel, isCalendarDate } from './dates';
import { getSessionToken } from '../api';
import { requestError, validationMessage } from './validation';

export type Member = { user_id: number; achievements: boolean; subjects: boolean; notify_uploads: boolean };
export type CampaignConfig = { title: string; starts_on: string; ends_on: string; accepting: boolean; rules: string; members: Member[]; artifact_required: boolean; selection_before_review?: boolean; selection_notify_on_open?: boolean; order_date: string; order_number: string; signatory: string; session_label: string; restricted_wording: string };
export type Campaign = { id: number; version: number; rules_version: number; title: string; config: CampaignConfig; selection_open: boolean; opens_at: string | null; closes_at: string | null; selection_rules?: string };
export type Access = { user_id: number; role: 'administrator' | 'reviewer' | 'reader'; all_students: boolean; groups: string[]; student_ids: string[]; departments: string[]; can_download: boolean; all_submissions?: boolean; name?: string; username?: string | null };
export type BotUser = { user_id: number; name: string; username: string | null; educational_group: string; access_role: Access['role'] | null };
export type Bootstrap = { telegram_username: string; user_id: number; name: string; educational_group: string; access: Access | null; campaigns: Campaign[] };
export type CatalogData = { name: string; teacher: string; event_type: 'hackathon' | 'sport' | 'ml' | 'other'; held_on: string; website: string; participants: string; prize_pool: string; conditions: string; restricted: boolean; benefit: string; groups: string[]; aliases?: string[] };
export type Catalog = { id: string; campaign_id: number; kind: 'course' | 'competition'; version: number; verified: boolean; data: CatalogData };
export type Data = { achievement_type?: 'victory' | 'participation'; telegram_username?: string; artifact_text?: string; name: string; educational_group: string; email: string; competition_id: string | null; competition?: CatalogData; won_on: string | null; result: string; description: string; role: string; team: string; track: string; artifacts: string[]; file_ids: string[]; file_categories?: Record<string, string>; primary_file_id: string | null; accepted_rules_version: number | null; late_days?: number; course?: CatalogData; course_id?: string; course_version?: number; evidence?: string; source_list?: string; proposed_course_id?: string; rules_snapshot?: string; source_sha256?: string; source_row?: number };
export type AIRecommendation = { version: number; verdict: 'match' | 'check' | 'issue'; conclusion: string; checked_at: string; details: { checks: string[]; evidence?: { file_id: string; filename: string; page: number; text: string }[] } };
export type RecordItem = { private_fio?: string; id: string; campaign_id: number; campaign_title?: string; student_id: string; user_id: number | null; name: string; educational_group: string; department: string; kind: 'achievement' | 'subject'; parent_id: string | null; source: string; status: string; version: number; data: Data; updated_at: string; submitted_at: string | null; ai_recommendation?: AIRecommendation | null };
export type Material = { id: string; name: string; category: string; content_type: string; size_bytes: number };
export type Detail = RecordItem & { can_check_conditions?: boolean; can_select_subject?: boolean; basis_pending?: boolean; acm_approval?: { blocked: boolean; missing: string[]; message: string } | null; achievement?: RecordItem; current_version: number; versions: { version: number; created_at: string }[]; reviews: { reviewer_id: number; reviewer_name: string; decision: string; reason: string; changes: string }[]; check: { reviewer_id: number; evidence: string } | null; files: Material[]; can_review: boolean; can_preapprove: boolean; audit: { id: number; action: string; created_at: string; data: unknown }[] };
export type Student = { id: string; user_id: number | null; name: string; educational_group: string; department: string };
export type ExportJob = { id: string; format: string; state: string; error: string; created_at: string; count: number };

let portalToken: string | undefined;
export function setCreditToken(token: string | undefined) { portalToken = token; }
const apiBase = (import.meta.env.VITE_API_BASE_URL || '').replace(/\/$/, '');
const base = apiBase + '/api/v1/credit';
export const publishedRulesUrl = 'https://info.itatmisis.ru/perezachet-predmetov';

export async function getPublishedRules(signal: AbortSignal): Promise<string> {
  const result = await fetch(apiBase + '/api/v1/public/showcase/pages/perezachet-predmetov', { signal, cache: 'no-store' });
  if (!result.ok) throw new Error('Не удалось загрузить опубликованные правила. Попробуйте ещё раз.');
  const page = await result.json();
  if (page.slug !== 'perezachet-predmetov' || page.status !== 'published' || typeof page.body !== 'string' || page.body.trim().length < 10 || page.body.length > 30000) {
    throw new Error('Опубликованные правила недоступны или не подходят для сохранения. Проверьте текст на сайте.');
  }
  return page.body;
}

async function response(path: string, options: RequestInit = {}) {
  const headers = new Headers(options.headers);
  const token = portalToken || getSessionToken();
  if (token) headers.set('Authorization', `Bearer ${token}`);
  if (typeof options.body === 'string') headers.set('Content-Type', 'application/json');
  let result: Response;
  try { result = await fetch(base + path, { ...options, headers, cache: 'no-store' }); }
  catch { throw new Error('Нет связи с сервером. Проверьте подключение к интернету и повторите действие.'); }
  if (!result.ok) {
    const body = await result.json().catch(() => null);
    if (path.startsWith('/login/password') && [400, 401, 403, 410, 429].includes(result.status)) {
      const message = validationMessage(body?.detail);
      if (message) throw new Error(message);
    }
    throw new Error(requestError(result.status, body?.detail, options.body instanceof File));
  }
  return result;
}
async function readJson<T>(result: Response): Promise<T> {
  try { return await result.json(); }
  catch { throw new Error('Не удалось прочитать ответ сервера. Проверьте, сохранились ли изменения, прежде чем повторить действие.'); }
}
export async function api<T>(path: string, data?: unknown): Promise<T> {
  return readJson<T>(await response(path, data === undefined ? {} : { method: 'POST', body: JSON.stringify(data) }));
}
export async function sendFile<T>(path: string, file: File): Promise<T> {
  if (!file.size) throw new Error('Файл пустой. Сохраните его заново и выберите новую копию.');
  if (file.size > 20 * 1024 * 1024) throw new Error(requestError(413, null, true));
  return readJson<T>(await response(path + (path.includes('?') ? '&' : '?') + 'filename=' + encodeURIComponent(file.name), { method: 'POST', body: file }));
}
export async function blob(path: string): Promise<Blob> { return (await response(path)).blob(); }
export async function download(path: string, name: string) {
  const url = URL.createObjectURL(await blob(path));
  const anchor = document.createElement('a'); anchor.href = url; anchor.download = name; anchor.click();
  setTimeout(() => URL.revokeObjectURL(url), 30000);
}
export const statusName: Record<string, string> = { draft: 'Черновик', review: 'На рассмотрении', revision: 'Нужно исправить', rejected: 'Отклонено', approved: 'Подтверждено', finalized: 'В распоряжении', cancelled: 'Отменено', pending: 'Ожидает решения', approve: 'Подтверждено', reject: 'Отклонено', ready: 'Готово', running: 'Собирается', failed: 'Ошибка', sent: 'Доставлено', sending: 'Отправляется' };
export const emptyCatalog: CatalogData = { name: '', teacher: '', event_type: 'hackathon', held_on: '', website: '', participants: '', prize_pool: '', conditions: '', restricted: false, benefit: 'Отлично / зачтено', groups: [], aliases: [] };
export const textLines = (s: string) => s.split('\n').map(v => v.trim()).filter(Boolean);
export const dateLabel = (s?: string | null) => !s ? '—' : isCalendarDate(s) ? calendarDateLabel(s) : /^\d{4}-\d{2}-\d{2}T/.test(s) ? new Date(s).toLocaleString('ru-RU', { timeZone: 'Europe/Moscow', dateStyle: 'medium', timeStyle: 'short' }) : s;
