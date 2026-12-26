import { useEffect, useId, useLayoutEffect, useRef, useState, type ReactNode } from 'react';
import { api, emptyCatalog, textLines, statusName, type Catalog, type CatalogData } from './api';
import { textLength } from './validation';
import { DateInput } from './DateInput';
import { findSimilarCatalogItems, type CatalogOption } from './catalogMatch';

export function Field({ label, children, hint, counter }: { label: string; children: ReactNode; hint?: string; counter?: { value: string; max: number } }) { return <label className="ac-field"><span>{label}</span>{children}{hint && <small>{hint}</small>}{counter && <small className={'ac-character-count' + (textLength(counter.value) > counter.max ? ' ac-character-count--error' : '')}>{textLength(counter.value)} / {counter.max} символов</small>}</label>; }
export function Status({ value }: { value: string }) { return <span className={'ac-status ac-status--' + value}>{statusName[value] || value}</span>; }
export function Notice({ children, error = false }: { children: ReactNode; error?: boolean }) { return <div role={error ? 'alert' : 'status'} className={'ac-notice' + (error ? ' ac-error' : '')}>{children}</div>; }
export function useAction() {
  const [busy, setBusy] = useState(false), [error, setError] = useState(''), [success, setSuccess] = useState('');
  async function run(action: () => Promise<unknown>, message = '') {
    if (busy) return;
    setBusy(true); setError(''); setSuccess('');
    try { await action(); setSuccess(message); } catch (e) { setError(e instanceof Error ? e.message : 'Не удалось выполнить действие'); }
    finally { setBusy(false); }
  }
  return { busy, error, success, run, feedback: <>{error && <Notice error>{error}</Notice>}{success && <Notice>{success}</Notice>}</> };
}

export function CatalogEditor({ campaign, kind, item, admin = false, modal = false, sportOnly = false, initialHeldOn = '', dateMin = '', dateMax = '', existingItems = [], onPickExisting, saveEntry, onSaved, onCancel }: { campaign: number; kind: 'competition' | 'course'; item?: Catalog; admin?: boolean; modal?: boolean; sportOnly?: boolean; initialHeldOn?: string; dateMin?: string; dateMax?: string; existingItems?: CatalogOption[]; onPickExisting?: (v: CatalogOption) => void; saveEntry?: (data: CatalogData) => Promise<Catalog>; onSaved: (v: Catalog) => void; onCancel: () => void }) {
  const [data, setData] = useState<CatalogData>(item?.data || { ...emptyCatalog, held_on: initialHeldOn, event_type: sportOnly ? 'sport' : emptyCatalog.event_type });
  const [verified, setVerified] = useState(item?.verified || false);
  const [groups, setGroups] = useState(data.groups.join('\n'));
  const [aliases, setAliases] = useState((data.aliases || []).join('\n'));
  const similarItems = !admin && !item && kind === 'course' ? findSimilarCatalogItems(existingItems, 'course', data.name, data.teacher, 4) : [];
  const action = useAction();
  const dialogRef = useRef<HTMLDialogElement>(null);
  const titleRef = useRef<HTMLHeadingElement>(null);
  const titleId = useId();
  useLayoutEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;
    dialog.showModal();
    titleRef.current?.focus({ preventScroll: true });
    return () => dialog.close();
  }, [modal]);
  function change<K extends keyof CatalogData>(key: K, value: CatalogData[K]) { setData(d => ({ ...d, [key]: value })); }
  const extraCompetitionFields = <>
    <Field label="Сайт соревнования"><input type="url" value={data.website} onChange={e => change('website', e.target.value)} /></Field>
    <Field label="Количество участников / команд"><input value={data.participants} onChange={e => change('participants', e.target.value)} /></Field>
    <Field label="Призовой фонд"><input value={data.prize_pool} onChange={e => change('prize_pool', e.target.value)} /></Field>
  </>;
  const form = <form className="ac-card ac-form" onInvalidCapture={e => {
    const details = (e.target as HTMLElement).closest('details');
    if (details) details.open = true;
  }} onSubmit={e => { e.preventDefault(); e.stopPropagation(); void action.run(async () => {
    const payload: CatalogData = { ...data, groups: textLines(groups), aliases: textLines(aliases) };
    const saved = saveEntry ? await saveEntry(payload) : await api<Catalog>(`/catalog/${kind}?campaign_id=${campaign}${item ? '&catalog_id=' + item.id : ''}&verified=${admin && verified}`, payload);
    if (sportOnly && saved.data.event_type !== 'sport') throw new Error('В списке уже есть соревнование с таким названием и датой. У него указан другой вид. Проверьте название и дату. Если они верны, попросите комиссию исправить вид соревнования.');
    onSaved(saved);
  }); }}>
    <h3 id={titleId} ref={titleRef} tabIndex={modal ? -1 : undefined}>{item ? 'Изменить запись' : kind === 'course' ? 'Добавить предмет и преподавателя' : 'Добавить соревнование'}</h3>
    <div className="ac-catalog-fields">
    <Field label="Полное название"><input required value={data.name} onChange={e => change('name', e.target.value)} maxLength={300} /></Field>
    {kind === 'course' ? <>
      <Field label="ФИО преподавателя"><input required value={data.teacher} onChange={e => change('teacher', e.target.value)} /></Field>
      {admin && <>
        <label className="ac-check"><input type="checkbox" checked={data.restricted} onChange={e => change('restricted', e.target.checked)} />Есть специальные условия</label>
        <Field label="Результат для студента" hint="Например: «Повышение оценки на 1 балл». Этот текст попадёт в уведомление и приложение."><input required value={data.benefit} onChange={e => change('benefit', e.target.value)} /></Field>
        <Field label="Условия преподавателя"><textarea required={data.restricted} value={data.conditions} onChange={e => change('conditions', e.target.value)} /></Field>
        <Field label="Только для групп (по одной в строке)" hint="Пустое поле — для всех групп."><textarea value={groups} onChange={e => setGroups(e.target.value)} /></Field>
        <Field label="Синонимы и альтернативные названия (по одному в строке)" hint="Например: полное название из расписания или аббревиатура (ВМСиС)."><textarea value={aliases} onChange={e => setAliases(e.target.value)} /></Field>
        <label className="ac-check"><input type="checkbox" checked={verified} onChange={e => setVerified(e.target.checked)} />Название, преподаватель и условия проверены</label>
        {item && <Notice>Изменение условий вернёт незавершённые заявки по этому предмету на согласование.</Notice>}
      </>}
      {!admin && similarItems.length > 0 && <div className="ac-similar-box" role="region" aria-label="Похожие предметы в справочнике">
        <strong>Похоже, этот предмет уже есть</strong>
        
        <div className="ac-similar-list">
          {similarItems.map(match => <div key={match.id} className="ac-similar-item">
            <div>
              <strong>{match.data.name}</strong>
              <div className="ac-similar-meta">{match.data.teacher}{match.verified ? '' : ' · На проверке'}{match.data.restricted ? ' · Есть ограничения' : ''}</div>
              {match.data.restricted && match.data.benefit && <small>{match.data.benefit}</small>}
            </div>
            {onPickExisting && <button type="button" className="ac-secondary" onClick={() => onPickExisting(match)}>Выбрать</button>}
          </div>)}
        </div>
      </div>}
      {!admin && <Notice>Комиссия проверит название, преподавателя и условия перед согласованием.</Notice>}
    </> : <>
      {sportOnly ? <dl className="ac-fixed-kind"><dt>Вид соревнования</dt><dd>Спортивное программирование</dd></dl> :
        <Field label="Вид соревнования"><select value={data.event_type} onChange={e => change('event_type', e.target.value as CatalogData['event_type'])}><option value="hackathon">Хакатон</option><option value="sport">Спортивное программирование</option><option value="ml">ML / AI</option><option value="other">Другое</option></select></Field>}
      <Field label="Дата мероприятия" hint="Для многодневного мероприятия укажите день подведения итогов."><DateInput required value={data.held_on} min={dateMin} max={dateMax} onChange={value => change('held_on', value)} /></Field>
      {modal ? <details className="ac-disclosure"><summary>Дополнительные сведения (необязательно)</summary><div className="ac-catalog-fields">{extraCompetitionFields}</div></details> : extraCompetitionFields}
    </>}
    </div>
    <div className="ac-catalog-footer">{action.feedback}<div className="ac-actions"><button disabled={action.busy}>{action.busy ? 'Сохраняем…' : modal ? 'Сохранить и выбрать' : 'Сохранить'}</button><button type="button" className="ac-secondary" disabled={action.busy} onClick={onCancel}>Отмена</button></div></div>
  </form>;
  if (!modal) return form;
  return <dialog ref={dialogRef} className="ac-catalog-dialog" aria-labelledby={titleId} onCancel={e => {
    e.preventDefault();
    if (!action.busy) onCancel();
  }}>{form}</dialog>;
}

export function useCatalog(campaign: number | undefined, kind: 'competition' | 'course') {
  const [items, setItems] = useState<Catalog[]>([]), [error, setError] = useState('');
  const [loaded, setLoaded] = useState(false);
  const [generation, setGeneration] = useState(0);
  useEffect(() => {
    if (!campaign) return;
    let active = true;
    setLoaded(false);
    setError('');
    api<Catalog[]>(`/catalog/${kind}?campaign_id=${campaign}`).then(v => { if (active) { setItems(v); setError(''); setLoaded(true); } }).catch(e => { if (active) setError(e.message); });
    return () => { active = false; };
  }, [campaign, kind, generation]);
  function refresh(saved?: Catalog) {
    if (saved) setItems(values => [...values.filter(v => v.id !== saved.id), saved]);
    setGeneration(n => n + 1);
  }
  return { items, error, loaded, refresh };
}
