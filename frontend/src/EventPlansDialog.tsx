import { useEffect, useRef, useState } from "react";
import { adminApi as api } from "./admin/api";
import { saveBlob } from "./downloads";
import type { EventPlan, EventSummary } from "./types";
import { formatDateTime, Icon, LoadingState } from "./ui";

export function EventPlansDialog({ event, onClose }: { event: EventSummary; onClose: () => void }) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const [plans, setPlans] = useState<EventPlan[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [query, setQuery] = useState("");
  const [occurrenceId, setOccurrenceId] = useState("");
  const [revision, setRevision] = useState(0);
  const [exporting, setExporting] = useState(false);
  const [exportMessage, setExportMessage] = useState("");

  useEffect(() => {
    const dialog = dialogRef.current;
    if (dialog && !dialog.open) dialog.showModal();
    return () => { if (dialog?.open) dialog.close(); };
  }, []);
  useEffect(() => {
    let active = true;
    setLoading(true);
    setError("");
    api.eventPlans(event.id).then((items) => { if (active) setPlans(items); })
      .catch((reason: unknown) => { if (active) setError(reason instanceof Error ? reason.message : "Не удалось загрузить список"); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [event.id, revision]);

  const dates = [...new Map(plans.map((item) => [item.occurrence_id, item.starts_at])).entries()];
  const normalizedQuery = query.trim().toLocaleLowerCase("ru-RU");
  const visiblePlans = plans.filter((item) => (!occurrenceId || String(item.occurrence_id) === occurrenceId)
    && `${item.display_name} ${item.username || ""} ${item.educational_group || ""} ${item.user_id}`.toLocaleLowerCase("ru-RU").includes(normalizedQuery));

  const download = async (format: "csv" | "xlsx") => {
    setExporting(true);
    setExportMessage("");
    try {
      const blob = await api.exportEventPlans(event.id, format, { occurrenceId, query });
      const result = await saveBlob(blob, `itam-${event.slug}-plans.${format}`);
      setExportMessage(result === "shared" ? "Файл передан в выбранное приложение" : `Скачивание ${format === "xlsx" ? "Excel" : "CSV"} началось`);
    } catch (reason) {
      setExportMessage(reason instanceof Error ? reason.message : "Не удалось выгрузить список");
    } finally {
      setExporting(false);
    }
  };

  return <dialog className="admin-editor-dialog" ref={dialogRef} aria-labelledby="event-plans-title"
    onCancel={(action) => { action.preventDefault(); onClose(); }}>
    <div className="admin-editor-sheet">
      <header className="admin-editor-header">
        <div><span className="eyebrow">{event.title}</span><h2 id="event-plans-title">Добавили в планы</h2></div>
        <button className="icon-button" type="button" aria-label="Закрыть список" onClick={onClose}><Icon name="close" /></button>
      </header>
      <p className="muted">Здесь участники, которые добавили дату в «Мои мероприятия». Напоминания также планируются по одобренным заявкам и подпискам на курс — их здесь нет, если участник не добавил дату в планы.</p>
      <div className="admin-form">
        <label>Поиск по имени, Telegram или группе<input maxLength={200} value={query} onChange={(action) => setQuery(action.target.value)} /></label>
        <label>Дата мероприятия<select value={occurrenceId} onChange={(action) => setOccurrenceId(action.target.value)}>
          <option value="">Все даты</option>{dates.map(([id, start]) => <option key={id} value={id}>{formatDateTime(start)}</option>)}
        </select></label>
        <button className="secondary" disabled={loading} type="button" onClick={() => setRevision((value) => value + 1)}>Обновить список</button>
        <div className="row-actions">
          <button disabled={loading || Boolean(error) || exporting} type="button" onClick={() => void download("xlsx")}>Скачать Excel</button>
          <button disabled={loading || Boolean(error) || exporting} type="button" onClick={() => void download("csv")}>Скачать CSV</button>
        </div>
        <small>Выгрузка учитывает выбранную дату и поиск. Чтобы скачать весь список, выберите все даты и очистите поиск.</small>
        {exportMessage && <p className="form-message" role="status">{exportMessage}</p>}
      </div>
      {loading ? <LoadingState label="Загружаем участников…" /> : error ? <p role="alert" className="form-message error-text">{error}</p> : <>
        <p role="status">Участников: {new Set(visiblePlans.map((item) => item.user_id)).size} · Записей по датам: {visiblePlans.length}</p>
        <div className="admin-list">{visiblePlans.map((item) => <article className="admin-row" key={`${item.occurrence_id}:${item.user_id}`}>
          <div><strong>{item.display_name}</strong><p>{item.username ? `@${item.username}` : "Telegram без имени пользователя"}{item.educational_group ? ` · ${item.educational_group}` : ""}</p>
            <small>Мероприятие: {formatDateTime(item.starts_at)} · Добавлено: {formatDateTime(item.planned_at)}</small></div>
        </article>)}</div>
        {!visiblePlans.length && <p className="muted">{plans.length ? "По выбранным условиям никого нет." : "Пока никто не добавил мероприятие в планы."}</p>}
      </>}
    </div>
  </dialog>;
}
