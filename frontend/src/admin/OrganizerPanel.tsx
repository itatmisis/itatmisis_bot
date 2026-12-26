import { useCallback, useEffect, useState } from "react";
import { QRCodeSVG } from "qrcode.react";
import { ScheduledCheckins } from "../ScheduledCheckins";
import { useLiveQr } from "../useLiveQr";
import { adminApi as api } from "./api";
import { AttendanceExportButtons } from "../AttendanceExportButtons";
import type { AttendanceRecord, AttendanceSession, AttendanceDisplayLink, EventSummary, Occurrence, UserLookup } from "../types";
import { EmptyState, formatDateTime, Icon, LoadingState, StatusPill } from "../ui";
import { adminQrChallenge, copyText } from "./shared";

export function OrganizerPanel({
  event,
  backLabel,
  onBack,
  embedded = false,
}: {
  event?: EventSummary;
  backLabel: string;
  onBack: () => void;
  embedded?: boolean;
}) {
  const [occurrences, setOccurrences] = useState<Occurrence[]>(
    event?.next_occurrence ? [event.next_occurrence] : [],
  );
  const [occurrenceId, setOccurrenceId] = useState<number | undefined>(
    event?.next_occurrence?.id,
  );
  const occurrence =
    occurrences.find((item) => item.id === occurrenceId) ||
    event?.next_occurrence;
  const [session, setSession] = useState<AttendanceSession | null>();
  const loadChallenge = useCallback((signal: AbortSignal) => api.challenge(session!.id, signal), [session?.id]);
  const liveQr = useLiveQr(session ? String(session.id) : undefined, loadChallenge, adminQrChallenge);
  const challenge = liveQr.valid ? liveQr.value : undefined;
  const [attendance, setAttendance] = useState<AttendanceRecord[]>([]);
  const [bonusPointsLimit, setBonusPointsLimit] = useState<number>();
  const [bonusBusyUserId, setBonusBusyUserId] = useState<number>();
  const [bonusFeedback, setBonusFeedback] = useState<{
    userId: number;
    message: string;
  }>();
  const [query, setQuery] = useState("");
  const [users, setUsers] = useState<UserLookup[]>([]);
  const [message, setMessage] = useState<string>();
  const [revokeTarget, setRevokeTarget] = useState<number>();
  const [displayLink, setDisplayLink] =
    useState<AttendanceDisplayLink | null>();
  const [displayLinkBusy, setDisplayLinkBusy] = useState(false);
  const [displayLinkHours, setDisplayLinkHours] = useState(8);
  const [scheduledOccurrence, setScheduledOccurrence] = useState<number>();

  useEffect(() => {
    if (!event) {
      setOccurrences([]);
      setOccurrenceId(undefined);
      return;
    }
    let active = true;
    const fallback = event.next_occurrence;
    setBonusPointsLimit(undefined);
    setBonusFeedback(undefined);
    setOccurrences(fallback ? [fallback] : []);
    setOccurrenceId(fallback?.id);
    void api
      .adminEvent(event.id)
      .then((details) => {
        if (!active) return;
        const sorted = [...details.occurrences].sort(
          (left, right) =>
            new Date(left.starts_at).getTime() -
            new Date(right.starts_at).getTime(),
        );
        setBonusPointsLimit(details.bonus_points_limit);
        setOccurrences(sorted);
        setOccurrenceId((current) =>
          sorted.some((item) => item.id === current)
            ? current
            : details.next_occurrence?.id || sorted[0]?.id,
        );
      })
      .catch((reason) => {
        if (active)
          setMessage(
            reason instanceof Error
              ? reason.message
              : "Не удалось загрузить даты мероприятия",
          );
      });
    return () => {
      active = false;
    };
  }, [event?.id]);

  const refreshAttendance = async () => {
    if (occurrence) setAttendance(await api.attendance(occurrence.id));
  };

  const openCheckIn = async () => {
    if (!occurrence) return;
    setMessage(undefined);
    try {
      setSession(await api.openAttendanceSession(occurrence.id));
    } catch (reason) {
      // A concurrent organizer may have opened it after the page loaded.
      try {
        const current = await api.openSession(occurrence.id);
        if (current) {
          setSession(current);
          setMessage("Продолжаем уже открытую чекин-сессию");
          return;
        }
      } catch {
        // Preserve the original, more useful failure below.
      }
      setMessage(
        reason instanceof Error ? reason.message : "Не удалось открыть чекин",
      );
    }
  };

  useEffect(() => {
    setSession(undefined);
    setDisplayLink(undefined);
    if (!occurrence) return;
    let current = true;
    void Promise.all([
      api.openSession(occurrence.id).then(value => { if (current) setSession(value); }),
      api.attendance(occurrence.id).then(value => { if (current) setAttendance(value); }),
      api.attendanceDisplayLink(occurrence.id).then(value => { if (current) setDisplayLink(value); }),
    ]).catch(reason => {
      if (current) setMessage(reason instanceof Error ? reason.message : "Не удалось загрузить чекины");
    });
    return () => { current = false; };
  }, [occurrence?.id]);



  useEffect(() => {
    if (!occurrence || (!session && occurrence.id !== scheduledOccurrence)) return;
    const occurrenceId = occurrence.id;
    let stopped = false;
    let loading = false;
    let timer = 0;

    const schedule = () => {
      if (!stopped) timer = window.setTimeout(() => void load(), 2500);
    };
    const load = async () => {
      if (stopped || loading) return;
      if (document.visibilityState === "hidden") {
        schedule();
        return;
      }
      loading = true;
      try {
        const items = await api.attendance(occurrenceId);
        if (!stopped) setAttendance(items);
      } catch {
        // A transient refresh error must not interrupt the live check-in screen.
      } finally {
        loading = false;
        schedule();
      }
    };
    const refreshWhenVisible = () => {
      if (document.visibilityState !== "visible") return;
      window.clearTimeout(timer);
      void load();
    };

    schedule();
    document.addEventListener("visibilitychange", refreshWhenVisible);
    return () => {
      stopped = true;
      window.clearTimeout(timer);
      document.removeEventListener("visibilitychange", refreshWhenVisible);
    };
  }, [occurrence?.id, session?.id, scheduledOccurrence]);

  useEffect(() => {
    if (!occurrence) return;
    const controller = new AbortController();
    const timer = window.setTimeout(() => {
      void api
        .searchUsers(occurrence.id, query, controller.signal)
        .then((items) => setUsers(items))
        .catch((reason) => {
          if ((reason as Error).name !== "AbortError") setUsers([]);
        });
    }, 180);
    return () => {
      controller.abort();
      window.clearTimeout(timer);
    };
  }, [occurrence?.id, query]);

  if (!event || !occurrence)
    return (
      <EmptyState
        icon="qr"
        title="Выберите мероприятие"
        text="Откройте вкладку «События» и нажмите «Чекин» в нужной карточке."
      />
    );

  const manual = async (userId: number) => {
    try {
      await api.manualCheckIn(occurrence.id, userId);
      setMessage("Участник отмечен");
      setQuery("");
      setUsers([]);
      await refreshAttendance();
    } catch (reason) {
      setMessage(
        reason instanceof Error
          ? reason.message
          : "Не удалось отметить участника",
      );
    }
  };
  const revoke = async (record: AttendanceRecord) => {
    try {
      await api.revokeAttendance(record.id, "Исправление организатором");
      setRevokeTarget(undefined);
      setMessage("Посещение и связанные баллы отменены");
      await refreshAttendance();
    } catch (reason) {
      setMessage(
        reason instanceof Error
          ? reason.message
          : "Не удалось отменить посещение",
      );
    }
  };
  const bonus = async (record: AttendanceRecord) => {
    if (bonusBusyUserId !== undefined) return;
    setBonusBusyUserId(record.user_id);
    setBonusFeedback(undefined);
    try {
      await api.grantBonus(
        occurrence.id,
        record.user_id,
        1,
        "Активность на мероприятии",
      );
      setBonusFeedback({
        userId: record.user_id,
        message: "+1 балл начислен",
      });
    } catch (reason) {
      const message = reason instanceof Error ? reason.message : "";
      setBonusFeedback({
        userId: record.user_id,
        message:
          message === "bonus points are disabled for this event"
            ? "Бонусы выключены в настройках мероприятия"
            : message === "event bonus limit would be exceeded"
              ? "Лимит бонусов для участника исчерпан"
              : message || "Не удалось начислить бонус",
      });
    } finally {
      setBonusBusyUserId(undefined);
    }
  };
  const displayUrl = (link: AttendanceDisplayLink) => {
    return link.url;
  };
  const copyDisplayLink = async () => {
    if (!occurrence) return;
    setDisplayLinkBusy(true);
    try {
      const expiresAt = new Date(
        Date.now() + displayLinkHours * 60 * 60 * 1000,
      );
      const link =
        displayLink ||
        (await api.createAttendanceDisplayLink(
          occurrence.id,
          expiresAt.toISOString(),
        ));
      setDisplayLink(link);
      try {
        await copyText(displayUrl(link));
        setMessage("Ссылка на экран QR‑кода скопирована");
      } catch {
        setMessage("Ссылка создана. Скопируйте её из поля ниже");
      }
    } catch (reason) {
      setMessage(
        reason instanceof Error
          ? reason.message
          : "Не получилось создать ссылку. Попробуйте снова",
      );
    } finally {
      setDisplayLinkBusy(false);
    }
  };
  const revokeDisplayLink = async () => {
    if (!occurrence) return;
    setDisplayLinkBusy(true);
    try {
      await api.revokeAttendanceDisplayLink(occurrence.id);
      setDisplayLink(null);
      setMessage(
        "Ссылка отозвана. Открытая по ней страница больше не работает",
      );
    } catch (reason) {
      setMessage(
        reason instanceof Error
          ? reason.message
          : "Не получилось отозвать ссылку. Попробуйте снова",
      );
    } finally {
      setDisplayLinkBusy(false);
    }
  };

  return (
    <>
      {!embedded && <button className="back" type="button" onClick={onBack}>
        <Icon name="arrow" />
        {backLabel}
      </button>}
      <div className="organizer-layout organizer-layout--with-back">
        <section className="organizer-session">
          <div className="organizer-title">
            <span className="eyebrow">Чекин мероприятия</span>
            <h2>{event.title}</h2>
            <p>
              <Icon name="clock" size={16} />
              {formatDateTime(occurrence.starts_at)}
              {occurrence.place_name ? ` · ${occurrence.place_name}` : ""}
            </p>
          </div>
          {occurrences.length > 1 && (
            <label>
              Дата и площадка
              <select
                value={occurrence.id}
                onChange={(changeEvent) =>
                  setOccurrenceId(Number(changeEvent.target.value))
                }
              >
                {occurrences.map((item) => (
                  <option value={item.id} key={item.id}>
                    {formatDateTime(item.starts_at)}
                    {item.place_name ? ` · ${item.place_name}` : ""}
                  </option>
                ))}
              </select>
            </label>
          )}
          <ScheduledCheckins key={occurrence.id} occurrence={occurrence} occurrences={occurrences}
            formatTime={formatDateTime} copyText={copyText} onScheduleLoaded={setScheduledOccurrence}
            manualUrl={displayLink === null ? "" : displayLink?.occurrence_id === occurrence.id ? displayLink.url : undefined} />
          <h3>Разовый чекин</h3>
          {!session ? (
            <div className="session-closed">
              <span>
                <Icon name="qr" size={28} />
              </span>
              <strong>Чекин закрыт</strong>
              <p>
                Откройте сессию, когда участники уже в аудитории. Код начнёт
                обновляться автоматически.
              </p>
              <button
                className="primary"
                type="button"
                onClick={() => void openCheckIn()}
              >
                <Icon name="qr" />
                Открыть чекин
              </button>
            </div>
          ) : (
            <>
              <div className="session-status">
                <span className="live-dot" />
                <strong>Чекин открыт</strong>
                <span>
                  До {formatDateTime(session.closes_at)} · окно приложения можно
                  закрыть
                </span>
              </div>
              {challenge ? (
                <div className="qr-card">
                  <QRCodeSVG
                    value={`itam-checkin:${challenge.token}`}
                    size={260}
                    level="M"
                  />
                  <strong>Наведите камеру Telegram</strong>
                  <span>Скриншот кода быстро перестанет работать</span>
                </div>
              ) : (
                <LoadingState label="Обновляем QR-код…" />
              )}
              {liveQr.error != null && <p className="form-message error-text" role="alert">Не удалось обновить QR-код. Повторяем автоматически. <button type="button" className="ghost-button" onClick={liveQr.retry}>Повторить сейчас</button></p>}
              <button
                className="secondary"
                type="button"
                onClick={() =>
                  void api.closeAttendanceSession(session.id).then(() => {
                    setSession(null);
                    setMessage("Чекин закрыт");
                  })
                }
              >
                <Icon name="close" />
                Закрыть чекин
              </button>
            </>
          )}
          <div className="display-link-panel">
            <div>
              <strong>Экран QR‑кода для браузера</strong>
              <p>
                Откройте ссылку на ноутбуке или проекторе. QR‑код появится после
                запуска чекина и будет обновляться автоматически
              </p>
            </div>
            {!displayLink && (
              <label>
                Срок действия ссылки
                <select
                  value={displayLinkHours}
                  onChange={(event) =>
                    setDisplayLinkHours(Number(event.target.value))
                  }
                >
                  <option value={1}>1 час</option>
                  <option value={4}>4 часа</option>
                  <option value={8}>8 часов</option>
                  <option value={24}>1 день</option>
                  <option value={72}>3 дня</option>
                  <option value={168}>7 дней</option>
                </select>
                <small>
                  После этого ссылка перестанет открывать QR автоматически.
                </small>
              </label>
            )}
            <button
              className="button-accent-subtle"
              disabled={displayLinkBusy}
              type="button"
              onClick={() => void copyDisplayLink()}
            >
              <Icon name="external" size={16} />
              {displayLinkBusy
                ? "Готовим…"
                : displayLink
                  ? "Скопировать ссылку"
                  : "Создать ссылку"}
            </button>
            {displayLink && (
              <>
                <label className="display-link-field">
                  Ссылка на экран
                  <input
                    aria-label="Ссылка на экран QR-кода"
                    onFocus={(event) => event.currentTarget.select()}
                    readOnly
                    value={displayUrl(displayLink)}
                  />
                </label>
                <small>
                  <Icon name="clock" size={14} />
                  Работает до {formatDateTime(displayLink.expires_at)}
                </small>
                <a
                  className="ghost-button"
                  href={displayUrl(displayLink)}
                  target="_blank"
                  rel="noreferrer"
                >
                  <Icon name="external" size={16} />
                  Открыть экран
                </a>
                <button
                  className="button-danger-subtle"
                  disabled={displayLinkBusy}
                  type="button"
                  onClick={() => void revokeDisplayLink()}
                >
                  <Icon name="close" size={16} />
                  Отозвать ссылку
                </button>
                <small>
                  <Icon name="lock" size={14} />
                  Не пересылайте эту ссылку участникам: по ней виден актуальный
                  QR‑код
                </small>
              </>
            )}
          </div>
          {message && (
            <p className="form-message" role="status">
              {message}
            </p>
          )}
        </section>
        <section className="organizer-attendees">
          <div className="admin-heading">
            <div>
              <h2>Посещения</h2>
              <p>
                {
                  attendance.filter((item) => item.status === "confirmed")
                    .length
                }{" "}
                отмечено{session ? " · обновляется автоматически" : ""}
              </p>
            </div>
            {occurrence && <AttendanceExportButtons
              scope="occurrence"
              resourceId={occurrence.id}
              label={event.series_id ? "Посещаемость занятия" : "Посещаемость выбранной даты"}
            />}
          </div>
          <label className="search-field">
            <Icon name="search" />
            <span className="visually-hidden">
              Найти участника для ручной отметки
            </span>
            <input
              value={query}
              onChange={(item) => setQuery(item.target.value)}
              placeholder="Имя, @username, группа или Telegram ID"
            />
          </label>
          {query && users.length === 0 && (
            <p className="inline-hint">По запросу пока ничего не найдено</p>
          )}
          <div className="admin-list compact-list search-results">
            {users.slice(0, 10).map((item) => (
              <article className="admin-row" key={item.id}>
                <div>
                  <strong>{item.display_name}</strong>
                  <small>
                    {[item.educational_group, item.username ? `@${item.username}` : `Telegram ID: ${item.id}`].filter(Boolean).join(" · ")}
                  </small>
                </div>
                <button
                  className="button-accent-subtle"
                  type="button"
                  onClick={() => void manual(item.id)}
                >
                  <Icon name="check" size={16} />
                  Отметить
                </button>
              </article>
            ))}
          </div>
          <div className="admin-list compact-list attendance-list">
            {attendance.map((item) => (
              <article
                className={`admin-row ${item.status === "revoked" ? "row-revoked" : ""}`}
                key={item.id}
              >
                <div>
                  <StatusPill
                    tone={item.status === "confirmed" ? "success" : "neutral"}
                  >
                    {item.status === "confirmed"
                      ? "На мероприятии"
                      : "Отменено"}
                  </StatusPill>
                  <strong>{item.display_name}</strong>
                  <small>
                    {[item.educational_group, item.username ? `@${item.username}` : `Telegram ID: ${item.user_id}`].filter(Boolean).join(" · ")}
                  </small>
                  {Boolean(item.checkins?.length) && <small>{item.checkins!.join(" · ")}</small>}
                  <small>
                    {item.source === "self_qr"
                      ? "Самостоятельно по QR"
                      : "Добавлен организатором"}
                  </small>
                  {bonusFeedback?.userId === item.user_id && (
                    <small role="status">{bonusFeedback.message}</small>
                  )}
                </div>
                {item.status === "confirmed" && (
                  <div className="row-actions">
                    {revokeTarget === item.id ? (
                      <>
                        <button
                          className="danger-button"
                          type="button"
                          onClick={() => void revoke(item)}
                        >
                          Подтвердить
                        </button>
                        <button
                          type="button"
                          onClick={() => setRevokeTarget(undefined)}
                        >
                          Назад
                        </button>
                      </>
                    ) : (
                      <>
                        <button
                          disabled={
                            bonusBusyUserId !== undefined ||
                            bonusPointsLimit === 0
                          }
                          title={
                            bonusPointsLimit === 0
                              ? "Включите бонусные баллы в настройках мероприятия"
                              : undefined
                          }
                          type="button"
                          onClick={() => void bonus(item)}
                        >
                          <Icon name="plus" size={16} />
                          {bonusBusyUserId === item.user_id
                            ? "Начисляем…"
                            : "1 балл"}
                        </button>
                        <button
                          className="button-danger-subtle"
                          type="button"
                          onClick={() => setRevokeTarget(item.id)}
                        >
                          Отменить
                        </button>
                      </>
                    )}
                  </div>
                )}
              </article>
            ))}
          </div>
          {!attendance.length && (
            <EmptyState
              icon="users"
              title="Пока никто не отметился"
              text="Участники появятся здесь сразу после QR или ручного чекина."
            />
          )}
        </section>
      </div>
    </>
  );
}
