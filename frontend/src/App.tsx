import { Activity, lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api as creditApi } from "./credit/api";
import { attendanceHistoryState, attendanceLocationFromState, type AttendanceLocation } from "./personalAttendance";
import "./personalAttendance.css";

import { api, ApiError, authenticate, resumeCmsSession } from "./api";
import { completeBoot, markBoot, retryBoot, stageBoot } from "./boot";
import { checkInErrorMessage, createCheckInGuard } from "./checkIn";
import { ChunkErrorBoundary } from "./ChunkErrorBoundary";
import { isCurrentEvent } from "./eventSchedule";
import { collectPerformanceProperties, runWhenIdle, startWebVitalsReporting } from "./performance";
import { EventDialog } from "./student/EventDetailModal";
import { ExploreTab } from "./student/ExploreTab";
import { ConsentGate, TelegramSessionExpired, VisibilityGate } from "./student/Gates";
import { KnowledgeTab } from "./student/KnowledgeTab";
import { ProfileTab } from "./student/ProfileTab";
import {
  bootFailureOutcome,
  INITIAL_REQUEST_TIMEOUT_MS,
  knowledgeHistoryDepth,
  MainTabbar,
  tabFromHistoryState,
  tabHistoryState,
  tabMeta,
  within,
  type CreditSummary,
  type Tab,
} from "./student/shared";
import { TodayTab } from "./student/TodayTab";
import {
  acquireTelegramBackButton,
  hapticImpact,
  hapticNotification,
  hapticSelection,
  launchApplicationEventId,
  launchArticleId,
  launchAttribution,
  launchCheckInToken,
  launchEventId,
  launchFeedbackEventId,
  parseScannedToken,
  telegram,
  telegramSupports,
} from "./telegram";
import type { Application, EventDetails, EventSummary, Series, User } from "./types";
import { BrandLogo, Icon, LoadingState } from "./ui";

const StudentCredit = lazy(() => import("./credit/Student"));
const AdminView = lazy(() => import("./AdminView").then((module) => ({ default: module.AdminView })));
const AttendanceDisplayPage = lazy(() =>
  import("./AttendanceDisplayPage").then((module) => ({ default: module.AttendanceDisplayPage })),
);

const CMS_PORTAL_MODE = new URLSearchParams(window.location.search).get("cms") === "1";
const ATTENDANCE_DISPLAY_TOKEN = new URLSearchParams(window.location.search).get("attendance_display") || "";

function CmsAdminReady({ user }: { user: User }) {
  useEffect(() => completeBoot(true), []);
  return <AdminView user={user} />;
}

function MiniApp() {
  const checkInGuard = useRef(createCheckInGuard());
  const appShellRef = useRef<HTMLDivElement>(null);
  const [checkInNotice, setCheckInNotice] = useState<string>();
  const [creditOpen, setCreditOpen] = useState<false | "list" | "new" | "trial">(() =>
    new URLSearchParams(location.search).get("credit") === "trial"
      ? "trial"
      : new URLSearchParams(location.search).has("credit")
        ? "list"
        : false,
  );
  const [creditSummary, setCreditSummary] = useState<CreditSummary>();
  const creditSummaryRequestRef = useRef(0);
  const [user, setUser] = useState<User>();
  const [events, setEvents] = useState<EventSummary[]>([]);
  const eventsRef = useRef(events);
  eventsRef.current = events;
  const [eventClock, setEventClock] = useState(Date.now);
  const [courseSeries, setCourseSeries] = useState<Series[] | null>(null);
  const [courseSeriesError, setCourseSeriesError] = useState(false);
  const [courseSeriesRetryKey, setCourseSeriesRetryKey] = useState(0);
  const [selectedEvent, setSelectedEvent] = useState<EventDetails>();
  const [eventFeedbackOpen, setEventFeedbackOpen] = useState(false);
  const [tab, setTab] = useState<Tab>(CMS_PORTAL_MODE ? "admin" : "today");
  const [visitedTabs, setVisitedTabs] = useState<Set<Tab>>(() => new Set([CMS_PORTAL_MODE ? "admin" : "today"]));
  const [deepArticleId, setDeepArticleId] = useState<number>();
  const [knowledgeResetKey, setKnowledgeResetKey] = useState(0);
  const [knowledgeDetailOpen, setKnowledgeDetailOpen] = useState(false);
  const [attendanceLocation, setAttendanceLocation] = useState<AttendanceLocation>();
  const [error, setError] = useState<string>();
  const [loading, setLoading] = useState(true);
  const [consentRequired, setConsentRequired] = useState(false);
  const [reauthRequired, setReauthRequired] = useState(false);
  const [applicationsByEvent, setApplicationsByEvent] = useState<Record<number, Application>>({});
  const capacityRefreshes = useRef(new Map<number, AbortController>());
  const tg = useMemo(() => telegram(), []);
  const initDataRef = useRef("");
  const launchHandledRef = useRef(false);
  const consentAccepted = Boolean(user?.personal_data_consent.accepted);

  useEffect(() => {
    if (loading) return;
    // Successful CMS auth is not a completed boot until the lazy AdminView
    // chunk has loaded and committed. Auth errors remain terminal UI states.
    if (CMS_PORTAL_MODE && user) return;
    completeBoot(Boolean(!CMS_PORTAL_MODE && (user || consentRequired)));
  }, [consentRequired, loading, user]);

  useEffect(() => {
    if (CMS_PORTAL_MODE || !consentAccepted) return;
    let active = true;
    let refreshing = false;
    const refreshExpired = () => {
      const now = Date.now();
      setEventClock(now);
      if (document.visibilityState !== "visible" || refreshing || !eventsRef.current.some((event) => !isCurrentEvent(event, now))) return;
      refreshing = true;
      void api.events().then((items) => { if (active) setEvents(items); })
        .catch(() => { /* Retry on the next tick; expired cards are already hidden. */ })
        .finally(() => { refreshing = false; });
    };
    const timer = window.setInterval(refreshExpired, 30_000);
    document.addEventListener("visibilitychange", refreshExpired);
    return () => { active = false; window.clearInterval(timer); document.removeEventListener("visibilitychange", refreshExpired); };
  }, [consentAccepted]);

  const markTabVisited = useCallback((nextTab: Tab) => {
    setVisitedTabs((current) => {
      if (current.has(nextTab)) return current;
      const next = new Set(current);
      next.add(nextTab);
      return next;
    });
  }, []);

  const refreshCreditSummary = useCallback(async () => {
    if (CMS_PORTAL_MODE || !user?.personal_data_consent.accepted || !user.profile.public_profile_decided) return;
    const requestId = ++creditSummaryRequestRef.current;
    try {
      const value = await creditApi<CreditSummary>("/selection-summary");
      if (creditSummaryRequestRef.current === requestId) setCreditSummary(value);
    } catch {
      // Credit summary is an optional shortcut banner.
    }
  }, [user?.personal_data_consent.accepted, user?.profile.public_profile_decided]);

  useEffect(() => {
    const initialTab: Tab = CMS_PORTAL_MODE ? "admin" : "today";
    window.history.replaceState(tabHistoryState(initialTab), "");
    const handlePopState = (event: PopStateEvent) => {
      const nextTab =
        tabFromHistoryState(event.state) ||
        (knowledgeHistoryDepth(event.state) > 0 ? "knowledge" : "today");
      setAttendanceLocation(attendanceLocationFromState(event.state));
      markTabVisited(nextTab);
      setTab(nextTab);
      window.scrollTo({ top: 0, behavior: "auto" });
    };
    window.addEventListener("popstate", handlePopState);
    return () => window.removeEventListener("popstate", handlePopState);
  }, [markTabVisited]);

  const runCheckIn = useCallback(async (checkInToken: string, channel: "qr" | "link" = "qr") => {
    if (!checkInGuard.current.begin(checkInToken)) return;
    setError(undefined);
    setCheckInNotice(undefined);
    let succeeded = false;
    let message: string;
    try {
      const result = await api.checkIn(checkInToken);
      succeeded = true;
      void api.track("checkin_attempted", "occurrence", result.occurrence_id, {
        occurrence_id: result.occurrence_id,
        properties: {
          result: "success",
          channel,
          attendance_id: result.attendance_id,
          awarded_points: result.awarded_points,
          already_checked_in: result.already_checked_in
        }
      }).catch(() => {});
      message = result.already_checked_in ? "Эта отметка уже сохранена" : `Чекин готов${result.awarded_points ? ` · +${result.awarded_points} балл(ов)` : ""}`;
      setCheckInNotice(message);
    } catch (reason) {
      const apiError = reason instanceof ApiError ? reason : undefined;
      const reasonCode = apiError?.code || (apiError ? `http_${apiError.status}` : "request_failed");
      void api.track("checkin_attempted", apiError?.occurrenceId ? "occurrence" : "attendance", apiError?.occurrenceId, {
        occurrence_id: apiError?.occurrenceId,
        properties: { result: "failure", channel, reason_code: reasonCode }
      }).catch(() => {});
      message = checkInErrorMessage(apiError?.code, apiError?.status);
      setError(message);
    } finally {
      checkInGuard.current.finish(checkInToken, succeeded);
    }
    // Telegram UI failures must never turn a saved attendance into a failed check-in.
    try { hapticNotification(succeeded ? "success" : "error"); } catch { /* Inline feedback remains visible. */ }
    try { tg?.showAlert(message); } catch { /* Another Telegram popup may already be open. */ }
  }, [tg]);

  useEffect(() => {
    void refreshCreditSummary();
    return () => { creditSummaryRequestRef.current += 1; };
  }, [refreshCreditSummary]);

  useEffect(() => {
    if (CMS_PORTAL_MODE || tab !== "today" || !user?.personal_data_consent.accepted || !user.profile.public_profile_decided) return;
    let active = true;
    setCourseSeriesError(false);
    void within(api.series())
      .then((items) => {
        if (!active) return;
        setCourseSeries(items.filter((item) => item.series_type === "course"));
      })
      .catch(() => {
        if (active) setCourseSeriesError(true);
      });
    return () => { active = false; };
  }, [courseSeriesRetryKey, tab, user?.personal_data_consent.accepted, user?.profile.public_profile_decided]);

  useEffect(() => {
    stageBoot("auth");
    tg?.ready();
    tg?.expand();
    if (telegramSupports("6.9", tg)) {
      tg?.setHeaderColor?.("#0e0d0f");
      tg?.setBackgroundColor?.("#0e0d0f");
    } else if (telegramSupports("6.1", tg)) {
      tg?.setHeaderColor?.("bg_color");
      tg?.setBackgroundColor?.("bg_color");
    }
    if (telegramSupports("7.10", tg)) tg?.setBottomBarColor?.("#171618");
    if (CMS_PORTAL_MODE) {
      let active = true;
      const authController = new AbortController();
      markBoot("auth_started", "auth", "started");
      void within(
        resumeCmsSession(authController.signal),
        INITIAL_REQUEST_TIMEOUT_MS,
        () => authController.abort()
      )
        .then((sessionUser) => {
          if (!active) return;
          markBoot("auth_succeeded", "auth", "ok");
          stageBoot("bootstrap");
          setUser(sessionUser);
          setLoading(false);
        })
        .catch((reason: unknown) => {
          if (!active) return;
          markBoot("boot_failed", "auth", bootFailureOutcome(reason));
          setError(reason instanceof ApiError ? reason.message : "Не удалось открыть управление");
          setLoading(false);
        });
      return () => { active = false; authController.abort(); };
    }
    const initData = tg?.initData || import.meta.env.VITE_DEV_INIT_DATA;
    if (!initData) {
      markBoot("boot_failed", "auth", "missing");
      setError("Открой приложение кнопкой внутри Telegram-бота.");
      setLoading(false);
      return;
    }
    initDataRef.current = initData;
    let active = true;
    const authController = new AbortController();
    const authStartedAt = performance.now();
    markBoot("auth_started", "auth", "started");
    void within(
      authenticate(initData, false, authController.signal),
      INITIAL_REQUEST_TIMEOUT_MS,
      () => authController.abort()
    )
      .then((session) => {
        if (!active) return;
        markBoot("auth_succeeded", "auth", "ok");
        stageBoot("bootstrap");
        const authDuration = performance.now() - authStartedAt;
        setUser(session.user);
        setEvents(session.events);
        setApplicationsByEvent(Object.fromEntries(session.applications.map((item) => [item.event_id, item])));
        setLoading(false);
        if (session.bootstrap_errors.includes("events")) {
          setError("Не удалось загрузить афишу. Проверь соединение и попробуй обновить приложение.");
        }
        if (session.user.personal_data_consent.accepted) {
          requestAnimationFrame(() => {
            const properties = collectPerformanceProperties(
              tg,
              authDuration,
              performance.now()
            );
            if (properties) {
              void api.track("mini_app_performance", undefined, undefined, { properties });
            }
            startWebVitalsReporting((vitalProperties) => {
              void api.track("mini_app_web_vital", undefined, undefined, {
                properties: vitalProperties
              });
            });
          });
          runWhenIdle(() => {
            void api.track("mini_app_opened", undefined, undefined, launchAttribution());
          });
        }
      })
      .catch((reason: unknown) => {
        if (!active) return;
        if (reason instanceof ApiError && reason.status === 428) {
          markBoot("auth_succeeded", "auth", "ok");
          stageBoot("bootstrap");
          setConsentRequired(true);
          setError(undefined);
          return;
        }
        if (reason instanceof ApiError && reason.status === 401) {
          markBoot("boot_failed", "auth", "error");
          setReauthRequired(true);
          setError(undefined);
          return;
        }
        markBoot("boot_failed", "auth", bootFailureOutcome(reason));
        setError(reason instanceof ApiError ? reason.message : "Не удалось открыть приложение");
      })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; authController.abort(); };
  }, [tg]);

  useEffect(() => {
    const editableSelector = 'input, textarea, select, [contenteditable="true"]';
    let revealTimer = 0;
    let blurTimer = 0;

    const setEditingClass = (isEditing: boolean) => {
      appShellRef.current?.classList.toggle("app-shell--editing", isEditing);
    };
    const scheduleSearchReveal = () => {
      window.clearTimeout(revealTimer);
      revealTimer = window.setTimeout(() => {
        const active = document.activeElement;
        if (!(active instanceof HTMLElement)) return;
        const searchField = active.closest<HTMLElement>(".search-field");
        searchField?.scrollIntoView({ behavior: "smooth", block: "center" });
      }, 120);
    };
    const syncEditingState = () => {
      const active = document.activeElement;
      setEditingClass(active instanceof HTMLElement && active.matches(editableSelector));
    };
    const handleFocusIn = (event: FocusEvent) => {
      if (!(event.target instanceof HTMLElement) || !event.target.matches(editableSelector)) return;
      window.clearTimeout(blurTimer);
      setEditingClass(true);
      if (event.target.closest(".search-field")) scheduleSearchReveal();
    };
    const handleFocusOut = () => {
      window.clearTimeout(blurTimer);
      blurTimer = window.setTimeout(syncEditingState, 0);
    };

    document.addEventListener("focusin", handleFocusIn);
    document.addEventListener("focusout", handleFocusOut);
    window.visualViewport?.addEventListener("resize", scheduleSearchReveal);
    return () => {
      window.clearTimeout(revealTimer);
      window.clearTimeout(blurTimer);
      setEditingClass(false);
      document.removeEventListener("focusin", handleFocusIn);
      document.removeEventListener("focusout", handleFocusOut);
      window.visualViewport?.removeEventListener("resize", scheduleSearchReveal);
    };
  }, []);

  useEffect(() => {
    if (CMS_PORTAL_MODE || !user?.personal_data_consent.accepted || !user.profile.public_profile_decided || launchHandledRef.current) return;
    launchHandledRef.current = true;
    let active = true;
    const feedbackEventId = launchFeedbackEventId();
    const deepEventId = feedbackEventId || launchEventId();
    if (deepEventId) {
      void within(api.event(deepEventId)).then((event) => {
        if (active) {
          setEventFeedbackOpen(Boolean(feedbackEventId));
          setSelectedEvent(event);
        }
      }).catch(() => {
        if (active) {
          markTabVisited("events");
          setTab("events");
          setError("Не удалось открыть мероприятие по ссылке. Показываем актуальную афишу.");
        }
      });
    }
    const articleId = launchArticleId();
    if (articleId) {
      setDeepArticleId(articleId);
      markTabVisited("knowledge");
      window.history.pushState(tabHistoryState("knowledge"), "");
      setTab("knowledge");
    }
    const checkInToken = launchCheckInToken();
    if (checkInToken) void runCheckIn(checkInToken, "link");
    return () => { active = false; };
  }, [markTabVisited, runCheckIn, user?.personal_data_consent.accepted, user?.profile.public_profile_decided]);

  const openScanner = () => {
    if (!tg?.showScanQrPopup || (tg.isVersionAtLeast && !tg.isVersionAtLeast("6.4"))) { setError("Сканер QR недоступен в этом клиенте Telegram."); return; }
    try {
      hapticImpact("light");
      let handled = false;
      tg.showScanQrPopup({ text: "Наведи камеру на QR организатора" }, (value) => {
        if (handled) return true;
        const checkInToken = parseScannedToken(value);
        if (!checkInToken) return false;
        handled = true;
        try { tg.closeScanQrPopup(); } catch { /* Returning true also closes the scanner. */ }
        void runCheckIn(checkInToken, "qr");
        return true;
      });
    } catch { setError("Сканер QR недоступен в этом клиенте Telegram."); }
  };

  const openEvent = async (event: EventSummary) => {
    setEventFeedbackOpen(false);
    try {
      setSelectedEvent(await api.event(event.id));
      void api.track("event_opened", "event", event.id, {
        campaign_id: event.campaign_id,
        series_id: event.series_id,
        club_id: event.attribution.lead_club_id
      });
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Не удалось открыть событие");
    }
  };

  const closeEvent = useCallback(() => { setSelectedEvent(undefined); setEventFeedbackOpen(false); }, []);

  const updateApplication = (application: Application) => {
    setApplicationsByEvent((items) => ({ ...items, [application.event_id]: application }));
    const eventId = application.event_id;
    if (applicationsByEvent[eventId]?.status === application.status) return;
    capacityRefreshes.current.get(eventId)?.abort();
    const controller = new AbortController();
    capacityRefreshes.current.set(eventId, controller);
    void api.event(eventId, controller.signal).then(({ approved_places, remaining_capacity }) => {
      if (controller.signal.aborted) return;
      const capacity = { approved_places, remaining_capacity };
      setEvents((items) => items.map((item) => item.id === eventId ? { ...item, ...capacity } : item));
      setSelectedEvent((item) => item?.id === eventId ? { ...item, ...capacity } : item);
    }).catch(() => undefined).finally(() => {
      if (capacityRefreshes.current.get(eventId) === controller) capacityRefreshes.current.delete(eventId);
    });
  };

  const updatePlan = (occurrenceId: number, planned: boolean) => setEvents((items) => items.map((event) => event.next_occurrence?.id === occurrenceId ? { ...event, next_occurrence: { ...event.next_occurrence, planned } } : event));
  const openAttendance = (location: AttendanceLocation) => {
    window.history.pushState(attendanceHistoryState(tabHistoryState("profile"), location), "");
    setAttendanceLocation(location);
    window.scrollTo({ top: 0, behavior: "auto" });
  };
  const changeTab = (nextTab: Tab) => {
    if (nextTab === "profile") setAttendanceLocation(undefined);
    if (nextTab === "knowledge") {
      void Promise.allSettled([
        api.sections(),
        api.series(),
        api.articles(),
        api.mentors(),
        api.mentorshipRequests()
      ]);
      setDeepArticleId(undefined);
      setKnowledgeResetKey((value) => value + 1);
      const detailDepth = knowledgeHistoryDepth(window.history.state);
      if (nextTab === tab && detailDepth > 0) window.history.go(-detailDepth);
    }
    if (nextTab !== tab || (nextTab === "profile" && attendanceLocation)) window.history.pushState(tabHistoryState(nextTab), "");
    markTabVisited(nextTab);
    setTab(nextTab);
    hapticSelection();
    window.scrollTo({ top: 0, behavior: "smooth" });
  };

  const currentEvents = events.filter((event) => isCurrentEvent(event, eventClock));
  const homeEvents = currentEvents.filter((event) => event.event_type !== "club_stand");
  const myCourses = (courseSeries || []).filter((course) => course.subscribed);
  const myCourseIds = new Set(myCourses.map((course) => course.id));
  const registeredEventIds = new Set(Object.values(applicationsByEvent)
    .filter((application) => ["submitted", "approved", "waitlisted"].includes(application.status))
    .map((application) => application.event_id));
  const displayedHomeEvents = homeEvents
    .filter((event) => event.series_id !== null
      ? myCourseIds.has(event.series_id)
      : Boolean(event.next_occurrence?.planned) || registeredEventIds.has(event.id)
    )
    .sort((left, right) => new Date(left.next_occurrence!.starts_at).getTime() - new Date(right.next_occurrence!.starts_at).getTime());
  const catalogEvents = currentEvents.filter((event) => event.series_id === null || myCourseIds.has(event.series_id));
  const canAdmin = Boolean(user?.roles.some((assignment) => assignment.role !== "media_editor") || user?.legacy_rights.length);
  const tabs: Tab[] = canAdmin ? ["today", "events", "knowledge", "profile", "admin"] : ["today", "events", "knowledge", "profile"];
  const plannedCount = currentEvents.filter((event) => event.next_occurrence?.planned).length;

  useEffect(() => {
    if (!CMS_PORTAL_MODE && consentAccepted) void api.track("tab_opened", "tab", tab);
  }, [tab, consentAccepted]);

  useEffect(() => {
    const nestedViewOwnsBack = Boolean(creditOpen || selectedEvent || (tab === "knowledge" && knowledgeDetailOpen));
    const rootOwnsBack = tab !== "today" && !nestedViewOwnsBack;
    if (!rootOwnsBack) return;
    return acquireTelegramBackButton(() => {
      hapticImpact("light");
      window.history.back();
    }, tg);
  }, [creditOpen, knowledgeDetailOpen, selectedEvent, tab, tg]);

  const lastTrackedCredit = useRef<typeof creditOpen>(false);
  useEffect(() => {
    if (CMS_PORTAL_MODE || loading || reauthRequired || consentRequired ||
        !user?.personal_data_consent.accepted || !user.profile.public_profile_decided) return;
    if (lastTrackedCredit.current === creditOpen) return;
    lastTrackedCredit.current = creditOpen;
    if (creditOpen && creditOpen !== "trial") {
      void api.track("perezachet_opened", "academic_credit");
    }
  }, [creditOpen, loading, reauthRequired, consentRequired,
      user?.personal_data_consent.accepted, user?.profile.public_profile_decided]);

  if (loading) return <main className="state-screen state-screen--loading"><div className="brand-lockup"><BrandLogo /></div><LoadingState label="Собираем твой ITAM…" /></main>;
  const closeExpiredSession = () => {
    hapticImpact("light");
    if (tg) tg.close();
    else window.location.reload();
  };
  if (reauthRequired) return <TelegramSessionExpired onClose={closeExpiredSession} />;
  if (consentRequired || (user && !user.personal_data_consent.accepted)) {
    return (
      <ConsentGate
        onComplete={async () => {
          if (!user) {
            const session = await within(authenticate(initDataRef.current, true));
            setUser(session.user);
            setEvents(session.events);
            setApplicationsByEvent(Object.fromEntries(session.applications.map((item) => [item.event_id, item])));
            setConsentRequired(false);
            void api.track("consent_accepted", "privacy_consent", undefined, { properties: { result: "accepted" } }).catch(() => undefined);
            if (session.user.profile.public_profile_decided) {
              trackConsentCompleted(session.user.personal_data_consent, session.user.profile);
            }
            if (session.bootstrap_errors.includes("events")) setError("Не удалось загрузить афишу. Проверь соединение и попробуй обновить приложение.");
            return;
          }
          const consent = await within(api.acceptPersonalDataConsent());
          setUser((current) => current ? { ...current, personal_data_consent: consent } : current);
          setConsentRequired(false);
          void api.track("consent_accepted", "privacy_consent", undefined, { properties: { result: "accepted" } }).catch(() => undefined);
          if (user.profile.public_profile_decided) trackConsentCompleted(consent, user.profile);
          const [eventResult, applicationResult] = await Promise.allSettled([
            within(api.events()),
            within(api.applications())
          ]);
          if (eventResult.status === "fulfilled") setEvents(eventResult.value);
          else setError("Согласие сохранено, но афиша не загрузилась. Попробуйте обновить приложение");
          if (applicationResult.status === "fulfilled") {
            setApplicationsByEvent(Object.fromEntries(applicationResult.value.map((item) => [item.event_id, item])));
          }
          runWhenIdle(() => void api.track("mini_app_opened", undefined, undefined, launchAttribution()));
        }}
        onSessionExpired={closeExpiredSession}
      />
    );
  }
  if (!user) return <main className="state-screen"><div className="state-screen__icon"><Icon name="lock" size={28} /></div><strong>{CMS_PORTAL_MODE ? "Не удалось открыть управление" : "Не удалось открыть Mini App"}</strong><span>{error}</span><button className="secondary secondary--fit" type="button" onClick={retryBoot}>Повторить</button></main>;
  if (CMS_PORTAL_MODE) return <main className="cms-portal-shell"><ChunkErrorBoundary section="cms_admin" title="Не удалось загрузить управление"><Suspense fallback={<LoadingState label="Загружаем управление…" />}><CmsAdminReady user={user} /></Suspense></ChunkErrorBoundary></main>;
  if (!user.profile.public_profile_decided) return <VisibilityGate user={user} onComplete={(profile) => {
    setUser((current) => current ? { ...current, profile } : current);
    trackConsentCompleted(user.personal_data_consent, profile);
  }} />;

  const openCredit = (mode: false | "list" | "new" | "trial", source: "today" | "profile") => {
    if (mode) {
      void api.track("academic_credit_opened", "academic_credit", undefined, {
        properties: { section: source, target_type: mode }
      }).catch(() => undefined);
    }
    setCreditOpen(mode);
  };
  if (creditOpen) {
    return (
      <ChunkErrorBoundary
        key={creditOpen}
        section="student_credit"
        title="Не удалось загрузить перезачёт"
        onClose={() => { setCreditOpen(false); void refreshCreditSummary(); }}
        closeLabel="← В ITAM"
      >
        <Suspense fallback={<LoadingState label="Загружаем достижения…" />}>
          <StudentCredit
            trial={creditOpen === "trial"}
            startNew={creditOpen === "new"}
            onClose={() => { setCreditOpen(false); void refreshCreditSummary(); }}
          />
        </Suspense>
      </ChunkErrorBoundary>
    );
  }
  return (
    <div className="app-shell" ref={appShellRef}>
      <header className="topbar">
        <button className="brand-lockup" type="button" onClick={() => changeTab("today")} aria-label="На главную"><BrandLogo decorative /></button>
        <span className="topbar__context">{tabMeta[tab].label}</span>
        <button aria-label="Открыть сканер QR для чекина" className="scan" onClick={openScanner} type="button"><Icon name="qr" /><span>Чекин</span></button>
      </header>
      {error && <button className="error-banner" onClick={() => setError(undefined)} type="button" role="alert"><span>{error}</span><Icon name="close" size={18} /></button>}
      {checkInNotice && <p className="form-message positive" role="status">{checkInNotice}</p>}
      <main id="main-content">
        <Activity mode={tab === "today" ? "visible" : "hidden"}>
          <TodayTab
            creditSummary={creditSummary}
            courseSeries={courseSeries}
            courseSeriesError={courseSeriesError}
            displayedHomeEvents={displayedHomeEvents}
            myCourseIds={myCourseIds}
            onRetryCourses={() => setCourseSeriesRetryKey((value) => value + 1)}
            onOpenEventsTab={() => changeTab("events")}
            onOpenEvent={(event) => void openEvent(event)}
            onOpenCredit={(mode) => openCredit(mode, "today")}
          />
        </Activity>
        {visitedTabs.has("events") && (
          <Activity mode={tab === "events" ? "visible" : "hidden"}>
            <ExploreTab
              catalogEvents={catalogEvents}
              myCourseIds={myCourseIds}
              onOpenEvent={(event) => void openEvent(event)}
            />
          </Activity>
        )}
        {visitedTabs.has("knowledge") && (
          <Activity mode={tab === "knowledge" ? "visible" : "hidden"}>
            <KnowledgeTab initialArticleId={deepArticleId} key={knowledgeResetKey} onDetailChange={setKnowledgeDetailOpen} />
          </Activity>
        )}
        {visitedTabs.has("profile") && (
          <Activity mode={tab === "profile" ? "visible" : "hidden"}>
            <ProfileTab
              user={user}
              events={events}
              creditSummary={creditSummary}
              attendanceLocation={attendanceLocation}
              onAttendanceNavigate={openAttendance}
              onCredit={(startNew = false) => openCredit(startNew === "trial" ? "trial" : startNew ? "new" : "list", "profile")}
              onOpen={(event) => void openEvent(event)}
              onProfileSaved={(profile) => setUser((current) => current ? { ...current, profile } : current)}
            />
          </Activity>
        )}
        {canAdmin && visitedTabs.has("admin") && (
          <Activity mode={tab === "admin" ? "visible" : "hidden"}>
            <ChunkErrorBoundary section="admin_view" title="Не удалось загрузить управление">
              <Suspense fallback={<LoadingState label="Загружаем управление…" />}>
                <AdminView user={user} />
              </Suspense>
            </ChunkErrorBoundary>
          </Activity>
        )}
      </main>
      <footer className="partner-footer">
        <span>При поддержке</span>
        <a href="https://timeweb.cloud/" target="_blank" rel="noopener noreferrer" aria-label="Timeweb Cloud — партнёр проекта">
          <img src={`${import.meta.env.BASE_URL}timeweb-cloud-white.svg`} alt="Timeweb Cloud" />
        </a>
      </footer>
      <MainTabbar tabs={tabs} activeTab={tab} plannedCount={plannedCount} onChange={changeTab} />
      {selectedEvent && (
        <EventDialog
          key={selectedEvent.id}
          initialFeedbackOpen={eventFeedbackOpen}
          courseRegistered={selectedEvent.series_id !== null && myCourseIds.has(selectedEvent.series_id)}
          event={selectedEvent}
          user={user}
          tabs={tabs}
          activeTab={tab}
          plannedCount={plannedCount}
          onNavigate={changeTab}
          initialApplicationFormOpen={launchApplicationEventId() === selectedEvent.id}
          initialApplication={applicationsByEvent[selectedEvent.id]}
          onClose={closeEvent}
          onPlanChanged={updatePlan}
          onApplicationChanged={updateApplication}
        />
      )}
    </div>
  );
}

function trackConsentCompleted(
  consent: User["personal_data_consent"],
  profile: User["profile"],
) {
  if (!consent.accepted || !profile.public_profile_decided) return;
  void api.track("consent_completed", "privacy_consent", undefined, {
    properties: { accepted: consent.accepted, profile_visible: profile.public_profile },
  });
}

function App() {
  if (ATTENDANCE_DISPLAY_TOKEN) {
    return (
      <ChunkErrorBoundary section="attendance_display" title="Не удалось загрузить экран чекина">
        <Suspense fallback={<LoadingState label="Загружаем экран чекина…" />}>
          <AttendanceDisplayPage token={ATTENDANCE_DISPLAY_TOKEN} />
        </Suspense>
      </ChunkErrorBoundary>
    );
  }
  return <MiniApp />;
}

export default App;
