import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";

import { adminApi as api } from "./api";
import { queryKeys } from "../queryClient";
import type { BroadcastPreview } from "../types";
import {
  BrandLogo,
  EmptyState,
  Icon,
  LoadingState,
  formatDateTime,
  SectionHeading,
  StatusPill,
  statusLabels,
  statusTone,
} from "../ui";
import { localValue, plainText } from "./helpers";

export function BroadcastManager() {
  const queryClient = useQueryClient();
  const broadcastsQuery = useQuery({
    queryKey: queryKeys.broadcasts,
    queryFn: () => api.broadcasts(),
  });
  const testGroupsQuery = useQuery({
    queryKey: queryKeys.broadcastTestGroups,
    queryFn: () => api.broadcastTestGroups(),
  });
  const items = broadcastsQuery.data ?? [];
  const testGroups = testGroupsQuery.data ?? [];
  const [testGroupId, setTestGroupId] = useState("");
  const [testGroupTitle, setTestGroupTitle] = useState("");
  const [testGroupUsers, setTestGroupUsers] = useState("");
  const [audience, setAudience] = useState("");
  const [club, setClub] = useState("");
  const [targetEventId, setTargetEventId] = useState("");
  const [targetOccurrenceId, setTargetOccurrenceId] = useState("");
  const [username, setUsername] = useState("");
  const [message, setMessage] = useState("");
  const [scheduledAt, setScheduledAt] = useState(localValue(1));
  const [sendImmediately, setSendImmediately] = useState(false);
  const [silent, setSilent] = useState(false);
  const [alumniRelevant, setAlumniRelevant] = useState(false);
  const studentSegment = audience === "student_segment";
  const personal = audience === "personal_username";
  const targeted = studentSegment || personal;
  const targetsQuery = useQuery({
    queryKey: queryKeys.broadcastTargets,
    queryFn: () => api.broadcastTargets(),
    enabled: studentSegment,
  });
  const targets = targetsQuery.data;
  const targetsError = targetsQuery.isError;
  const normalizedUsername = username.trim().replace(/^@/, "").toLowerCase();
  const targetEvent = targets?.events.find((event) => String(event.id) === targetEventId);
  const clubFilters: Record<string, string | number> = club.startsWith("bot:")
    ? { legacy_club: club.slice(4) }
    : club ? { club_id: Number(club) } : {};
  const recipientFilters: Record<string, string | number | boolean> = personal
    ? { username: normalizedUsername }
    : studentSegment
      ? { ...clubFilters, ...(targetEventId ? {
          event_id: Number(targetEventId), occurrence_id: Number(targetOccurrenceId),
        } : {}) }
      : { alumni_relevant: audience === "admins" ? false : alumniRelevant };
  const effectiveImmediate = personal || sendImmediately;
  const [status, setStatus] = useState<string>();
  const [confirmImmediate, setConfirmImmediate] = useState(false);
  const [preview, setPreview] = useState<BroadcastPreview>();
  const [busy, setBusy] = useState(false);
  const load = () => {
    void queryClient.invalidateQueries({ queryKey: queryKeys.broadcasts });
    void queryClient.invalidateQueries({ queryKey: queryKeys.broadcastTestGroups });
  };
  const resetPreview = () => {
    setPreview(undefined);
    setConfirmImmediate(false);
    setStatus(undefined);
  };
  const send = async (event: React.FormEvent) => {
    event.preventDefault();
    setStatus(undefined);
    if (studentSegment && ((!club && !targetEventId) || (targetEventId && !targetOccurrenceId))) {
      setStatus("Выберите клуб или мероприятие с датой.");
      return;
    }
    if (personal && !/^[a-z][a-z0-9_]{3,31}$/.test(normalizedUsername)) {
      setStatus("Укажите корректный Telegram @username.");
      return;
    }
    if (targeted && !message.trim()) {
      setStatus("Напишите сообщение.");
      return;
    }
    const scheduledDate = effectiveImmediate ? undefined : new Date(scheduledAt);
    const scheduledTimestamp = scheduledDate?.getTime();
    if (
      !effectiveImmediate &&
      (!scheduledAt ||
        scheduledTimestamp === undefined ||
        Number.isNaN(scheduledTimestamp) ||
        scheduledTimestamp <= Date.now() + 60_000)
    ) {
      setStatus("Выберите время минимум на минуту позже текущего.");
      return;
    }
    if (
      !preview ||
      preview.audience !== audience ||
      Object.keys(preview.filters).length !== Object.keys(recipientFilters).length ||
      Object.entries(recipientFilters).some(([key, value]) => preview.filters[key] !== value) ||
      new Date(preview.expires_at).getTime() <= Date.now()
    ) {
      setBusy(true);
      try {
        const calculated = await api.broadcastPreflight(audience, recipientFilters);
        setPreview(calculated);
        setConfirmImmediate(false);
        setStatus(
          personal && !calculated.recipient_count
            ? "Адресат не найден среди доступных пользователей бота."
            : `Получателей: ${calculated.recipient_count}. Проверьте аудиторию и текст.`,
        );
      } catch (reason) {
        setStatus(
          reason instanceof Error
            ? reason.message
            : "Не удалось рассчитать аудиторию",
        );
      } finally {
        setBusy(false);
      }
      return;
    }
    if (targeted && preview.recipient_count === 0) return;
    if (effectiveImmediate && !confirmImmediate) {
      setConfirmImmediate(true);
      return;
    }
    try {
      setBusy(true);
      await api.createBroadcast({
        audience,
        message,
        scheduled_at: scheduledDate?.toISOString() || null,
        send_immediately: effectiveImmediate,
        disable_notification: silent,
        preview_id: preview.id,
      });
      setMessage("");
      setAudience("");
      setClub("");
      setTargetEventId("");
      setTargetOccurrenceId("");
      setUsername("");
      setScheduledAt(localValue(1));
      setSendImmediately(false);
      setAlumniRelevant(false);
      setConfirmImmediate(false);
      setPreview(undefined);
      setStatus(
        effectiveImmediate
          ? "Рассылка поставлена на отправку"
          : "Рассылка запланирована",
      );
      load();
    } catch (reason) {
      setPreview(undefined);
      setConfirmImmediate(false);
      setStatus(reason instanceof Error ? reason.message : "Ошибка");
    } finally {
      setBusy(false);
    }
  };
  const testSelf = async () => {
    if (!message.trim()) {
      setStatus("Сначала напишите сообщение.");
      return;
    }
    setBusy(true);
    try {
      await api.testBroadcastToSelf(
        message,
        silent,
        testGroupId ? Number(testGroupId) : undefined,
      );
      setStatus(
        testGroupId
          ? "Тест поставлен в очередь выбранной тестовой группе. Массовая аудитория не затронута."
          : "Тест поставлен в очередь только вам. Массовая аудитория не затронута.",
      );
      load();
    } catch (reason) {
      setStatus(
        reason instanceof Error ? reason.message : "Не удалось отправить тест",
      );
    } finally {
      setBusy(false);
    }
  };
  const cancel = async (id: string) => {
    try {
      await api.cancelBroadcast(id);
      setStatus("Рассылка отменена и не будет отправлена");
      load();
    } catch (reason) {
      setStatus(
        reason instanceof Error
          ? reason.message
          : "Не удалось отменить рассылку",
      );
      load();
    }
  };
  const createTestGroup = async (event: React.FormEvent) => {
    event.preventDefault();
    const userIds = [
      ...new Set(
        testGroupUsers
          .split(/[\s,;]+/)
          .map(Number)
          .filter((id) => Number.isSafeInteger(id) && id > 0),
      ),
    ];
    if (!userIds.length) {
      setStatus("Укажите хотя бы один корректный Telegram ID.");
      return;
    }
    try {
      const created = await api.createBroadcastTestGroup(
        testGroupTitle,
        userIds,
      );
      setTestGroupId(String(created.id));
      setTestGroupTitle("");
      setTestGroupUsers("");
      setStatus("Тестовая группа создана.");
      load();
    } catch (reason) {
      setStatus(
        reason instanceof Error
          ? reason.message
          : "Не удалось создать тестовую группу",
      );
    }
  };
  const audienceLabels: Record<string, string> = {
    all: "Все пользователи",
    admins: "Администраторы",
    coworking: "Коворкинг",
    itam_digest: "Подписчики дайджеста",
    explicit: "Выбранные получатели",
    student_segment: "Студенты по клубу или мероприятию",
    personal_username: `@${normalizedUsername}`,
  };
  return (
    <>
      <SectionHeading
        title="Рассылки"
        caption="Сначала сервер считает аудиторию; тест уходит только вам или выбранной тестовой группе"
      />
      <details className="admin-disclosure">
        <summary>
          <span className="admin-disclosure__icon">
            <Icon name="users" />
          </span>
          <span>
            <strong>Тестовые группы</strong>
            <small>
              {testGroupsQuery.isPending
                ? "Загружаем группы…"
                : testGroupsQuery.isError
                  ? "Не удалось загрузить группы"
                  : `${testGroups.length} групп`}{" "}
              · не входят в статистику массовых рассылок
            </small>
          </span>
        <Icon className="admin-disclosure__chevron" name="chevron" />
        </summary>
        {testGroupsQuery.isPending && (
          <LoadingState label="Загружаем тестовые группы…" />
        )}
        <form
          className="admin-form admin-form--inside"
          onSubmit={(event) => void createTestGroup(event)}
        >
          <label>
            Название
            <input
              required
              value={testGroupTitle}
              onChange={(event) => setTestGroupTitle(event.target.value)}
              placeholder="Команда организаторов"
            />
          </label>
          <label>
            Telegram ID участников
            <textarea
              required
              value={testGroupUsers}
              onChange={(event) => setTestGroupUsers(event.target.value)}
              placeholder="123456789, 987654321"
            />
            <small>Разделяйте ID запятой, пробелом или новой строкой.</small>
          </label>
          <button className="secondary" type="submit">
            <Icon name="plus" />
            Создать группу
          </button>
        </form>
      </details>
      {testGroupsQuery.isError && (
        <div className="form-message error-text" role="alert">
          <p>
            {testGroupsQuery.error instanceof Error
              ? testGroupsQuery.error.message
              : "Не удалось загрузить тестовые группы."}
          </p>
          <button
            className="secondary secondary--fit"
            type="button"
            onClick={() => void testGroupsQuery.refetch()}
          >
            Повторить
          </button>
        </div>
      )}
      <form
        className="admin-form broadcast-form"
        onSubmit={(event) => void send(event)}
      >
        <label>
          Аудитория
          <select
            required
            value={audience}
            onChange={(event) => {
              const nextAudience = event.target.value;
              setAudience(nextAudience);
              if (nextAudience === "admins") setAlumniRelevant(false);
              setConfirmImmediate(false);
              setPreview(undefined);
              setStatus(undefined);
            }}
          >
            <option disabled value="">
              Выберите аудиторию
            </option>
            <option value="student_segment">Студенты по клубу или мероприятию</option>
            <option value="personal_username">Личное сообщение по @username</option>
            <option value="itam_digest">Подписчики дайджеста</option>
            <option value="coworking">Коворкинг</option>
            <option value="admins">Администраторы</option>
            <option value="all">Все пользователи — массовая рассылка</option>
          </select>
        </label>
        {studentSegment && (
          <>
            <label>
              Клуб
              <select disabled={busy || !targets} value={club} onChange={(event) => {
                setClub(event.target.value);
                resetPreview();
              }}>
                <option value="">Без фильтра по клубу</option>
                <optgroup label="Подписки Mini App">
                  {targets?.clubs.map((item) => (
                    <option key={item.id} value={item.id}>{item.title}</option>
                  ))}
                </optgroup>
                <optgroup label="Подписки в меню Telegram-бота">
                  {targets?.clubs.filter((item) => item.legacy_key).map((item) => (
                    <option key={item.id} value={`bot:${item.legacy_key}`}>{item.title} · бот</option>
                  ))}
                </optgroup>
              </select>
            </label>
            <label>
              Мероприятие
              <select disabled={busy || !targets} value={targetEventId} onChange={(event) => {
                setTargetEventId(event.target.value);
                const selected = targets?.events.find((item) => String(item.id) === event.target.value);
                setTargetOccurrenceId(selected?.occurrences.length === 1 ? String(selected.occurrences[0].id) : "");
                resetPreview();
              }}>
                <option value="">Без фильтра по мероприятию</option>
                {targets?.events.map((event) => (
                  <option key={event.id} value={event.id}>{event.title}</option>
                ))}
              </select>
            </label>
            {targetEvent && (
              <label>
                Дата мероприятия
                <select required disabled={busy} value={targetOccurrenceId} onChange={(event) => {
                  setTargetOccurrenceId(event.target.value);
                  resetPreview();
                }}>
                  <option value="">Выберите дату</option>
                  {targetEvent.occurrences.map((occurrence) => (
                    <option key={occurrence.id} value={occurrence.id}>
                      {formatDateTime(occurrence.starts_at)}
                    </option>
                  ))}
                </select>
              </label>
            )}
            <p className="inline-hint">
              Учитываются студенты с указанной учебной группой. Если выбраны клуб и мероприятие,
              сообщение получат только студенты, которые подходят под оба условия.
            </p>
            {targetsError && <p role="alert">Не удалось загрузить клубы и мероприятия. Перевыберите аудиторию.</p>}
          </>
        )}
        {personal && (
          <label>
            Telegram @username получателя
            <input required disabled={busy} value={username} maxLength={33} placeholder="@username"
              autoCapitalize="none" autoComplete="off" onChange={(event) => {
                setUsername(event.target.value);
                resetPreview();
              }} />
            <small>Получатель должен начать диалог с ITAM-ботом.</small>
          </label>
        )}
        {audience === "all" && (
          <div className="audience-warning" role="alert">
            <Icon name="users" />
            <span>
              <strong>Массовая рассылка</strong>
              <small>
                По умолчанию сообщение получат все пользователи бота, кроме
                выпускников. Перед отправкой перепроверьте текст и аудиторию.
              </small>
            </span>
          </div>
        )}
        {audience && audience !== "admins" && !targeted && (
          <label className="checkbox-label option-card">
            <input
              type="checkbox"
              checked={alumniRelevant}
              onChange={(event) => {
                setAlumniRelevant(event.target.checked);
                setConfirmImmediate(false);
                setPreview(undefined);
                setStatus(undefined);
              }}
            />
            <span>
              <strong>Сообщение подходит выпускникам</strong>
              <small>
                Включите, только если информация актуальна и для выпускников.
                Они войдут в рассчитанную аудиторию.
              </small>
            </span>
          </label>
        )}
        <label>
          Сообщение
          <textarea
            className="large-textarea"
            required
            maxLength={4000}
            value={message}
            onChange={(event) => {
              setMessage(event.target.value);
              setConfirmImmediate(false);
            }}
            placeholder="Напишите сообщение так, как его увидит получатель…"
          />
          <small className="character-count">{message.length} / 4000</small>
        </label>
        <div className="broadcast-preview">
          <span className="broadcast-preview__avatar">
            <BrandLogo decorative />
          </span>
          <div>
            <strong>ITAM.Bot</strong>
            <p>{message || "Здесь появится предпросмотр сообщения"}</p>
          </div>
        </div>
        {!personal && <label className="checkbox-label option-card">
          <input
            type="checkbox"
            checked={sendImmediately}
            onChange={(event) => {
              setSendImmediately(event.target.checked);
              setConfirmImmediate(false);
            }}
          />
          <span>
            <strong>Отправить прямо сейчас</strong>
            <small>Используйте только для срочных сообщений</small>
          </span>
        </label>}
        {!effectiveImmediate && (
          <label>
            Время отправки
            <input
              required
              type="datetime-local"
              value={scheduledAt}
              onChange={(event) => setScheduledAt(event.target.value)}
            />
            <small>Минимум на минуту позже текущего времени.</small>
          </label>
        )}
        <label className="checkbox-label option-card">
          <input
            type="checkbox"
            checked={silent}
            onChange={(event) => setSilent(event.target.checked)}
          />
          <span>
            <strong>Без звукового уведомления</strong>
            <small>Сообщение придёт тихо</small>
          </span>
        </label>
        {preview && (
          <div className="confirm-panel">
            <span className="confirm-panel__icon">
              <Icon name="users" />
            </span>
            <div>
              <strong>
                {preview.recipient_count} получателей · «
                {audienceLabels[preview.audience]}»
              </strong>
              <p>
                {!targeted && (preview.filters.alumni_relevant
                  ? "Выпускники включены в аудиторию."
                  : `Выпускники не получат сообщение: исключено ${preview.excluded_count}.`)}{" "}
                Расчёт: {formatDateTime(preview.calculated_at)}. Истекает:{" "}
                {formatDateTime(preview.expires_at)}.
              </p>
            </div>
          </div>
        )}
        {!targeted && <div className="confirm-panel__actions">
          <label>
            Тестовая аудитория
            <select
              value={testGroupId}
              onChange={(event) => setTestGroupId(event.target.value)}
            >
              <option value="">Только я</option>
              {testGroups.map((group) => (
                <option value={group.id} key={group.id}>
                  {group.title} · {group.member_user_ids.length}
                </option>
              ))}
            </select>
          </label>
          <button
            className="secondary"
            disabled={busy || !message.trim()}
            type="button"
            onClick={() => void testSelf()}
          >
            <Icon name="user" />
            Отправить безопасный тест
          </button>
        </div>}
        {confirmImmediate && preview && (
          <div className="confirm-panel confirm-panel--danger">
            <span className="confirm-panel__icon">
              <Icon name="send" />
            </span>
            <div>
              <strong>
                {personal ? `Отправить лично @${normalizedUsername}?` :
                  `Отправить сейчас ${preview.recipient_count} получателям?`}
              </strong>
              <p>
                Аудитория: «{audienceLabels[audience]}». Это действие нельзя
                отменить после начала доставки.
              </p>
              <div className="confirm-panel__actions">
                <button
                  className="danger-button"
                  disabled={busy || preview.recipient_count === 0}
                  type="submit"
                >
                  Подтвердить отправку
                </button>
                <button
                  className="ghost-button"
                  type="button"
                  onClick={() => setConfirmImmediate(false)}
                >
                  Вернуться
                </button>
              </div>
            </div>
          </div>
        )}{" "}
        {!confirmImmediate && (
          <button className="primary" disabled={busy || (targeted && preview?.recipient_count === 0)} type="submit">
            <Icon
              name={preview ? (effectiveImmediate ? "send" : "clock") : "users"}
            />
            {busy
              ? "Проверяем…"
              : !preview
                ? "Рассчитать аудиторию"
                : effectiveImmediate
                  ? "Проверить и отправить"
                  : "Подтвердить расписание"}
          </button>
        )}
        {status && (
          <p className="form-message" role="status">
            {status}
          </p>
        )}
      </form>
      <SectionHeading
        title="Последние рассылки"
        caption={
          broadcastsQuery.isPending
            ? "Загружаем…"
            : broadcastsQuery.isError
              ? "Не удалось загрузить рассылки"
              : `${items.length} записей`
        }
      />
      {broadcastsQuery.isPending ? (
        <LoadingState label="Загружаем рассылки…" />
      ) : broadcastsQuery.isError ? (
        <div className="form-message error-text" role="alert">
          <p>
            {broadcastsQuery.error instanceof Error
              ? broadcastsQuery.error.message
              : "Не удалось загрузить рассылки."}
          </p>
          <button
            className="secondary secondary--fit"
            type="button"
            onClick={() => void broadcastsQuery.refetch()}
          >
            Повторить
          </button>
        </div>
      ) : (
        <>
          <div className="admin-list">
            {items.map((item) => (
              <article className="admin-row broadcast-row" key={item.id}>
                <div>
                  <div className="broadcast-row__meta">
                    <StatusPill tone={statusTone(item.status)}>
                      {statusLabels[item.status] || item.status}
                    </StatusPill>
                    <span>{audienceLabels[item.audience] || item.audience}</span>
                    {item.alumni_relevant && (
                      <StatusPill tone="neutral">Для выпускников</StatusPill>
                    )}
                  </div>
                  <strong>{plainText(item.message).slice(0, 120)}</strong>
                  <small>
                    <Icon name="clock" size={14} />
                    {item.status === "queued" &&
                    new Date(item.scheduled_at).getTime() > Date.now()
                      ? `Отправится ${formatDateTime(item.scheduled_at)}`
                      : `Время запуска: ${formatDateTime(item.scheduled_at)}`}
                  </small>
                </div>
                <div className="delivery-stat">
                  <strong>
                    {item.sent_count}/{item.recipient_count}
                  </strong>
                  <small>доставлено</small>
                  {item.failed_count > 0 && (
                    <details>
                      <summary>{item.failed_count} ошибок</summary>
                      {Object.entries(item.terminal_failures).map(
                        ([reason, count]) => (
                          <small key={reason}>
                            {count} · {reason}
                          </small>
                        ),
                      )}
                    </details>
                  )}
                  {item.status === "queued" && (
                    <button
                      className="button-danger-subtle"
                      type="button"
                      onClick={() => void cancel(item.id)}
                    >
                      Отменить рассылку
                    </button>
                  )}
                </div>
              </article>
            ))}
          </div>
          {!items.length && (
            <EmptyState
              icon="send"
              title="Рассылок пока нет"
              text="Запланированные и отправленные сообщения появятся здесь."
            />
          )}
        </>
      )}
    </>
  );
}

