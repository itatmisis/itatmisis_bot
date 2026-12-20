import { useEffect, useState } from 'react';
import { api, dateLabel, download, getPublishedRules, publishedRulesUrl, sendFile, textLines, type Access, type Bootstrap, type Campaign, type CampaignConfig, type ExportJob, type Student } from './api';
import { MarkdownContent } from '../MarkdownContent';
import { BotUserPicker } from './BotUserPicker';
import { Field, Notice, Status, useAction } from './shared';
import { DateInput } from './DateInput';

export function CampaignSettings({ campaign, onSaved, ownId }: { campaign?: Campaign; onSaved: (id?: number) => void; ownId: number }) {
  const [data, setData] = useState<CampaignConfig>(campaign?.config || { title: '', starts_on: '', ends_on: '', accepting: false, rules: '', members: [{ user_id: ownId, achievements: true, subjects: true, notify_uploads: true }], artifact_required: true, order_date: '', order_number: '', signatory: '', session_label: '', restricted_wording: 'Рекомендовать лекторам учесть результаты студентов в соответствии с указанными условиями.' });
  const [opens, setOpens] = useState(''), [closes, setCloses] = useState(() => campaign?.closes_at ? new Date(new Date(campaign.closes_at).getTime() + 3 * 60 * 60 * 1000).toISOString().slice(0, 16) : '');
  const [notifyStudents, setNotifyStudents] = useState(campaign?.config.selection_notify_on_open ?? false);
  const [preview, setPreview] = useState<{ recipients: number; achievements: number; multiple: number; pending_achievements: number; verified_courses: number; reviewers: number; blockers: string[]; message: string }>();
  useEffect(() => { let active = true; if (campaign) api<typeof preview>(`/campaigns/${campaign.id}/selection-preview`).then(v => { if (active) setPreview(v); }).catch(() => undefined); return () => { active = false; }; }, [campaign?.id, campaign?.version]);
  const [rulesLoading, setRulesLoading] = useState(!campaign), [rulesError, setRulesError] = useState(''), [rulesReload, setRulesReload] = useState(0);
  const [rulesSource, setRulesSource] = useState<'saved' | 'published' | 'edited'>('saved');
  const action = useAction();
  function change<K extends keyof CampaignConfig>(k: K, value: CampaignConfig[K]) { setData(d => ({ ...d, [k]: value })); }
  useEffect(() => {
    if (campaign?.id && rulesReload === 0) return;
    let active = true;
    const controller = new AbortController();
    const timeout = window.setTimeout(() => controller.abort(), 15000);
    setRulesLoading(true); setRulesError('');
    getPublishedRules(controller.signal).then(rules => {
      if (active) { setData(d => ({ ...d, rules })); setRulesSource('published'); }
    }).catch(() => {
      if (active) setRulesError('Не удалось загрузить опубликованные правила. Проверьте соединение и попробуйте ещё раз.');
    }).finally(() => {
      window.clearTimeout(timeout);
      if (active) setRulesLoading(false);
    });
    return () => { active = false; window.clearTimeout(timeout); controller.abort(); };
  }, [campaign?.id, rulesReload]);
  return <div className="ac-form-page"><h1>{campaign ? 'Настройки семестра' : 'Новый семестр'}</h1>
    <form className="ac-card ac-form" onSubmit={e => { e.preventDefault(); if (rulesLoading || data.rules.trim().length < 10 || data.members.some(m => !m.user_id)) return; void action.run(async () => { const saved = await api<Campaign>('/campaigns' + (campaign ? '?campaign_id=' + campaign.id : ''), { version: campaign?.version || 0, campaign: data }); onSaved(saved.id); }, 'Настройки сохранены'); }}>
      <Field label="Название семестра"><input required value={data.title} onChange={e => change('title', e.target.value)} placeholder="Осень 2026" /></Field>
      <div className="ac-columns"><Field label="Начало периода побед"><DateInput required value={data.starts_on} onChange={value => change('starts_on', value)} /></Field><Field label="Окончание периода"><DateInput required min={data.starts_on} value={data.ends_on} onChange={value => change('ends_on', value)} /></Field></div>
      <section className="ac-form" aria-labelledby="campaign-rules-heading">
        <h2 id="campaign-rules-heading">Правила семестра</h2>
        <a href={publishedRulesUrl} target="_blank" rel="noopener noreferrer">Опубликованные правила перезачёта ↗</a>
        {rulesLoading ? <Notice>Загружаем правила с сайта…</Notice> : rulesError ? <Notice error>{rulesError}</Notice> : <Notice>{rulesSource === 'published' ? 'Опубликованные правила подставлены — копировать их вручную не нужно.' : rulesSource === 'edited' ? 'Текст изменён для этого семестра. Сохраните настройки, чтобы применить изменения.' : 'Используется сохранённая версия правил этого семестра.'}</Notice>}
        <p>При сохранении текст закрепляется за семестром. Дальнейшие изменения на сайте не меняют его автоматически.</p>
        <button type="button" className="ac-secondary" disabled={rulesLoading || action.busy} onClick={() => { setRulesLoading(true); setRulesReload(n => n + 1); }}>{rulesError ? 'Повторить загрузку правил' : 'Подставить актуальные правила с сайта'}</button>
        {data.rules && <details><summary>Посмотреть правила семестра</summary><MarkdownContent>{data.rules}</MarkdownContent></details>}
        <details><summary>Изменить текст для этого семестра</summary><Field label="Текст правил"><textarea disabled={rulesLoading || action.busy} required minLength={10} maxLength={30000} rows={9} value={data.rules} onChange={e => { change('rules', e.target.value); setRulesSource('edited'); setRulesError(''); }} /></Field></details>
      </section>
      <label className="ac-check"><input type="checkbox" checked={data.accepting} onChange={e => change('accepting', e.target.checked)} />Приём достижений открыт</label>
      <label className="ac-check"><input type="checkbox" checked={data.artifact_required} onChange={e => change('artifact_required', e.target.checked)} />Для ИТ-соревнований нужна ссылка на артефакт</label>
      <h2>Комиссия и уведомления</h2><p>Каждую заявку подтверждают все назначенные проверяющие этапа. Подписка на загрузки не меняет право голоса. Изменения состава действуют для новых отправок.</p>
      {data.members.map((m, i) => <div className="ac-member-row" key={m.user_id ? 'user:' + m.user_id : 'new:' + i}><BotUserPicker value={m.user_id} disabled={action.busy} forCommission excluded={data.members.filter((_, n) => n !== i).map(v => v.user_id)} onChange={user_id => change('members', data.members.map((v, n) => n === i ? { ...v, user_id } : v))} />{(['achievements', 'subjects', 'notify_uploads'] as const).map((k, n) => <label className="ac-check" key={k}><input type="checkbox" checked={m[k]} onChange={e => change('members', data.members.map((v, index) => index === i ? { ...v, [k]: e.target.checked } : v))} />{['Достижения', 'Предметы', 'Сообщать о новых загрузках'][n]}</label>)}<button type="button" className="ac-text-button" onClick={() => change('members', data.members.filter((_, n) => n !== i))}>Убрать из состава</button></div>)}
      <button type="button" className="ac-secondary" onClick={() => change('members', [...data.members, { user_id: 0, achievements: true, subjects: true, notify_uploads: false }])}>Добавить члена комиссии</button>
      <h2>Реквизиты распоряжения</h2><div className="ac-columns"><Field label="Дата распоряжения"><input value={data.order_date} onChange={e => change('order_date', e.target.value)} placeholder="20.12.2026" /></Field><Field label="Номер"><input value={data.order_number} onChange={e => change('order_number', e.target.value)} /></Field></div>
      <Field label="Подписант"><input value={data.signatory} onChange={e => change('signatory', e.target.value)} /></Field><Field label="Наименование сессии"><input value={data.session_label} onChange={e => change('session_label', e.target.value)} placeholder="зимней промежуточной аттестации 2026/2027 учебного года" /></Field>
      <Field label="Формулировка приложения с ограничениями" hint="Без общего обещания оценки «отлично». Конкретный результат и условия будут указаны отдельно."><textarea required value={data.restricted_wording} onChange={e => change('restricted_wording', e.target.value)} /></Field>
      {campaign && <Notice>Если изменить правила, незавершённые согласования будут возвращены на ознакомление. Выпущенные распоряжения сохраняют свой снимок данных.</Notice>}
      <button disabled={action.busy || rulesLoading || data.rules.trim().length < 10 || data.members.some(m => !m.user_id)}>Сохранить настройки</button>
    </form>
    {campaign && <section className="ac-card ac-form"><h2>Выбор предметов</h2>{preview && <><p>Получателей: <strong>{preview.recipients}</strong> · достижений для выбора: <strong>{preview.achievements}</strong> · студентов с несколькими: <strong>{preview.multiple}</strong></p><p>Ещё ждут проверки: {preview.pending_achievements}. Проверенных предметов: {preview.verified_courses}. Проверяющих предметы: {preview.reviewers}.</p>{preview.blockers.map(v => <Notice error key={v}>{v}</Notice>)}<details><summary>Пример сообщения студенту с двумя достижениями</summary><p className="ac-selection-preview">{preview.message}</p></details></>}<button className="ac-secondary" disabled={action.busy} onClick={() => void action.run(async () => { await api(`/campaigns/${campaign!.id}/selection-trial`, {}); }, 'Тестовая рассылка отправлена только вам. Откройте кнопку в боте или «Тест выбора предметов» в своём профиле.')}>Протестировать на себе с двумя достижениями</button><Notice>{campaign.selection_open ? 'Открыт' : 'Закрыт'}{campaign.opens_at ? ' · запланирован на ' + dateLabel(campaign.opens_at) : ''}{campaign.closes_at ? ' · закрытие ' + dateLabel(campaign.closes_at) : ''}</Notice>
      <button role="switch" aria-checked={campaign.selection_open} disabled={action.busy || (!campaign.selection_open && !!preview?.blockers.length)} onClick={() => void action.run(async () => { await api(`/campaigns/${campaign.id}/gate`, { version: campaign.version, action: campaign.selection_open ? 'close' : 'open', notify_students: notifyStudents, closes_at: closes ? closes + ':00+03:00' : null }); onSaved(); }, 'Режим выбора предметов изменён')}>{campaign.selection_open ? 'Закрыть выбор предметов' : 'Открыть выбор предметов сейчас'}</button>
      <label className="ac-check"><input type="checkbox" checked={notifyStudents} onChange={e => setNotifyStudents(e.target.checked)} />Сообщить студентам об открытии в боте</label><p>Предметы доступны для отправленных достижений. Сообщение получат студенты, которым еще есть что выбрать</p>
      <div className="ac-columns"><Field label="Открыть по расписанию (Москва)"><input type="datetime-local" value={opens} onChange={e => setOpens(e.target.value)} /></Field><Field label="Закрыть (необязательно, Москва)"><input type="datetime-local" value={closes} onChange={e => setCloses(e.target.value)} /></Field></div>
      <button className="ac-secondary" disabled={action.busy || !opens} onClick={() => void action.run(async () => { await api(`/campaigns/${campaign.id}/gate`, { version: campaign.version, action: 'schedule', notify_students: notifyStudents, opens_at: opens + ':00+03:00', closes_at: closes ? closes + ':00+03:00' : null }); onSaved(); }, 'Расписание сохранено')}>Запланировать открытие</button>
    </section>}{action.feedback}
  </div>;
}

export function StaffSettings() {
  const [items, setItems] = useState<Access[]>([]), [generation, setGeneration] = useState(0);
  const [form, setForm] = useState<Access>({ user_id: 0, role: 'reviewer', all_students: true, groups: [], student_ids: [], departments: [], can_download: true });
  const [groups, setGroups] = useState(''), [departments, setDepartments] = useState(''), [ids, setIds] = useState('');
  const action = useAction();
  useEffect(() => { void action.run(async () => setItems(await api<Access[]>('/access'))); }, [generation]);
  function edit(v: Access) { setForm(v); setGroups(v.groups.join('\n')); setDepartments(v.departments.join('\n')); setIds(v.student_ids.join('\n')); }
  return <><h1>Сотрудники</h1><p>Эти назначения дают доступ только к кабинету достижений. Для получения доступа сотрудник сначала должен открыть бота.</p><div className="ac-record-list">{items.map(v => <button className="ac-record-card" key={v.user_id} onClick={() => edit(v)}><strong>{v.name}{v.username ? ' · @' + v.username : ''}</strong><span>{v.role === 'administrator' ? 'Администратор' : v.role === 'reviewer' ? 'Комиссия' : 'Просмотр и выгрузка'}</span></button>)}</div>
    <form className="ac-card ac-form" onSubmit={e => { e.preventDefault(); if (!form.user_id) return; void action.run(async () => { await api('/access', { user_id: form.user_id, role: form.role, all_students: form.all_students, groups: textLines(groups), departments: textLines(departments), student_ids: textLines(ids), can_download: form.can_download, all_submissions: form.all_submissions || false }); setGeneration(n => n + 1); }, 'Доступ сохранён'); }}>
      <h2>Предоставить или изменить доступ</h2><BotUserPicker value={form.user_id} disabled={action.busy} onChange={user_id => setForm(v => ({ ...v, user_id }))} /><Field label="Роль"><select value={form.role} onChange={e => setForm(v => ({ ...v, role: e.target.value as Access['role'] }))}><option value="reviewer">Член комиссии</option><option value="reader">Представитель кафедры: просмотр и выгрузка</option><option value="administrator">Администратор достижений</option></select></Field>
      <label className="ac-check"><input type="checkbox" checked={form.all_students} onChange={e => setForm(v => ({ ...v, all_students: e.target.checked }))} />Все студенты</label>
      {!form.all_students && <><Field label="Группы (по одной в строке)"><textarea value={groups} onChange={e => setGroups(e.target.value)} /></Field><Field label="Кафедры (по одной в строке)"><textarea value={departments} onChange={e => setDepartments(e.target.value)} /></Field><Field label="ID конкретных студентов (по одному в строке)"><textarea value={ids} onChange={e => setIds(e.target.value)} /></Field></>}
      {form.role === 'reader' && <label className="ac-check"><input type="checkbox" checked={form.all_submissions || false} onChange={e => setForm(v => ({ ...v, all_submissions: e.target.checked }))} />Показывать все отправленные заявки, включая находящиеся на рассмотрении</label>}
      <label className="ac-check"><input type="checkbox" checked={form.can_download} onChange={e => setForm(v => ({ ...v, can_download: e.target.checked }))} />Представителю кафедры доступны оригиналы дипломов и ZIP</label>{action.feedback}<button disabled={action.busy || !form.user_id}>Сохранить доступ</button>
    </form>
  </>;
}

type ImportRow = { row_number: number; name: string; educational_group: string; subject: string; teacher: string; external_ref: string; student_id: string | null; matches: Student[]; error: string };
export function ImportLists({ campaign, onImported }: { campaign: Campaign; onImported: () => void }) {
  const [notifyStudents, setNotifyStudents] = useState(campaign?.config.selection_notify_on_open ?? false);
  const [preview, setPreview] = useState<{ rows: ImportRow[]; source_sha256: string }>(), [name, setName] = useState(''), [source, setSource] = useState('acm'), [paste, setPaste] = useState(''), [confirmed, setConfirmed] = useState(false);
  const [result, setResult] = useState<{ id: string; outcome: string }[]>();
  const action = useAction();
  async function load(file: File) { setPreview(await sendFile('/imports/preview', file)); setConfirmed(false); setResult(undefined); if (!name) setName(file.name); }
  function update(index: number, patch: Partial<ImportRow>) { setPreview(p => p ? { ...p, rows: p.rows.map((r, i) => i === index ? { ...r, ...patch } : r) } : p); }
  return <><h1>Списки ACM и секций</h1><p>Окончательный список подтверждает основание. Предмет отдельно проверит комиссия. Диплом и дата победы для такого основания не требуются.</p><section className="ac-card ac-form"><Field label="Источник"><select value={source} onChange={e => setSource(e.target.value)}><option value="acm">Спортивное программирование / ACM</option><option value="section">Активность в секции</option><option value="other">Другой окончательный список</option></select></Field><Field label="Название списка"><input required value={name} onChange={e => setName(e.target.value)} /></Field><Field label="XLSX или CSV, до 10 МБ"><input type="file" accept=".xlsx,.csv,.tsv" disabled={action.busy} onChange={e => { const f = e.target.files?.[0]; if (f) void action.run(() => load(f)); }} /></Field><details><summary>Вставить строки из таблицы</summary><p>Колонки: ФИО, группа, предмет, преподаватель. Разделитель — табуляция.</p><textarea rows={6} value={paste} onChange={e => setPaste(e.target.value)} /><button className="ac-secondary" disabled={action.busy || !paste} onClick={() => void action.run(() => load(new File([paste], 'Список.tsv', { type: 'text/tab-separated-values' })))}>Проверить строки</button></details></section>
    {preview && <section className="ac-card"><h2>Проверка перед импортом · {preview.rows.length} строк</h2><p>Выберите существующий профиль вручную. «Новая запись» не привязывает студента к Telegram; это можно сделать позднее в его профиле.</p><div className="ac-table-scroll"><table><thead><tr><th>Строка</th><th>ФИО / группа</th><th>Предмет / преподаватель</th><th>Профиль</th></tr></thead><tbody>{preview.rows.map((r, i) => <tr key={r.row_number}><td>{r.row_number}</td><td><input aria-label={'ФИО, строка ' + r.row_number} value={r.name} onChange={e => update(i, { name: e.target.value })} /><input aria-label={'Группа, строка ' + r.row_number} value={r.educational_group} onChange={e => update(i, { educational_group: e.target.value })} /></td><td><input aria-label={'Предмет, строка ' + r.row_number} value={r.subject} onChange={e => update(i, { subject: e.target.value })} /><input aria-label={'Преподаватель, строка ' + r.row_number} value={r.teacher} onChange={e => update(i, { teacher: e.target.value })} /></td><td><select aria-label={'Профиль, строка ' + r.row_number} value={r.student_id || ''} onChange={e => update(i, { student_id: e.target.value || null })}><option value="">Новая запись без привязки</option>{r.matches.map(s => <option key={s.id} value={s.id}>{s.name} · {s.educational_group} · {s.user_id || 'без Telegram'}</option>)}</select></td></tr>)}</tbody></table></div><label className="ac-check"><input type="checkbox" checked={confirmed} onChange={e => setConfirmed(e.target.checked)} />Список окончательный, данные и сопоставления проверены.</label><button disabled={action.busy || !confirmed || name.length < 3} onClick={() => void action.run(async () => {
      setResult(await api('/imports', { campaign_id: campaign.id, source, list_name: name, source_sha256: preview.source_sha256, rows: preview.rows.map(({ matches: _m, error: _e, ...r }) => r) })); onImported();
    }, 'Импорт завершён')}>Импортировать список</button></section>}
    {result && <Notice>Добавлено: {result.filter(r => r.outcome === 'created').length}. Уже были в системе: {result.filter(r => r.outcome === 'existing').length}. Откройте основания в реестре и отправьте предметы на согласование.</Notice>}{action.feedback}
  </>;
}

export function ExportPanel({ campaign, access }: { campaign: Campaign; access: Access }) {
  const [jobs, setJobs] = useState<ExportJob[]>([]), [generation, setGeneration] = useState(0), [format, setFormat] = useState('xlsx'), [status, setStatus] = useState(''), [source, setSource] = useState(''), [freeze, setFreeze] = useState(false);
  const action = useAction();
  useEffect(() => {
    let active = true;
    async function load() { try { const rows = await api<ExportJob[]>('/exports?campaign_id=' + campaign.id); if (active) setJobs(rows); } catch { /* An explicit refresh exposes network errors. */ } }
    void load(); const timer = setInterval(() => void load(), 5000);
    return () => { active = false; clearInterval(timer); };
  }, [campaign.id, generation]);
  return <><h1>Выгрузки и распоряжения</h1><form className="ac-card ac-form" onSubmit={e => { e.preventDefault(); void action.run(async () => { await api('/exports', { campaign_id: campaign.id, format, status, source }); setGeneration(n => n + 1); }, 'Выгрузка поставлена в очередь'); }}><Field label="Формат"><select value={format} onChange={e => { setFormat(e.target.value); setFreeze(false); if (e.target.value === 'docx') setStatus(''); }}><option value="xlsx">Реестр достижений · Excel</option><option value="csv">Реестр достижений · CSV</option>{(access.role !== 'reader' || access.can_download) && <option value="zip">Реестр, дипломы и ссылки · ZIP</option>}{access.role === 'administrator' && <option value="docx">Распоряжение с тремя приложениями · Word</option>}</select></Field>
    <div className="ac-columns"><Field label="Статус"><select value={status} onChange={e => setStatus(e.target.value)}><option value="">Все подходящие</option><option value="approved">Подтверждены</option><option value="review">На рассмотрении</option><option value="revision">На доработке</option><option value="rejected">Отклонены</option></select></Field><Field label="Источник"><select value={source} onChange={e => setSource(e.target.value)}><option value="">Все источники</option><option value="student">Заявки студентов</option><option value="acm">ACM</option><option value="section">Секция</option><option value="other">Другие списки</option></select></Field></div>
    {format === 'docx' && <><Notice>В распоряжение войдут согласованные предметы. Приложение 1 — ACM и спортпрог; 2 — остальные победы; 3 — все записи со специальными условиями. После формирования записи фиксируются и больше не редактируются.</Notice><label className="ac-check"><input type="checkbox" required checked={freeze} onChange={e => setFreeze(e.target.checked)} />Зафиксировать согласованные записи и сформировать распоряжение.</label></>}{action.feedback}<button disabled={action.busy || (format === 'docx' && !freeze)}>Сформировать</button></form>
    <div className="ac-record-list">{jobs.map(j => <section className="ac-card" key={j.id}><div className="ac-title-row"><strong>{j.format.toUpperCase()} · {j.count} записей</strong><Status value={j.state} /></div><p>{dateLabel(j.created_at)}</p>{j.error && <Notice error>{j.error}</Notice>}{j.state === 'ready' && <button disabled={action.busy} onClick={() => void action.run(() => download(`/exports/${j.id}/download`, `itam-${campaign.id}-${j.id}.${j.format}`))}>Скачать</button>}{j.state === 'failed' && <button onClick={() => void action.run(async () => { await api(`/exports/${j.id}/retry`, {}); setGeneration(n => n + 1); })}>Повторить сборку</button>}</section>)}</div>
  </>;
}

export function NotificationPanel() {
  const [items, setItems] = useState<{ id: number; user_id: number; state: string; attempts: number; last_error: string }[]>([]), [generation, setGeneration] = useState(0);
  const action = useAction();
  useEffect(() => { void action.run(async () => setItems(await api('/notifications'))); }, [generation]);
  return <><h1>Доставка уведомлений</h1><button className="ac-secondary" onClick={() => setGeneration(n => n + 1)}>Обновить</button>{!items.length && <Notice>Неотправленных уведомлений нет.</Notice>}{items.map(n => <div className="ac-card" key={n.id}><p>Получатель {n.user_id} · попыток {n.attempts}</p><Status value={n.state} /><p>{n.last_error}</p>{n.state === 'failed' && <button onClick={() => void action.run(async () => { await api(`/notifications/${n.id}/retry`, {}); setGeneration(g => g + 1); })}>Повторить отправку</button>}</div>)}{action.feedback}</>;
}
