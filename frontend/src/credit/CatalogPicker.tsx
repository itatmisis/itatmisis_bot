import { useLayoutEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { dateLabel, type Catalog, type CatalogData } from './api';
import { sortCatalogItems, type CatalogOption } from './catalogMatch';
import { CatalogEditor, Field, Notice } from './shared';

type Option = CatalogOption;
type Props = {
  campaign: number; kind: Catalog['kind']; items: Option[]; value: string; loaded: boolean;
  error: string; busy: boolean; onRetry: () => void;
  onSelect: (id: string) => void; onSaved: (item: Catalog) => void;
  createEntry?: (data: CatalogData) => Promise<Catalog>; sportOnly?: boolean; initialHeldOn?: string; dateMin?: string; dateMax?: string;
};

export function CatalogPicker({ campaign, kind, items, value, loaded, error, busy, onRetry, onSelect, onSaved, createEntry, sportOnly, initialHeldOn, dateMin, dateMax }: Props) {
  const [host, setHost] = useState<Element | null>(null);
  const [saved, setSaved] = useState<CatalogOption>();
  const select = useRef<HTMLSelectElement>(null), trigger = useRef<HTMLButtonElement>(null);
  const returnFocus = useRef<HTMLElement | null>(null);
  useLayoutEffect(() => {
    if (!host && returnFocus.current) {
      returnFocus.current.focus();
      returnFocus.current = null;
    }
  }, [host]);

  const course = kind === 'course';
  const sorted = sortCatalogItems(items);
  const verifiedItems = sorted.filter(item => item.verified === true);
  const unverifiedItems = sorted.filter(item => item.verified !== true);
  const useGroups = course && verifiedItems.length > 0 && unverifiedItems.length > 0;
  const selectedItem = sorted.find(item => item.id === value);

  const label = course ? 'Предмет и преподаватель' : sportOnly ? 'Соревнование по спортивному программированию' : 'Соревнование';
  const placeholder = course ? 'Выберите предмет' : 'Выберите соревнование';

  function renderOption(item: Option) {
    const suffix = course
      ? `${item.data.teacher}${item.data.restricted ? ' · есть ограничения' : ''}${item.verified === false ? ' · на проверке' : ''}`
      : dateLabel(item.data.held_on);
    return <option key={item.id} value={item.id}>{item.verified ? '✓ ' : ''}{item.data.name} · {suffix}</option>;
  }

  return <div className="ac-catalog-picker">
    <Field label={label} hint={undefined}>
      <select ref={select} required disabled={busy} value={value} onChange={event => { setSaved(undefined); onSelect(event.target.value); }}>
        <option value="">{sorted.length ? placeholder : error ? 'Список недоступен' : loaded ? 'Список пока пуст' : 'Загружаем список…'}</option>
        {useGroups ? <>
          <optgroup label="Проверенные">{verifiedItems.map(renderOption)}</optgroup>
          <optgroup label="На проверке">{unverifiedItems.map(renderOption)}</optgroup>
        </> : sorted.map(renderOption)}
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
      existingItems={sorted}
      onPickExisting={picked => {
        onSelect(picked.id);
        setSaved(picked);
        returnFocus.current = select.current;
        setHost(null);
      }}
      onCancel={() => { returnFocus.current = trigger.current; setHost(null); }}
      onSaved={item => {
        onSaved(item);
        setSaved(item);
        returnFocus.current = select.current;
        setHost(null);
      }} />, host)}
  </div>;
}
