import { useState } from "react";

import { hapticSelection } from "../telegram";
import type { EventSummary } from "../types";
import { EmptyState, Icon } from "../ui";
import { EventCard, pluralize } from "./shared";

export function ExploreTab({
  catalogEvents,
  myCourseIds,
  onOpenEvent,
}: {
  catalogEvents: EventSummary[];
  myCourseIds: ReadonlySet<number>;
  onOpenEvent: (event: EventSummary) => void;
}) {
  const [eventQuery, setEventQuery] = useState("");
  const [eventFilter, setEventFilter] = useState<"all" | "open" | "limited" | "planned">("all");

  const visibleEvents = catalogEvents.filter((event) => {
    const matchesQuery = `${event.title} ${event.summary}`.toLowerCase().includes(eventQuery.trim().toLowerCase());
    return matchesQuery && (
      eventFilter === "all"
      || (eventFilter === "open" && event.participation_policy === "open")
      || (eventFilter === "limited" && event.participation_policy !== "open")
      || (eventFilter === "planned" && Boolean(event.next_occurrence?.planned))
    );
  });

  return (
    <section className="page">
      <div className="page-title">
        <span className="eyebrow">Афиша ITAM</span>
        <h1>Мероприятия</h1>
        <p>Лекции, курсы, клубы и большие события семестра</p>
      </div>
      <label className="search-field">
        <Icon name="search" />
        <span className="visually-hidden">Поиск по афише</span>
        <input
          type="search"
          value={eventQuery}
          onChange={(event) => setEventQuery(event.target.value)}
          placeholder="Поиск по названию и описанию"
        />
      </label>
      <div className="chips" role="group" aria-label="Фильтры афиши">
        {([["all", "Все"], ["open", "Без регистрации"], ["limited", "По заявке"], ["planned", "Мои планы"]] as const).map(([id, label]) => (
          <button
            aria-pressed={eventFilter === id}
            className={eventFilter === id ? "chip chip--active" : "chip"}
            type="button"
            key={id}
            onClick={() => { setEventFilter(id); hapticSelection(); }}
          >
            {label}
          </button>
        ))}
      </div>
      <div className="results-summary">
        <span>{visibleEvents.length} {pluralize(visibleEvents.length, "событие", "события", "событий")}</span>
        {(eventFilter !== "all" || eventQuery) && (
          <button type="button" onClick={() => { setEventFilter("all"); setEventQuery(""); }}>Сбросить</button>
        )}
      </div>
      <div className="stack">
        {visibleEvents.map((event) => (
          <EventCard
            courseRegistered={event.series_id !== null && myCourseIds.has(event.series_id)}
            event={event}
            key={event.id}
            onOpen={() => onOpenEvent(event)}
          />
        ))}
      </div>
      {!visibleEvents.length && (catalogEvents.length === 0
        ? <EmptyState icon="calendar" title="Пока нет доступных мероприятий" text="Здесь появятся новые мероприятия и занятия курсов, на которые вы записаны" />
        : eventFilter === "planned" && !eventQuery.trim()
          ? <EmptyState icon="bell" title="В планах пока пусто" text="Откройте мероприятие и нажмите «Добавить в планы». Карточка появится здесь и в профиле, а бот напомнит перед началом" action={<button className="secondary secondary--fit" type="button" onClick={() => setEventFilter("all")}>Выбрать мероприятия</button>} />
          : <EmptyState icon="search" title="Ничего не найдено" text="Измените запрос или посмотрите все события" action={<button className="secondary secondary--fit" type="button" onClick={() => { setEventFilter("all"); setEventQuery(""); }}>Показать всё</button>} />)}
    </section>
  );
}
