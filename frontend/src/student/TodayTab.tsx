import { useState } from "react";

import { hapticSelection } from "../telegram";
import type { EventSummary, Series } from "../types";
import { AnimatedHeading, EmptyState, Icon, LoadingState, SectionHeading } from "../ui";
import { EventCard, type CreditSummary } from "./shared";

export function TodayTab({
  creditSummary,
  courseSeries,
  courseSeriesError,
  displayedHomeEvents,
  myCourseIds,
  onRetryCourses,
  onOpenEventsTab,
  onOpenEvent,
  onOpenCredit,
}: {
  creditSummary?: CreditSummary;
  courseSeries: Series[] | null;
  courseSeriesError: boolean;
  displayedHomeEvents: EventSummary[];
  myCourseIds: ReadonlySet<number>;
  onRetryCourses: () => void;
  onOpenEventsTab: () => void;
  onOpenEvent: (event: EventSummary) => void;
  onOpenCredit: (mode: false | "list" | "new" | "trial") => void;
}) {
  const [homeScheduleExpanded, setHomeScheduleExpanded] = useState(false);
  const showHomeCreditBanner = Boolean(
    creditSummary && (creditSummary.available > 0 || creditSummary.pending > 0 || creditSummary.trial_available),
  );
  const visibleHomeEvents = homeScheduleExpanded ? displayedHomeEvents : displayedHomeEvents.slice(0, 1);
  const hiddenHomeEventsCount = Math.max(0, displayedHomeEvents.length - 1);

  return (
    <section className="page hero-page">
      <div className="hero-copy">
        <span className="eyebrow">Моё расписание</span>
        <AnimatedHeading onceKey="home-intro">Ближайшие события</AnimatedHeading>
        <p>Занятия ваших курсов и мероприятия, на которые вы записались</p>
      </div>
      {showHomeCreditBanner && creditSummary && (
        <section className="profile-credit-card" aria-labelledby="home-credit-title">
          <div className="profile-credit-card__intro">
            <span className="profile-credit-card__icon"><Icon name="trophy" /></span>
            <div>
              <h2 id="home-credit-title">Перезачёт предметов</h2>
              <p>
                {creditSummary.available
                  ? `Можно выбрать предметы по достижениям: ${creditSummary.available}.`
                  : creditSummary.pending
                    ? `Заявки на проверке комиссии: ${creditSummary.pending}.`
                    : "Открыт тестовый выбор предметов."}
              </p>
            </div>
          </div>
          <div className="profile-credit-card__actions">
            <button
              className="primary"
              type="button"
              onClick={() => onOpenCredit(
                creditSummary.available
                  ? "list"
                  : creditSummary.trial_available && !creditSummary.pending
                    ? "trial"
                    : "list",
              )}
            >
              {creditSummary.available ? `Выбрать предметы (${creditSummary.available})` : "Открыть перезачёт"}
            </button>
            {creditSummary.accepting && (
              <button className="secondary" type="button" onClick={() => onOpenCredit("new")}>
                <Icon name="plus" />Подать достижение
              </button>
            )}
          </div>
        </section>
      )}
      {courseSeries === null && !courseSeriesError && <LoadingState label="Собираем расписание…" />}
      {courseSeriesError && courseSeries === null && displayedHomeEvents.length === 0 && (
        <EmptyState
          icon="calendar"
          title="Не удалось загрузить расписание"
          text="Проверьте подключение и повторите попытку"
          action={<button className="secondary secondary--fit" type="button" onClick={onRetryCourses}>Повторить</button>}
        />
      )}
      {courseSeries !== null && displayedHomeEvents.length === 0 && (
        <EmptyState
          icon="calendar"
          title="Пока ничего не запланировано"
          text="Запишитесь на курс или мероприятие — ближайшие даты появятся здесь"
          action={<button className="secondary secondary--fit" type="button" onClick={onOpenEventsTab}>Открыть афишу</button>}
        />
      )}
      {displayedHomeEvents.length > 0 && (
        <>
          <SectionHeading
            title="Занятия и мероприятия"
            action={<button className="text-action" type="button" onClick={onOpenEventsTab}>Вся афиша <Icon name="chevron" size={16} /></button>}
          />
          <div className="stack">
            {visibleHomeEvents.map((event, index) => (
              <EventCard
                courseRegistered={event.series_id !== null && myCourseIds.has(event.series_id)}
                event={event}
                featured={index === 0}
                key={event.id}
                onOpen={() => onOpenEvent(event)}
              />
            ))}
          </div>
          {hiddenHomeEventsCount > 0 && (
            <button
              aria-expanded={homeScheduleExpanded}
              className="secondary home-schedule-toggle"
              type="button"
              onClick={() => { setHomeScheduleExpanded((expanded) => !expanded); hapticSelection(); }}
            >
              {homeScheduleExpanded ? "Свернуть" : `Показать ещё ${hiddenHomeEventsCount}`}
              <Icon name="chevron" size={16} />
            </button>
          )}
        </>
      )}
    </section>
  );
}
