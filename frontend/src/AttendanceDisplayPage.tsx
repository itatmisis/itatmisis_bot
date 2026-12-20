import { useCallback, useEffect, useState } from "react";
import { QRCodeSVG } from "qrcode.react";

import { ApiError, request } from "./api";
import { completeBoot, stageBoot } from "./boot";
import type { AttendanceDisplaySnapshot, ScheduledCheckin } from "./types";
import { BrandLogo, formatDateTime, formatEventTime, Icon, LoadingState } from "./ui";
import { useLiveQr } from "./useLiveQr";
import "./AttendanceDisplayPage.css";

const displayChallenge = (value: AttendanceDisplaySnapshot) => value.challenge;

function fetchAttendanceDisplay(displayToken: string, signal?: AbortSignal): Promise<AttendanceDisplaySnapshot> {
  return request<AttendanceDisplaySnapshot>(
    `/api/v1/public/attendance-displays/${encodeURIComponent(displayToken)}`,
    { signal },
  );
}

function fetchScheduledCheckins(occurrenceId: number): Promise<ScheduledCheckin[]> {
  return request<ScheduledCheckin[]>(`/api/v1/admin/occurrences/${occurrenceId}/scheduled-checkins`);
}

function updateDisplayState(
  displayToken: string,
  control: string,
  opened: boolean,
  version: number,
): Promise<void> {
  return request<void>(
    `/api/v1/public/attendance-displays/${encodeURIComponent(displayToken)}/state`,
    { method: "PUT", body: JSON.stringify({ control, opened, version }) },
  );
}

export function AttendanceDisplayPage({ token }: { token: string }) {
  const load = useCallback((signal: AbortSignal) => fetchAttendanceDisplay(token, signal), [token]);
  const live = useLiveQr(token, load, displayChallenge);
  const snapshot = live.value;
  const sharedControl = new URLSearchParams(window.location.hash.slice(1)).get("control");
  const [organizerControl, setOrganizerControl] = useState<string>();
  const occurrenceId = snapshot?.schedule_label ? snapshot.occurrence_id : undefined;

  useEffect(() => {
    if (sharedControl || !occurrenceId) return;
    let current = true;
    // Existing display-only bookmarks can use the organizer's authenticated session.
    void fetchScheduledCheckins(occurrenceId).then((items) => {
      const item = items.find((entry) => token === "schedule-" + entry.key);
      if (current && item) {
        setOrganizerControl(new URLSearchParams(new URL(item.url).hash.slice(1)).get("control") || undefined);
      }
    }).catch(() => { /* A projector can also display the QR without organizer access. */ });
    return () => { current = false; };
  }, [occurrenceId, token, sharedControl]);

  const control = sharedControl || organizerControl;
  const [changing, setChanging] = useState(false);
  const [actionError, setActionError] = useState("");

  async function toggleCheckin() {
    if (!control || !snapshot?.control_version || changing) return;
    setChanging(true);
    setActionError("");
    try {
      await updateDisplayState(token, control, !snapshot.checkin_open, snapshot.control_version);
    } catch (reason) {
      setActionError(reason instanceof Error ? reason.message : "Не удалось изменить состояние чекина");
    } finally {
      live.retry();
      setChanging(false);
    }
  }

  const error = live.error instanceof ApiError && live.error.status === 404
    ? "Ссылка отозвана или мероприятие больше недоступно"
    : live.error ? "Не удалось обновить QR-код. Повторяем автоматически." : undefined;

  useEffect(() => { stageBoot("bootstrap"); }, []);
  useEffect(() => { if (snapshot || error) completeBoot(Boolean(snapshot)); }, [error, snapshot]);

  return (
    <main className="attendance-display-page">
      <header className="attendance-display-brand"><BrandLogo /><span>Чекин мероприятия</span></header>
      {snapshot ? (
        <section className="attendance-display-card">
          <div className="attendance-display-heading">
            <span className="eyebrow">ITAM · чекин</span>
            <h1>{snapshot.event_title}</h1>
            {snapshot.schedule_label && <strong>{snapshot.schedule_label}</strong>}
            <p><Icon name="clock" size={18} />{formatDateTime(snapshot.starts_at)}{snapshot.place_name ? ` · ${snapshot.place_name}` : ""}</p>
          </div>
          {snapshot.schedule_label && control && (
            <button
              className={snapshot.checkin_open ? "secondary" : "primary"}
              type="button"
              disabled={changing || !snapshot.control_version}
              onClick={() => void toggleCheckin()}
            >
              {changing ? "Сохраняем…" : snapshot.checkin_open ? "Закрыть чекин" : "Открыть чекин"}
            </button>
          )}
          {actionError && <p role="alert">{actionError}</p>}
          {snapshot.checkin_open && snapshot.challenge && live.valid ? (
            <>
              <div className="attendance-display-live">
                <span className="live-dot" />
                Чекин открыт{snapshot.accepting_until && " до " + formatEventTime(snapshot.accepting_until)}
              </div>
              <div className="attendance-display-qr">
                <QRCodeSVG value={`itam-checkin:${snapshot.challenge.token}`} size={520} level="M" />
              </div>
              <strong className="attendance-display-action">Отсканируйте QR‑код в Mini App ITAM</strong>
              <span className="attendance-display-hint">Код обновляется автоматически</span>
            </>
          ) : (
            <div className="attendance-display-waiting">
              <span><Icon name="qr" size={42} /></span>
              <strong>{snapshot.checkin_open ? "Обновляем QR-код…" : snapshot.schedule_label ? "Чекин закрыт" : "Чекин ещё не открыт"}</strong>
              <p>{snapshot.checkin_open ? "Дождитесь нового кода. Он появится автоматически." : snapshot.schedule_label && control ? `После открытия QR-код будет доступен ${snapshot.duration_minutes} мин. Чекин можно закрыть раньше.` : "QR-код появится после запуска чекина организатором."}</p>
            </div>
          )}
        </section>
      ) : !error && <LoadingState label="Загружаем экран чекина…" />}
      {error && (
        <section className="attendance-display-error" role="alert">
          <Icon name="lock" size={28} />
          <strong>Не удалось обновить код</strong>
          <p>{error}</p>
          <button className="secondary secondary--fit" type="button" onClick={live.retry}>Повторить</button>
        </section>
      )}
    </main>
  );
}
