import { lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { QueryClientProvider } from "@tanstack/react-query";
import { adminApi as api, ApiError } from "./admin/api";
import { appQueryClient } from "./queryClient";
import type { Campaign, EventSummary, Series, User } from "./types";
import { ChunkErrorBoundary } from "./ChunkErrorBoundary";
import { acquireTelegramBackButton, telegram } from "./telegram";
import { Icon, LoadingState, type IconName } from "./ui";
import { userCan } from "./admin/shared";
import "./admin/admin.css";

const ConsultantView = lazy(() =>
  import("./ConsultantView").then((module) => ({ default: module.ConsultantView })),
);
const BroadcastManager = lazy(() =>
  import("./admin/BroadcastManager").then((module) => ({ default: module.BroadcastManager })),
);
const CoworkingManager = lazy(() =>
  import("./admin/CoworkingManager").then((module) => ({ default: module.CoworkingManager })),
);
const PrivacyManager = lazy(() =>
  import("./admin/PrivacyManager").then((module) => ({ default: module.PrivacyManager })),
);
const OrganizerPanel = lazy(() =>
  import("./admin/OrganizerPanel").then((module) => ({ default: module.OrganizerPanel })),
);
const ApplicationsManager = lazy(() =>
  import("./admin/ApplicationsManager").then((module) => ({ default: module.ApplicationsManager })),
);
const EventsManager = lazy(() =>
  import("./admin/EventsManager").then((module) => ({ default: module.EventsManager })),
);
const EventWorkspace = lazy(() =>
  import("./admin/EventWorkspace").then((module) => ({ default: module.EventWorkspace })),
);
const AnalyticsPanel = lazy(() =>
  import("./admin/AnalyticsPanel").then((module) => ({ default: module.AnalyticsPanel })),
);
const MentoringManager = lazy(() =>
  import("./admin/MentoringManager").then((module) => ({ default: module.MentoringManager })),
);
const AchievementsManager = lazy(() =>
  import("./admin/AchievementsManager").then((module) => ({ default: module.AchievementsManager })),
);
const CourseWorkspace = lazy(() =>
  import("./admin/CoursesDomain").then((module) => ({ default: module.CourseWorkspace })),
);
const ClubTeamsManager = lazy(() =>
  import("./admin/ContentDomain").then((module) => ({ default: module.ClubTeamsManager })),
);
const ContentManager = lazy(() =>
  import("./admin/ContentDomain").then((module) => ({ default: module.ContentManager })),
);
const AttributionManager = lazy(() =>
  import("./admin/AttributionManager").then((module) => ({ default: module.AttributionManager })),
);
const RolesManager = lazy(() =>
  import("./admin/RolesManager").then((module) => ({ default: module.RolesManager })),
);
const OnboardingManager = lazy(() =>
  import("./admin/OnboardingManager").then((module) => ({ default: module.OnboardingManager })),
);

type AdminSection =
  | "events"
  | "eventArchive"
  | "courses"
  | "checkin"
  | "applications"
  | "onboarding"
  | "analytics"
  | "attribution"
  | "clubs"
  | "content"
  | "achievements"
  | "mentoring"
  | "coworking"
  | "broadcasts"
  | "privacy"
  | "roles";

type CheckinReturnSection = "events" | "courses";

const ADMIN_CHECKIN_HISTORY_KEY = "itamAdminCheckin";

const adminSectionMeta: Record<
  AdminSection,
  { label: string; caption: string; icon: IconName }
> = {
  events: {
    label: "События",
    caption: "Афиша, кампании и расписание",
    icon: "calendar",
  },
  eventArchive: {
    label: "Архив мероприятий",
    caption: "Завершённые и убранные события",
    icon: "archive",
  },
  courses: {
    label: "Курсы",
    caption: "Программа, занятия и сообщения",
    icon: "book",
  },
  checkin: {
    label: "Чекин",
    caption: "QR‑код и отметка участников",
    icon: "qr",
  },
  applications: {
    label: "Заявки",
    caption: "Участники, команды и лист ожидания",
    icon: "users",
  },
  onboarding: {
    label: "Первый день",
    caption: "Маршрут и выдача стикеров",
    icon: "sparkles",
  },
  analytics: {
    label: "Аналитика",
    caption: "Воронка и посещаемость",
    icon: "chart",
  },
  attribution: {
    label: "Атрибуция",
    caption: "Клубы, партнёры и типы",
    icon: "compass",
  },
  clubs: {
    label: "Команды клубов",
    caption: "Люди и должности на страницах",
    icon: "users",
  },
  content: { label: "Контент", caption: "Материалы и менторы", icon: "book" },
  achievements: {
    label: "Ачивки",
    caption: "Уровни и выдача участникам",
    icon: "trophy",
  },
  mentoring: {
    label: "Заявки менторства",
    caption: "Запросы участников и статусы",
    icon: "users",
  },
  coworking: {
    label: "Коворкинг",
    caption: "Статус и ответственный",
    icon: "home",
  },
  broadcasts: {
    label: "Рассылки",
    caption: "Сообщения и напоминания",
    icon: "send",
  },
  privacy: { label: "Данные", caption: "Запросы пользователей", icon: "lock" },
  roles: {
    label: "Команда",
    caption: "Роли и зоны ответственности",
    icon: "admin",
  },
};

export function AdminView({ user }: { user: User }) {
  return (
    <QueryClientProvider client={appQueryClient}>
      {user.roles.some(({ role }) => role === "external_consultant")
        ? (
          <ChunkErrorBoundary section="consultant" title="Не удалось загрузить кабинет">
            <Suspense fallback={<LoadingState label="Загружаем кабинет…" />}>
              <ConsultantView />
            </Suspense>
          </ChunkErrorBoundary>
        )
        : <CommunityAdminView user={user} />}
    </QueryClientProvider>
  );
}

function CommunityAdminView({ user }: { user: User }) {
  const [section, setSection] = useState<AdminSection>("events");
  const [mobileNavOpen, setMobileNavOpen] = useState(false);
  const adminNavRef = useRef<HTMLElement>(null);
  const [events, setEvents] = useState<EventSummary[]>([]);
  const [campaigns, setCampaigns] = useState<Campaign[]>([]);
  const [series, setSeries] = useState<Series[]>([]);
  const [selectedEvent, setSelectedEvent] = useState<EventSummary>();
  const [workspaceEvent, setWorkspaceEvent] = useState<EventSummary>();
  const [selectedApplicationsEventId, setSelectedApplicationsEventId] =
    useState<number>();
  const [checkinReturnSection, setCheckinReturnSection] =
    useState<CheckinReturnSection>("events");
  const [error, setError] = useState<string>();
  const activeEvents = useMemo(
    () => events.filter((event) => event.status !== "archived"),
    [events],
  );
  const load = () => {
    setError(undefined);
    const needsEvents =
      userCan(user, "eventsRead") ||
      userCan(user, "applications") ||
      userCan(user, "attendance") ||
      userCan(user, "content") ||
      userCan(user, "roles");
    const needsCampaigns =
      userCan(user, "eventsRead") ||
      userCan(user, "analytics") ||
      userCan(user, "content") ||
      userCan(user, "roles");
    const needsSeries =
      userCan(user, "eventsRead") ||
      userCan(user, "courses") ||
      userCan(user, "content") ||
      userCan(user, "roles");
    void Promise.allSettled([
      needsEvents ? api.adminEvents() : Promise.resolve([]),
      needsCampaigns ? api.campaigns(true) : Promise.resolve([]),
      needsSeries ? api.series(true) : Promise.resolve([]),
    ]).then(([eventResult, campaignResult, seriesResult]) => {
      if (eventResult.status === "fulfilled") setEvents(eventResult.value);
      if (campaignResult.status === "fulfilled")
        setCampaigns(campaignResult.value);
      if (seriesResult.status === "fulfilled") setSeries(seriesResult.value);
      if (userCan(user, "eventsRead") && eventResult.status === "rejected") {
        const reason = eventResult.reason;
        const statusCode = reason instanceof ApiError ? reason.status : undefined;
        void api.track("admin_error", "admin_section", "events", {
          properties: {
            section: "events",
            reason_code: statusCode ? `http_${statusCode}` : "load_failed",
            ...(statusCode ? { status_code: statusCode } : {}),
          },
        }).catch(() => undefined);
        setError(
          reason instanceof Error
            ? reason.message
            : "Не удалось загрузить мероприятия",
        );
      }
    });
  };
  useEffect(load, []);
  const leaveCheckin = useCallback(() => {
    setSelectedEvent(undefined);
    setSection(checkinReturnSection);
    window.scrollTo({ top: 0, behavior: "auto" });
  }, [checkinReturnSection]);
  const chooseOccurrence = (
    event: EventSummary,
    returnSection: CheckinReturnSection,
  ) => {
    const currentState = window.history.state;
    const state =
      currentState && typeof currentState === "object"
        ? (currentState as Record<string, unknown>)
        : {};
    setCheckinReturnSection(returnSection);
    setSelectedEvent(event);
    window.history.pushState(
      { ...state, [ADMIN_CHECKIN_HISTORY_KEY]: true },
      "",
    );
    setSection("checkin");
    window.scrollTo({ top: 0, behavior: "auto" });
  };
  const chooseApplications = (event: EventSummary) => {
    setSelectedApplicationsEventId(event.id);
    setSection("applications");
    setMobileNavOpen(false);
    window.scrollTo({ top: 0, behavior: "auto" });
  };
  const exitCheckin = useCallback(() => {
    const currentState = window.history.state;
    if (
      currentState &&
      typeof currentState === "object" &&
      (currentState as Record<string, unknown>)[ADMIN_CHECKIN_HISTORY_KEY] ===
        true
    ) {
      window.history.back();
      return;
    }
    leaveCheckin();
  }, [leaveCheckin]);
  useEffect(() => {
    if (!selectedEvent) return;
    const handlePopState = () => leaveCheckin();
    window.addEventListener("popstate", handlePopState);
    return () => window.removeEventListener("popstate", handlePopState);
  }, [leaveCheckin, selectedEvent]);
  useEffect(() => {
    if (!workspaceEvent) return;
    return acquireTelegramBackButton(() => setWorkspaceEvent(undefined));
  }, [workspaceEvent]);
  const navigation = useMemo(
    () =>
      [
        userCan(user, "eventsRead") && "events",
        userCan(user, "eventsRead") && "eventArchive",
        userCan(user, "courses") && "courses",
        userCan(user, "attendance") && "checkin",
        userCan(user, "applications") && "applications",
        userCan(user, "onboarding") && "onboarding",
        userCan(user, "analytics") && "analytics",
        userCan(user, "content") && "attribution",
        userCan(user, "content") && "clubs",
        (userCan(user, "content") || userCan(user, "mentoring")) && "content",
        userCan(user, "achievements") && "achievements",
        userCan(user, "mentoring") && "mentoring",
        userCan(user, "coworking") && "coworking",
        userCan(user, "broadcasts") && "broadcasts",
        userCan(user, "privacy") && "privacy",
        userCan(user, "roles") && "roles",
      ].filter(Boolean) as AdminSection[],
    [user],
  );
  useEffect(() => {
    if (!navigation.includes(section) && navigation[0])
      setSection(navigation[0]);
  }, [navigation, section]);
  useEffect(() => {
    if (!mobileNavOpen) return;
    const closeOnOutsidePress = (event: PointerEvent) => {
      if (!adminNavRef.current?.contains(event.target as Node))
        setMobileNavOpen(false);
    };
    const closeOnEscape = (event: KeyboardEvent) => {
      if (event.key === "Escape") setMobileNavOpen(false);
    };
    document.addEventListener("pointerdown", closeOnOutsidePress);
    document.addEventListener("keydown", closeOnEscape);
    return () => {
      document.removeEventListener("pointerdown", closeOnOutsidePress);
      document.removeEventListener("keydown", closeOnEscape);
    };
  }, [mobileNavOpen]);
  const isPlatformOwner = user.roles.some(
    ({ role, scope_type, scope_id }) =>
      role === "owner" && scope_type === "platform" && scope_id === null,
  );
  const primaryRole =
    user.roles[0]?.role ||
    (user.legacy_rights.length ? "legacy admin" : "администратор");
  const activeSection = adminSectionMeta[section];
  const chooseSection = (id: AdminSection) => {
    if (selectedEvent && id !== "checkin") {
      const currentState = window.history.state;
      if (currentState && typeof currentState === "object") {
        const state = { ...(currentState as Record<string, unknown>) };
        delete state[ADMIN_CHECKIN_HISTORY_KEY];
        window.history.replaceState(state, "");
      }
      setSelectedEvent(undefined);
    }
    setSection(id);
    setWorkspaceEvent(undefined);
    setMobileNavOpen(false);
    window.scrollTo({ top: 0, behavior: "smooth" });
  };
  return (
    <section className="page admin-page">
      <div className="admin-hero">
        <div>
          <span className="eyebrow">Управление ITAM</span>
          <h1>Рабочее пространство</h1>
          <p>События, участники и коммуникации в одном месте</p>
        </div>
        <div className="admin-identity">
          <span className="user-avatar" aria-hidden="true">
            {(user.profile.fio || user.first_name).slice(0, 1).toUpperCase()}
            {user.photo_url && (
              <img
                src={user.photo_url}
                alt=""
                loading="eager"
                decoding="async"
                referrerPolicy="no-referrer"
                onError={(event) => {
                  event.currentTarget.style.display = "none";
                }}
              />
            )}
          </span>
          <span>
            <strong>{user.profile.fio || user.first_name}</strong>
            <small>{primaryRole}</small>
          </span>
        </div>
      </div>
      {error && (
        <p className="form-message error-text" role="alert">
          {error}
        </p>
      )}
      <div className="admin-shell">
        <nav
          className={mobileNavOpen ? "admin-nav admin-nav--open" : "admin-nav"}
          aria-label="Разделы управления"
          ref={adminNavRef}
        >
          <button
            className="admin-nav__trigger"
            type="button"
            aria-expanded={mobileNavOpen}
            aria-controls="admin-section-list"
            onClick={() => setMobileNavOpen((current) => !current)}
          >
            <span className="admin-nav__trigger-icon">
              <Icon name={activeSection.icon} />
            </span>
            <span>
              <strong>{activeSection.label}</strong>
              <small>{activeSection.caption}</small>
            </span>
            <Icon
              className="admin-nav__trigger-chevron"
              name="chevron"
              size={18}
            />
          </button>
          <div className="admin-nav__items" id="admin-section-list">
            {navigation.map((id) => {
              const isActive = section === id;
              return (
                <button
                  aria-current={isActive ? "page" : undefined}
                  className={
                    isActive
                      ? "admin-nav__item admin-nav__item--active"
                      : "admin-nav__item"
                  }
                  onClick={() => chooseSection(id)}
                  type="button"
                  key={id}
                >
                  <span className="admin-nav__icon">
                    <Icon name={adminSectionMeta[id].icon} />
                  </span>
                  <span>
                    <strong>{adminSectionMeta[id].label}</strong>
                    <small>{adminSectionMeta[id].caption}</small>
                  </span>
                  <Icon
                    className="admin-nav__chevron"
                    name={isActive ? "check" : "chevron"}
                    size={16}
                  />
                </button>
              );
            })}
            {isPlatformOwner && (
              <a
                className="admin-nav__item"
                href="https://itatmisis.ru/community/app/credit.html"
                target="_blank"
                rel="noopener noreferrer"
                onClick={(event) => {
                  setMobileNavOpen(false);
                  const webApp = telegram();
                  if (webApp?.initData) {
                    event.preventDefault();
                    webApp.openLink(event.currentTarget.href);
                  }
                }}
              >
                <span className="admin-nav__icon" aria-hidden="true">
                  <Icon name="trophy" />
                </span>
                <span>
                  <strong style={{ whiteSpace: "normal" }}>Кабинет комиссии</strong>
                  <small>Перезачёт предметов</small>
                </span>
                <Icon
                  className="admin-nav__chevron"
                  name="external"
                  size={16}
                />
              </a>
            )}
          </div>
        </nav>
        <div className="admin-content">
          <ChunkErrorBoundary
            key={workspaceEvent ? `${section}:${workspaceEvent.id}` : section}
            section={section}
          >
          <Suspense fallback={<LoadingState label="Загружаем раздел…" />}>
          {section === "events" && workspaceEvent && (
            <EventWorkspace
              key={workspaceEvent.id}
              event={workspaceEvent}
              campaigns={campaigns}
              series={series}
              canWrite={userCan(user, "eventsWrite")}
              canAttendance={userCan(user, "attendance")}
              canApplications={userCan(user, "applications", workspaceEvent)}
              canBroadcast={userCan(user, "broadcasts") || userCan(user, "courseCommunicate")}
              canAchievements={userCan(user, "achievements")}
              onBack={() => setWorkspaceEvent(undefined)}
              onReload={load}
            />
          )}
          {section === "events" && !workspaceEvent && (
            <EventsManager
              events={activeEvents}
              campaigns={campaigns}
              series={series}
              reload={load}
              openEvent={setWorkspaceEvent}
              chooseOccurrence={(event) => chooseOccurrence(event, "events")}
              chooseApplications={chooseApplications}
              canWrite={userCan(user, "eventsWrite")}
              canAttendance={userCan(user, "attendance")}
              canApplications={userCan(user, "applications")}
              canBroadcast={
                userCan(user, "broadcasts") ||
                userCan(user, "courseCommunicate")
              }
              onOpenBroadcasts={
                userCan(user, "broadcasts")
                  ? () => chooseSection("broadcasts")
                  : undefined
              }
            />
          )}
          {section === "eventArchive" && workspaceEvent && (
            <EventWorkspace
              key={workspaceEvent.id}
              event={workspaceEvent}
              campaigns={campaigns}
              series={series}
              canWrite={userCan(user, "eventsWrite")}
              canAttendance={userCan(user, "attendance")}
              canApplications={userCan(user, "applications", workspaceEvent)}
              canBroadcast={false}
              canAchievements={userCan(user, "achievements")}
              onBack={() => setWorkspaceEvent(undefined)}
              onReload={load}
            />
          )}
          {section === "eventArchive" && !workspaceEvent && (
            <EventsManager
              events={events}
              campaigns={campaigns}
              series={series}
              reload={load}
              openEvent={setWorkspaceEvent}
              chooseOccurrence={(event) =>
                chooseOccurrence(event, "events")
              }
              chooseApplications={chooseApplications}
              canWrite={userCan(user, "eventsWrite")}
              canAttendance={false}
              canApplications={false}
              canBroadcast={false}
              view="archive"
            />
          )}
          {section === "courses" && (
            <CourseWorkspace
              courses={series}
              events={activeEvents}
              canCreate={userCan(user, "courseCreate")}
              canCommunicate={userCan(user, "courseCommunicate")}
              canAttendance={userCan(user, "attendance")}
              reload={load}
              chooseOccurrence={(event) => chooseOccurrence(event, "courses")}
            />
          )}
          {section === "checkin" && (
            <OrganizerPanel
              event={selectedEvent}
              backLabel={
                checkinReturnSection === "courses" ? "К курсам" : "К событиям"
              }
              onBack={exitCheckin}
            />
          )}
          {section === "applications" && (
            <ApplicationsManager
              events={activeEvents}
              initialEventId={selectedApplicationsEventId}
            />
          )}
          {section === "onboarding" && (
            <OnboardingManager onEventsChanged={load} />
          )}
          {section === "analytics" && <AnalyticsPanel campaigns={campaigns} />}
          {section === "attribution" && <AttributionManager />}
          {section === "clubs" && <ClubTeamsManager />}
          {section === "content" && (
            <ContentManager
              campaigns={campaigns}
              series={series}
              canCreateEvents={userCan(user, "eventsWrite")}
              canManageMaterials={userCan(user, "content")}
              canManageMentors={
                userCan(user, "content") || userCan(user, "mentoring")
              }
              onEventCreated={load}
            />
          )}
          {section === "achievements" && <AchievementsManager />}
          {section === "mentoring" && (
            <MentoringManager
              canEdit={false}
              canReview={userCan(user, "mentoring")}
              mode="requests"
            />
          )}
          {section === "coworking" && <CoworkingManager />}
          {section === "broadcasts" && <BroadcastManager />}
          {section === "privacy" && <PrivacyManager />}
          {section === "roles" && (
            <RolesManager
              events={activeEvents}
              campaigns={campaigns}
              series={series}
            />
          )}
          </Suspense>
          </ChunkErrorBoundary>
        </div>
      </div>
    </section>
  );
}
