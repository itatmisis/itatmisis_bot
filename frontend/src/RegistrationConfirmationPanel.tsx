import { useCallback, useEffect, useState } from "react";

import { adminApi as api, type RegistrationConfirmationOverview } from "./admin/api";
import { formatDateTime, Icon } from "./ui";

const deliveryStatus: Record<string, string> = {
  queued: "В очереди",
  running: "Отправляется",
  completed: "Отправка завершена",
  completed_with_errors: "Отправлена часть сообщений",
  cancelled: "Рассылка отменена",
  failed: "Ошибка рассылки",
};

export function RegistrationConfirmationPanel({ eventId }: { eventId: number }) {
  const [overview, setOverview] = useState<RegistrationConfirmationOverview>();
  const [confirmation, setConfirmation] = useState<{ id: string; count: number }>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();
  const [message, setMessage] = useState<string>();

  const latest = overview?.latest;
  const sending = latest?.status === "queued" || latest?.status === "running";

  const load = useCallback(async (signal?: AbortSignal) => {
    try {
      const current = await api.registrationConfirmation(eventId, signal);
      if (signal?.aborted) return;
      setOverview(current);
    } catch (reason) {
      if (!signal?.aborted) {
        setError(reason instanceof Error ? reason.message : "Не удалось загрузить данные рассылки");
      }
    }
  }, [eventId]);

  useEffect(() => {
    const controller = new AbortController();
    void load(controller.signal);
    return () => controller.abort();
  }, [load]);

  useEffect(() => {
    if (!sending) return;
    const controller = new AbortController();
    const timer = window.setInterval(() => void load(controller.signal), 5000);
    return () => {
      controller.abort();
      window.clearInterval(timer);
    };
  }, [load, sending]);

  const send = async () => {
    if (!confirmation || busy) return;
    setBusy(true);
    setError(undefined);
    try {
      setOverview(await api.sendRegistrationConfirmation(eventId, confirmation.id, confirmation.count));
      setConfirmation(undefined);
      setMessage("Запросы подтверждения поставлены в очередь.");
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Не удалось отправить запрос");
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="event-followup" aria-labelledby="registration-confirmation-title">
      <div>
        <h2 id="registration-confirmation-title">Подтверждение участия</h2>
        <p>Бот спросит участников с подтверждённой регистрацией, смогут ли они прийти. При отказе место освобождается. Участники без ответа сохранят свои места.</p>
      </div>
      {latest && (
        <div>
          <strong>Последняя рассылка · {formatDateTime(latest.scheduled_at)}</strong>
          <p>{deliveryStatus[latest.status] || latest.status} · Доставлено {latest.sent_count} из {latest.recipient_count}{latest.failed_count > 0 && ` · Не доставлено ${latest.failed_count}`}</p>
          <p>Подтвердили участие: {latest.confirmed} · Отказались: {latest.declined}</p>
        </div>
      )}
      {confirmation ? (
        <div className="confirm-panel" role="group" aria-label="Подтверждение рассылки">
          <span className="confirm-panel__icon"><Icon name="send" /></span>
          <div>
            <strong>Запросить подтверждение у {confirmation.count} человек?</strong>
            <p>Бот отправит сообщение с кнопками «Подтвердить участие» и «Не смогу прийти».</p>
            <div className="confirm-panel__actions">
              <button className="primary primary--fit" disabled={busy} type="button" onClick={() => void send()}>
                {busy ? "Ставим в очередь…" : "Разослать запрос"}
              </button>
              <button className="ghost-button" disabled={busy} type="button" onClick={() => { setConfirmation(undefined); setError(undefined); }}>
                Отмена
              </button>
            </div>
          </div>
        </div>
      ) : (
        <>
          {overview?.eligible_recipients === 0 && <p>Нет получателей с подтверждённой регистрацией.</p>}
          <div className="row-actions">
            <button className="secondary" disabled={!overview?.eligible_recipients || sending} type="button" onClick={() => {
              if (!overview?.eligible_recipients) return;
              setError(undefined);
              setMessage(undefined);
              setConfirmation({ id: crypto.randomUUID(), count: overview.eligible_recipients });
            }}><Icon name="send" />Запросить подтверждение</button>
            <button className="ghost-button" type="button" onClick={() => { setError(undefined); void load(); }}>Обновить ответы</button>
          </div>
        </>
      )}
      {error && <p className="form-message error-text" role="alert">{error}</p>}
      {message && <p className="form-message" role="status">{message}</p>}
    </section>
  );
}
