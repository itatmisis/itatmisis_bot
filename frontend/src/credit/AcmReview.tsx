import { useEffect, useState } from 'react';
import { api, dateLabel } from './api';
import { acmConditions, acmResult, acmResultLabel, type AcmCheck, type AcmCondition, type AcmEntry } from './acmState';
import { Field, Notice, Status, useAction } from './shared';

function AcmRow({ entry, onSaved, onOpen }: { entry: AcmEntry; onSaved: (check: AcmCheck) => void; onOpen: (id: string) => void }) {
  const [draft, setDraft] = useState(entry.check), action = useAction();
  const dirty = acmConditions.some(c => draft[c.key] !== entry.check[c.key]) || draft.note !== entry.check.note;
  const result = acmResult(entry.check);
  return <form className="ac-card ac-acm-review-row" onSubmit={e => { e.preventDefault(); void action.run(async () => {
    const saved = await api<AcmCheck>(`/campaigns/${entry.campaign_id}/acm/${entry.student_id}`, {
      version: entry.check.version, participation: draft.participation, attendance: draft.attendance, practice: draft.practice, note: draft.note,
    }); onSaved(saved);
  }); }}>
    <header className="ac-acm-review-heading"><div><h2>{entry.name}</h2><p>{entry.educational_group}{entry.telegram_username && <> · <a href={'https://t.me/' + entry.telegram_username} target="_blank" rel="noreferrer">@{entry.telegram_username}</a></>}</p></div><span className={'ac-status ac-status--' + (result === 'passed' ? 'approved' : result === 'failed' ? 'rejected' : 'pending')}>{acmResultLabel[result]}</span></header>
    <div className="ac-acm-review-evidence"><div><p className="ac-eyebrow">Участия · {entry.participations.length}</p>{entry.participations.map(p => <div key={p.id}><button className="ac-text-button" type="button" onClick={() => onOpen(p.id)}>{p.title}</button><Status value={p.status} /><small>{p.result}</small></div>)}</div><div><p className="ac-eyebrow">Выбранный предмет</p>{entry.subjects.length ? entry.subjects.map(s => <div key={s.id}><button type="button" className="ac-text-button" onClick={() => onOpen(s.id)}>{s.name}</button><small>{s.teacher}</small></div>) : <small>Предмет пока не выбран.</small>}</div></div>
    <div className="ac-acm-condition-fields">{acmConditions.map(c => <Field label={c.label} key={c.key}><select aria-label={c.label + ' — ' + entry.name} value={draft[c.key]} disabled={!entry.can_edit || action.busy} onChange={e => setDraft(v => ({ ...v, [c.key]: e.target.value as AcmCondition }))}><option value="pending">Не проверено</option><option value="passed">Выполнено</option><option value="failed">Не выполнено</option></select></Field>)}</div>
    <details><summary>Комментарий{draft.note ? ' · есть' : ''}</summary><Field label="Комментарий к проверке"><textarea rows={2} maxLength={1000} disabled={!entry.can_edit || action.busy} value={draft.note} onChange={e => setDraft(v => ({ ...v, note: e.target.value }))} /><small>{draft.note.length} / 1000</small></Field></details>
    <footer><small>{entry.check.updated_at ? `${entry.check.updated_by_name || 'Сотрудник'} · ${dateLabel(entry.check.updated_at)}` : 'Условия ещё не проверяли.'}</small>{entry.can_edit ? <div className="ac-actions">{dirty && <small>Есть несохранённые изменения</small>}<button disabled={action.busy || !dirty}>{action.busy ? 'Сохраняем…' : 'Сохранить проверку'}</button></div> : <small>Отметки вносит комиссия по достижениям этого семестра.</small>}</footer>
    {action.feedback}
  </form>;
}

export function AcmReview({ campaignId, generation, onOpen }: { campaignId: number; generation: number; onOpen: (id: string) => void }) {
  const [entries, setEntries] = useState<AcmEntry[]>(), [error, setError] = useState(''), [query, setQuery] = useState(''), [filter, setFilter] = useState(''), [refresh, setRefresh] = useState(0);
  useEffect(() => {
    let active = true; setError('');
    api<AcmEntry[]>(`/campaigns/${campaignId}/acm`).then(rows => { if (active) setEntries(rows); }).catch(e => { if (active) setError(e.message); });
    return () => { active = false; };
  }, [campaignId, generation, refresh]);
  const rows = entries?.filter(e => (!filter || acmResult(e.check) === filter) && `${e.name} ${e.educational_group} ${e.telegram_username || ''}`.toLowerCase().includes(query.trim().toLowerCase().replace(/^@/, '')));
  return <section aria-label="Проверка ACM MISIS"><div className="ac-title-row"><div><p className="ac-eyebrow">Участия и условия перезачёта</p><h1>ACM MISIS</h1></div><button className="ac-secondary" onClick={() => setRefresh(v => v + 1)}>Обновить список</button></div>
    <p>Одна проверка условий на студента за семестр. Отметьте участие, посещаемость и нарешку вручную; заявки на достижения открываются по названию соревнования.</p>
    {entries && <div className="ac-selection-counts"><span>Подали: <strong>{entries.length}</strong></span>{(['pending', 'passed', 'failed'] as const).map(s => <span key={s}>{acmResultLabel[s]}: <strong>{entries.filter(e => acmResult(e.check) === s).length}</strong></span>)}</div>}
    <div className="ac-filters"><Field label="Найти студента"><input value={query} onChange={e => setQuery(e.target.value)} placeholder="ФИО, группа или Telegram" /></Field><Field label="Проверка условий"><select value={filter} onChange={e => setFilter(e.target.value)}><option value="">Все подавшиеся</option>{Object.entries(acmResultLabel).map(([v, label]) => <option value={v} key={v}>{label}</option>)}</select></Field></div>
    {error && <Notice error>{error}</Notice>}{!entries && !error && <Notice>Загружаем заявки ACM…</Notice>}
    {rows?.map(entry => <AcmRow key={entry.student_id + ':' + entry.check.version} entry={entry} onOpen={onOpen} onSaved={check => setEntries(values => values?.map(v => v.student_id === entry.student_id ? { ...v, check } : v))} />)}
    {entries && !entries.length && <Notice>В этом семестре пока нет поданных участий ACM.</Notice>}{entries?.length && !rows?.length ? <Notice>По заданным условиям студентов не найдено.</Notice> : null}
  </section>;
}
