import { useEffect, useRef, useState } from "react";

import { adminApi as api } from "./admin/api";
import { savePreparedDownload, type PreparedDownload } from "./downloads";
import type { EventRegistrationSummary } from "./types";
import { Icon, LoadingState } from "./ui";

export function EventRegistrationsPanel({ eventId }: { eventId: number }) {
  const [loadedSummary, setSummary] = useState<EventRegistrationSummary>();
  const summary = loadedSummary?.event_id === eventId ? loadedSummary : undefined;
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string>();
  const [revision, setRevision] = useState(0);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string>();
  const [file, setFile] = useState<PreparedDownload>();
  const generation = useRef(0);

  useEffect(() => {
    generation.current += 1;
    setBusy(false);
    setMessage(undefined);
    setFile(undefined);
    return () => { generation.current += 1; };
  }, [eventId]);

  useEffect(() => {
    let active = true;
    setLoading(true);
    setError(undefined);
    setSummary(undefined);
    void api.eventRegistrationSummary(eventId).then((result) => {
      if (result.event_id !== eventId) throw new Error("Не удалось загрузить регистрации. Попробуйте ещё раз.");
      if (active) setSummary(result);
    }).catch((reason) => {
      if (active) setError(reason instanceof Error ? reason.message : "Не удалось загрузить регистрации. Попробуйте ещё раз.");
    }).finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [eventId, revision]);

  useEffect(() => {
    if (!file) return;
    const timer = window.setTimeout(() => setFile(undefined), file.expires_in * 1000);
    return () => window.clearTimeout(timer);
  }, [file]);

  const download = async () => {
    if (busy) return;
    const current = generation.current;
    setBusy(true);
    setMessage(undefined);
    setFile(undefined);
    try {
      const prepared = await api.prepareEventRegistrationExport(eventId);
      if (current !== generation.current) return;
      if (prepared.summary.event_id !== eventId) throw new Error("Не удалось скачать регистрации. Попробуйте ещё раз.");
      setSummary(prepared.summary);
      setFile(prepared);
      const result = await savePreparedDownload(prepared);
      if (current !== generation.current) return;
      setMessage(result === "cancelled" ? "Скачивание отменено"
        : result === "opened" ? "Файл открыт для скачивания" : "Скачивание началось");
    } catch (reason) {
      if (current !== generation.current) return;
      setMessage(reason instanceof Error ? reason.message : "Не удалось скачать регистрации. Попробуйте ещё раз.");
    } finally {
      if (current === generation.current) setBusy(false);
    }
  };

  return (
    <section className="event-registrations" aria-label="Регистрации на мероприятие">
      <div className="event-registrations__heading">
        <div><h3>Регистрации</h3><p>Заявки участников и ответы анкеты</p></div>
        <button className="secondary" type="button" disabled={loading || busy} onClick={() => setRevision((value) => value + 1)}>Обновить</button>
      </div>
      {loading && <LoadingState label="Загружаем регистрации…" />}
      {error && <p className="form-message error-text" role="alert">{error}</p>}
      {summary && <>
        <p className="event-registrations__total" role="status">Зарегистрировались: <strong>{summary.total}</strong></p>
        <dl className="event-registrations__counts">
          <div><dt>Приняты</dt><dd>{summary.approved}</dd></div>
          <div><dt>Новые</dt><dd>{summary.submitted}</dd></div>
          <div><dt>Лист ожидания</dt><dd>{summary.waitlisted}</dd></div>
          <div><dt>Подтвердили участие</dt><dd>{summary.confirmed_participation}</dd></div>
          <div><dt>Отказались</dt><dd>{summary.declined_participation}</dd></div>
        </dl>
        {summary.total === 0 && <p>Зарегистрировавшихся пока нет.</p>}
        <p className="event-registrations__note">Добавление в планы не считается регистрацией. Отклонённые и отозванные заявки не входят в число зарегистрировавшихся.</p>
        {summary.teams > 0 && <p className="event-registrations__note">Команд: {summary.teams}. Каждый участник команды учитывается отдельно; ответы анкеты сохраняются у капитана.</p>}
      </>}
      <button className="primary" type="button" disabled={busy || loading || !summary} onClick={() => void download()}>
        <Icon name="external" size={17} />{busy ? "Готовим Excel…" : "Скачать регистрации — Excel"}
      </button>
      {message && <p className="form-message" role="status">{message}</p>}
      {file && <a href={file.url} download={file.filename} target="_blank" rel="noopener noreferrer">Открыть файл · ссылка на 5 минут</a>}
    </section>
  );
}
