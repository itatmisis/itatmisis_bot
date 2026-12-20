import { useEffect, useMemo, useState } from "react";
import { adminApi as api } from "./api";
import { compareAdminEvents, isCurrentEvent, type EventSortOrder } from "../eventSchedule";
import { EventPlansDialog } from "../EventPlansDialog";
import type { AttributionCatalog, BroadcastPreview, Campaign, EventSummary, Series } from "../types";
import { BrandLogo, EmptyState, formatDateTime, Icon, SectionHeading, StatusPill, statusLabels, statusTone } from "../ui";
import { copyText, rescheduleBroadcastMessage } from "./shared";
import { EventCreator, CampaignCreator, CampaignProgramPublisher } from "./EventCreators";

export function EventsManager({
  events,
  campaigns,
  series,
  reload,
  openEvent,
  chooseOccurrence,
  chooseApplications,
  canWrite,
  canAttendance,
  canApplications,
  canBroadcast,
  onOpenBroadcasts,
  view = "current",
}: {
  events: EventSummary[];
  campaigns: Campaign[];
  series: Series[];
  reload: () => void;
  openEvent: (event: EventSummary) => void;
  chooseOccurrence: (event: EventSummary) => void;
  chooseApplications: (event: EventSummary) => void;
  canWrite: boolean;
  canAttendance: boolean;
  canApplications: boolean;
  canBroadcast: boolean;
  onOpenBroadcasts?: () => void;
  view?: "current" | "archive";
}) {
  const archiveMode = view === "archive";
  const [action, setAction] = useState<{
    event: EventSummary;
    type: "archive" | "cancel" | "move" | "delete";
  }>();
  const [moveValue, setMoveValue] = useState("");
  const [showMovedBadge, setShowMovedBadge] = useState(true);
  const [announcement, setAnnouncement] = useState<{
    event: EventSummary;
    previousStart: string;
    nextStart: string;
    message: string;
    preview?: BroadcastPreview;
  }>();
  const [message, setMessage] = useState<string>();
  const [eventMessage, setEventMessage] = useState<{
    eventId: number;
    text: string;
    error?: boolean;
  }>();
  const [busy, setBusy] = useState(false);
  const [copyingLinkEventId, setCopyingLinkEventId] = useState<number>();
  const [copiedLinkEventId, setCopiedLinkEventId] = useState<number>();
  const [registrationLink, setRegistrationLink] = useState<{
    eventId: number;
    url: string;
  }>();
  const [registrationBusyEventId, setRegistrationBusyEventId] = useState<number>();
  const [plansEvent, setPlansEvent] = useState<EventSummary>();
  const [catalog, setCatalog] = useState<AttributionCatalog>();
  const [originFilter, setOriginFilter] = useState("");
  const [clubFilter, setClubFilter] = useState("");
  const [clubRoleFilter, setClubRoleFilter] = useState<
    "any" | "lead" | "participant"
  >("any");
  const [partnerFilter, setPartnerFilter] = useState("");
  const [visibilityFilter, setVisibilityFilter] = useState<
    "all" | "public" | "hidden"
  >("all");
  const [queryFilter, setQueryFilter] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [scheduleFilter, setScheduleFilter] = useState<
    "all" | "upcoming" | "past" | "undated"
  >("all");
  const [campaignFilter, setCampaignFilter] = useState("");
  const [eventTypeFilter, setEventTypeFilter] = useState("");
  const [sortOrder, setSortOrder] = useState<EventSortOrder>("upcoming_first");
  const [pageSize, setPageSize] = useState(10);
  const [currentPage, setCurrentPage] = useState(1);
  const managedEvents = useMemo(
    () =>
      events.filter((event) =>
        archiveMode
          ? event.status === "archived"
          : event.status !== "archived",
      ),
    [archiveMode, events],
  );
  useEffect(() => {
    let active = true;
    void api
      .attributionCatalog()
      .then((items) => {
        if (active) setCatalog(items);
      })
      .catch(() => undefined);
    return () => {
      active = false;
    };
  }, []);
  const units = useMemo(
    () =>
      catalog?.units ??
      Array.from(
        new Map(
          managedEvents
            .flatMap((item) => item.attribution.units)
            .map((item) => [item.id, item]),
        ).values(),
      ),
    [catalog, managedEvents],
  );
  const partners = useMemo(
    () =>
      catalog?.partners ??
      Array.from(
        new Map(
          managedEvents
            .flatMap((item) => item.attribution.partners)
            .map((item) => [item.id, item]),
        ).values(),
      ),
    [catalog, managedEvents],
  );
  const eventTypes = useMemo(
    () => [...new Set(managedEvents.map((item) => item.event_type))].sort(),
    [managedEvents],
  );
  const eventStatuses = useMemo(
    () => [...new Set(managedEvents.map((item) => item.status))].sort(),
    [managedEvents],
  );
  const normalizedQuery = queryFilter.trim().toLocaleLowerCase("ru-RU");
  const filteredEvents = managedEvents.filter((item) => {
    if (
      normalizedQuery &&
      ![
        item.title,
        item.summary,
        item.next_occurrence?.place_name || "",
      ].some((value) =>
        value.toLocaleLowerCase("ru-RU").includes(normalizedQuery),
      )
    )
      return false;
    if (visibilityFilter === "public" && item.hidden_from_public) return false;
    if (visibilityFilter === "hidden" && !item.hidden_from_public) return false;
    if (statusFilter && item.status !== statusFilter) return false;
    if (eventTypeFilter && item.event_type !== eventTypeFilter) return false;
    if (campaignFilter && item.campaign_id !== Number(campaignFilter))
      return false;
    const startsAt = item.next_occurrence
      ? new Date(item.next_occurrence.starts_at).getTime()
      : undefined;
    if (scheduleFilter === "undated" && startsAt !== undefined) return false;
    if (
      scheduleFilter === "upcoming" &&
      !isCurrentEvent(item)
    )
      return false;
    if (
      scheduleFilter === "past" &&
      (startsAt === undefined || isCurrentEvent(item))
    )
      return false;
    if (originFilter && item.attribution.activity_origin !== originFilter)
      return false;
    if (
      partnerFilter &&
      !item.attribution.partner_ids.includes(Number(partnerFilter))
    )
      return false;
    if (!clubFilter) return true;
    const clubId = Number(clubFilter);
    if (clubRoleFilter === "lead")
      return item.attribution.lead_club_id === clubId;
    if (clubRoleFilter === "participant")
      return item.attribution.participating_club_ids.includes(clubId);
    return (
      item.attribution.lead_club_id === clubId ||
      item.attribution.participating_club_ids.includes(clubId)
    );
  });
  const sortTime = Date.now();
  const sortedEvents = [...filteredEvents].sort((left, right) => compareAdminEvents(left, right, sortOrder, sortTime));
  const pageCount = Math.max(1, Math.ceil(sortedEvents.length / pageSize));
  const safePage = Math.min(currentPage, pageCount);
  const pageStart = (safePage - 1) * pageSize;
  const paginatedEvents = sortedEvents.slice(pageStart, pageStart + pageSize);
  useEffect(() => {
    setCurrentPage(1);
  }, [
    queryFilter,
    visibilityFilter,
    statusFilter,
    scheduleFilter,
    campaignFilter,
    eventTypeFilter,
    originFilter,
    clubFilter,
    clubRoleFilter,
    partnerFilter,
    sortOrder,
    pageSize,
  ]);
  useEffect(() => {
    if (currentPage > pageCount) setCurrentPage(pageCount);
  }, [currentPage, pageCount]);
  const hiddenEventsCount = managedEvents.filter(
    (item) => item.hidden_from_public,
  ).length;
  const resetFilters = () => {
    setQueryFilter("");
    setVisibilityFilter("all");
    setStatusFilter("");
    setScheduleFilter("all");
    setCampaignFilter("");
    setEventTypeFilter("");
    setOriginFilter("");
    setClubFilter("");
    setClubRoleFilter("any");
    setPartnerFilter("");
    setSortOrder("upcoming_first");
  };
  const showToParticipants = async (event: EventSummary) => {
    setBusy(true);
    setMessage(undefined);
    try {
      await api.updateEvent(event.id, { hidden_from_public: false });
      setMessage(`«${event.title}» снова видно участникам`);
      reload();
    } catch (reason) {
      setMessage(
        reason instanceof Error
          ? reason.message
          : "Не удалось показать мероприятие",
      );
    } finally {
      setBusy(false);
    }
  };
  const publish = async (event: EventSummary) => {
    setBusy(true);
    setMessage(undefined);
    setEventMessage(undefined);
    try {
      await api.updateEvent(event.id, {
        status: "published",
        hidden_from_public: false,
      });
      setEventMessage({
        eventId: event.id,
        text: `«${event.title}» опубликовано и видно участникам`,
      });
      reload();
    } catch (reason) {
      setEventMessage({
        eventId: event.id,
        text:
          reason instanceof Error
            ? reason.message
            : "Не удалось опубликовать событие",
        error: true,
      });
    } finally {
      setBusy(false);
    }
  };
  const restoreFromArchive = async (event: EventSummary) => {
    setBusy(true);
    setMessage(undefined);
    try {
      await api.updateEvent(event.id, { status: "draft" });
      setMessage(`«${event.title}» возвращено в черновики`);
      reload();
    } catch (reason) {
      setMessage(
        reason instanceof Error
          ? reason.message
          : "Не удалось вернуть мероприятие из архива",
      );
    } finally {
      setBusy(false);
    }
  };
  const copyRegistrationLink = async (event: EventSummary) => {
    setCopyingLinkEventId(event.id);
    setEventMessage(undefined);
    try {
      const result = await api.eventRegistrationLink(event.id);
      setRegistrationLink({ eventId: event.id, url: result.url });
      const opensApplicationForm = result.url.includes("startapp=apply_");
      try {
        await copyText(result.url);
        setCopiedLinkEventId(event.id);
        setEventMessage({
          eventId: event.id,
          text:
            event.status === "published"
              ? opensApplicationForm
                ? "Ссылка скопирована. Она сразу откроет анкету регистрации"
                : "Ссылка скопирована. Она зарегистрирует участника и откроет мероприятие"
              : "Ссылка скопирована. Регистрация заработает после публикации мероприятия",
        });
      } catch {
        setCopiedLinkEventId(undefined);
        setEventMessage({
          eventId: event.id,
          text: "Ссылка готова. Скопируйте её из поля ниже или поделитесь через меню телефона",
        });
      }
    } catch (reason) {
      setEventMessage({
        eventId: event.id,
        text:
          reason instanceof Error
            ? reason.message
            : "Не получилось получить ссылку. Попробуйте снова",
        error: true,
      });
    } finally {
      setCopyingLinkEventId(undefined);
    }
  };
  const copyPreparedRegistrationLink = async () => {
    if (!registrationLink) return;
    try {
      await copyText(registrationLink.url);
      setCopiedLinkEventId(registrationLink.eventId);
      setEventMessage({
        eventId: registrationLink.eventId,
        text: "Ссылка скопирована",
      });
    } catch {
      setEventMessage({
        eventId: registrationLink.eventId,
        text: "Буфер обмена недоступен. Зажмите ссылку в поле и выберите «Копировать»",
        error: true,
      });
    }
  };
  const sharePreparedRegistrationLink = () => {
    if (!registrationLink || typeof navigator.share !== "function") return;
    void navigator
      .share({ url: registrationLink.url, title: "Регистрация на мероприятие" })
      .catch((reason: unknown) => {
        if (reason instanceof DOMException && reason.name === "AbortError") return;
        setEventMessage({
          eventId: registrationLink.eventId,
          text: "Не получилось открыть меню телефона. Скопируйте ссылку из поля",
          error: true,
        });
      });
  };
  const toggleEventRegistration = async (event: EventSummary) => {
    const next = !event.registration_open;
    setRegistrationBusyEventId(event.id);
    setEventMessage(undefined);
    try {
      await api.updateEvent(event.id, { registration_open: next });
      setEventMessage({
        eventId: event.id,
        text: next
          ? `Регистрация на «${event.title}» открыта`
          : `Регистрация на «${event.title}» закрыта`,
      });
      reload();
    } catch (reason) {
      setEventMessage({
        eventId: event.id,
        text:
          reason instanceof Error
            ? reason.message
            : "Не удалось изменить приём заявок",
        error: true,
      });
    } finally {
      setRegistrationBusyEventId(undefined);
    }
  };
  const prepareMove = (event: EventSummary) => {
    const occurrence = event.next_occurrence;
    if (!occurrence) return;
    const current = new Date(occurrence.starts_at);
    setMoveValue(
      new Date(current.getTime() - current.getTimezoneOffset() * 60_000)
        .toISOString()
        .slice(0, 16),
    );
    setShowMovedBadge(true);
    setAnnouncement(undefined);
    setAction({ event, type: "move" });
  };
  const confirmMove = async () => {
    const occurrence = action?.event.next_occurrence;
    if (!occurrence || action?.type !== "move") return;
    const current = new Date(occurrence.starts_at);
    const nextStart = new Date(moveValue);
    if (Number.isNaN(nextStart.getTime())) {
      setMessage("Проверьте дату и время");
      return;
    }
    if (nextStart.getTime() === current.getTime()) {
      setMessage("Укажите новое время — оно совпадает с текущим");
      return;
    }
    const duration = new Date(occurrence.ends_at).getTime() - current.getTime();
    const nextStartIso = nextStart.toISOString();
    setBusy(true);
    try {
      await api.updateOccurrence(
        occurrence.id,
        {
          starts_at: nextStartIso,
          ends_at: new Date(nextStart.getTime() + duration).toISOString(),
          status: showMovedBadge ? "moved" : "scheduled",
          change_note: showMovedBadge
            ? "Мероприятие перенесено организатором"
            : null,
        },
        false,
      );
      if (canBroadcast) {
        setAnnouncement({
          event: action.event,
          previousStart: occurrence.starts_at,
          nextStart: nextStartIso,
          message: rescheduleBroadcastMessage(
            action.event,
            occurrence.starts_at,
            nextStartIso,
          ),
        });
        setMessage("Новое время сохранено. Рассылка ещё не отправлена.");
      } else {
        setMessage(
          "Новое время сохранено без рассылки. Уведомить зарегистрированных может менеджер с доступом к рассылкам.",
        );
      }
      setAction(undefined);
      reload();
    } catch (reason) {
      setMessage(
        reason instanceof Error
          ? reason.message
          : "Не удалось перенести событие",
      );
    } finally {
      setBusy(false);
    }
  };
  const prepareAnnouncement = async () => {
    if (!announcement) return;
    setBusy(true);
    try {
      const occurrence = announcement.event.next_occurrence;
      if (!occurrence) throw new Error("У мероприятия не найдена дата");
      const preview = await api.broadcastPreflight("event_registrants", {
        event_id: announcement.event.id,
        occurrence_id: occurrence.id,
      });
      setAnnouncement({ ...announcement, preview });
      setMessage(
        `Проверьте рассылку: получателей — ${preview.recipient_count}. Сообщение ещё не отправлено.`,
      );
    } catch (reason) {
      setMessage(
        reason instanceof Error
          ? reason.message
          : "Не удалось проверить получателей",
      );
    } finally {
      setBusy(false);
    }
  };
  const sendAnnouncement = async () => {
    if (!announcement?.preview) return;
    setBusy(true);
    try {
      await api.createBroadcast({
        audience: "event_registrants",
        message: announcement.message,
        send_immediately: true,
        disable_notification: false,
        preview_id: announcement.preview.id,
      });
      setMessage(
        `Уведомление поставлено в очередь для ${announcement.preview.recipient_count} зарегистрированных.`,
      );
      setAnnouncement(undefined);
    } catch (reason) {
      setMessage(
        reason instanceof Error
          ? reason.message
          : "Не удалось отправить уведомление",
      );
      setAnnouncement((current) =>
        current ? { ...current, preview: undefined } : current,
      );
    } finally {
      setBusy(false);
    }
  };
  const confirmCancel = async () => {
    const occurrence = action?.event.next_occurrence;
    if (!occurrence || action?.type !== "cancel") return;
    setBusy(true);
    try {
      await api.updateOccurrence(occurrence.id, {
        status: "cancelled",
        change_note: "Мероприятие отменено организатором",
      });
      setMessage("Событие отменено, подписчики получат уведомление");
      setAction(undefined);
      reload();
    } catch (reason) {
      setMessage(
        reason instanceof Error
          ? reason.message
          : "Не удалось отменить событие",
      );
    } finally {
      setBusy(false);
    }
  };
  const confirmDelete = async () => {
    if (!action || action.type !== "delete") return;
    setBusy(true);
    try {
      await api.deleteEvent(action.event.id);
      setMessage("Мероприятие удалено навсегда");
      setAction(undefined);
      reload();
    } catch (reason) {
      setMessage(
        reason instanceof Error
          ? reason.message
          : "Не удалось удалить мероприятие",
      );
      setAction(undefined);
    } finally {
      setBusy(false);
    }
  };
  const confirmArchive = async () => {
    if (!action || action.type !== "archive") return;
    setBusy(true);
    try {
      await api.updateEvent(action.event.id, { status: "archived" });
      setMessage(`«${action.event.title}» перемещено в архив`);
      setAction(undefined);
      reload();
    } catch (reason) {
      setMessage(
        reason instanceof Error
          ? reason.message
          : "Не удалось архивировать мероприятие",
      );
    } finally {
      setBusy(false);
    }
  };
  return (
    <>
      {plansEvent && <EventPlansDialog event={plansEvent} onClose={() => setPlansEvent(undefined)} />}
      {!archiveMode && canWrite && (
        <CampaignProgramPublisher
          campaigns={campaigns}
          events={managedEvents}
          reload={reload}
        />
      )}
      {!archiveMode && canWrite && (
        <>
          <CampaignCreator onCreated={reload} />
          <EventCreator
            campaigns={campaigns}
            series={series}
            onCreated={reload}
          />
        </>
      )}
      <SectionHeading
        title={archiveMode ? "Архив мероприятий" : "Мероприятия"}
        caption={
          sortedEvents.length
            ? `${pageStart + 1}–${Math.min(pageStart + pageSize, sortedEvents.length)} из ${sortedEvents.length} · всего ${managedEvents.length}`
            : `0 из ${managedEvents.length}`
        }
      />
      <div className="form-grid admin-list-filters admin-list-filters--events">
        <label className="admin-list-filters__search">
          Поиск
          <input
            type="search"
            value={queryFilter}
            onChange={(event) => setQueryFilter(event.target.value)}
            placeholder="Название, описание или место"
          />
        </label>
        <label>
          Период
          <select
            value={scheduleFilter}
            onChange={(event) =>
              setScheduleFilter(
                event.target.value as
                  | "all"
                  | "upcoming"
                  | "past"
                  | "undated",
              )
            }
          >
            <option value="all">Все даты</option>
            <option value="upcoming">Предстоящие</option>
            <option value="past">Прошедшие</option>
            <option value="undated">Без даты</option>
          </select>
        </label>
        {!archiveMode && (
          <label>
            Статус
            <select
              value={statusFilter}
              onChange={(event) => setStatusFilter(event.target.value)}
            >
              <option value="">Все статусы</option>
              {eventStatuses.map((status) => (
                <option key={status} value={status}>
                  {statusLabels[status] || status}
                </option>
              ))}
            </select>
          </label>
        )}
        {!archiveMode && (
          <label>
            Видимость
            <select
              value={visibilityFilter}
              onChange={(event) =>
                setVisibilityFilter(
                  event.target.value as "all" | "public" | "hidden",
                )
              }
            >
              <option value="all">Все события</option>
              <option value="public">Видны участникам</option>
              <option value="hidden">Скрытые ({hiddenEventsCount})</option>
            </select>
          </label>
        )}
        <label>
          Кампания
          <select
            value={campaignFilter}
            onChange={(event) => setCampaignFilter(event.target.value)}
          >
            <option value="">Все кампании</option>
            {campaigns.map((campaign) => (
              <option key={campaign.id} value={campaign.id}>
                {campaign.title}
              </option>
            ))}
          </select>
        </label>
        <label>
          Тип
          <select
            value={eventTypeFilter}
            onChange={(event) => setEventTypeFilter(event.target.value)}
          >
            <option value="">Все типы</option>
            {eventTypes.map((eventType) => (
              <option key={eventType} value={eventType}>
                {eventType}
              </option>
            ))}
          </select>
        </label>
        <label>
          Происхождение
          <select
            value={originFilter}
            onChange={(event) => setOriginFilter(event.target.value)}
          >
            <option value="">Все</option>
            <option value="own">Собственные</option>
            <option value="partner">Партнёрские</option>
            <option value="external">Внешние</option>
            <option value="unknown">Не указано</option>
          </select>
        </label>
        <label>
          Клуб / программа
          <select
            value={clubFilter}
            onChange={(event) => setClubFilter(event.target.value)}
          >
            <option value="">Все</option>
            {units.map((item) => (
              <option value={item.id} key={item.id}>
                {item.title}
              </option>
            ))}
          </select>
        </label>
        <label>
          Роль клуба
          <select
            disabled={!clubFilter}
            value={clubRoleFilter}
            onChange={(event) =>
              setClubRoleFilter(
                event.target.value as "any" | "lead" | "participant",
              )
            }
          >
            <option value="any">Любая</option>
            <option value="lead">Ведущий</option>
            <option value="participant">Соорганизатор</option>
          </select>
        </label>
        <label>
          Партнёр
          <select
            value={partnerFilter}
            onChange={(event) => setPartnerFilter(event.target.value)}
          >
            <option value="">Все</option>
            {partners.map((item) => (
              <option value={item.id} key={item.id}>
                {item.title}
              </option>
            ))}
          </select>
        </label>
        <label>
          Сортировка
          <select
            value={sortOrder}
            onChange={(event) =>
              setSortOrder(
                event.target.value as EventSortOrder,
              )
            }
          >
            <option value="upcoming_first">Сначала предстоящие</option>
            <option value="date_asc">По дате: от ранних к поздним</option>
            <option value="date_desc">Сначала поздние</option>
            <option value="title_asc">По названию А–Я</option>
            <option value="title_desc">По названию Я–А</option>
          </select>
        </label>
        <label>
          На странице
          <select
            value={pageSize}
            onChange={(event) => setPageSize(Number(event.target.value))}
          >
            <option value={5}>5 мероприятий</option>
            <option value={10}>10 мероприятий</option>
            <option value={20}>20 мероприятий</option>
          </select>
        </label>
        <button
          className="ghost-button admin-list-filters__reset"
          type="button"
          onClick={resetFilters}
        >
          Сбросить фильтры
        </button>
      </div>
      {message && (
        <p className="form-message" role="status">
          {message}
        </p>
      )}
      {action && (
        <div
          className={`confirm-panel ${action.type === "delete" || action.type === "cancel" ? "confirm-panel--danger" : ""}`}
          role="alertdialog"
          aria-label={
            action.type === "delete"
              ? "Подтверждение удаления"
              : action.type === "archive"
                ? "Подтверждение архивации"
              : action.type === "cancel"
                ? "Подтверждение отмены"
                : "Перенос события"
          }
        >
          <span className="confirm-panel__icon">
            <Icon
              name={
                action.type === "delete"
                  ? "trash"
                  : action.type === "archive"
                    ? "archive"
                  : action.type === "cancel"
                    ? "close"
                    : "clock"
              }
            />
          </span>
          <div>
            <strong>
              {action.type === "delete"
                ? `Удалить «${action.event.title}» навсегда?`
                : action.type === "archive"
                  ? `Перенести «${action.event.title}» в архив?`
                : action.type === "cancel"
                  ? `Отменить «${action.event.title}»?`
                  : `Перенести «${action.event.title}»`}
            </strong>
            <p>
              {action.type === "delete"
                ? "Это действие нельзя отменить. Удалить можно только мероприятие без планов, заявок, команд, чекинов, баллов и назначенных ролей."
                : action.type === "archive"
                  ? "Мероприятие исчезнет из афиши, а запланированные напоминания будут отменены. Заявки, планы, чекины и аналитика сохранятся."
                : action.type === "cancel"
                  ? "Событие исчезнет из актуальной афиши, а подписчики получат уведомление."
                  : "Продолжительность сохранится автоматически. Уведомление не уйдёт без отдельного подтверждения."}
            </p>
            {action.type === "move" && (
              <>
                <label>
                  Новое время начала
                  <input
                    type="datetime-local"
                    required
                    value={moveValue}
                    onChange={(event) => setMoveValue(event.target.value)}
                  />
                </label>
                <label className="checkbox-label confirm-panel__checkbox">
                  <input
                    type="checkbox"
                    checked={showMovedBadge}
                    onChange={(event) =>
                      setShowMovedBadge(event.target.checked)
                    }
                  />
                  <span>
                    Показывать плашку «Перенесено» в карточке мероприятия
                  </span>
                </label>
              </>
            )}
            <div className="confirm-panel__actions">
              <button
                className={
                  action.type === "delete" || action.type === "cancel"
                    ? "danger-button"
                    : "primary primary--fit"
                }
                disabled={busy}
                type="button"
                onClick={() =>
                  void (action.type === "delete"
                    ? confirmDelete()
                    : action.type === "archive"
                      ? confirmArchive()
                      : action.type === "cancel"
                        ? confirmCancel()
                        : confirmMove())
                }
              >
                {busy
                  ? action.type === "delete"
                    ? "Удаляем…"
                    : action.type === "archive"
                      ? "Архивируем…"
                    : "Сохраняем…"
                  : action.type === "delete"
                    ? "Удалить навсегда"
                    : action.type === "archive"
                      ? "Архивировать"
                    : action.type === "cancel"
                      ? "Да, отменить"
                      : "Сохранить новое время"}
              </button>
              <button
                className="ghost-button"
                type="button"
                onClick={() => setAction(undefined)}
              >
                {action.type === "delete" || action.type === "archive"
                  ? "Оставить мероприятие"
                  : "Не менять"}
              </button>
            </div>
          </div>
        </div>
      )}
      {announcement && (
        <div
          className="confirm-panel reschedule-announcement"
          role="alertdialog"
          aria-label="Уведомление о переносе"
        >
          <span className="confirm-panel__icon">
            <Icon name="send" />
          </span>
          <div>
            <strong>Уведомить зарегистрированных?</strong>
            <p>
              Перенос уже сохранён. Сообщение получат только добавившие событие
              в планы и участники с активной заявкой.
            </p>
            <label>
              Текст уведомления
              <textarea
                required
                minLength={1}
                maxLength={4000}
                rows={7}
                value={announcement.message}
                onChange={(event) =>
                  setAnnouncement({
                    ...announcement,
                    message: event.target.value,
                  })
                }
              />
            </label>
            <div className="broadcast-preview">
              <span className="broadcast-preview__avatar">
                <BrandLogo />
              </span>
              <div>
                <strong>ITAM</strong>
                <p>{announcement.message.replace(/<[^>]+>/g, "")}</p>
              </div>
            </div>
            {announcement.preview && (
              <div className="audience-warning reschedule-announcement__audience">
                <Icon name="users" />
                <span>
                  <strong>
                    {announcement.preview.recipient_count} зарегистрированных
                  </strong>
                  <small>
                    Подписчики курса без регистрации на это событие не входят в
                    аудиторию.
                  </small>
                </span>
              </div>
            )}
            <div className="confirm-panel__actions">
              {announcement.preview ? (
                <button
                  className="danger-button"
                  disabled={
                    busy ||
                    announcement.preview.recipient_count === 0 ||
                    !announcement.message.trim()
                  }
                  type="button"
                  onClick={() => void sendAnnouncement()}
                >
                  {busy
                    ? "Ставим в очередь…"
                    : announcement.preview.recipient_count
                      ? `Отправить ${announcement.preview.recipient_count} зарегистрированным`
                      : "Нет получателей"}
                </button>
              ) : (
                <button
                  className="secondary"
                  disabled={busy || !announcement.message.trim()}
                  type="button"
                  onClick={() => void prepareAnnouncement()}
                >
                  <Icon name="users" />
                  {busy ? "Считаем…" : "Проверить получателей"}
                </button>
              )}
              <button
                className="ghost-button"
                disabled={busy}
                type="button"
                onClick={() => setAnnouncement(undefined)}
              >
                Не отправлять
              </button>
            </div>
          </div>
        </div>
      )}
      <div className="admin-list">
        {paginatedEvents.map((event) => (
          <article
            className="admin-row admin-row--stacked admin-event-row"
            key={event.id}
          >
            <div>
              {event.cover_image_url && (
                <img
                  className="admin-event-cover"
                  src={event.cover_image_url}
                  alt=""
                  loading="lazy"
                  decoding="async"
                />
              )}
              <StatusPill tone={statusTone(event.status)}>
                {statusLabels[event.status] || event.status}
              </StatusPill>
              {event.hidden_from_public && (
                <StatusPill tone="warning">Скрыто от участников</StatusPill>
              )}
              {event.next_occurrence?.status === "moved" && (
                <StatusPill tone="warning">Перенесено</StatusPill>
              )}
              {event.attribution.activity_origin === "external" && (
                <StatusPill tone="warning">Внешняя возможность</StatusPill>
              )}
              <strong>{event.title}</strong>
              <small>
                <Icon name="clock" size={14} />
                {formatDateTime(event.next_occurrence?.starts_at)}
              </small>
              {event.next_occurrence?.place_name && (
                <small>
                  <Icon name="location" size={14} />
                  {event.next_occurrence.place_name}
                </small>
              )}
              {event.capacity !== null && (
                <small>
                  {event.remaining_capacity === 0
                    ? event.waitlist_enabled
                      ? "Мест нет · лист ожидания открыт"
                      : "Мест нет · без листа ожидания"
                    : `Осталось: ${event.remaining_capacity} из ${event.capacity} ${event.capacity_unit === "teams" ? "команд" : "мест"}`}
                </small>
              )}
            </div>
            <div className="row-actions">
              <button
                className="primary event-open-button"
                type="button"
                onClick={() => openEvent(event)}
              >
                <Icon name="chevron" size={16} />
                Открыть мероприятие
              </button>
              {archiveMode && canWrite && (
                <button
                  className="button-accent-subtle"
                  disabled={busy}
                  type="button"
                  onClick={() => void restoreFromArchive(event)}
                >
                  <Icon name="arrow" size={16} />
                  Вернуть из архива
                </button>
              )}
              <details className="event-quick-actions">
                <summary>Быстрые действия</summary>
                <div className="row-actions">
              {!archiveMode &&
                canWrite &&
                event.participation_policy !== "open" && (
                  <button
                    className={
                      event.registration_open
                        ? "button-danger-subtle"
                        : "button-accent-subtle"
                    }
                    disabled={registrationBusyEventId === event.id}
                    type="button"
                    onClick={() => void toggleEventRegistration(event)}
                  >
                    <Icon
                      name={event.registration_open ? "close" : "check"}
                      size={16}
                    />
                    {registrationBusyEventId === event.id
                      ? "Сохраняем…"
                      : event.registration_open
                        ? "Закрыть регистрацию"
                        : "Открыть регистрацию"}
                  </button>
                )}
              {!archiveMode && (
                <button
                  disabled={copyingLinkEventId === event.id}
                  type="button"
                  onClick={() => void copyRegistrationLink(event)}
                >
                  <Icon
                    name={
                      copiedLinkEventId === event.id ? "check" : "external"
                    }
                    size={16}
                  />
                  {copiedLinkEventId === event.id
                    ? "Скопировано"
                    : "Скопировать ссылку"}
                </button>
              )}
              {!archiveMode && canWrite && event.hidden_from_public && (
                <button
                  className="button-accent-subtle"
                  disabled={busy}
                  type="button"
                  onClick={() => void showToParticipants(event)}
                >
                  <Icon name="check" size={16} />
                  Показать участникам
                </button>
              )}
              {!archiveMode && canWrite && (
                <button
                  className="button-accent-subtle"
                  type="button"
                  onClick={() => openEvent(event)}
                >
                  <Icon name="admin" size={16} />
                  Администрирование
                </button>
              )}
              {(canAttendance || canApplications) && (
                <button type="button" onClick={() => setPlansEvent(event)}>
                  <Icon name="bell" size={16} />
                  Добавили в планы
                </button>
              )}
              {!archiveMode && canWrite && event.status === "draft" && (
                <button
                  disabled={busy}
                  type="button"
                  onClick={() => void publish(event)}
                >
                  <Icon name="check" size={16} />
                  Опубликовать
                </button>
              )}
              {!archiveMode && canWrite &&
                event.next_occurrence &&
                event.next_occurrence.status !== "cancelled" && (
                  <>
                    <button type="button" onClick={() => prepareMove(event)}>
                      <Icon name="clock" size={16} />
                      Перенести
                    </button>
                    <button
                      className="button-danger-subtle"
                      type="button"
                      onClick={() => setAction({ event, type: "cancel" })}
                    >
                      <Icon name="close" size={16} />
                      Отменить
                    </button>
                  </>
                )}
              {!archiveMode && canWrite && (
                <button
                  className="button-danger-subtle"
                  type="button"
                  onClick={() => setAction({ event, type: "archive" })}
                >
                  <Icon name="archive" size={16} />
                  В архив
                </button>
              )}
              {!archiveMode && canWrite && (
                <button
                  className="button-danger-subtle"
                  type="button"
                  onClick={() => setAction({ event, type: "delete" })}
                >
                  <Icon name="trash" size={16} />
                  Удалить
                </button>
              )}
              {!archiveMode &&
                canApplications &&
                event.participation_policy !== "open" && (
                  <button
                    className="button-accent-subtle"
                    type="button"
                    onClick={() => chooseApplications(event)}
                  >
                    <Icon name="users" size={16} />
                    Заявки участников
                  </button>
                )}
              {!archiveMode && canAttendance && event.next_occurrence && (
                <button
                  className="button-accent-subtle"
                  type="button"
                  onClick={() => chooseOccurrence(event)}
                >
                  <Icon name="qr" size={16} />
                  Чекин и посещения
                </button>
              )}
                </div>
              </details>
            </div>
            {registrationLink?.eventId === event.id && (
              <div className="display-link-panel">
                <label className="display-link-field">
                  Ссылка на регистрацию
                  <input
                    readOnly
                    value={registrationLink.url}
                    onClick={(clickEvent) => clickEvent.currentTarget.select()}
                    onFocus={(focusEvent) => focusEvent.currentTarget.select()}
                  />
                </label>
                <button
                  className="button-accent-subtle"
                  type="button"
                  onClick={() => void copyPreparedRegistrationLink()}
                >
                  <Icon name="external" size={16} />
                  {copiedLinkEventId === event.id ? "Скопировано" : "Копировать ссылку"}
                </button>
                {typeof navigator.share === "function" && (
                  <button
                    className="secondary"
                    type="button"
                    onClick={sharePreparedRegistrationLink}
                  >
                    <Icon name="send" size={16} />
                    Поделиться ссылкой
                  </button>
                )}
                <small>
                  <Icon name="lock" size={14} />
                  Если Telegram не разрешит копирование, зажмите ссылку в поле
                </small>
              </div>
            )}
            {eventMessage?.eventId === event.id && (
              <p
                className={`form-message${eventMessage.error ? " error-text" : ""}`}
                role={eventMessage.error ? "alert" : "status"}
              >
                {eventMessage.text}
              </p>
            )}
          </article>
        ))}
      </div>
      {sortedEvents.length > pageSize && (
        <nav className="admin-pagination" aria-label="Страницы мероприятий">
          <button
            className="secondary"
            disabled={safePage === 1}
            type="button"
            onClick={() => setCurrentPage((page) => Math.max(1, page - 1))}
          >
            Назад
          </button>
          <span>
            Страница {safePage} из {pageCount}
          </span>
          <button
            className="secondary"
            disabled={safePage === pageCount}
            type="button"
            onClick={() =>
              setCurrentPage((page) => Math.min(pageCount, page + 1))
            }
          >
            Далее
          </button>
        </nav>
      )}
      {!managedEvents.length && (
        <EmptyState
          icon={archiveMode ? "archive" : "calendar"}
          title={archiveMode ? "Архив пуст" : "Событий пока нет"}
          text={
            archiveMode
              ? "Архивированные мероприятия появятся здесь"
              : canWrite
                ? "Создайте первое мероприятие в форме выше."
                : "В вашей области управления пока нет событий."
          }
        />
      )}
      {managedEvents.length > 0 && !sortedEvents.length && (
        <EmptyState
          icon="search"
          title="По фильтрам ничего не найдено"
          text="Измените параметры поиска или сбросьте фильтры"
        />
      )}
    </>
  );
}
