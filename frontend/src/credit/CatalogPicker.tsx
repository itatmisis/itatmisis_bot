import { useLayoutEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { dateLabel, type Catalog, type CatalogData } from './api';
import { CatalogEditor, Field, Notice } from './shared';

type Option = Pick<Catalog, 'id' | 'data'> & Partial<Pick<Catalog, 'verified'>>;
type Props = {
  campaign: number; kind: Catalog['kind']; items: Option[]; value: string; loaded: boolean;
  error: string; busy: boolean; onRetry: () => void;
  onSelect: (id: string) => void; onSaved: (item: Catalog) => void;
  createEntry?: (data: CatalogData) => Promise<Catalog>; sportOnly?: boolean; initialHeldOn?: string; dateMin?: string; dateMax?: string;
};

export function CatalogPicker({ campaign, kind, items, value, loaded, error, busy, onRetry, onSelect, onSaved, createEntry, sportOnly, initialHeldOn, dateMin, dateMax }: Props) {
  const [host, setHost] = useState<Element | null>(null);
  const [saved, setSaved] = useState<Catalog>();
  const select = useRef<HTMLSelectElement>(null), trigger = useRef<HTMLButtonElement>(null);
  const returnFocus = useRef<HTMLElement | null>(null);
  useLayoutEffect(() => {
    if (!host && returnFocus.current) {
      returnFocus.current.focus();
      returnFocus.current = null;
    }
  }, [host]);

  const course = kind === 'course';
  const label = course ? 'Предмет и преподаватель' : sportOnly ? 'Соревнование по спортивному программированию' : 'Соревнование';
  const placeholder = course ? 'Выберите предмет' : 'Выберите соревнование';
  return <div className="ac-catalog-picker">
    <Field label={label} hint={course ? 'Выберите свой предмет текущего семестра и преподавателя. Если нужного варианта нет в списке, нажмите «Добавить предмет и преподавателя»' : undefined}>
      <select ref={select} required disabled={busy} value={value} onChange={event => { setSaved(undefined); onSelect(event.target.value); }}>
        <option value="">{items.length ? placeholder : error ? 'Список недоступен' : loaded ? 'Список пока пуст' : 'Загружаем список…'}</option>
        {items.map(item => <option key={item.id} value={item.id}>{item.data.name} · {course ? item.data.teacher : dateLabel(item.data.held_on)}{course && item.data.restricted ? ' · есть ограничения' : ''}</option>)}
      </select>
    </Field>
    {error && <Notice error>{error} <button type="button" className="ac-secondary" onClick={() => onRetry()}>Загрузить список ещё раз</button></Notice>}
    <button ref={trigger} type="button" className="ac-secondary ac-add-item" disabled={busy} aria-haspopup="dialog"
      onClick={event => setHost(event.currentTarget.closest('.ac-root') || document.body)}>
      <span aria-hidden="true">＋</span>{course ? 'Добавить предмет и преподавателя' : 'Добавить соревнование'}
    </button>
    <small role="status">{saved && saved.id === value && (course ? `Выбран предмет «${saved.data.name}».` : `Выбрано соревнование «${saved.data.name}».`)}</small>
    {host && createPortal(<CatalogEditor modal campaign={campaign} kind={kind} sportOnly={sportOnly}
      initialHeldOn={initialHeldOn} dateMin={dateMin} dateMax={dateMax} saveEntry={createEntry}
      onCancel={() => { returnFocus.current = trigger.current; setHost(null); }}
      onSaved={item => {
        onSaved(item);
        setSaved(item);
        returnFocus.current = select.current;
        setHost(null);
      }} />, host)}
  </div>;
}
