import { useEffect, useState } from "react";

import { adminApi as api } from "./api";
import type { CoworkingAdminState } from "../types";
import { formatDateTime, Icon, LoadingState, SectionHeading, StatusPill } from "../ui";

type CoworkingAction = {
  action: "open" | "close" | "gain_control";
  duration_minutes?: number;
  reopen_time?: string;
  idempotencyKey: string;
};

export function CoworkingManager() {
  const [state, setState] = useState<CoworkingAdminState>();
  const [pending, setPending] = useState<CoworkingAction>();
  const [customDuration, setCustomDuration] = useState("30");
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string>();

  const load = () => {
    setLoading(true);
    setMessage(undefined);
    void api
      .coworkingState()
      .then(setState)
      .catch((reason) =>
        setMessage(
          reason instanceof Error
            ? reason.message
            : "Не удалось загрузить статус",
        ),
      )
      .finally(() => setLoading(false));
  };
  useEffect(load, []);

  const prepare = (
    action: CoworkingAction["action"],
    timing?: number | string,
  ) => {
    setMessage(undefined);
    setPending({
      action,
      duration_minutes: typeof timing === "number" ? timing : undefined,
      reopen_time: typeof timing === "string" ? timing : undefined,
      idempotencyKey: crypto.randomUUID(),
    });
  };

  const confirm = async () => {
    if (!pending || busy) return;
    setBusy(true);
    setMessage(undefined);
    try {
      const next = await api.changeCoworkingStatus(
        {
          action: pending.action,
          duration_minutes: pending.duration_minutes,
          reopen_time: pending.reopen_time,
          confirmed: true,
        },
        pending.idempotencyKey,
      );
      setState(next);
      setPending(undefined);
      setMessage(
        next.replayed
          ? "Операция уже была выполнена — показан актуальный статус"
          : "Статус обновлён",
      );
    } catch (reason) {
      setMessage(
        reason instanceof Error ? reason.message : "Не удалось изменить статус",
      );
      void api
        .coworkingState()
        .then(setState)
        .catch(() => undefined);
    } finally {
      setBusy(false);
    }
  };

  if (loading && !state)
    return <LoadingState label="Загружаем статус коворкинга…" />;
  const isOpen = state?.status === "open";
  const responsible = state?.responsible_username
    ? `@${state.responsible_username}`
    : state?.responsible_name;
  const pendingDescription =
    pending?.action === "gain_control"
      ? "Подписчикам не придёт немедленное сообщение. Вы станете ответственным, а автозакрытие на 22:00 будет переназначено."
      : `Уведомление получат ${state?.subscriber_count ?? 0} подписчиков коворкинга.`;
  const pendingTitle =
    pending?.action === "open"
      ? "Открыть коворкинг?"
      : pending?.action === "gain_control"
        ? "Взять ответственность?"
        : pending?.duration_minutes === -1
          ? "Закрыть до следующего открытия?"
          : pending?.reopen_time
            ? `Закрыть до ${pending.reopen_time} сегодня, по Москве?`
            : `Закрыть на ${pending?.duration_minutes} минут?`;

  return (
    <>
      <SectionHeading
        title="Коворкинг"
        caption="Единый статус для мини-аппа, бота и уведомлений"
      />
      <div
        className={`coworking-status-card coworking-status-card--${state?.status || "unknown"}`}
      >
        <span className="coworking-status-card__icon">
          <Icon name={isOpen ? "home" : "lock"} size={26} />
        </span>
        <div>
          <StatusPill
            tone={
              isOpen
                ? "success"
                : state?.status === "close"
                  ? "danger"
                  : "neutral"
            }
          >
            {isOpen
              ? "Открыт"
              : state?.status === "close"
                ? "Закрыт"
                : "Статус не задан"}
          </StatusPill>
          <h3>
            {responsible
              ? `Ответственный: ${responsible}`
              : "Ответственный пока не назначен"}
          </h3>
          <p>
            {state?.reopens_at
              ? `Автоматически откроется ${formatDateTime(state.reopens_at)}`
              : state?.auto_closes_at
                ? `Автоматически закроется ${formatDateTime(state.auto_closes_at)}`
                : state?.changed_at
                  ? `Обновлено ${formatDateTime(state.changed_at)}`
                  : "Укажите первый статус коворкинга"}
          </p>
        </div>
        <div className="coworking-subscribers">
          <strong>{state?.subscriber_count ?? 0}</strong>
          <small>подписчиков</small>
        </div>
      </div>
      <div className="audience-warning coworking-warning" role="note">
        <Icon name="bell" />
        <span>
          <strong>Статус связан с рассылкой</strong>
          <small>
            Открытие и закрытие создают уведомление для всех подписчиков
            коворкинга. Сообщение отправится только после отдельного
            подтверждения ниже.
          </small>
        </span>
      </div>
      <div className="coworking-actions">
        {!isOpen && (
          <button
            className="primary"
            type="button"
            onClick={() => prepare("open")}
          >
            <Icon name="home" />
            Открыть коворкинг
          </button>
        )}
        {isOpen && (
          <>
            <div className="coworking-action-group">
              <strong>Закрыть коворкинг</strong>
              <div>
                <button
                  className="secondary"
                  type="button"
                  onClick={() => prepare("close", 30)}
                >
                  На 30 минут
                </button>
                <button
                  className="secondary"
                  type="button"
                  onClick={() => prepare("close", 60)}
                >
                  На 60 минут
                </button>
                <button
                  className="secondary"
                  type="button"
                  onClick={() => prepare("close", -1)}
                >
                  До следующего открытия
                </button>
              </div>
              <form
                className="coworking-custom-duration"
                onSubmit={(event) => {
                  event.preventDefault();
                  const value = customDuration.trim();
                  const duration = Number(value);
                  const clock = /^([0-9]|[01][0-9]|2[0-3]):([0-5][0-9])$/.exec(value);
                  if (clock) {
                    prepare("close", clock[1].padStart(2, "0") + ":" + clock[2]);
                  } else if (/^[0-9]+$/.test(value) && duration >= 1 && duration <= 1440) {
                    prepare("close", duration);
                  } else {
                    setMessage("Введите число минут или время в формате ЧЧ:ММ");
                  }
                }}
              >
                <label>
                  Минуты или время открытия
                  <input
                    type="text"
                    placeholder="Например, 45 или 21:00"
                    value={customDuration}
                    onChange={(event) => setCustomDuration(event.target.value)}
                  />
                </label>
                <button className="secondary" type="submit">
                  Выбрать
                </button>
              </form>
              <small>
                При временном закрытии укажите время открытия не позже 21:00 мск.
              </small>
            </div>
            {state?.can_gain_control && (
              <button
                className="secondary"
                type="button"
                onClick={() => prepare("gain_control")}
              >
                <Icon name="user" />
                Взять ответственность без рассылки
              </button>
            )}
          </>
        )}
      </div>
      {pending && (
        <div
          className="confirm-panel confirm-panel--danger coworking-confirm"
          role="alert"
        >
          <span className="confirm-panel__icon">
            <Icon name={pending.action === "gain_control" ? "user" : "bell"} />
          </span>
          <div>
            <strong>{pendingTitle}</strong>
            <p>{pendingDescription}</p>
            <div className="confirm-panel__actions">
              <button
                className="danger-button"
                type="button"
                disabled={busy}
                onClick={() => void confirm()}
              >
                {busy ? "Выполняем…" : "Да, изменить статус"}
              </button>
              <button
                className="ghost-button"
                type="button"
                disabled={busy}
                onClick={() => setPending(undefined)}
              >
                Отмена
              </button>
            </div>
          </div>
        </div>
      )}
      {message && (
        <p className="form-message" role="status">
          {message}
        </p>
      )}
    </>
  );
}

