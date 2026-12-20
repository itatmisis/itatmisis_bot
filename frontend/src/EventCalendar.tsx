import { useEffect, useId, useState, type ReactNode } from "react";

import { api, ApiError } from "./api";
import { savePreparedDownload } from "./downloads";
import { telegram } from "./telegram";
import type { EventDetails, Occurrence } from "./types";
import { formatDateTime, Icon } from "./ui";

function googleCalendarUrl(title: string, occurrence: Occurrence): string {
  const stamp = (value: string) => new Date(value).toISOString().replace(/[-:]|\.\d{3}/g, "");
  const params = new URLSearchParams({
    action: "TEMPLATE",
    text: title,
    dates: [stamp(occurrence.starts_at), stamp(occurrence.ends_at)].join("/"),
  });
  if (occurrence.place_name) params.set("location", occurrence.place_name);
  return `https://calendar.google.com/calendar/r/eventedit?${params}`;
}

function AppleCalendarLink({ eventId, occurrenceId }: { eventId: number; occurrenceId: number }) {
  const [attempt, setAttempt] = useState(0);
  const [preview, setPreview] = useState<{ url: string; expiresAt: number } | "expired" | "error">();

  useEffect(() => {
    const controller = new AbortController();
    let expiration: number | undefined;
    void api.prepareEventCalendar(eventId, occurrenceId, controller.signal)
      .then((file) => {
        if (controller.signal.aborted) return;
        if (!file.preview_url) {
          setPreview("error");
          return;
        }
        const remaining = Math.max(0, file.expires_in - 5) * 1000;
        setPreview({ url: file.preview_url, expiresAt: Date.now() + remaining });
        expiration = window.setTimeout(() => setPreview("expired"), remaining);
      })
      .catch(() => {
        if (!controller.signal.aborted) setPreview("error");
      });
    return () => {
      controller.abort();
      window.clearTimeout(expiration);
    };
  }, [eventId, occurrenceId, attempt]);

  function refresh() {
    setPreview(undefined);
    setAttempt((number) => number + 1);
  }

  if (!preview) {
    return <button className="secondary" type="button" disabled>Готовим ссылку на Календарь…</button>;
  }
  if (typeof preview === "string") {
    return (
      <button className="secondary" type="button" onClick={refresh}>
        {preview === "expired" ? "Обновить ссылку на Календарь" : "Повторить открытие Календаря"}
      </button>
    );
  }

  return (
    <a
      className="secondary"
      href={preview.url}
      target="_blank"
      rel="noopener noreferrer"
      onClick={(click) => {
        if (Date.now() >= preview.expiresAt) {
          click.preventDefault();
          refresh();
          return;
        }
        const webApp = telegram();
        if (webApp?.initData) {
          webApp.openLink(click.currentTarget.href);
          click.preventDefault();
        }
      }}
    >
      <Icon name="calendar" size={18} />
      Apple Calendar
    </a>
  );
}

export function EventCalendar({ event, adjacentAction }: { event: EventDetails; adjacentAction?: ReactNode }) {
  const panelId = useId();
  const onAppleDevice = telegram()?.platform === "ios" || /iPhone|iPad|iPod/.test(navigator.userAgent);
  const multipleDates = event.occurrences.length > 1;
  const availableDates = event.occurrences.filter((item) => (
    event.status === "published" && item.status !== "cancelled"
  ));
  const [expanded, setExpanded] = useState(false);
  const [selectedId, setSelectedId] = useState<number>();
  const [downloading, setDownloading] = useState(false);
  const [error, setError] = useState<string>();
  const selected = multipleDates
    ? availableDates.find((item) => item.id === selectedId)
    : availableDates[0];

  async function download(occurrence: Occurrence) {
    setError(undefined);
    setDownloading(true);
    try {
      const file = await api.prepareEventCalendar(event.id, occurrence.id);
      await savePreparedDownload(file);
    } catch (reason) {
      setError(reason instanceof ApiError && reason.status === 404
        ? "Дата больше недоступна. Откройте карточку заново."
        : "Не удалось скачать файл. Попробуйте ещё раз.");
    } finally {
      setDownloading(false);
    }
  }

  const actions = expanded && selected && (
    <div className="event-calendar__actions">
      {onAppleDevice && (
        <AppleCalendarLink key={selected.id} eventId={event.id} occurrenceId={selected.id} />
      )}
      <a
        className="secondary"
        href={googleCalendarUrl(event.title, selected)}
        target="_blank"
        rel="noopener noreferrer"
        onClick={(click) => {
          const webApp = telegram();
          if (webApp?.initData) {
            click.preventDefault();
            webApp.openLink(click.currentTarget.href);
          }
        }}
      >
        <Icon name="external" size={18} />
        Открыть в Google Calendar
      </a>
      <button className="secondary" type="button" disabled={downloading} onClick={() => void download(selected)}>
        {downloading ? "Подготавливаем файл…" : "Скачать .ics"}
      </button>
      {error && <p className="form-message error-text" role="alert">{error}</p>}
    </div>
  );

  const calendarButton = availableDates.length > 0 && (
    <button
      className="secondary secondary--fit"
      type="button"
      aria-expanded={expanded}
      aria-controls={panelId}
      onClick={() => setExpanded((value) => !value)}
    >
      <Icon name="calendar" size={18} />
      В календарь
    </button>
  );
  if (!multipleDates && !calendarButton) return adjacentAction;

  return (
    <div className="event-calendar">
      {adjacentAction && calendarButton
        ? <div className="event-calendar__action-row">{adjacentAction}{calendarButton}</div>
        : adjacentAction || calendarButton}
      {multipleDates ? (
        <details
          className="detail-disclosure"
          id={panelId}
          open={expanded}
          onToggle={(toggle) => setExpanded(toggle.currentTarget.open)}
        >
          <summary>Все даты · {event.occurrences.length}<Icon name="chevron" /></summary>
          <div className="detail-disclosure__body event-calendar__dates">
            {event.occurrences.map((item) => {
              const label = formatDateTime(item.starts_at);
              const status = item.status === "cancelled" ? " · отменено" : item.status === "moved" ? " · перенесено" : "";
              return (
                <div key={item.id}>
                  <div className="event-calendar__date">
                    <div>
                      <strong>{label}{status}</strong>
                      <span>{item.place_name || "Место уточняется"}</span>
                    </div>
                    {event.status === "published" && item.status !== "cancelled" && (
                      <button
                        className="secondary secondary--fit"
                        type="button"
                        aria-label={`Выбрать дату: ${label}`}
                        aria-pressed={selectedId === item.id}
                        disabled={downloading}
                        onClick={() => {
                          setError(undefined);
                          setSelectedId(item.id);
                        }}
                      >
                        {selectedId === item.id ? "Выбрано" : "Выбрать"}
                      </button>
                    )}
                  </div>
                  {selected?.id === item.id && actions}
                </div>
              );
            })}
          </div>
        </details>
      ) : (
        <div id={panelId} hidden={!expanded}>{actions}</div>
      )}
    </div>
  );
}
