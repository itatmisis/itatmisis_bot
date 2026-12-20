import { useEffect, useState } from "react";
import { adminApi as api } from "./admin/api";
import type { CheckinSchedule, Occurrence, ScheduledCheckin } from "./types";

type Props = {
  occurrence: Occurrence;
  occurrences: Occurrence[];
  manualUrl?: string;
  onScheduleLoaded: (id: number | undefined) => void;
  formatTime: (value: string) => string;
  copyText: (value: string) => Promise<void>;
};

type Draft = CheckinSchedule & { key: string };

export function ScheduledCheckins({ occurrence, occurrences, manualUrl, formatTime, copyText, onScheduleLoaded }: Props) {
  const [items, setItems] = useState<ScheduledCheckin[]>();
  const [draft, setDraft] = useState<Draft>();
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [fallback, setFallback] = useState("");
  const [reload, setReload] = useState(0);
  const [removeKey, setRemoveKey] = useState("");
  useEffect(() => {
    let current = true;
    api.scheduledCheckins(occurrence.id).then(rows => { if (current) setItems(rows); })
      .catch(() => { if (current) setNotice("Не удалось загрузить чекины"); });
    return () => { current = false; };
  }, [occurrence.id, reload]);

  useEffect(() => {
    onScheduleLoaded(items?.length ? occurrence.id : undefined);
  }, [occurrence.id, items, onScheduleLoaded]);

  async function save() {
    if (!draft) return;
    setBusy(true);
    try {
      await api.saveScheduledCheckin(occurrence.id, draft.key, draft);
      setDraft(undefined);
      setItems(await api.scheduledCheckins(occurrence.id));
      setNotice("Настройки сохранены");
      setFallback("");
    } catch (e) {
      setNotice(e instanceof Error ? e.message : "Не удалось сохранить расписание");
    } finally { setBusy(false); }
  }

  async function remove(key: string) {
    setBusy(true);
    try {
      await api.removeScheduledCheckin(occurrence.id, key);
      setItems(prev => prev?.filter(item => item.key !== key));
      setRemoveKey("");
      setFallback("");
      setNotice("Чекин удалён");
    } catch (e) {
      setNotice(e instanceof Error ? e.message : "Не удалось удалить чекин");
    } finally { setBusy(false); }
  }

  async function copyLinks() {
    setBusy(true);
    setFallback("");
    try {
      const formatLinks = (date: Occurrence, scheduled: ScheduledCheckin[], manual?: string) => {
        const lines = scheduled.map(item => item.label + " · " + formatTime(date.starts_at) + "\n" + item.url);
        if (manual) lines.push("Ручной запуск · " + formatTime(date.starts_at) + "\n" + manual);
        return lines.join("\n\n");
      };
      const dates = occurrences.filter(date => date.status !== "cancelled");
      const links = dates.length === 1 && dates[0].id === occurrence.id && items && manualUrl !== undefined
        ? formatLinks(occurrence, items, manualUrl)
        : (await Promise.all(dates.map(async date => {
          const [scheduled, manual] = await Promise.all([
            api.scheduledCheckins(date.id), api.attendanceDisplayLink(date.id)
          ]);
          return formatLinks(date, scheduled, manual?.url);
        }))).filter(Boolean).join("\n\n");
      if (!links) { setNotice("У мероприятия пока нет ссылок на чекин"); return; }
      try { await copyText(links); setNotice("Ссылки на чекины скопированы"); }
      catch { setFallback(links); setNotice("Выделите и скопируйте ссылки из поля"); }
    } catch { setNotice("Не удалось собрать все ссылки. Попробуйте ещё раз."); }
    finally { setBusy(false); }
  }

  return <section className="display-link-panel" aria-label="Чекины мероприятия">
    <h3>Чекины мероприятия</h3>
    <p className="inline-hint">Откройте ссылку ведущего на проекторе. Чтобы участники увидели QR-код, нажмите «Открыть чекин».</p>
    {items?.map(item => <div className="display-link-panel" key={item.key}>
      <strong>{item.label}</strong>
      <small>{item.duration_minutes} мин с момента открытия</small>
      <div className="row-actions">
        <a className="secondary" target="_blank" rel="noreferrer" href={item.url}>Открыть страницу чекина</a>
        <button type="button" disabled={busy} onClick={() => { setDraft({ key: item.key, label: item.label, duration_minutes: item.duration_minutes }); setRemoveKey(""); }}>Изменить</button>
        {removeKey === item.key
          ? <><button type="button" disabled={busy} onClick={() => void remove(item.key)}>Подтвердить удаление</button>
            <button type="button" disabled={busy} onClick={() => setRemoveKey("")}>Отмена</button></>
          : <button type="button" disabled={busy} onClick={() => { setRemoveKey(item.key); setDraft(undefined); }}>Удалить</button>}
      </div>
    </div>)}
    {draft ? <form className="display-link-panel" onSubmit={event => { event.preventDefault(); void save(); }}>
      <label>Название чекина<input required maxLength={80} value={draft.label} onChange={e => setDraft({ ...draft, label: e.target.value })} /></label>
      <label>Длительность после открытия, мин<input type="number" required min={1} max={1440} value={Number.isFinite(draft.duration_minutes) ? draft.duration_minutes : ""} onChange={e => setDraft({ ...draft, duration_minutes: e.target.valueAsNumber })} /></label>
      <div className="row-actions"><button type="submit" disabled={busy || !draft.label.trim()}>Сохранить</button>
        <button type="button" disabled={busy} onClick={() => setDraft(undefined)}>Отмена</button></div>
    </form> : <button type="button" disabled={busy || !items} onClick={() => {
      setRemoveKey(""); setDraft({ key: crypto.randomUUID(), label: "", duration_minutes: 10 });
    }}>Добавить чекин</button>}
    {(Boolean(items?.length || manualUrl) || occurrences.length > 1) && <button className="primary" type="button" disabled={busy} onClick={() => void copyLinks()}>Скопировать все ссылки на чекины</button>}
    {notice && <p role="status">{notice}</p>}
    {!items && notice && <button type="button" onClick={() => { setNotice(""); setReload(n => n + 1); }}>Повторить загрузку</button>}
    {fallback && <textarea aria-label="Все ссылки на чекины" readOnly value={fallback} onFocus={event => event.target.select()} />}
  </section>;
}
