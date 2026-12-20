import { api as creditApi } from './credit/api';
import { Activity, lazy, Suspense, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type FormEvent } from "react";
import { QRCodeSVG } from "qrcode.react";
const StudentCredit = lazy(() => import('./credit/Student'));
const PersonalAttendance = lazy(() => import('./AttendanceHistoryPage'));
import { attendanceHistoryKey, attendanceHistoryState, attendanceLocationFromState, type AttendanceLocation } from './personalAttendance';
import './personalAttendance.css';

import { api, ApiError, authenticate, resumeCmsSession } from "./api";
import { ChunkErrorBoundary } from "./ChunkErrorBoundary";
import { EventCalendar } from "./EventCalendar";
import { EventFeedbackForm } from "./EventFeedbackForm";
import { useLiveQr } from "./useLiveQr";
import { createCheckInGuard, checkInErrorMessage } from "./checkIn";
import { completeBoot, markBoot, retryBoot, stageBoot } from "./boot";
import { isCurrentEvent } from "./eventSchedule";
import { buildAppealOccurrenceOptions, filterOpportunitiesCourses } from "./studentHelpers";
import { collectPerformanceProperties, runWhenIdle, startWebVitalsReporting } from "./performance";
import { acquireTelegramBackButton, hapticImpact, hapticNotification, hapticSelection, launchApplicationEventId, launchArticleId, launchAttribution, launchCheckInToken, launchEventId, launchFeedbackEventId, parseScannedToken, telegram, telegramSupports } from "./telegram";
import type {
  Application,
  EventDetails,
  EventSummary,
  CollaborationFacet,
  CollaborationFacets,
  KnowledgeArticle,
  KnowledgeArticleSummary,
  KnowledgeSection,
  Mentor,
  MentorSummary,
  MentorshipRequest,
  MyActivity,
  PrivacyRequest,
  UserFeedback,
  PublicMemberProfile,
  PublicMemberSummary,
  PublicAchievement,
  ClubPageMember,
  Series,
  User,
  AttendanceDisplaySnapshot
} from "./types";
import {
  applicationLabels,
  registrationDeclineLabel,
  AnimatedHeading,
  BrandLogo,
  EmptyState,
  formatDateTime,
  formatEventDate,
  formatEventTime,
  Icon,
  type IconName,
  LoadingState,
  SectionHeading,
  StatusPill,
  statusLabels
} from "./ui";

const AdminView = lazy(() => import("./AdminView").then((module) => ({ default: module.AdminView })));
const MarkdownContent = lazy(() => import("./MarkdownContent").then((module) => ({ default: module.MarkdownContent })));

type Tab = "today" | "events" | "knowledge" | "profile" | "admin";
type CreditSummary = { available: number; pending: number; trial_available: boolean; accepting?: boolean };

const KNOWLEDGE_HISTORY_DEPTH_KEY = "itamKnowledgeDepth";
const APP_TAB_HISTORY_KEY = "itamTab";

const INITIAL_REQUEST_TIMEOUT_MS = 12_000;
const CMS_PORTAL_MODE = new URLSearchParams(window.location.search).get("cms") === "1";
const ATTENDANCE_DISPLAY_TOKEN = new URLSearchParams(window.location.search).get("attendance_display") || "";

class RequestTimeoutError extends Error {}

function CmsAdminReady({ user }: { user: User }) {
  useEffect(() => completeBoot(true), []);
  return <AdminView user={user} />;
}

function pluralize(count: number, one: string, few: string, many: string): string {
  const tens = count % 100;
  const units = count % 10;
  if (tens >= 11 && tens <= 14) return many;
  if (units === 1) return one;
  if (units >= 2 && units <= 4) return few;
  return many;
}

function within<T>(
  promise: Promise<T>,
  timeoutMs = INITIAL_REQUEST_TIMEOUT_MS,
  onTimeout?: () => void
): Promise<T> {
  return new Promise<T>((resolve, reject) => {
    const timer = window.setTimeout(() => {
      onTimeout?.();
      reject(new RequestTimeoutError("Превышено время ожидания ответа"));
    }, timeoutMs);
    promise.then(
      (value) => {
        window.clearTimeout(timer);
        resolve(value);
      },
      (reason) => {
        window.clearTimeout(timer);
        reject(reason);
      }
    );
  });
}

function bootFailureOutcome(reason: unknown): "timeout" | "error" {
  return reason instanceof RequestTimeoutError ? "timeout" : "error";
}

function knowledgeHistoryDepth(state: unknown): number {
  if (!state || typeof state !== "object") return 0;
  const value = (state as Record<string, unknown>)[KNOWLEDGE_HISTORY_DEPTH_KEY];
  return typeof value === "number" && Number.isSafeInteger(value) && value > 0 ? value : 0;
}

function knowledgeHistoryState(depth: number): Record<string, unknown> {
  const current = window.history.state;
  const state = current && typeof current === "object" ? current as Record<string, unknown> : {};
  return { ...state, [KNOWLEDGE_HISTORY_DEPTH_KEY]: depth };
}

function tabFromHistoryState(state: unknown): Tab | undefined {
  if (!state || typeof state !== "object") return undefined;
  const value = (state as Record<string, unknown>)[APP_TAB_HISTORY_KEY];
  return value === "today" || value === "events" || value === "knowledge" || value === "profile" || value === "admin"
    ? value
    : undefined;
}

function tabHistoryState(tab: Tab): Record<string, unknown> {
  const current = window.history.state;
  const state = current && typeof current === "object" ? current as Record<string, unknown> : {};
  return {
    ...state,
    [APP_TAB_HISTORY_KEY]: tab,
    [attendanceHistoryKey]: null,
    [KNOWLEDGE_HISTORY_DEPTH_KEY]: tab === "knowledge" ? knowledgeHistoryDepth(state) : 0
  };
}

const tabMeta: Record<Tab, { label: string; icon: IconName }> = {
  today: { label: "Сегодня", icon: "home" },
  events: { label: "Афиша", icon: "calendar" },
  knowledge: { label: "Возможности", icon: "compass" },
  profile: { label: "Профиль", icon: "user" },
  admin: { label: "Управление", icon: "admin" }
};

function MainTabbar({
  tabs,
  activeTab,
  plannedCount,
  onChange
}: {
  tabs: Tab[];
  activeTab: Tab;
  plannedCount: number;
  onChange: (tab: Tab) => void;
}) {
  return <nav className={`tabbar ${tabs.length === 5 ? "tabbar--five" : ""}`} aria-label="Основная навигация">{tabs.map((item) => <button aria-current={activeTab === item ? "page" : undefined} className={activeTab === item ? "tab tab--active" : "tab"} key={item} onClick={() => onChange(item)} type="button"><Icon name={tabMeta[item].icon} /><span>{tabMeta[item].label}</span>{item === "profile" && plannedCount > 0 && <span className="tab__badge">{plannedCount}</span>}</button>)}</nav>;
}

const knowledgeIcons: Record<KnowledgeArticleSummary["article_type"], IconName> = {
  about: "sparkles",
  club: "users",
  course: "book",
  help: "book",
  opportunity: "compass"
};

const knowledgeSectionMeta: Record<string, { label: string; description: string }> = {
  clubs: { label: "Клубы", description: "Клубы и студенческие сообщества" },
  courses: { label: "Курсы", description: "Курсы и учебные программы" },
  opportunities: { label: "Возможности", description: "Проекты, стажировки и другие способы включиться" },
  about: { label: "Об ITAM", description: "Как устроен ITAM и как с нами связаться" },
  help: { label: "Помощь", description: "Ответы на частые вопросы и полезные инструкции" }
};

function knowledgeSectionLabel(section: Pick<KnowledgeSection, "slug" | "title">): string {
  return knowledgeSectionMeta[section.slug]?.label || section.title;
}

function knowledgeSectionDescription(section: KnowledgeSection): string {
  return knowledgeSectionMeta[section.slug]?.description || section.description;
}

function ParticipationBadge({ event, courseRegistered = false }: { event: EventSummary; courseRegistered?: boolean }) {
  if (courseRegistered) {
    return <StatusPill tone="success"><Icon name="check" size={14} /> Вы записаны на курс</StatusPill>;
  }
  if (event.participation_policy === "open") {
    return <StatusPill tone="success"><Icon name="check" size={14} /> Можно без регистрации</StatusPill>;
  }
  if (!event.registration_open) {
    return <StatusPill tone="neutral"><Icon name="lock" size={14} /> Регистрация завершена</StatusPill>;
  }
  if (event.remaining_capacity === 0) {
    return <StatusPill tone="warning"><Icon name="lock" size={14} />{event.waitlist_enabled ? " Лист ожидания" : " Мест нет"}</StatusPill>;
  }
  return <StatusPill tone="warning"><Icon name="lock" size={14} />{event.capacity === null && !event.approval_required ? " Нужна регистрация" : " По заявке"}{event.remaining_capacity !== null ? ` · осталось ${event.remaining_capacity}` : ""}</StatusPill>;
}

function ParticipationNotice({ event, courseRegistered = false }: { event: EventSummary; courseRegistered?: boolean }) {
  if (courseRegistered) {
    return (
      <div className="notice notice--open">
        <span className="notice__icon"><Icon name="check" /></span>
        <div><strong>Вы записаны на курс</strong><span>Занятие уже добавлено в ваше расписание</span></div>
      </div>
    );
  }
  if (event.participation_policy === "open") {
    return (
      <div className="notice notice--open">
        <span className="notice__icon"><Icon name="check" /></span>
        <div><strong>Регистрация не обязательна</strong><span>Можно просто прийти. Добавление в планы нужно только для напоминаний.</span></div>
      </div>
    );
  }
  if (!event.registration_open) {
    return (
      <div className="notice notice--limited">
        <span className="notice__icon"><Icon name="lock" /></span>
        <div><strong>Регистрация завершена</strong><span>Новые заявки больше не принимаются. Мероприятие остаётся в афише.</span></div>
      </div>
    );
  }
  const capacityLabel = event.remaining_capacity === 0
    ? event.waitlist_enabled ? "Свободных мест нет, но можно встать в лист ожидания." : "Свободных мест больше нет. Лист ожидания не используется."
    : event.remaining_capacity !== null ? `Сейчас доступно ${event.remaining_capacity} ${event.capacity_unit === "teams" ? "командных мест" : "мест"}.` : event.capacity === null ? "Количество мест не ограничено. Заполните анкету для участия." : "Количество мест ограничено.";
  return (
    <div className="notice notice--limited">
      <span className="notice__icon"><Icon name="lock" /></span>
      <div><strong>{event.approval_required ? "Нужно дождаться подтверждения" : event.capacity === null ? "Нужна регистрация" : "Участие по заявке"}</strong><span>{capacityLabel}</span></div>
    </div>
  );
}

function EventCard({ event, onOpen, featured = false, courseRegistered = false }: { event: EventSummary; onOpen: () => void; featured?: boolean; courseRegistered?: boolean }) {
  const occurrence = event.next_occurrence;
  return (
    <button className={`event-card${featured ? " event-card--featured" : ""}${event.cover_image_url ? " event-card--with-cover" : ""}`} onClick={onOpen} type="button">
      {event.cover_image_url && <img className="event-card__cover" src={event.cover_image_url} alt="" loading="lazy" decoding="async" />}
      <span className="date-tile" aria-hidden="true">
        <strong>{occurrence ? new Date(occurrence.starts_at).getDate() : "—"}</strong>
        <span>{occurrence ? new Intl.DateTimeFormat("ru-RU", { month: "short" }).format(new Date(occurrence.starts_at)).replace(".", "") : "дата"}</span>
      </span>
      <span className="event-card__content">
        <span className="event-card__meta">
          <span>{occurrence ? formatEventTime(occurrence.starts_at) : "Дата уточняется"}</span>
          {occurrence?.place_name && <span><Icon name="location" size={14} /> {occurrence.place_name}</span>}
        </span>
        <strong className="event-card__title">{event.title}</strong>
        {event.summary && <span className="event-card__summary">{event.summary}</span>}
        <span className="event-card__footer">{occurrence?.status === "moved" && <StatusPill tone="warning"><Icon name="clock" size={14} /> Перенесено</StatusPill>}{event.alumni_relevant && <StatusPill tone="neutral">Для выпускников</StatusPill>}<ParticipationBadge courseRegistered={courseRegistered} event={event} />{occurrence?.planned && <StatusPill tone="accent"><Icon name="bell" size={14} /> В моих планах</StatusPill>}<Icon className="event-card__arrow" name="chevron" size={18} /></span>
        {event.attribution.activity_origin === "external" && <span className="event-card__external"><Icon name="external" size={14} />Внешняя возможность</span>}
      </span>
    </button>
  );
}

function EventDialog({
  event,
  user,
  tabs,
  activeTab,
  plannedCount,
  onNavigate,
  initialApplicationFormOpen,
  initialFeedbackOpen,
  onClose,
  onPlanChanged,
  onApplicationChanged,
  initialApplication,
  courseRegistered
}: {
  event: EventDetails;
  user: User;
  tabs: Tab[];
  activeTab: Tab;
  plannedCount: number;
  onNavigate: (tab: Tab) => void;
  initialApplicationFormOpen?: boolean;
  initialFeedbackOpen?: boolean;
  onClose: () => void;
  onPlanChanged: (occurrenceId: number, planned: boolean) => void;
  onApplicationChanged: (application: Application) => void;
  initialApplication?: Application;
  courseRegistered: boolean;
}) {
  const occurrence = event.next_occurrence;
  const [feedbackOpen, setFeedbackOpen] = useState(Boolean(initialFeedbackOpen));
  const feedbackAvailable = event.occurrences.some((item) => item.status !== "cancelled" && Date.parse(item.ends_at) <= Date.now())
    && (event.feedback_open || event.occurrences.some((item) => item.attended));
  useEffect(() => setFeedbackOpen(Boolean(initialFeedbackOpen)), [initialFeedbackOpen]);
  const dialogRef = useRef<HTMLDialogElement>(null);
  const [planned, setPlanned] = useState(Boolean(occurrence?.planned));
  const [busy, setBusy] = useState(false);
  const [application, setApplication] = useState<Application | undefined>(initialApplication);
  const [applicationError, setApplicationError] = useState<string>();
  const [applicationMessage, setApplicationMessage] = useState<string>();
  const [confirmWithdrawal, setConfirmWithdrawal] = useState(false);
  const [awaitingConfirmation, setAwaitingConfirmation] = useState(event.awaiting_confirmation_response === true);
  const [teamName, setTeamName] = useState("");
  const [applicationFormOpen, setApplicationFormOpen] = useState(Boolean(
    initialApplicationFormOpen
    && initialApplication?.status !== "rejected"
    && (initialApplication?.status !== "withdrawn" || (event.participation_policy !== "open" && event.registration_open))
  ));
  const [teamOptions, setTeamOptions] = useState<Array<{ value: string; label: string }>>([]);
  const [customTeamFields, setCustomTeamFields] = useState<Set<string>>(() => new Set());
  const [applicationAnswers, setApplicationAnswers] = useState<Record<string, string>>(() =>
    Object.fromEntries(event.application_form.map((field) => {
      const saved = initialApplication?.form_answers[field.id];
      if (saved !== undefined) return [field.id, saved];
      if (field.prefill === "full_name") {
        return [field.id, user.profile.fio || [user.first_name, user.last_name].filter(Boolean).join(" ")];
      }
      if (field.prefill === "telegram") return [field.id, user.username ? `@${user.username}` : ""];
      if (field.prefill === "educational_group") return [field.id, user.profile.educational_group || ""];
      return [field.id, ""];
    }))
  );
  const hasApplicationForm = event.application_form.length > 0;
  const applicationStatus = application?.status;
  const applicationIsActive = Boolean(
    application && ["submitted", "approved", "waitlisted"].includes(application.status)
  );
  const applicationCanBeEdited = applicationIsActive && hasApplicationForm;
  const canApply = event.participation_policy !== "open" && event.registration_open
    && (!applicationStatus || applicationStatus === "withdrawn");
  const applicationCanBeWithdrawn = applicationIsActive && event.participation_policy !== "open"
    && event.occurrences.some((item) => item.status !== "cancelled" && Date.parse(item.starts_at) > Date.now());

  const applicationAnswersRef = useRef(applicationAnswers);
  applicationAnswersRef.current = applicationAnswers;

  useEffect(() => {
    const dialog = dialogRef.current;
    if (dialog && !dialog.open) dialog.showModal();
    const releaseBack = acquireTelegramBackButton(() => onClose());
    return () => {
      releaseBack();
      if (dialog?.open) dialog.close();
    };
  }, [onClose]);

  useEffect(() => {
    if (!applicationFormOpen || !event.application_form.some((field) => field.type === "team_select")) return;
    let active = true;
    void api.applicationFormOptions(event.id)
      .then((options) => {
        if (!active) return;
        setTeamOptions(options.teams);
        const knownNames = new Set(options.teams.map((option) => option.value.toLocaleLowerCase("ru-RU")));
        const currentAnswers = applicationAnswersRef.current;
        setCustomTeamFields(new Set(event.application_form
          .filter((field) => {
            if (field.type !== "team_select") return false;
            const value = currentAnswers[field.id]?.trim();
            return Boolean(value && value !== "__no_team__" && !knownNames.has(value.toLocaleLowerCase("ru-RU")));
          })
          .map((field) => field.id)));
      })
      .catch((reason) => {
        if (active) setApplicationError(reason instanceof Error ? reason.message : "Не удалось загрузить список команд");
      });
    return () => { active = false; };
  }, [application?.id, applicationFormOpen, event.application_form, event.id]);

  const togglePlan = async () => {
    if (!occurrence || busy) return;
    setBusy(true);
    setApplicationError(undefined);
    try {
      await api.plan(occurrence.id, !planned);
      void api.track(!planned ? "event_planned" : "event_unplanned", "occurrence", occurrence.id, {
        campaign_id: event.campaign_id,
        occurrence_id: occurrence.id,
        series_id: event.series_id,
        club_id: event.attribution.lead_club_id
      });
      setPlanned(!planned);
      onPlanChanged(occurrence.id, !planned);
      hapticNotification("success");
    } catch (reason) {
      setApplicationError(reason instanceof Error ? reason.message : "Не удалось изменить планы");
    } finally {
      setBusy(false);
    }
  };

  const apply = async (answers: Record<string, string> = {}) => {
    if (busy) return;
    setBusy(true);
    setApplicationError(undefined);
    setApplicationMessage(undefined);
    try {
      const editing = application && applicationIsActive;
      const saved = editing
        ? await api.updateApplication(application.id, answers, application.note)
        : await api.apply(event.id, answers);
      void api.track(editing ? "application_updated" : "application_submitted", "event", event.id, {
        campaign_id: event.campaign_id,
        series_id: event.series_id,
        club_id: event.attribution.lead_club_id,
        properties: { application_status: saved.status }
      });
      setApplication(saved);
      onApplicationChanged(saved);
      setApplicationFormOpen(false);
      if (editing) setApplicationMessage("Изменения сохранены");
      hapticNotification("success");
    } catch (reason) {
      setApplicationError(reason instanceof Error ? reason.message : applicationIsActive ? "Не удалось сохранить изменения" : "Не удалось подать заявку");
    } finally {
      setBusy(false);
    }
  };

  const withdrawApplication = async () => {
    if (!application || !applicationCanBeWithdrawn || busy) return;
    setBusy(true);
    setApplicationError(undefined);
    try {
      await api.withdrawApplication(application.id);
      const withdrawn: Application = { ...application, status: "withdrawn" };
      setApplication(withdrawn);
      setAwaitingConfirmation(false);
      onApplicationChanged(withdrawn);
      setConfirmWithdrawal(false);
      hapticNotification("success");
    } catch (reason) {
      setApplicationError(reason instanceof Error ? reason.message : "Не удалось удалить заявку");
    } finally {
      setBusy(false);
    }
  };

  const createTeam = async () => {
    if (busy || teamName.trim().length < 2) return;
    setBusy(true);
    setApplicationError(undefined);
    try {
      const team = await api.createTeam(event.id, teamName.trim());
      setApplication(team.application);
      onApplicationChanged(team.application);
      void api.track("application_submitted", "event", event.id, {
        campaign_id: event.campaign_id,
        series_id: event.series_id,
        club_id: event.attribution.lead_club_id,
        properties: { application_status: team.application.status }
      });
      hapticNotification("success");
    } catch (reason) {
      setApplicationError(reason instanceof Error ? reason.message : "Не удалось создать команду");
    } finally {
      setBusy(false);
    }
  };

  const applicationAction = !applicationFormOpen && !confirmWithdrawal && (
    applicationCanBeEdited
      ? <button className="secondary" onClick={() => { setApplicationAnswers({ ...application!.form_answers }); setApplicationMessage(undefined); setApplicationError(undefined); setApplicationFormOpen(true); }} type="button">Изменить заявку</button>
      : canApply && (
        <button className="primary" onClick={() => hasApplicationForm ? setApplicationFormOpen(true) : void apply()} type="button" disabled={busy}>
          {busy ? "Отправляем…" : applicationStatus === "withdrawn" ? "Подать заявку снова"
            : hasApplicationForm ? "Заполнить заявку" : "Подать индивидуальную заявку"}
        </button>
      )
  );
  const planAction = occurrence && (
    <button className={event.participation_policy === "open" ? "primary" : "secondary"} onClick={() => void togglePlan()} disabled={busy} type="button"><Icon name={planned ? "check" : "bell"} />{planned ? "Добавлено в планы" : "Добавить в планы"}</button>
  );

  return (
    <dialog className={feedbackOpen ? "event-dialog event-dialog--feedback" : "event-dialog"} ref={dialogRef} onCancel={(action) => { action.preventDefault(); onClose(); }} aria-labelledby="event-dialog-title">
      <div className="sheet sheet--with-tabbar">
        <div className="sheet__handle" aria-hidden="true" />
        <button className="icon-button sheet__close" onClick={onClose} type="button" aria-label="Закрыть"><Icon name="close" /></button>
        {feedbackOpen ? <>
          <span className="eyebrow event-feedback__eyebrow">Обратная связь</span>
          <div className="feedback-event">
            {event.cover_image_url && <img src={event.cover_image_url} alt="" decoding="async" />}
            <div>
              <h2 id="event-dialog-title">{event.title}</h2>
              {occurrence && <time dateTime={occurrence.starts_at}>{new Intl.DateTimeFormat("ru-RU", {
                day: "numeric", month: "long", timeZone: "Europe/Moscow"
              }).format(new Date(occurrence.starts_at))}</time>}
              {occurrence?.place_name && <span><Icon name="location" />{occurrence.place_name}</span>}
            </div>
          </div>
        </> : <>
          {event.cover_image_url && <img className="event-detail__cover" src={event.cover_image_url} alt="" decoding="async" />}
          <div className="event-detail__date"><span>{formatEventDate(occurrence?.starts_at)}</span><strong>{formatEventTime(occurrence?.starts_at)}</strong></div>
          <h2 id="event-dialog-title">{event.title}</h2>
        </>}
        <div hidden={!feedbackOpen}><EventFeedbackForm key={event.id} event={event} /></div>
        {feedbackOpen ? <button className="secondary event-feedback__details-button" type="button" onClick={() => setFeedbackOpen(false)}>Подробнее о мероприятии</button>
          : feedbackAvailable && <button className="primary event-feedback__open-button" type="button" onClick={() => setFeedbackOpen(true)}><Icon name="send" />Оставить отзыв о мероприятии</button>}
        <div hidden={feedbackOpen}>
        <div className="event-detail__facts">
          {occurrence?.place_name && <span><Icon name="location" />{occurrence.place_name}</span>}
          {event.series_id && <span><Icon name="book" />Регулярная программа</span>}
          {event.alumni_relevant && <span><Icon name="users" />Подходит выпускникам</span>}
        </div>
        {occurrence?.status === "moved" && <div className="notice notice--moved"><span className="notice__icon"><Icon name="clock" /></span><div><strong>Мероприятие перенесено</strong><span>{occurrence.change_note || "Дата и время изменились. Выше указано актуальное расписание."}</span></div></div>}
        <ParticipationNotice courseRegistered={courseRegistered} event={event} />
        {(event.description || event.summary) && <p className="body-copy preline">{event.description || event.summary}</p>}
        {applicationStatus && !applicationFormOpen && (
          <div className="application-status" role="status">
            <Icon name={applicationStatus === "approved" ? "check" : applicationIsActive ? "clock" : "close"} />
            <div>
              <strong>{application?.declined_by_participant ? registrationDeclineLabel(event.approval_required) : applicationLabels[applicationStatus]}</strong>
              <span>{applicationStatus === "waitlisted" ? "Мы сообщим, если появится место."
                : applicationStatus === "submitted" ? "Организатор рассмотрит её и пришлёт уведомление."
                : applicationStatus === "approved" ? "Статус сохранён в профиле."
                : applicationStatus === "rejected" ? "Повторно подать заявку на это мероприятие нельзя."
                : canApply ? "Вы можете подать новую заявку." : "Регистрация завершена."}</span>
            </div>
          </div>
        )}
        {awaitingConfirmation && !applicationFormOpen && (
          <div className="notice notice--limited" role="status">
            <span className="notice__icon"><Icon name="clock" /></span>
            <div><strong>Ожидает ответа</strong><span>Ответьте на запрос в чате с ботом. Место пока сохраняется за вами.</span></div>
          </div>
        )}
        {confirmWithdrawal && (
          <div className="confirm-panel confirm-panel--danger" role="group" aria-labelledby="withdraw-application-title">
            <span className="confirm-panel__icon"><Icon name="trash" /></span>
            <div>
              <strong id="withdraw-application-title">Удалить {application?.application_type === "team" ? "командную заявку" : "заявку"}?</strong>
              {(application?.application_type === "team" || applicationStatus === "approved" || event.registration_open) && (
                <p>{application?.application_type === "team" ? "Регистрация всей команды будет отменена. "
                  : applicationStatus === "approved" ? "Ваше место освободится. " : ""}
                  {event.registration_open && "Пока регистрация открыта, можно подать новую заявку."}
                </p>
              )}
              <div className="confirm-panel__actions">
                <button autoFocus className="ghost-button" disabled={busy} onClick={() => setConfirmWithdrawal(false)} type="button">Оставить заявку</button>
                <button className="danger-button" disabled={busy} onClick={() => void withdrawApplication()} type="button">{busy ? "Удаляем…" : "Да, удалить"}</button>
              </div>
            </div>
          </div>
        )}
        {hasApplicationForm && applicationFormOpen && (
          <form className="event-application-form" onSubmit={(formEvent) => { formEvent.preventDefault(); void apply(applicationAnswers); }}>
            <div className="event-application-form__heading">
              <strong>{applicationIsActive ? "Изменить заявку" : "Анкета участника"}</strong>
              <span>{applicationIsActive ? "Проверьте ответы и сохраните изменения" : "Заполните поля — после отправки организатор увидит ответы и время подачи заявки"}</span>
            </div>
            {event.application_form.map((field) => {
              const common = {
                id: `application-field-${field.id}`,
                name: field.id,
                required: field.required,
                value: applicationAnswers[field.id] || "",
                onChange: (changeEvent: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement>) => setApplicationAnswers((answers) => ({ ...answers, [field.id]: changeEvent.target.value }))
              };
              return <label className="event-application-field" htmlFor={common.id} key={field.id}><span>{field.label}{field.required && <em aria-hidden="true">*</em>}</span>{field.type === "textarea"
                ? <textarea {...common} maxLength={4000} rows={5} placeholder={field.placeholder} />
                : field.type === "select"
                  ? <select {...common}><option value="">Выберите вариант</option>{field.options.map((option) => <option key={option} value={option}>{option}</option>)}</select>
                  : field.type === "team_select"
                    ? <div className="team-select-field"><select id={common.id} name={common.name} required={common.required} value={customTeamFields.has(field.id) ? "__custom_team__" : common.value} onChange={(changeEvent) => {
                      const value = changeEvent.target.value;
                      setCustomTeamFields((current) => {
                        const next = new Set(current);
                        if (value === "__custom_team__") next.add(field.id);
                        else next.delete(field.id);
                        return next;
                      });
                      setApplicationAnswers((answers) => ({ ...answers, [field.id]: value === "__custom_team__" ? "" : value }));
                    }}><option value="">Выберите команду</option>{teamOptions.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}<option value="__custom_team__">Ввести название команды</option><option value="__no_team__">Команды пока нет</option></select>{customTeamFields.has(field.id) && <input autoFocus maxLength={100} minLength={2} required onChange={(changeEvent) => setApplicationAnswers((answers) => ({ ...answers, [field.id]: changeEvent.target.value }))} placeholder="Название команды" type="text" value={applicationAnswers[field.id] || ""} />}</div>
                    : <input {...common} maxLength={4000} placeholder={field.placeholder} type={field.type === "email" ? "email" : "text"} />}{field.help_text && <small>{field.help_text}</small>}</label>;
            })}
            <div className="event-application-form__actions">
              <button className="primary" disabled={busy} type="submit">{busy ? "Сохраняем…" : applicationIsActive ? "Сохранить изменения" : "Отправить заявку"}</button>
              {application && <button className="secondary" disabled={busy} onClick={() => { setApplicationFormOpen(false); setApplicationError(undefined); }} type="button">Отмена</button>}
            </div>
          </form>
        )}
        <div className="sheet__actions">
          <EventCalendar key={event.id} event={event} adjacentAction={applicationAction || planAction} />
          {applicationAction && planAction}
          {applicationCanBeWithdrawn && !applicationFormOpen && !confirmWithdrawal && (
            <button className="secondary button-danger-subtle" disabled={busy} type="button" onClick={() => {
              setApplicationError(undefined);
              setApplicationMessage(undefined);
              setConfirmWithdrawal(true);
            }}>Удалить заявку</button>
          )}
        </div>
        {canApply && event.team_registration_enabled && !hasApplicationForm && (
          <details className="team-apply"><summary>Участвовать командой <Icon name="chevron" /></summary><div className="team-apply__body"><label>Название команды<input value={teamName} onChange={(item) => setTeamName(item.target.value)} placeholder="Например, Byte Force" /></label><button className="secondary" disabled={busy || teamName.trim().length < 2} onClick={() => void createTeam()} type="button"><Icon name="users" />Подать командную заявку</button><p>Если команды пока нет, подай индивидуальную заявку — организаторы помогут распределиться на месте.</p></div></details>
        )}
        {applicationError && <p className="form-message error-text" role="alert">{applicationError}</p>}
        {applicationMessage && <p className="form-message" role="status">{applicationMessage}</p>}
        </div>
      </div>
      <MainTabbar tabs={tabs} activeTab={activeTab} plannedCount={plannedCount} onChange={(nextTab) => { onClose(); onNavigate(nextTab); }} />
    </dialog>
  );
}

function KnowledgeCatalog({ initialArticleId, onOpenMentors, onDetailChange }: { initialArticleId?: number; onOpenMentors: () => void; onDetailChange: (open: boolean) => void }) {
  const [sections, setSections] = useState<KnowledgeSection[]>([]);
  const [allArticles, setAllArticles] = useState<KnowledgeArticleSummary[]>([]);
  const [section, setSection] = useState<string>();
  const [articleStack, setArticleStack] = useState<KnowledgeArticle[]>([]);
  const [courseSeries, setCourseSeries] = useState<Series[]>([]);
  const [query, setQuery] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string>();
  const [busySeriesId, setBusySeriesId] = useState<number>();
  const [clubMembers, setClubMembers] = useState<ClubPageMember[]>([]);
  const [clubMemberDetail, setClubMemberDetail] = useState<PublicMemberProfile>();
  const articleTrailRef = useRef<KnowledgeArticle[]>([]);
  const articleDepthRef = useRef(0);
  const articleRequestRef = useRef(0);
  const selected = articleStack.at(-1);

  const showArticle = useCallback((item: KnowledgeArticle) => {
    const nextTrail = [...articleTrailRef.current.slice(0, articleDepthRef.current), item];
    articleTrailRef.current = nextTrail;
    articleDepthRef.current = nextTrail.length;
    window.history.pushState(knowledgeHistoryState(nextTrail.length), "");
    setArticleStack(nextTrail);
  }, []);

  const closeArticle = useCallback(() => {
    articleRequestRef.current += 1;
    if (articleDepthRef.current <= 0) return;
    const nextDepth = articleDepthRef.current - 1;
    articleDepthRef.current = nextDepth;
    setArticleStack(articleTrailRef.current.slice(0, nextDepth));
    window.history.back();
  }, []);

  const openMentors = useCallback(() => {
    articleRequestRef.current += 1;
    const depth = articleDepthRef.current;
    articleDepthRef.current = 0;
    articleTrailRef.current = [];
    setArticleStack([]);
    if (depth > 0) window.history.go(-depth);
    onOpenMentors();
  }, [onOpenMentors]);

  const openArticle = async (articleId: number) => {
    const requestId = ++articleRequestRef.current;
    setError(undefined);
    try {
      const item = await api.article(articleId);
      if (articleRequestRef.current !== requestId) return;
      showArticle(item);
      void api.track("knowledge_opened", "knowledge_article", articleId);
      void api.recordOnboardingArticleView(articleId).catch(() => undefined);
    } catch (reason) {
      if (articleRequestRef.current === requestId) {
        setError(reason instanceof Error ? reason.message : "Не удалось открыть материал");
      }
    }
  };

  const openArticleBySlug = async (slug: string) => {
    const requestId = ++articleRequestRef.current;
    setError(undefined);
    try {
      const item = await api.articleBySlug(slug);
      if (articleRequestRef.current !== requestId) return;
      showArticle(item);
      void api.track("knowledge_opened", "knowledge_article", item.id);
      void api.recordOnboardingArticleView(item.id).catch(() => undefined);
    } catch (reason) {
      if (articleRequestRef.current === requestId) {
        setError(reason instanceof Error ? reason.message : "Не удалось открыть материал");
      }
    }
  };

  useEffect(() => {
    if (knowledgeHistoryDepth(window.history.state) !== articleDepthRef.current) {
      window.history.replaceState(knowledgeHistoryState(articleDepthRef.current), "");
    }
    const handlePopState = (event: PopStateEvent) => {
      const nextDepth = Math.min(knowledgeHistoryDepth(event.state), articleTrailRef.current.length);
      articleDepthRef.current = nextDepth;
      setArticleStack(articleTrailRef.current.slice(0, nextDepth));
    };
    window.addEventListener("popstate", handlePopState);
    return () => {
      articleRequestRef.current += 1;
      window.removeEventListener("popstate", handlePopState);
    };
  }, []);

  useEffect(() => {
    if (initialArticleId && articleDepthRef.current === 0) {
      void openArticle(initialArticleId);
    }
  }, [initialArticleId]);

  useEffect(() => {
    void Promise.all([api.sections(), api.series(), api.articles()])
      .then(([sectionItems, seriesItems, articleItems]) => {
        setSections(sectionItems);
        setCourseSeries(seriesItems.filter((item) => item.series_type === "course"));
        setAllArticles(articleItems);
        setLoading(false);
      })
      .catch((reason) => {
        setError(reason instanceof Error ? reason.message : "Не удалось загрузить возможности");
        setLoading(false);
      });
  }, []);

  useEffect(() => {
    const root = document.documentElement;
    const previousBehavior = root.style.scrollBehavior;
    root.style.scrollBehavior = "auto";
    window.scrollTo(0, 0);
    root.style.scrollBehavior = previousBehavior;
  }, [selected?.id]);

  useEffect(() => {
    setClubMembers([]);
    setClubMemberDetail(undefined);
    if (selected?.entity_type !== "club" || !selected.entity_id) return;
    let active = true;
    void api.clubMembers(selected.entity_id)
      .then((items) => { if (active) setClubMembers(items); })
      .catch(() => undefined);
    return () => { active = false; };
  }, [selected?.entity_id, selected?.entity_type]);

  useEffect(() => {
    onDetailChange(Boolean(selected));
    return () => onDetailChange(false);
  }, [onDetailChange, selected]);

  useEffect(() => {
    if (!selected) return;
    const back = clubMemberDetail ? () => setClubMemberDetail(undefined) : closeArticle;
    return acquireTelegramBackButton(back);
  }, [closeArticle, clubMemberDetail, selected]);

  const toggleSubscription = async (article: KnowledgeArticle) => {
    const targetType = article.entity_type === "club" ? "club" : article.entity_type === "series" ? "series" : "article";
    const targetId = article.entity_type === "club" || article.entity_type === "series" ? article.entity_id : article.id;
    if (!targetId) return;
    try {
      await api.subscribe(targetType, targetId, !article.subscribed);
      if (!article.subscribed) {
        const eventName = targetType === "club" ? "club_followed" : targetType === "series" ? "course_followed" : "next_step_opened";
        void api.track(eventName, targetType, targetId, {
          article_id: article.id,
          club_id: targetType === "club" ? targetId : undefined,
          series_id: targetType === "series" ? targetId : undefined,
          properties: { target_type: targetType }
        });
      }
      const updated = { ...article, subscribed: !article.subscribed };
      const currentIndex = articleDepthRef.current - 1;
      if (currentIndex >= 0) articleTrailRef.current[currentIndex] = updated;
      setArticleStack((items) => items.map((item, index) =>
        index === items.length - 1 ? updated : item
      ));
      hapticNotification("success");
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Не удалось изменить подписку");
    }
  };

  const toggleSeriesSubscription = async (course: Series) => {
    if (busySeriesId === course.id) return;
    setBusySeriesId(course.id);
    setError(undefined);
    try {
      await api.subscribe("series", course.id, !course.subscribed);
      if (!course.subscribed) {
        void api.track("course_followed", "series", course.id, {
          series_id: course.id,
          club_id: course.attribution.lead_club_id,
          properties: { target_type: "series" }
        });
      }
      setCourseSeries((items) => items.map((item) => item.id === course.id ? { ...item, subscribed: !item.subscribed } : item));
      hapticNotification("success");
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Не удалось изменить подписку на курс");
      hapticNotification("error");
    } finally {
      setBusySeriesId((current) => current === course.id ? undefined : current);
    }
  };

  if (clubMemberDetail) {
    return <PublicMemberDetail member={clubMemberDetail} onBack={() => setClubMemberDetail(undefined)} />;
  }

  if (selected) {
    const selectedSection = sections.find((item) => item.slug === selected.section_slug);
    const sectionTitle = selectedSection ? knowledgeSectionLabel(selectedSection) : selected.section_slug;
    const normalizedSummary = selected.summary.trim().replace(/\s+/g, " ").toLocaleLowerCase("ru-RU");
    const normalizedBody = selected.body.trim().replace(/\s+/g, " ").toLocaleLowerCase("ru-RU");
    const showSummary = Boolean(normalizedSummary && normalizedBody && !normalizedBody.startsWith(normalizedSummary));
    return (
      <section className="page detail-page">
        <button className="back" onClick={closeArticle} type="button"><Icon name="arrow" />{articleStack.length > 1 ? "Назад" : "Все возможности"}</button>
        {selected.cover_image_url && <img className={`knowledge-cover${selected.article_type === "club" ? " knowledge-cover--logo" : ""}`} src={selected.cover_image_url} alt="" decoding="async" />}
        {!selected.cover_image_url && <div className="knowledge-detail__icon"><Icon name={knowledgeIcons[selected.article_type]} size={26} /></div>}
        <span className="eyebrow">{sectionTitle}</span>
        <h1>{selected.title}</h1>
        {showSummary && <p className="knowledge-lead">{selected.summary}</p>}
        <ChunkErrorBoundary key={selected.id} section="knowledge_markdown" title="Не удалось открыть материал">
          <Suspense fallback={<LoadingState label="Открываем материал…" />}>
            <MarkdownContent
              onOpenArticle={(slug) => void openArticleBySlug(slug)}
              tableOfContents={
                selected.slug === "baza-znaniy-hakaton-kluba"
              }
            >
              {selected.body || selected.summary}
            </MarkdownContent>
          </Suspense>
        </ChunkErrorBoundary>
        {clubMembers.length > 0 && <><SectionHeading title="Команда клуба" caption="Люди, к которым можно обратиться" /><div className="club-team-list">{clubMembers.map((member) => <button className="club-team-member" key={member.user_id} type="button" onClick={() => void api.member(member.user_id).then((profile) => { setClubMemberDetail(profile); window.scrollTo(0, 0); }).catch(() => setError("Не удалось открыть профиль участника"))}><MemberAvatar member={member} /><span><strong>{member.display_name}</strong><small>{member.title}{member.educational_group ? ` · ${member.educational_group}` : ""}</small></span><Icon name="chevron" size={16} /></button>)}</div></>}
        {selected.slug === "programma-mentorstva" && <button className="primary" onClick={openMentors} type="button"><Icon name="users" />Выбрать ментора</button>}
        {(selected.article_type === "club" || selected.article_type === "course") && <button className={`${selected.subscribed ? "secondary" : "primary"} knowledge-subscribe`} onClick={() => void toggleSubscription(selected)} type="button"><Icon name={selected.subscribed ? "check" : "bell"} />{selected.article_type === "course" ? (selected.subscribed ? "Вы записаны" : "Записаться на курс") : (selected.subscribed ? "Обновления включены" : "Подписаться на обновления")}</button>}
        <div className="link-list">{selected.links.map((link) => <a className="link-button" href={link.url} key={`${link.label}-${link.url}`} rel="noopener noreferrer" target="_blank"><span>{link.label}</span><Icon name="external" /></a>)}</div>
      </section>
    );
  }

  const activeSection = sections.find((item) => item.slug === section);
  const activeSectionLabel = activeSection ? knowledgeSectionLabel(activeSection) : undefined;
  const activeSectionDescription = activeSection ? knowledgeSectionDescription(activeSection) : undefined;
  const filterSections = sections.filter((item) => item.slug !== "about" && item.slug !== "help");
  const normalizedQuery = query.trim().toLocaleLowerCase("ru-RU");
  const articles = allArticles.filter((article) =>
    (!section || article.section_slug === section)
    && (!normalizedQuery || `${article.title} ${article.summary}`.toLocaleLowerCase("ru-RU").includes(normalizedQuery))
  );
  const matchingCourses = filterOpportunitiesCourses(courseSeries, query, section);
  const courseCatalogVisible = matchingCourses.length > 0;

  return (
    <section className="page">
      <div className="page-title"><span className="eyebrow">Возможности ITAM</span><h1>Найдите своё в IT</h1><p>Клубы, курсы, проекты и люди, с которых можно начать</p></div>
      <label className="search-field"><Icon name="search" /><span className="visually-hidden">Поиск по возможностям</span><input type="search" value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Клуб, курс или справка" /></label>
      <div className="chips" role="group" aria-label="Разделы возможностей">
        <button aria-pressed={!section} className={!section ? "chip chip--active" : "chip"} onClick={() => { setSection(undefined); hapticSelection(); }} type="button">Все</button>
        {filterSections.map((item) => <button aria-pressed={section === item.slug} className={section === item.slug ? "chip chip--active" : "chip"} key={item.id} onClick={() => { setSection(item.slug); hapticSelection(); }} type="button">{knowledgeSectionLabel(item)}</button>)}
      </div>
      {error && <p className="form-message error-text" role="alert">{error}</p>}
      {courseCatalogVisible && <><SectionHeading title="Регулярные курсы" caption="Запишитесь на курс — бот напомнит о занятиях и переносах" /><div className="horizontal-cards">{matchingCourses.map((course) => <article className="course-card" key={`series-${course.id}`}><span className="course-card__icon"><Icon name="book" /></span><StatusPill tone="accent">Регулярный курс</StatusPill><strong>{course.title}</strong><p>{course.summary || `${course.upcoming_occurrences} предстоящих занятий`}</p><button className="card-action" disabled={busySeriesId === course.id} type="button" onClick={() => void toggleSeriesSubscription(course)}><Icon name={course.subscribed ? "check" : "bell"} />{course.subscribed ? "Вы записаны" : "Записаться на курс"}</button></article>)}</div></>}
      {(!courseCatalogVisible || articles.length > 0) && <SectionHeading title={query ? "Результаты поиска" : activeSectionLabel || "Все возможности"} caption={query ? `По запросу «${query}»` : activeSectionDescription || "Клубы, курсы, проекты и полезные материалы"} />}
      {loading ? <LoadingState label="Ищем возможности…" /> : articles.length > 0 && <div className="knowledge-grid">{articles.map((article) => { const articleSection = sections.find((item) => item.slug === article.section_slug); return <button className={`knowledge-card${article.cover_image_url ? " knowledge-card--image" : ""}${article.cover_image_url && article.article_type === "club" ? " knowledge-card--logo" : ""}`} key={article.id} onClick={() => void openArticle(article.id)} type="button">{article.cover_image_url && <img className="knowledge-card__cover" src={article.cover_image_url} alt="" loading="lazy" decoding="async" />}<span className="knowledge-card__icon"><Icon name={knowledgeIcons[article.article_type]} /></span><span className="eyebrow">{articleSection ? knowledgeSectionLabel(articleSection) : article.section_slug}</span><strong>{article.title}</strong><span>{article.summary}</span><span className="knowledge-card__more">Подробнее <Icon name="chevron" size={16} /></span></button>; })}</div>}
      {!loading && articles.length === 0 && !courseCatalogVisible && (query
        ? <EmptyState icon="search" title="Ничего не нашли" text="Попробуйте другой запрос или измените фильтр" action={<button className="secondary secondary--fit" type="button" onClick={() => { setQuery(""); setSection(undefined); }}>Сбросить поиск</button>} />
        : activeSectionLabel
          ? <EmptyState icon="book" title={`В разделе «${activeSectionLabel}» пока пусто`} text="Материалы появятся здесь после публикации" action={<button className="secondary secondary--fit" type="button" onClick={() => setSection(undefined)}>Показать все возможности</button>} />
          : <EmptyState icon="compass" title="Витрина пока пуста" text="Клубы, курсы и проекты появятся здесь после публикации" />)}
    </section>
  );
}

const mentorshipStatusLabels: Record<MentorshipRequest["status"], string> = {
  submitted: "Заявка отправлена",
  matching: "Подбираем ментора",
  contacted: "Передаём контакт",
  accepted: "Менторство началось",
  completed: "Завершено",
  rejected: "Заявка закрыта",
  withdrawn: "Отозвана"
};

function MentorAvatar({ mentor, large = false }: { mentor: Pick<MentorSummary, "display_name" | "photo_url">; large?: boolean }) {
  return <span className={`mentor-avatar${large ? " mentor-avatar--large" : ""}`} aria-hidden="true"><span>{mentor.display_name.slice(0, 1)}</span>{mentor.photo_url && <img src={mentor.photo_url} alt="" loading={large ? "eager" : "lazy"} decoding="async" onError={(event) => { event.currentTarget.style.display = "none"; }} />}</span>;
}

function MemberAvatar({ member, large = false }: { member: Pick<PublicMemberSummary, "display_name" | "photo_url">; large?: boolean }) {
  return <span className={`member-avatar${large ? " member-avatar--large" : ""}`} aria-hidden="true"><span>{member.display_name.trim().slice(0, 1).toUpperCase()}</span>{member.photo_url && <img src={member.photo_url} alt="" loading={large ? "eager" : "lazy"} decoding="async" referrerPolicy="no-referrer" onError={(event) => { event.currentTarget.style.display = "none"; }} />}</span>;
}

const CUSTOM_COLLABORATION_PREFIX = "custom:";

function collaborationValueLabel(value: string, options: CollaborationFacet[]): string {
  const option = options.find((item) => item.key === value);
  if (option) return option.label;
  return value.toLocaleLowerCase("ru-RU").startsWith(CUSTOM_COLLABORATION_PREFIX)
    ? value.slice(CUSTOM_COLLABORATION_PREFIX.length)
    : value;
}

function CollaborationPicker({ legend, description, customPlaceholder, options, value, onChange }: { legend: string; description: string; customPlaceholder: string; options: CollaborationFacet[]; value: string[]; onChange: (value: string[]) => void }) {
  const [customValue, setCustomValue] = useState("");
  const [customError, setCustomError] = useState<string>();
  const customInputId = legend === "Ищу в ITAM" ? "looking-for-custom" : "can-help-with-custom";
  const toggle = (key: string) => {
    onChange(value.includes(key) ? value.filter((item) => item !== key) : [...value, key].slice(0, 4));
    setCustomError(undefined);
  };
  const addCustom = () => {
    const label = customValue.trim().replace(/\s+/gu, " ");
    if (!label) return;
    if (label.split(" ").length > 4) {
      setCustomError("Не больше четырёх слов");
      return;
    }
    const matchingOption = options.find((item) => item.label.toLocaleLowerCase("ru-RU") === label.toLocaleLowerCase("ru-RU"));
    const key = matchingOption?.key || `${CUSTOM_COLLABORATION_PREFIX}${label}`;
    const duplicate = value.some((item) => collaborationValueLabel(item, options).toLocaleLowerCase("ru-RU") === label.toLocaleLowerCase("ru-RU"));
    if (duplicate) {
      setCustomError("Такой вариант уже добавлен");
      return;
    }
    if (value.length >= 4) {
      setCustomError("Можно добавить до четырёх вариантов");
      return;
    }
    onChange([...value, key]);
    setCustomValue("");
    setCustomError(undefined);
  };
  const customValues = value.filter((item) => item.toLocaleLowerCase("ru-RU").startsWith(CUSTOM_COLLABORATION_PREFIX));
  return (
    <fieldset className="collaboration-picker">
      <legend>{legend}</legend>
      <p>{description}</p>
      <div className="collaboration-picker__options">
        {options.map((option) => {
          const selected = value.includes(option.key);
          return <button aria-pressed={selected} className={selected ? "collaboration-option collaboration-option--selected" : "collaboration-option"} disabled={!selected && value.length >= 4} key={option.key} onClick={() => toggle(option.key)} type="button">{selected && <Icon name="check" size={14} />}{option.label}</button>;
        })}
        {customValues.map((item) => {
          const label = collaborationValueLabel(item, options);
          return <button aria-label={`Удалить «${label}»`} aria-pressed={true} className="collaboration-option collaboration-option--selected collaboration-option--custom" key={item} onClick={() => toggle(item)} type="button">{label}<Icon name="close" size={13} /></button>;
        })}
      </div>
      <div className="collaboration-picker__custom">
        <label htmlFor={customInputId}>Свой вариант</label>
        <div className="collaboration-picker__custom-row">
          <input id={customInputId} maxLength={64} placeholder={customPlaceholder} value={customValue} onChange={(event) => { setCustomValue(event.target.value); setCustomError(undefined); }} onKeyDown={(event) => { if (event.key === "Enter") { event.preventDefault(); addCustom(); } }} />
          <button className="secondary secondary--fit" disabled={!customValue.trim() || value.length >= 4} onClick={addCustom} type="button"><Icon name="plus" size={16} />Добавить</button>
        </div>
      </div>
      {customError && <small className="collaboration-picker__error" role="alert">{customError}</small>}
      <small>{value.length} из 4 вариантов · заполнять необязательно · свой вариант — до 4 слов</small>
    </fieldset>
  );
}

function PublicMemberDetail({ member, onBack }: { member: PublicMemberProfile; onBack: () => void }) {
  const telegramUrl = member.username ? `https://t.me/${encodeURIComponent(member.username.replace(/^@/, ""))}` : undefined;
  return <section className="page detail-page member-detail"><button className="back" onClick={onBack} type="button"><Icon name="arrow" />Назад</button><MemberAvatar member={member} large /><span className="eyebrow">Участник ITAM</span><h1>{member.display_name}</h1>{member.educational_group && <p className="member-detail__group">Группа {member.educational_group}</p>}{member.bio && <p className="body-copy preline">{member.bio}</p>}{(member.looking_for.length > 0 || member.can_help_with.length > 0) && <div className="member-collaboration-detail">{member.looking_for.length > 0 && <section><strong>Ищу в ITAM</strong><div className="collaboration-badges">{member.looking_for.map((tag) => <span className="collaboration-badge collaboration-badge--looking" key={tag.key}>{tag.label}</span>)}</div></section>}{member.can_help_with.length > 0 && <section><strong>Могу помочь с</strong><div className="collaboration-badges">{member.can_help_with.map((tag) => <span className="collaboration-badge collaboration-badge--help" key={tag.key}>{tag.label}</span>)}</div></section>}</div>}{member.communication_topics.length > 0 && <><SectionHeading title="Можно пообщаться о" /><div className="tag-list member-tags">{member.communication_topics.map((topic) => <span key={topic}>{topic}</span>)}</div></>}{member.club_positions.length > 0 && <><SectionHeading title="В клубах" /><div className="member-position-list">{member.club_positions.map((position) => <div className="member-position" key={`${position.club_id}-${position.title}`}>{position.logo_url ? <img src={position.logo_url} alt="" loading="lazy" /> : <span><Icon name="users" /></span>}<div><strong>{position.club_title}</strong><small>{position.title}</small></div></div>)}</div></>}{member.achievements.length > 0 && <><SectionHeading title="Достижения" /><div className="achievement-grid">{member.achievements.map((achievement) => <article className="achievement-card" key={achievement.slug}>{achievement.image_url && <img src={achievement.image_url} alt="" loading="lazy" />}<strong>{achievement.title}</strong>{achievement.has_levels && <small className="achievement-card__level">Уровень {achievement.level}{achievement.level_label ? ` · ${achievement.level_label}` : ""}</small>}{achievement.description && <p>{achievement.description}</p>}{achievement.reason && <small className="achievement-card__reason">{achievement.reason}</small>}</article>)}</div></>}{telegramUrl && <a className="primary primary--fit member-contact" href={telegramUrl} target="_blank" rel="noopener noreferrer"><Icon name="send" />Написать в Telegram</a>}</section>;
}

function PublicMemberCard({ member, lookingFor, canHelpWith, onOpen }: { member: PublicMemberSummary; lookingFor: string; canHelpWith: string; onOpen: () => void }) {
  const lookingTag = member.looking_for.find((tag) => tag.key === lookingFor) || member.looking_for[0];
  const helpTag = member.can_help_with.find((tag) => tag.key === canHelpWith) || member.can_help_with[0];
  return <button className="member-card" onClick={onOpen} type="button"><MemberAvatar member={member} /><span className="member-card__identity"><strong>{member.display_name}</strong><small>{member.educational_group ? `Группа ${member.educational_group}` : member.username ? `@${member.username}` : "Участник ITAM"}</small>{member.club_positions.length > 0 && <span className="member-card__position">{member.club_positions[0].title} · {member.club_positions[0].club_title}</span>}{(lookingTag || helpTag) && <span className="member-card__collaboration">{lookingTag && <span className="collaboration-badge collaboration-badge--looking"><small>Ищу</small>{lookingTag.label}</span>}{helpTag && <span className="collaboration-badge collaboration-badge--help"><small>Помогу с</small>{helpTag.label}</span>}</span>}{member.communication_topics.length > 0 && <span className="tag-list member-card__tags">{member.communication_topics.slice(0, 2).map((topic) => <span key={topic}>{topic}</span>)}</span>}</span><Icon className="member-card__chevron" name="chevron" size={16} /></button>;
}

function PeopleView({ onDetailChange }: { onDetailChange: (open: boolean) => void }) {
  const [query, setQuery] = useState("");
  const [members, setMembers] = useState<PublicMemberSummary[]>([]);
  const [facets, setFacets] = useState<CollaborationFacets>({ looking_for: [], can_help_with: [] });
  const [lookingFor, setLookingFor] = useState("");
  const [canHelpWith, setCanHelpWith] = useState("");
  const [filtersOpen, setFiltersOpen] = useState(false);
  const [selected, setSelected] = useState<PublicMemberProfile>();
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string>();

  useEffect(() => {
    let active = true;
    void api.memberFacets()
      .then((items) => { if (active) setFacets(items); })
      .catch(() => undefined);
    return () => { active = false; };
  }, []);

  useEffect(() => {
    let active = true;
    const timer = window.setTimeout(() => {
      setLoading(true);
      void api.members(query.trim(), lookingFor, canHelpWith)
        .then((items) => { if (active) { setMembers(items); setError(undefined); } })
        .catch((reason) => { if (active) setError(reason instanceof Error ? reason.message : "Не удалось найти участников"); })
        .finally(() => { if (active) setLoading(false); });
    }, 180);
    return () => { active = false; window.clearTimeout(timer); };
  }, [canHelpWith, lookingFor, query]);

  useEffect(() => {
    onDetailChange(Boolean(selected));
    return () => onDetailChange(false);
  }, [onDetailChange, selected]);

  useEffect(() => {
    if (!selected) return;
    return acquireTelegramBackButton(() => setSelected(undefined));
  }, [selected]);

  const openMember = async (userId: number) => {
    try {
      setSelected(await api.member(userId));
      void api.track("member_profile_opened", "member", userId);
      window.scrollTo(0, 0);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Не удалось открыть профиль");
    }
  };

  const activeFilterCount = Number(Boolean(lookingFor)) + Number(Boolean(canHelpWith));
  const hasSearch = Boolean(query.trim() || activeFilterCount);
  const lookingOptions = facets.looking_for.filter((item) => item.count > 0 || item.key === lookingFor);
  const helpOptions = facets.can_help_with.filter((item) => item.count > 0 || item.key === canHelpWith);
  const resetFilters = () => { setLookingFor(""); setCanHelpWith(""); };

  if (selected) return <PublicMemberDetail member={selected} onBack={() => setSelected(undefined)} />;
  return (
    <section className="page people-page">
      <div className="page-title"><span className="eyebrow">Сообщество ITAM</span><h1>Найдите своих</h1><p>Ищите одногруппников, участников клубов и людей с похожими интересами</p></div>
      <label className="search-field"><Icon name="search" /><span className="visually-hidden">Поиск участников</span><input type="search" value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Имя, группа, клуб или интерес" /></label>
      <p className="directory-privacy-note"><Icon name="lock" size={16} />Здесь видны только участники, которые сами открыли профиль</p>
      <div className="member-filter-toolbar">
        <button aria-expanded={filtersOpen} className={activeFilterCount ? "member-filter-trigger member-filter-trigger--active" : "member-filter-trigger"} onClick={() => setFiltersOpen((value) => !value)} type="button"><span><Icon name="search" size={18} /><span><strong>Подобрать по запросу</strong><small>Кого ищут и с чем готовы помочь</small></span></span><span>{activeFilterCount || <Icon name="chevron" size={16} />}</span></button>
        {activeFilterCount > 0 && <button className="text-action" onClick={resetFilters} type="button">Сбросить</button>}
      </div>
      {filtersOpen && <div className="member-filter-panel">{lookingOptions.length > 0 && <section><div><strong>Ищут в ITAM</strong><small>Людей для общения, учёбы и проектов</small></div><div className="chips member-filter-chips">{lookingOptions.map((item) => <button aria-pressed={lookingFor === item.key} className={lookingFor === item.key ? "chip chip--active" : "chip"} key={item.key} onClick={() => { setLookingFor((value) => value === item.key ? "" : item.key); hapticSelection(); }} type="button">{item.label}<span>{item.count}</span></button>)}</div></section>}{helpOptions.length > 0 && <section><div><strong>Могут помочь с</strong><small>Опыт и навыки участников</small></div><div className="chips member-filter-chips">{helpOptions.map((item) => <button aria-pressed={canHelpWith === item.key} className={canHelpWith === item.key ? "chip chip--active" : "chip"} key={item.key} onClick={() => { setCanHelpWith((value) => value === item.key ? "" : item.key); hapticSelection(); }} type="button">{item.label}<span>{item.count}</span></button>)}</div></section>}{lookingOptions.length === 0 && helpOptions.length === 0 && <p className="member-filter-empty">Плашки появятся, когда участники укажут их в анкете профиля.</p>}</div>}
      {error && <p className="form-message error-text" role="alert">{error}</p>}
      <SectionHeading title={hasSearch ? "Результаты" : "Участники"} caption={`${members.length} ${pluralize(members.length, "профиль", "профиля", "профилей")}`} />
      {loading ? <LoadingState label="Ищем участников…" /> : <div className="member-grid">{members.map((member) => <PublicMemberCard canHelpWith={canHelpWith} key={member.user_id} lookingFor={lookingFor} member={member} onOpen={() => void openMember(member.user_id)} />)}</div>}
      {!loading && members.length === 0 && <EmptyState icon="search" title={hasSearch ? "Никого не нашли" : "Открытых профилей пока нет"} text={hasSearch ? "Измените запрос или сбросьте фильтры." : "Каталог наполнится, когда участники подтвердят видимость профиля."} action={activeFilterCount > 0 ? <button className="secondary secondary--fit" onClick={resetFilters} type="button">Сбросить фильтры</button> : undefined} />}
    </section>
  );
}

type MentorshipQuestion = {
  id: string;
  kind: "area" | "text" | "single" | "multi";
  label: string;
  hint?: string;
  placeholder?: string;
  options?: readonly string[];
  other?: boolean;
  otherInput?: boolean;
  condition?: { choice: string; placeholder: string };
  example?: string;
};

const mentorshipGoals: { id: string; label: string; questions: MentorshipQuestion[] }[] = [
  { id: "choice", label: "Выбор между вариантами", questions: [
    { id: "c1", kind: "area", label: "Между чем выбираешь?", placeholder: "Опиши варианты, между которыми колеблешься", example: "c1" },
    { id: "c2", kind: "area", label: "Что уже знаешь про каждый вариант?", placeholder: "Что читал, с кем говорил, что пробовал", example: "c2" },
    { id: "c3", kind: "multi", label: "Что мешает решить самому?", hint: "Можно несколько", options: ["Мало понимаю рынок", "Не знаю, моё ли это", "Слишком много информации", "Другое"], other: true }
  ] },
  { id: "plan", label: "План на ближайшие месяцы", questions: [
    { id: "p1", kind: "area", label: "К чему план?", hint: "Роль или направление и срок", placeholder: "Куда хочешь прийти и к какому сроку", example: "p1" },
    { id: "p3", kind: "area", label: "Что уже сделано к этой цели?", placeholder: "Где ты сейчас на пути к цели", example: "p3" },
    { id: "p2", kind: "single", label: "Сколько времени в неделю готов вкладывать?", options: ["До 3 часов", "3–6 часов", "6–10 часов", "Больше 10 часов"] }
  ] },
  { id: "review", label: "Разбор моего плана", questions: [
    { id: "r1", kind: "area", label: "Вставь план или ссылку на него", placeholder: "Текст плана или ссылка на Notion, Google Docs" },
    { id: "r2", kind: "area", label: "В чём сомневаешься или что смущает?", placeholder: "Что в плане вызывает вопросы", example: "r2" }
  ] },
  { id: "topic", label: "Разобраться в теме", questions: [
    { id: "t1", kind: "area", label: "В чём хочешь разобраться?", placeholder: "Тема, технология или область", example: "t1" },
    { id: "t2", kind: "area", label: "Что уже понятно, а что нет?", placeholder: "Где начинается путаница", example: "t2" }
  ] },
  { id: "qs", label: "Ответы на конкретные вопросы", questions: [
    { id: "q1", kind: "area", label: "Твои вопросы", hint: "Списком, каждый с новой строки", placeholder: "1. …\n2. …", example: "q1" },
    { id: "q2", kind: "multi", label: "Зачем тебе ответы?", hint: "Можно несколько", options: ["Стажировка или работа", "Выбор направления", "Свой проект", "Учёба"], otherInput: true }
  ] },
  { id: "mock", label: "Мок-собеседование", questions: [
    { id: "m1", kind: "text", label: "На какую позицию готовишься?", hint: "Роль и уровень", placeholder: "Роль и уровень", example: "m1" },
    { id: "m2", kind: "single", label: "Есть ли реальное собеседование впереди?", options: ["Да, уже назначено", "Откликаюсь, жду приглашений", "Нет, тренируюсь заранее"], condition: { choice: "Да, уже назначено", placeholder: "Компания и дата" } },
    { id: "m3", kind: "multi", label: "Какой этап хочешь прогнать?", hint: "Можно несколько", options: ["Алгоритмы / live-coding", "Техническое по стеку", "System design", "Кейс (для продакта или аналитика)", "Поведенческое / HR", "Не знаю, как оно устроено"] },
    { id: "m4", kind: "text", label: "Резюме или ссылка на него", hint: "Ментору проще собрать вопросы под тебя", placeholder: "Ссылка на резюме" }
  ] },
  { id: "own", label: "Напишу свой вариант", questions: [
    { id: "o1", kind: "area", label: "Что должно получиться?", placeholder: "Опиши результат, после которого запрос можно считать закрытым", example: "o1" }
  ] },
  { id: "unsure", label: "Пока не знаю", questions: [
    { id: "u1", kind: "area", label: "Что сейчас непонятно или беспокоит?", placeholder: "Что крутится в голове, когда думаешь про учёбу и работу", example: "u1" },
    { id: "u2", kind: "area", label: "Куда хочешь в идеале?", placeholder: "Кем видишь себя через год-два", example: "u2" }
  ] }
];

const mentorshipCourses = ["1 курс", "2 курс", "3 курс", "4 курс", "Магистратура", "Выпускник"];
const mentorshipFormats = ["Встреча вживую", "Созвон", "Переписка или голосовые", "Не важно"];
const mentorshipExperienceTopics = ["Учёба", "Самообучение и курсы", "Олимпиады", "Хакатоны", "Свои проекты", "Работа или стажировка", "Опыт вне IT"];

type MentorshipExamplePool = { pat?: readonly string[]; s?: readonly string[]; m?: readonly string[]; l?: readonly string[] };

const mentorshipExamplePools: Record<string, MentorshipExamplePool> = {
  exp: {
    pat:['m','l'],
    m:['Python на уровне ЕГЭ, программировал Arduino, на фрилансе делал дизайн карточек для маркетплейсов','Два года олимпиадного программирования на C++, дошёл до регионального этапа','Прошёл половину курса по аналитике в Яндекс Практикуме, SQL пишу уверенно','Кроме школьной информатики пока ничего, зато год работал бариста и вёл смены'],
    l:['Python уверенно: писал парсеры и Telegram-бота, им пользуются 30 человек. Git знаю на базовом уровне, с базами данных почти не работал','На хакатоне ITAM делал бэкенд на FastAPI и базу на PostgreSQL, фронт делали другие. До вуза два года спортпрога','Полгода работаю в поддержке в IT-компании: разбираю логи и пишу SQL-запросы. Хочу перейти в разработку, сам учу Java','В IT только школьная информатика, но три года вела паблик про кино: 5 тысяч подписчиков, сама делала дизайн и аналитику']
  },
  c1: {
    s:['Бэкенд или продакт','Go или Java','ML или аналитика','Учёба или работа'],
    m:['Go, Java или остаться на Python','Идти на стажировку сейчас или после второго курса','Бросать ли подработку ради учёбы'],
    l:['Позвали на стажировку в банк, а я хотел в продуктовую компанию. Идти сейчас или ждать весеннего отбора?','Нравится и дизайн, и фронтенд. Не понимаю, во что вкладываться, чтобы через год найти работу']
  },
  c2: {
    s:['Почти ничего','Читал Хабр','Смотрел пару видео','Спрашивал друзей'],
    m:['Друг работает бэкендером, рассказывал про задачи','Прошёл вводные курсы по обоим'],
    l:['Про аналитику смотрел видео и пробовал SQL, про ML знаю только то, что там много математики']
  },
  p1: {
    s:['Стажировка летом','Первый оффер','Поступить в ШАД','Джун к выпуску'],
    m:['Стажировка в Яндексе летом','2–3 проекта в портфолио к весне','Первая подработка до зимы'],
    l:['К концу семестра понять, моё ли вообще анализ данных, и если да, сделать первый проект','Срок не знаю, но хочу за этот год начать зарабатывать на коде хотя бы немного']
  },
  t1: {
    s:['Бэкенд целиком','Как устроен деплой','Базы данных','Что такое микросервисы'],
    m:['Как связаны фронт, бэк и база данных','Чем Docker отличается от Kubernetes'],
    l:['Прошёл школу разработки, но в голове каша из терминов: хочу понять, как всё связано в реальном проекте']
  },
  t2: {
    s:['Синтаксис понятен','Путаюсь в терминах','Не понимаю сети'],
    m:['Код писать умею, архитектуру не понимаю','По отдельности понятно, вместе нет'],
    l:['Сервис на Flask написал сам, а что происходит, когда он попадает на сервер, уже не понимаю']
  },
  p3: {
    s:['Пока ничего','Решаю LeetCode','Составил резюме'],
    m:['Прошёл два собеса, жду финал','Откликнулся в пять компаний'],
    l:['Сделал учебный проект на Django и решил сотню задач на LeetCode, но на отклики пока тишина']
  },
  r2: {
    s:['Слишком много тем','Не успеваю','Порядок тем'],
    m:['Не уверен, что успею к лету','Нужны ли алгоритмы для бэкенда?'],
    l:['План собран из роадмапа на GitHub, но непонятно, что реально спрашивают на стажировках, а что можно пропустить']
  },
  q1: {
    s:['Нужен ли английский?','Что учить первым?','Сколько платят стажёрам?'],
    m:['Как выглядит тестовое в Т-Банк?','Считаются ли пет-проекты опытом?'],
    l:['Как совмещать работу с учёбой на втором курсе и не вылететь? Реально ли это с нашим расписанием?']
  },
  m1: {
    s:['Стажёр-аналитик','Джун на Go','Стажёр QA','Стажёр-продакт'],
    m:['Стажёр-аналитик в Т-Банк','Джун iOS, первое собеседование в жизни','Отбор в летнюю школу после тестового'],
    l:['Пока хочу понять, как вообще проходят собесы, чтобы весной не растеряться на первом настоящем']
  },
  o1: {
    s:['Понять, куда расти','Разбор резюме','Совет по проекту'],
    m:['Разобрать резюме перед откликами','Понять, стоит ли идти в олимпиадное'],
    l:['Чтобы кто-то посмотрел мой пет-проект и сказал, что в нём не так с точки зрения продакшена']
  },
  u2: {
    s:['Пока не знаю','В геймдев','В аналитику'],
    m:['Делать то, чем пользуются люди','Кем-то вроде аналитика, но это неточно'],
    l:['Хочу работу, где видно результат: написал, и через неделю этим пользуются. Направление пока не важно']
  },
  u1: {
    s:['Не понимаю, куда расти','Боюсь не найти работу','Нет прогресса'],
    m:['Не понимаю, заменит ли ИИ джунов','Все уже на стажировках, а я нет','Учусь, но не вижу, зачем'],
    l:['Слышу, что ИИ скоро будет писать код сам, и не понимаю, есть ли смысл дальше учиться программированию']
  }
};

function buildMentorshipExampleFrames(pool: MentorshipExamplePool): string[][] {
  const pattern = pool.pat ?? ["sss", "sm", "l"];
  const index = { s: 0, m: 0, l: 0 };
  const count = Math.max(3, pool.s?.length ?? 0, (pool.m?.length ?? 0) * pattern.length, (pool.l?.length ?? 0) * pattern.length);
  return Array.from({ length: count }, (_, frame) => [...pattern[frame % pattern.length]].map((size) => {
    const key = size as "s" | "m" | "l";
    const examples = pool[key] ?? [];
    const value = examples[index[key] % examples.length];
    index[key] += 1;
    return value;
  }).filter((value): value is string => Boolean(value)));
}

function MentorshipExamples({ poolKey }: { poolKey: string }) {
  const pool = mentorshipExamplePools[poolKey];
  const frames = useMemo(() => pool ? buildMentorshipExampleFrames(pool) : [], [pool]);
  const [active, setActive] = useState(0);
  const [reducedMotion, setReducedMotion] = useState(false);
  const stageRef = useRef<HTMLDivElement>(null);

  useLayoutEffect(() => {
    const stage = stageRef.current;
    if (!stage) return;
    const elements = Array.from(stage.children) as HTMLElement[];
    const measure = () => {
      const height = Math.max(0, ...elements.map((element) => element.scrollHeight));
      if (height) stage.style.height = `${height}px`;
    };
    measure();
    const observer = typeof ResizeObserver === "undefined" ? undefined : new ResizeObserver(measure);
    elements.forEach((element) => observer?.observe(element));
    window.addEventListener("resize", measure);
    let mounted = true;
    void document.fonts?.ready.then(() => { if (mounted) measure(); });
    return () => {
      mounted = false;
      observer?.disconnect();
      window.removeEventListener("resize", measure);
    };
  }, [frames]);

  useEffect(() => {
    const preference = window.matchMedia("(prefers-reduced-motion: reduce)");
    const update = () => setReducedMotion(preference.matches);
    update();
    if (preference.addEventListener) {
      preference.addEventListener("change", update);
      return () => preference.removeEventListener("change", update);
    }
    preference.addListener(update);
    return () => preference.removeListener(update);
  }, []);

  useEffect(() => {
    if (reducedMotion || frames.length < 2) return;
    const timer = window.setInterval(() => {
      if (document.visibilityState !== "hidden") setActive((current) => (current + 1) % frames.length);
    }, 4200);
    return () => window.clearInterval(timer);
  }, [frames.length, reducedMotion]);

  if (!frames.length) return null;
  return <div className="mentorship-examples" aria-label="Примеры ответов">
    <span className="mentorship-examples__label">Например:</span>
    <div className="mentorship-examples__stage" ref={stageRef}>
      {frames.map((frame, index) => <div className={index === active ? "mentorship-examples__frame mentorship-examples__frame--active" : "mentorship-examples__frame"} aria-hidden={index !== active} key={index}>
        {frame.map((example, item) => <span className="mentorship-examples__item" key={`${item}-${example}`}>{example}</span>)}
      </div>)}
    </div>
  </div>;
}

function MentorshipRequestForm({ mentor, existing, visitId, onCreated, onWithdrawn }: { mentor?: Mentor; existing?: MentorshipRequest; visitId: string; onCreated: (item: MentorshipRequest) => void; onWithdrawn: (requestId: number) => void }) {
  const [course, setCourse] = useState("");
  const [experience, setExperience] = useState("");
  const [goalId, setGoalId] = useState("");
  const [answers, setAnswers] = useState<Record<string, string>>({});
  const [selections, setSelections] = useState<Record<string, string[]>>({});
  const [extra, setExtra] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string>();
  const trackedFields = useRef(new Set<string>());
  const openedTargets = useRef(new Set<string>());
  const formRef = useRef<HTMLFormElement>(null);
  const selectedGoal = mentorshipGoals.find((item) => item.id === goalId);

  const changeAnswer = (id: string, value: string) => setAnswers((current) => ({ ...current, [id]: value }));
  const changeSelection = (id: string, value: string, multiple: boolean) => setSelections((current) => {
    const previous = current[id] ?? [];
    return { ...current, [id]: multiple ? previous.includes(value) ? previous.filter((item) => item !== value) : [...previous, value] : [value] };
  });
  const questionAnswer = (question: MentorshipQuestion) => {
    if (question.kind === "area" || question.kind === "text") return (answers[question.id] ?? "").trim();
    const selected = (selections[question.id] ?? []).map((choice) => {
      if (question.other && choice === "Другое") return (answers[`${question.id}-other`] ?? "").trim() || choice;
      if (question.condition?.choice === choice) {
        const detail = (answers[`${question.id}-condition`] ?? "").trim();
        return detail ? `${choice}: ${detail}` : choice;
      }
      return choice;
    });
    if (question.otherInput && (answers[`${question.id}-free`] ?? "").trim()) selected.push(answers[`${question.id}-free`].trim());
    return selected.join(", ");
  };

  const activeStatuses = ["submitted", "matching", "contacted", "accepted"];
  const active = existing ? activeStatuses.includes(existing.status) : false;
  const recent = existing ? Date.now() - Date.parse(existing.created_at) < 7 * 24 * 60 * 60 * 1000 : false;
  const sameTarget = existing
    ? mentor
      ? existing.mentor_id === mentor.id
      : existing.mentor_id === null
    : false;
  const formAvailable = !(existing && (active || (existing.status !== "withdrawn" && recent)));
  const targetKey = mentor?.slug || "matching";
  const analyticsProperties = { visit_id: visitId, matching: !mentor, ...(mentor ? { mentor_slug: mentor.slug } : {}) };
  const trackFormOpened = () => {
    if (!formAvailable || openedTargets.current.has(targetKey)) return;
    openedTargets.current.add(targetKey);
    void api.track("mentorship_form_opened", "mentor", mentor?.id, { properties: analyticsProperties });
  };
  useEffect(() => {
    const element = formRef.current;
    if (!formAvailable || !element) return;
    if (!("IntersectionObserver" in window)) { trackFormOpened(); return; }
    const observer = new IntersectionObserver((entries) => {
      if (entries.some((entry) => entry.isIntersecting)) {
        trackFormOpened();
        observer.disconnect();
      }
    });
    observer.observe(element);
    return () => observer.disconnect();
  }, [formAvailable, targetKey, visitId, mentor?.id]);
  const trackFormElement = (target: EventTarget | null) => {
    if (!(target instanceof Element)) return;
    const field = target.closest("[data-analytics-field]")?.getAttribute("data-analytics-field");
    if (!field || trackedFields.current.has(field)) return;
    trackFormOpened();
    trackedFields.current.add(field);
    void api.track("mentorship_form_interacted", "mentor", mentor?.id, {
      properties: { ...analyticsProperties, form_element: field }
    });
  };
  const withdrawExisting = async () => {
    if (!existing) return;
    setBusy(true);
    setMessage(undefined);
    try {
      await api.withdrawMentorshipRequest(existing.id);
      onWithdrawn(existing.id);
      hapticNotification("success");
    } catch (reason) {
      setMessage(reason instanceof Error ? reason.message : "Не удалось отозвать заявку");
    } finally {
      setBusy(false);
    }
  };
  if (existing && active && sameTarget) {
    return <div className="mentorship-status-card"><span className="mentorship-status-card__icon"><Icon name="check" /></span><div><strong>Заявка отправлена</strong><p>Координатор программы получил запрос и свяжется с тобой в Telegram. Статус заявки также отображается в профиле.</p></div></div>;
  }
  if (existing && (active || (existing.status !== "withdrawn" && recent))) {
    const availableAt = new Date(Date.parse(existing.created_at) + 7 * 24 * 60 * 60 * 1000);
    const availableLabel = new Intl.DateTimeFormat("ru-RU", { day: "numeric", month: "long", hour: "2-digit", minute: "2-digit" }).format(availableAt);
    return <div className="mentorship-status-card"><span className="mentorship-status-card__icon"><Icon name="clock" /></span><div><strong>{active ? "Сначала завершите текущий запрос" : `Новая заявка — после ${availableLabel}`}</strong><p>{active ? "Лучше сосредоточиться на одном диалоге: так проще применить обратную связь и понять, что действительно помогает. Если хочешь выбрать другого ментора, отзови текущую заявку." : "Небольшая пауза поможет спокойно осмыслить рекомендации и точнее сформулировать следующий запрос."}</p>{existing.mentor_name && <small>Текущая заявка: {existing.mentor_name}</small>}{active && <button className="secondary secondary--fit" disabled={busy} onClick={() => void withdrawExisting()} type="button">{busy ? "Отзываем…" : "Отозвать текущую заявку"}</button>}{message && <p className="form-message error-text" role="alert">{message}</p>}</div></div>;
  }

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (!experience.trim() || !selectedGoal) return;
    const goal = [
      `Результат после работы с ментором: ${selectedGoal.label}`,
      ...selectedGoal.questions.map((question) => {
        const answer = questionAnswer(question);
        return answer ? `${question.label}\n${answer}` : "";
      }).filter(Boolean)
    ].join("\n\n");
    const context = [
      course ? `Курс: ${course}` : "",
      `Опыт:\n${experience.trim()}`,
      extra.trim() ? `Что-то ещё:\n${extra.trim()}` : ""
    ].filter(Boolean).join("\n\n");
    const preferredFormat = (selections.format ?? []).join(", ");
    // Notifications show at most 1500 characters from each text field.
    if (goal.length > 1500 || context.length > 1500 || preferredFormat.length > 256) {
      setMessage("Сократи ответы: текст запроса и блок с опытом должны быть не длиннее 1500 символов каждый.");
      return;
    }
    setBusy(true);
    setMessage(undefined);
    try {
      const created = await api.submitMentorshipRequest({ mentor_id: mentor?.id ?? null, goal, context, preferred_format: preferredFormat, visit_id: visitId });
      onCreated(created);
      setMessage("Заявка отправлена. Статус появится в профиле.");
      hapticNotification("success");
    } catch (reason) {
      setMessage(reason instanceof Error ? reason.message : "Не удалось отправить заявку");
    } finally {
      setBusy(false);
    }
  };

  return <form ref={formRef} className="mentorship-form" onSubmit={(event) => void submit(event)}
    onFocusCapture={(event) => { if (event.target.matches("input, textarea, select")) trackFormElement(event.target); }}
    onClickCapture={(event) => { if (event.target instanceof Element && event.target.closest("button[data-analytics-field]")) trackFormElement(event.target); }}>
    <div className="mentorship-explainer"><Icon name="clock" /><span><strong>Это заявка, а не автоматическая бронь</strong><small>Она появится у координатора программы. Координатор согласует запрос с ментором и свяжется с тобой в Telegram; статус будет виден в профиле.</small></span></div>
    <div className="eyebrow">О тебе</div>
    <div role="group" aria-label="Курс"><strong className="mentorship-question-title">Курс</strong><div className="chips mentorship-choice-list">{mentorshipCourses.map((item) => <button key={item} type="button" data-analytics-field="course" aria-pressed={course === item} className={course === item ? "chip chip--active" : "chip"} onClick={() => setCourse(item)}>{item}</button>)}</div></div>
    <div>
      <label htmlFor="mentorship-experience">Твой опыт *<small className="inline-hint">По нему ментор поймёт твой уровень и не начнёт с азов или, наоборот, со сложного. Расскажи обо всём, что было, даже если это не IT</small></label>
      <div className="inline-hint">Можно рассказать про:</div>
      <div className="chips mentorship-choice-list">{mentorshipExperienceTopics.map((topic) => <button key={topic} type="button" data-analytics-field="experience" aria-pressed={experience.includes(`${topic}:`)} className={experience.includes(`${topic}:`) ? "chip chip--active" : "chip"} onClick={() => setExperience((current) => current.includes(`${topic}:`) ? current : `${current.trimEnd()}${current.trim() ? "\n" : ""}${topic}: `)}>{`+ ${topic}`}</button>)}</div>
      <textarea id="mentorship-experience" className="mentorship-experience-input" data-analytics-field="experience" required value={experience} onChange={(event) => setExperience(event.target.value)} placeholder="Что умеешь и что делал сам" />
      <MentorshipExamples poolKey="exp" />
    </div>
    <div className="eyebrow">Запрос</div>
    <div role="group" aria-label="Какой результат ты хочешь получить после работы с ментором?"><strong className="mentorship-question-title">Какой результат ты хочешь получить после работы с ментором? *</strong><div className="inline-hint">Выбери главное</div><div className="chips mentorship-choice-list">{mentorshipGoals.map((item) => <button key={item.id} type="button" data-analytics-field="goal" aria-pressed={goalId === item.id} className={goalId === item.id ? "chip chip--active" : "chip"} onClick={() => { if (goalId === item.id) return; setGoalId(item.id); setAnswers({}); setSelections((current) => ({ format: current.format ?? [] })); }}>{item.label}</button>)}</div></div>
    {selectedGoal?.questions.map((question) => <div key={question.id} role={question.options ? "group" : undefined} aria-label={question.options ? question.label : undefined}>
      {question.options ? <><strong className="mentorship-question-title">{question.label}</strong>{question.hint && <div className="inline-hint">{question.hint}</div>}<div className="chips mentorship-choice-list">{question.options.map((option) => <button key={option} type="button" data-analytics-field={question.id} aria-pressed={(selections[question.id] ?? []).includes(option)} className={(selections[question.id] ?? []).includes(option) ? "chip chip--active" : "chip"} onClick={() => changeSelection(question.id, option, question.kind === "multi")}>{option}</button>)}</div>
        {question.other && (selections[question.id] ?? []).includes("Другое") && <label className="mentorship-followup">Что именно?<input data-analytics-field={`${question.id}-other`} value={answers[`${question.id}-other`] ?? ""} onChange={(event) => changeAnswer(`${question.id}-other`, event.target.value)} placeholder="Что именно?" /></label>}
        {question.condition && (selections[question.id] ?? []).includes(question.condition.choice) && <label className="mentorship-followup">Компания и дата<input data-analytics-field={`${question.id}-condition`} value={answers[`${question.id}-condition`] ?? ""} onChange={(event) => changeAnswer(`${question.id}-condition`, event.target.value)} placeholder={question.condition.placeholder} /></label>}
        {question.otherInput && <label className="mentorship-followup">Другое<input data-analytics-field={`${question.id}-free`} value={answers[`${question.id}-free`] ?? ""} onChange={(event) => changeAnswer(`${question.id}-free`, event.target.value)} placeholder="Другое: напиши своё" /></label>}
      </> : <><label>{question.label}{question.hint && <small className="inline-hint">{question.hint}</small>}{question.kind === "area" ? <textarea data-analytics-field={question.id} value={answers[question.id] ?? ""} onChange={(event) => changeAnswer(question.id, event.target.value)} placeholder={question.placeholder} /> : <input data-analytics-field={question.id} value={answers[question.id] ?? ""} onChange={(event) => changeAnswer(question.id, event.target.value)} placeholder={question.placeholder} />}</label>{question.example && <MentorshipExamples poolKey={question.example} />}</>}
    </div>)}
    {selectedGoal && <div role="group" aria-label="Как удобнее общаться?"><strong className="mentorship-question-title">Как удобнее общаться?</strong><div className="inline-hint">Можно несколько</div><div className="chips mentorship-choice-list">{mentorshipFormats.map((item) => <button key={item} type="button" data-analytics-field="format" aria-pressed={(selections.format ?? []).includes(item)} className={(selections.format ?? []).includes(item) ? "chip chip--active" : "chip"} onClick={() => changeSelection("format", item, true)}>{item}</button>)}</div></div>}
    <label>Что-то ещё?<small className="inline-hint">О чём важно знать ментору</small><textarea data-analytics-field="extra" value={extra} onChange={(event) => setExtra(event.target.value)} /></label>
    <button className="primary" disabled={busy || !experience.trim() || !selectedGoal} type="submit"><Icon name="send" />{busy ? "Отправляем…" : mentor ? "Отправить запрос" : "Отправить заявку на подбор"}</button>
    {message && <p className="form-message" role="status">{message}</p>}
  </form>;
}

function MentorsView({ onDetailChange }: { onDetailChange: (open: boolean) => void }) {
  const visitId = useRef(`m${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`).current;
  const sectionTracked = useRef(false);
  const [mentors, setMentors] = useState<MentorSummary[]>([]);
  const [requests, setRequests] = useState<MentorshipRequest[]>([]);
  const [selected, setSelected] = useState<Mentor>();
  const [query, setQuery] = useState("");
  const [specialty, setSpecialty] = useState<string>();
  const [showMatching, setShowMatching] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string>();
  const [openingMentorId, setOpeningMentorId] = useState<number>();
  const mentorRequestRef = useRef(0);

  useEffect(() => () => { mentorRequestRef.current += 1; }, []);

  useEffect(() => {
    if (sectionTracked.current) return;
    sectionTracked.current = true;
    void api.track("mentorship_section_opened", "mentorship", undefined, { properties: { visit_id: visitId } });
  }, [visitId]);

  useEffect(() => {
    void api.mentors()
      .then(setMentors)
      .catch((reason) => setError(reason instanceof Error ? reason.message : "Не удалось загрузить менторов"))
      .finally(() => setLoading(false));
    void api.mentorshipRequests()
      .then(setRequests)
      .catch(() => undefined);
  }, []);

  useEffect(() => {
    if (!selected && !showMatching) return;
    return acquireTelegramBackButton(() => { setSelected(undefined); setShowMatching(false); });
  }, [selected, showMatching]);

  useEffect(() => {
    if (!selected && !showMatching) return;
    const root = document.documentElement;
    const previousBehavior = root.style.scrollBehavior;
    root.style.scrollBehavior = "auto";
    window.scrollTo(0, 0);
    root.style.scrollBehavior = previousBehavior;
  }, [selected?.id, showMatching]);

  useEffect(() => {
    onDetailChange(Boolean(selected || showMatching));
    return () => onDetailChange(false);
  }, [onDetailChange, selected, showMatching]);

  const blockingRequest = () => requests.find((item) => ["submitted", "matching", "contacted", "accepted"].includes(item.status)) || requests.find((item) => item.status !== "withdrawn" && Date.now() - Date.parse(item.created_at) < 7 * 24 * 60 * 60 * 1000);
  const registerRequest = (item: MentorshipRequest) => setRequests((items) => [item, ...items.filter((current) => current.id !== item.id)]);
  const registerWithdrawal = (requestId: number) => setRequests((items) => items.map((item) => item.id === requestId ? { ...item, status: "withdrawn" } : item));
  const openMentor = async (mentor: MentorSummary, index: number) => {
    const requestId = ++mentorRequestRef.current;
    setOpeningMentorId(mentor.id);
    setError(undefined);
    try {
      const item = await api.mentor(mentor.id);
      if (mentorRequestRef.current !== requestId) return;
      setSelected(item);
      void api.track("mentor_opened", "mentor", mentor.id, {
        properties: { visit_id: visitId, mentor_slug: mentor.slug, card_position: index + 1 }
      });
    } catch (reason) {
      if (mentorRequestRef.current === requestId) {
        setError(reason instanceof Error ? reason.message : "Не удалось открыть карточку ментора");
      }
    } finally {
      if (mentorRequestRef.current === requestId) setOpeningMentorId(undefined);
    }
  };

  if (selected) {
    return <section className="page detail-page mentor-detail"><button className="back" onClick={() => setSelected(undefined)} type="button"><Icon name="arrow" />Все менторы</button><MentorAvatar mentor={selected} large /><span className="eyebrow">ITAM Alumni · Ментор</span><h1>{selected.display_name}</h1><div className="tag-list">{selected.specialties.map((item) => <span key={item}>{item}</span>)}</div><StatusPill tone={selected.availability_status === "closed" ? "neutral" : "success"}>{selected.availability_status === "open" ? "Принимает заявки" : selected.availability_status === "limited" ? "Количество мест ограничено" : "Новые заявки закрыты"}</StatusPill>{selected.bio && <><SectionHeading title="О менторе" /><p className="body-copy preline">{selected.bio}</p></>}{selected.work_experience && <><SectionHeading title="Опыт" /><p className="body-copy preline">{selected.work_experience}</p></>}{selected.help_topics && <><SectionHeading title="С чем поможет" /><p className="body-copy preline">{selected.help_topics}</p></>}{selected.audiences && <p className="mentor-audience"><Icon name="users" /><span><strong>Для кого</strong>{selected.audiences}</span></p>}{selected.formats.length > 0 && <div className="tag-list">{selected.formats.map((item) => <span key={item}>{item}</span>)}</div>}{selected.availability_status !== "closed" && <><SectionHeading title="Сформулируйте запрос" caption="Заявку сначала получит координатор программы" /><MentorshipRequestForm mentor={selected} existing={blockingRequest()} visitId={visitId} onCreated={registerRequest} onWithdrawn={registerWithdrawal} /></>}<div className="link-list">{selected.links.map((link) => <a className="link-button" href={link.url} key={link.url} rel="noopener noreferrer" target="_blank"><span>{link.label}</span><Icon name="external" /></a>)}{selected.source_url && <a className="secondary-source-link" href={selected.source_url} rel="noopener noreferrer" target="_blank">Архивная страница на info.itatmisis.ru <Icon name="external" size={14} /></a>}</div></section>;
  }

  if (showMatching) {
    return <section className="page detail-page"><button className="back" onClick={() => setShowMatching(false)} type="button"><Icon name="arrow" />Каталог менторов</button><span className="eyebrow">Подбор с координатором</span><h1>Поможем выбрать ментора</h1><p className="body-copy">Опишите задачу, а команда программы предложит подходящего специалиста</p><MentorshipRequestForm existing={blockingRequest()} visitId={visitId} onCreated={registerRequest} onWithdrawn={registerWithdrawal} /></section>;
  }

  const specialties = Array.from(new Set(mentors.flatMap((item) => item.specialties))).sort((left, right) => left.localeCompare(right, "ru")).slice(0, 16);
  const normalizedQuery = query.trim().toLocaleLowerCase("ru");
  const visible = mentors.filter((item) => (!specialty || item.specialties.includes(specialty)) && (!normalizedQuery || `${item.display_name} ${item.headline} ${item.specialties.join(" ")}`.toLocaleLowerCase("ru").includes(normalizedQuery)));

  return <section className="page"><div className="page-title"><span className="eyebrow">ITAM Alumni</span><h1>Найдите своего ментора</h1><p>Выпускники помогают с карьерой, технологиями и выбором профессионального трека</p></div><button className="matching-card" type="button" onClick={() => setShowMatching(true)}><span><small>Не знаете, кого выбрать?</small><strong>Опишите запрос — мы подберём</strong></span><Icon name="chevron" /></button><label className="search-field"><Icon name="search" /><span className="visually-hidden">Поиск ментора</span><input type="search" value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Имя или направление" /></label><div className="chips" role="group" aria-label="Специализации менторов"><button aria-pressed={!specialty} className={!specialty ? "chip chip--active" : "chip"} onClick={() => setSpecialty(undefined)} type="button">Все</button>{specialties.map((item) => <button aria-pressed={specialty === item} className={specialty === item ? "chip chip--active" : "chip"} onClick={() => setSpecialty(item)} type="button" key={item}>{item}</button>)}</div>{error && <p className="form-message error-text" role="alert">{error}</p>}<SectionHeading title="Менторы" caption={`${visible.length} ${pluralize(visible.length, "специалист", "специалиста", "специалистов")}`} />{loading ? <LoadingState label="Загружаем менторов…" /> : <div className="mentor-grid">{visible.map((mentor, index) => <button className="mentor-card" disabled={openingMentorId === mentor.id} type="button" key={mentor.id} onClick={() => void openMentor(mentor, index)}><MentorAvatar mentor={mentor} /><span className="mentor-card__identity"><strong>{mentor.display_name}</strong><small>{mentor.headline}</small><span className="tag-list mentor-card__tags">{mentor.specialties.slice(0, 4).map((item) => <span key={item}>{item}</span>)}</span></span><span className={`availability-dot availability-dot--${mentor.availability_status}`} aria-label={mentor.availability_status === "closed" ? "Заявки закрыты" : "Принимает заявки"} /><span className="mentor-card__more">Подробнее <Icon name="chevron" size={16} /></span></button>)}</div>}{!loading && !visible.length && <EmptyState icon="search" title="Ментор не найден" text="Попробуйте другое направление или оставьте заявку на подбор" />}</section>;
}

function KnowledgeView({ initialArticleId, onDetailChange }: { initialArticleId?: number; onDetailChange: (open: boolean) => void }) {
  const [mode, setMode] = useState<"catalog" | "mentors" | "people">("catalog");
  const [detailOpen, setDetailOpen] = useState(false);
  useEffect(() => onDetailChange(detailOpen), [detailOpen, onDetailChange]);
  useEffect(() => () => onDetailChange(false), [onDetailChange]);
  return <div className="knowledge-hub">{!detailOpen && <div className="view-switch-sticky"><div className="view-switch view-switch--three" role="tablist" aria-label="Раздел возможностей"><button role="tab" aria-selected={mode === "catalog"} className={mode === "catalog" ? "view-switch__item view-switch__item--active" : "view-switch__item"} onClick={() => { setMode("catalog"); setDetailOpen(false); hapticSelection(); }} type="button"><Icon name="compass" />Витрина</button><button role="tab" aria-selected={mode === "mentors"} className={mode === "mentors" ? "view-switch__item view-switch__item--active" : "view-switch__item"} onClick={() => { setMode("mentors"); setDetailOpen(false); hapticSelection(); }} type="button"><Icon name="users" />Менторы</button><button role="tab" aria-selected={mode === "people"} className={mode === "people" ? "view-switch__item view-switch__item--active" : "view-switch__item"} onClick={() => { setMode("people"); setDetailOpen(false); hapticSelection(); }} type="button"><Icon name="search" />Люди</button></div></div>}{mode === "catalog" ? <KnowledgeCatalog initialArticleId={initialArticleId} onOpenMentors={() => { setMode("mentors"); setDetailOpen(false); }} onDetailChange={setDetailOpen} /> : mode === "mentors" ? <MentorsView onDetailChange={setDetailOpen} /> : <PeopleView onDetailChange={setDetailOpen} />}</div>;
}

function ProfileView({ user, events, creditSummary: sharedCreditSummary, onOpen, onProfileSaved, onCredit, attendanceLocation, onAttendanceNavigate }: { attendanceLocation?: AttendanceLocation; onAttendanceNavigate: (location: AttendanceLocation) => void; user: User; events: EventSummary[]; creditSummary?: CreditSummary; onOpen: (event: EventSummary) => void; onProfileSaved: (profile: User["profile"]) => void; onCredit: (startNew?: boolean | 'trial') => void }) {
  const [localCreditSummary, setLocalCreditSummary] = useState<CreditSummary>();
  const creditSummary = sharedCreditSummary ?? localCreditSummary;
  useEffect(() => {
    if (sharedCreditSummary !== undefined) return;
    let active = true;
    creditApi<CreditSummary>('/selection-summary').then(v => { if (active) setLocalCreditSummary(v); }).catch(() => undefined);
    return () => { active = false; };
  }, [sharedCreditSummary]);
  const [activity, setActivity] = useState<MyActivity>();
  const [achievements, setAchievements] = useState<PublicAchievement[]>([]);
  const [profile, setProfile] = useState(user.profile);
  const [error, setError] = useState<string>();
  const [loading, setLoading] = useState(true);
  const [mentorshipRequests, setMentorshipRequests] = useState<MentorshipRequest[]>([]);
  const [withdrawingRequestId, setWithdrawingRequestId] = useState<number>();
  const [privacyRequests, setPrivacyRequests] = useState<PrivacyRequest[]>([]);
  const [appealOccurrenceId, setAppealOccurrenceId] = useState("");
  const [appealManualMode, setAppealManualMode] = useState(false);
  const [appealMessage, setAppealMessage] = useState("");
  const [appealBusy, setAppealBusy] = useState(false);
  const [appealStatus, setAppealStatus] = useState<string>();
  const [publicSaving, setPublicSaving] = useState(false);
  const appealOccurrenceOptions = useMemo(
    () => buildAppealOccurrenceOptions({
      attended: activity?.attended,
      planned: activity?.planned,
      catalog: events
    }),
    [activity, events]
  );
  const telegramName = [user.first_name, user.last_name].filter(Boolean).join(" ");
  const [profileName, setProfileName] = useState(user.profile.public_name || telegramName);
  const [profileFio, setProfileFio] = useState(user.profile.fio || "");
  const [profileGroup, setProfileGroup] = useState(user.profile.educational_group || "");
  const [profileBio, setProfileBio] = useState(user.profile.bio || "");
  const [profileTopics, setProfileTopics] = useState(user.profile.communication_topics.join(", "));
  const [profileLookingFor, setProfileLookingFor] = useState(user.profile.looking_for || []);
  const [profileCanHelpWith, setProfileCanHelpWith] = useState(user.profile.can_help_with || []);
  const [collaborationFacets, setCollaborationFacets] = useState<CollaborationFacets>({ looking_for: [], can_help_with: [] });
  const [profileAlumni, setProfileAlumni] = useState(user.profile.is_alumni);
  const [profileSaving, setProfileSaving] = useState(false);
  const [feedbackType, setFeedbackType] = useState<UserFeedback["feedback_type"]>("feedback");
  const [feedbackMessage, setFeedbackMessage] = useState("");
  const [feedbackStatus, setFeedbackStatus] = useState<string>();
  const [feedbackSending, setFeedbackSending] = useState(false);

  useEffect(() => {
    let active = true;
    void Promise.allSettled([
      within(api.activity()),
      within(api.myAchievements()),
      within(api.mentorshipRequests()),
      within(api.privacyRequests())
    ]).then(([activityItems, achievementItems, requestItems, privacyItems]) => {
      if (!active) return;
      if (activityItems.status === "fulfilled") setActivity(activityItems.value);
      if (achievementItems.status === "fulfilled") setAchievements(achievementItems.value);
      if (requestItems.status === "fulfilled") setMentorshipRequests(requestItems.value);
      if (privacyItems.status === "fulfilled") setPrivacyRequests(privacyItems.value);
      const results = [activityItems, achievementItems, requestItems, privacyItems];
      const failed = results.filter((result) => result.status === "rejected").length;
      if (failed > 0) setError(failed === results.length ? "Не удалось загрузить профиль" : "Часть данных профиля временно недоступна");
    }).finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, []);

  useEffect(() => {
    let active = true;
    void api.memberFacets()
      .then((items) => { if (active) setCollaborationFacets(items); })
      .catch(() => undefined);
    return () => { active = false; };
  }, []);

  const createAttendanceAppeal = async (event: React.FormEvent) => {
    event.preventDefault();
    if (appealBusy || !appealOccurrenceId || appealMessage.trim().length < 5) return;
    setAppealBusy(true);
    setAppealStatus(undefined);
    setError(undefined);
    try {
      const created = await api.createPrivacyRequest(
        "attendance_appeal",
        Number(appealOccurrenceId),
        appealMessage.trim()
      );
      setPrivacyRequests((items) => [created, ...items]);
      setAppealOccurrenceId("");
      setAppealManualMode(false);
      setAppealMessage("");
      setAppealStatus("Апелляция отправлена. Организаторы проверят обращение и обновят статус ниже.");
      hapticNotification("success");
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Не удалось отправить апелляцию");
      hapticNotification("error");
    } finally {
      setAppealBusy(false);
    }
  };

  const togglePublic = async () => {
    if (publicSaving) return;
    setPublicSaving(true);
    try {
      const updated = await api.updateProfile({ public_profile: !profile.public_profile });
      setProfile(updated);
      onProfileSaved(updated);
      setError(undefined);
      hapticNotification("success");
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Не удалось сохранить настройку");
    } finally {
      setPublicSaving(false);
    }
  };

  const withdrawMentorshipRequest = async (requestId: number) => {
    if (withdrawingRequestId === requestId) return;
    setWithdrawingRequestId(requestId);
    setError(undefined);
    try {
      await api.withdrawMentorshipRequest(requestId);
      setMentorshipRequests((items) => items.map((request) => request.id === requestId ? { ...request, status: "withdrawn" } : request));
      hapticNotification("success");
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Не удалось отозвать заявку");
      hapticNotification("error");
    } finally {
      setWithdrawingRequestId((current) => current === requestId ? undefined : current);
    }
  };

  const saveDirectoryProfile = async (event: React.FormEvent) => {
    event.preventDefault();
    setProfileSaving(true);
    try {
      const updated = await api.updateProfile({
        public_name: profileName.trim() || null,
        fio: profileFio.trim() || null,
        educational_group: profileGroup.trim() || null,
        bio: profileBio.trim() || null,
        communication_topics: profileTopics.split(",").map((topic) => topic.trim()).filter(Boolean).slice(0, 20),
        looking_for: profileLookingFor,
        can_help_with: profileCanHelpWith,
        is_alumni: profileAlumni
      });
      setProfile(updated);
      onProfileSaved(updated);
      setError(undefined);
      hapticNotification("success");
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Не удалось сохранить профиль");
    } finally {
      setProfileSaving(false);
    }
  };

  const submitFeedback = async (event: React.FormEvent) => {
    event.preventDefault();
    setFeedbackSending(true);
    setFeedbackStatus(undefined);
    try {
      await api.submitFeedback(feedbackType, feedbackMessage.trim());
      void api.track("feedback_submitted", "user_feedback", undefined, { action: feedbackType });
      setFeedbackMessage("");
      setFeedbackStatus("Спасибо! Сообщение отправлено команде ITAM.");
      hapticNotification("success");
    } catch (reason) {
      setFeedbackStatus(reason instanceof Error ? reason.message : "Не удалось отправить сообщение. Попробуй ещё раз.");
      hapticNotification("error");
    } finally {
      setFeedbackSending(false);
    }
  };


  const displayName = profile.public_name || telegramName;
  if (attendanceLocation) return (
    <ChunkErrorBoundary key={attendanceLocation.kind} section="personal_attendance" title="Не удалось загрузить посещения">
      <Suspense fallback={<LoadingState label="Загружаем посещения…" />}>
        <PersonalAttendance location={attendanceLocation} onNavigate={onAttendanceNavigate} onBack={() => window.history.back()} />
      </Suspense>
    </ChunkErrorBoundary>
  );
  return (
    <section className="page profile-page">
      <div className="profile-hero"><div className="avatar" aria-hidden="true">{displayName.trim().slice(0, 1).toUpperCase()}{user.photo_url && <img src={user.photo_url} alt="" loading="eager" decoding="async" referrerPolicy="no-referrer" onError={(event) => { event.currentTarget.style.display = "none"; }} />}</div><div><span className="eyebrow">{profile.is_alumni ? "Выпускник ITAM" : "Профиль участника"}</span><h1>{displayName}</h1>{profile.educational_group && <p>Группа {profile.educational_group}</p>}</div></div>
      <section className="profile-credit-card" aria-labelledby="profile-credit-title">
        <div className="profile-credit-card__intro"><span className="profile-credit-card__icon"><Icon name="trophy" /></span><div><h2 id="profile-credit-title">Перезачёт предметов</h2><p>{creditSummary?.available ? `Можно выбрать предметы по достижениям: ${creditSummary.available}.` : creditSummary?.pending ? `Ожидают подтверждения комиссии: ${creditSummary.pending}.` : 'Загрузите результат соревнования и подтверждающие материалы.'}</p></div></div>
        <div className="profile-credit-card__actions">{!!creditSummary?.available && <button className="primary" type="button" onClick={() => onCredit()}>Выбрать предметы ({creditSummary.available})</button>}{creditSummary?.accepting !== false && <button className={creditSummary?.available ? "secondary" : "primary"} type="button" onClick={() => onCredit(true)}><Icon name="plus" />Подать достижение</button>}<button className="secondary" type="button" onClick={() => onCredit()}>Мои заявки</button>{creditSummary?.trial_available && <button className="secondary" type="button" onClick={() => onCredit('trial')}>🧪 Тест выбора предметов</button>}</div>
      </section>
      <nav className="profile-attendance-nav" aria-label="Мои посещения"><button className="profile-attendance-link" type="button" onClick={() => onAttendanceNavigate({ kind: 'events' })}><Icon name="calendar" /><span><strong>Посещения мероприятий</strong><small>Мероприятия, на которых вы отметились</small></span><Icon name="chevron" size={18} /></button><button className="profile-attendance-link" type="button" onClick={() => onAttendanceNavigate({ kind: 'courses' })}><Icon name="book" /><span><strong>Посещения курсов</strong><small>Курсы и даты посещённых занятий</small></span><Icon name="chevron" size={18} /></button></nav>
      {error && <p className="form-message error-text" role="alert">{error}</p>}
      {loading && <LoadingState label="Загружаем профиль…" />}
      {achievements.length > 0 && <><SectionHeading title="Мои достижения" caption={`${achievements.length} ${pluralize(achievements.length, "ачивка", "ачивки", "ачивок")}`} /><div className="achievement-grid">{achievements.map((achievement) => <article className="achievement-card" key={achievement.slug}>{achievement.image_url && <img src={achievement.image_url} alt="" loading="lazy" />}<strong>{achievement.title}</strong>{achievement.has_levels && <small className="achievement-card__level">Уровень {achievement.level}{achievement.level_label ? ` · ${achievement.level_label}` : ""}</small>}{achievement.description && <p>{achievement.description}</p>}{achievement.reason && <small className="achievement-card__reason">{achievement.reason}</small>}</article>)}</div></>}
      <div className="privacy-card privacy-card--profile-visibility"><span className="privacy-card__icon"><Icon name="users" /></span><div><strong>Публичный профиль</strong><p>Показывать профиль в поиске участников и на страницах клубов.</p></div><button className={`switch ${profile.public_profile ? "switch--on" : ""}`} type="button" role="switch" aria-label="Публичный профиль" aria-checked={profile.public_profile} disabled={publicSaving} onClick={() => void togglePublic()}><span /></button></div>
      <details className="profile-editor"><summary><span><strong>Анкета профиля</strong><small>Имя, группа, интересы и плашки для знакомств</small></span><Icon name="chevron" size={17} /></summary><form onSubmit={(event) => void saveDirectoryProfile(event)}><label className="checkbox-label option-card"><input type="checkbox" checked={profileAlumni} onChange={(event) => setProfileAlumni(event.target.checked)} /><span><strong>Я выпускник</strong><small>Студенческие массовые уведомления отключатся. Сервисные сообщения по вашим записям сохранятся.</small></span></label><label>Имя в профиле<input maxLength={256} value={profileName} onChange={(event) => setProfileName(event.target.value)} placeholder={telegramName} autoComplete="nickname" /><small>Это имя видят другие участники в профиле и поиске. Можно указать псевдоним.</small></label><label>ФИО<input maxLength={256} value={profileFio} onChange={(event) => setProfileFio(event.target.value)} placeholder="Фамилия, имя и отчество (если есть)" autoComplete="name" /><small>Для организаторов и списков посещаемости. Другие участники не увидят ваше ФИО.</small></label><label>Учебная группа<input maxLength={100} value={profileGroup} onChange={(event) => setProfileGroup(event.target.value)} placeholder="Например, БИВТ-24-1" /></label><label>Коротко о себе<textarea maxLength={2000} value={profileBio} onChange={(event) => setProfileBio(event.target.value)} placeholder="Чем занимаетесь и с какими вопросами к вам можно обратиться" /></label><label>Интересы и темы<input maxLength={500} value={profileTopics} onChange={(event) => setProfileTopics(event.target.value)} placeholder="Python, дизайн, стажировки — через запятую" /><small>По этим темам вас смогут найти другие участники.</small></label><CollaborationPicker legend="Ищу в ITAM" description="Покажем эти запросы заметными плашками в каталоге." customPlaceholder="Например, фотографа" options={collaborationFacets.looking_for} value={profileLookingFor} onChange={setProfileLookingFor} /><CollaborationPicker legend="Могу помочь с" description="Другие участники смогут найти вас по опыту и навыкам." customPlaceholder="Например, видеомонтажом" options={collaborationFacets.can_help_with} value={profileCanHelpWith} onChange={setProfileCanHelpWith} /><button className="secondary" disabled={profileSaving} type="submit"><Icon name="check" />{profileSaving ? "Сохраняем…" : "Сохранить анкету"}</button></form></details>
      {mentorshipRequests.length > 0 && <><SectionHeading title="Менторская программа" caption="Твои заявки" /><div className="mentorship-request-list">{mentorshipRequests.map((item) => <div className="mentorship-request-row" key={item.id}><span className="mentorship-status-card__icon"><Icon name={item.status === "accepted" || item.status === "completed" ? "check" : "clock"} /></span><span><strong>{mentorshipStatusLabels[item.status]}</strong><small>{item.mentor_name || "Подбор ментора"}</small></span>{["submitted", "matching", "contacted", "accepted"].includes(item.status) && <button disabled={withdrawingRequestId === item.id} type="button" onClick={() => void withdrawMentorshipRequest(item.id)}>{withdrawingRequestId === item.id ? "Отзываем…" : "Отозвать"}</button>}</div>)}</div></>}
      {Boolean(activity?.planned.length) && <><SectionHeading title="Ближайшие планы" caption="Бот напомнит перед началом" /><div className="stack">{activity?.planned.map((event) => <EventCard event={event} key={`planned-${event.id}`} onOpen={() => onOpen(event)} />)}</div></>}
      <details className="privacy-card privacy-card--appeal">
        <summary><strong>Оспорить посещение или баллы</strong><Icon name="chevron" size={17} /></summary>
        <form className="privacy-appeal-form" onSubmit={(event) => void createAttendanceAppeal(event)}>
          {appealOccurrenceOptions.length > 0 && (
            <label>Занятие
              <select
                value={appealManualMode ? "__manual__" : appealOccurrenceId}
                onChange={(event) => {
                  const value = event.target.value;
                  setAppealStatus(undefined);
                  if (value === "__manual__") {
                    setAppealManualMode(true);
                    setAppealOccurrenceId("");
                  } else {
                    setAppealManualMode(false);
                    setAppealOccurrenceId(value);
                  }
                }}
              >
                <option value="">Выберите занятие из списка…</option>
                {appealOccurrenceOptions.map((item) => (
                  <option key={item.id} value={String(item.id)}>
                    {item.title} · {formatDateTime(item.startsAt)} (#{item.id})
                  </option>
                ))}
                <option value="__manual__">Нужного нет в списке — ввести ID вручную</option>
              </select>
            </label>
          )}
          {(appealManualMode || appealOccurrenceOptions.length === 0) && (
            <label>ID занятия
              <input required type="number" min={1} value={appealOccurrenceId} onChange={(event) => { setAppealOccurrenceId(event.target.value); setAppealStatus(undefined); }} placeholder="Например, 142" />
              <small>ID занятия можно посмотреть в истории посещений выше или уточнить у организатора курса/события.</small>
            </label>
          )}
          <label>Что нужно проверить<textarea required minLength={5} maxLength={2000} value={appealMessage} onChange={(event) => { setAppealMessage(event.target.value); setAppealStatus(undefined); }} placeholder="Опиши посещение, начисление или отмену" /></label>
          <button className="secondary" disabled={appealBusy || !appealOccurrenceId || appealMessage.trim().length < 5} type="submit">{appealBusy ? "Отправляем…" : "Отправить апелляцию"}</button>
          {appealStatus && <p className="form-message" role="status">{appealStatus}</p>}
        </form>
        {privacyRequests.filter((item) => item.request_type === "attendance_appeal").slice(0, 3).map((item) => <small key={item.id}>Занятие {item.subject_id} · {statusLabels[item.status] || item.status}{item.resolution_note ? ` · ${item.resolution_note}` : ""}</small>)}
      </details>
      <section className="feedback-card" id="event-feedback" aria-labelledby="feedback-title">
        <div className="feedback-card__intro"><span className="feedback-card__icon"><Icon name="send" /></span><div><h2 id="feedback-title">Помоги сделать бот лучше</h2><p>Сообщения об ошибках и идеи очень важны: они помогают нам быстрее исправлять проблемы и улучшать бот.</p></div></div>
        <form className="feedback-form" onSubmit={(event) => void submitFeedback(event)}>
          <div className="feedback-type" role="group" aria-label="Тип сообщения">
            <button aria-pressed={feedbackType === "feedback"} className={feedbackType === "feedback" ? "feedback-type__button feedback-type__button--active" : "feedback-type__button"} type="button" onClick={() => { setFeedbackType("feedback"); setFeedbackStatus(undefined); }}>Поделиться идеей</button>
            <button aria-pressed={feedbackType === "bug_report"} className={feedbackType === "bug_report" ? "feedback-type__button feedback-type__button--active" : "feedback-type__button"} type="button" onClick={() => { setFeedbackType("bug_report"); setFeedbackStatus(undefined); }}>Сообщить об ошибке</button>
          </div>
          <label>{feedbackType === "bug_report" ? "Что произошло?" : "Что можно улучшить?"}<textarea required minLength={3} maxLength={4000} value={feedbackMessage} onChange={(event) => { setFeedbackMessage(event.target.value); setFeedbackStatus(undefined); }} placeholder={feedbackType === "bug_report" ? "Опиши, что произошло, чего ты ожидал и как повторить ошибку" : "Расскажи об идее или впечатлении от бота"} /><small>{feedbackMessage.length} / 4000</small></label>
          <button className="primary" disabled={feedbackSending || feedbackMessage.trim().length < 3} type="submit"><Icon name="send" />{feedbackSending ? "Отправляем…" : "Отправить команде"}</button>
          {feedbackStatus && <p className="form-message" role="status">{feedbackStatus}</p>}
        </form>
      </section>
    </section>
  );
}

function VisibilityGate({ user, onComplete }: { user: User; onComplete: (profile: User["profile"]) => void }) {
  const [publicProfile, setPublicProfile] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();

  const save = async (value: boolean) => {
    setBusy(true);
    setError(undefined);
    try {
      const profile = await api.decideProfileVisibility(value);
      onComplete(profile);
      hapticNotification("success");
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Не удалось сохранить выбор");
      hapticNotification("error");
    } finally {
      setBusy(false);
    }
  };

  return <main className="visibility-gate"><div className="visibility-gate__panel"><BrandLogo /><span className="eyebrow">Сообщество начинается со знакомства</span><h1>Найдите своих в ITAM</h1><p className="visibility-gate__lead">Открытый профиль помогает одногруппникам и участникам клубов находить вас по группе, курсу и интересам, видеть достижения и понимать, о чём с вами можно пообщаться.</p><div className="visibility-benefits"><span><Icon name="users" /><span><strong>Свои люди рядом</strong><small>Одногруппники, участники клубов и направлений</small></span></span><span><Icon name="search" /><span><strong>Поиск по интересам</strong><small>Темы, обучение и опыт, которыми вы готовы делиться</small></span></span><span><Icon name="trophy" /><span><strong>Достижения и вклад</strong><small>Ачивки и должности в командах клубов</small></span></span></div><button aria-checked={publicProfile} className={`visibility-choice${publicProfile ? " visibility-choice--selected" : ""}`} onClick={() => setPublicProfile((value) => !value)} role="switch" type="button"><span><strong>Показывать мой профиль участникам ITAM</strong><small>Только согласившиеся пользователи появляются в поиске</small></span><span className={`switch ${publicProfile ? "switch--on" : ""}`} aria-hidden="true"><span /></span></button><p className="visibility-gate__note"><Icon name="lock" size={15} />Выбор можно изменить в профиле в любой момент.</p>{error && <p className="form-message error-text" role="alert">{error}</p>}<div className="visibility-gate__actions"><button className="primary" disabled={busy} onClick={() => void save(publicProfile)} type="button">{busy ? "Сохраняем…" : "Продолжить"}</button>{publicProfile && <button className="ghost-button" disabled={busy} onClick={() => void save(false)} type="button">Оставить профиль закрытым</button>}</div><small className="visibility-gate__identity">Вы вошли как {user.profile.public_name || [user.first_name, user.last_name].filter(Boolean).join(" ")}</small></div></main>;
}

function ConsentGate({
  onComplete,
  onSessionExpired
}: {
  onComplete: () => Promise<void>;
  onSessionExpired: () => void;
}) {
  const [checked, setChecked] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();
  const [sessionExpired, setSessionExpired] = useState(false);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (!checked || busy) return;
    setBusy(true);
    setError(undefined);
    try {
      await onComplete();
      hapticNotification("success");
    } catch (reason) {
      if (reason instanceof ApiError && reason.status === 401) {
        setSessionExpired(true);
        setError("Сессия устарела. Закройте приложение и откройте его снова кнопкой в боте");
      } else {
        setError("Не получилось сохранить согласие. Попробуйте снова");
      }
      hapticNotification("error");
    } finally {
      setBusy(false);
    }
  };

  return (
    <main className="visibility-gate consent-gate">
      <div className="visibility-gate__panel consent-gate__panel">
        <BrandLogo />
        <span className="eyebrow">Перед началом</span>
        <h1>Согласие на обработку персональных данных</h1>
        <p className="visibility-gate__lead">
          Пожалуйста, ознакомьтесь с документом. Согласие нужно для работы бота и приложения.
        </p>
        <form onSubmit={(event) => void submit(event)}>
          <label className={`consent-choice${checked ? " consent-choice--checked" : ""}`}>
            <input
              type="checkbox"
              checked={checked}
              onChange={(event) => setChecked(event.target.checked)}
            />
            <span>
              Я ознакомился(ась) с документом ниже и даю согласие на обработку персональных данных.
            </span>
          </label>
          <a
            className="consent-document"
            href="https://itatmisis.ru/community/legal/consent-personal-data/2026-08-26-v2"
            target="_blank"
            rel="noopener noreferrer"
          >
            <span className="consent-document__icon"><Icon name="book" /></span>
            <span><strong>Открыть документ</strong><small>Условия обработки персональных данных</small></span>
            <Icon name="chevron" size={18} />
          </a>
          <p className="visibility-gate__note"><Icon name="lock" size={15} />Согласие сохраняется с датой и версией документа.</p>
          {error && <p className="form-message error-text" role="alert">{error}</p>}
          {sessionExpired
            ? <button className="primary" onClick={onSessionExpired} type="button">Закрыть приложение</button>
            : <button className="primary" disabled={!checked || busy} type="submit">{busy ? "Сохраняем…" : "Продолжить"}</button>}
        </form>
      </div>
    </main>
  );
}

function TelegramSessionExpired({ onClose }: { onClose: () => void }) {
  return (
    <main className="state-screen">
      <div className="state-screen__icon"><Icon name="clock" size={28} /></div>
      <strong>Приложение нужно открыть снова</strong>
      <span>Закройте это окно и снова откройте Mini App кнопкой в боте</span>
      <button className="secondary secondary--fit" onClick={onClose} type="button">Закрыть приложение</button>
    </main>
  );
}

const displayChallenge = (value: AttendanceDisplaySnapshot) => value.challenge;

function AttendanceDisplayPage({ token }: { token: string }) {
  const load = useCallback((signal: AbortSignal) => api.attendanceDisplay(token, signal), [token]);
  const live = useLiveQr(token, load, displayChallenge);
  const snapshot = live.value;
  const sharedControl = new URLSearchParams(window.location.hash.slice(1)).get("control");
  const [organizerControl, setOrganizerControl] = useState<string>();
  const occurrenceId = snapshot?.schedule_label ? snapshot.occurrence_id : undefined;
  useEffect(() => {
    if (sharedControl || !occurrenceId) return;
    let current = true;
    // Existing display-only bookmarks can use the organizer's authenticated session.
    void api.scheduledCheckins(occurrenceId).then(items => {
      const item = items.find(entry => token === "schedule-" + entry.key);
      if (current && item) setOrganizerControl(new URLSearchParams(new URL(item.url).hash.slice(1)).get("control") || undefined);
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
      await api.setDisplayState(token, control, !snapshot.checkin_open, snapshot.control_version);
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

  return <main className="attendance-display-page">
    <header className="attendance-display-brand"><BrandLogo /><span>Чекин мероприятия</span></header>
    {snapshot ? <section className="attendance-display-card">
      <div className="attendance-display-heading">
        <span className="eyebrow">ITAM · чекин</span>
        <h1>{snapshot.event_title}</h1>
        {snapshot.schedule_label && <strong>{snapshot.schedule_label}</strong>}
        <p><Icon name="clock" size={18} />{formatDateTime(snapshot.starts_at)}{snapshot.place_name ? ` · ${snapshot.place_name}` : ""}</p>
      </div>
      {snapshot.schedule_label && control && <button className={snapshot.checkin_open ? "secondary" : "primary"}
        type="button" disabled={changing || !snapshot.control_version} onClick={() => void toggleCheckin()}>
        {changing ? "Сохраняем…" : snapshot.checkin_open ? "Закрыть чекин" : "Открыть чекин"}
      </button>}
      {actionError && <p role="alert">{actionError}</p>}
      {snapshot.checkin_open && snapshot.challenge && live.valid ? <>
        <div className="attendance-display-live"><span className="live-dot" />Чекин открыт{snapshot.accepting_until && " до " + formatEventTime(snapshot.accepting_until)}</div>
        <div className="attendance-display-qr"><QRCodeSVG value={`itam-checkin:${snapshot.challenge.token}`} size={520} level="M" /></div>
        <strong className="attendance-display-action">Отсканируйте QR‑код в Mini App ITAM</strong>
        <span className="attendance-display-hint">Код обновляется автоматически</span>
      </> : <div className="attendance-display-waiting">
        <span><Icon name="qr" size={42} /></span>
        <strong>{snapshot.checkin_open ? "Обновляем QR-код…" : snapshot.schedule_label ? "Чекин закрыт" : "Чекин ещё не открыт"}</strong>
        <p>{snapshot.checkin_open ? "Дождитесь нового кода. Он появится автоматически." : snapshot.schedule_label && control ? `После открытия QR-код будет доступен ${snapshot.duration_minutes} мин. Чекин можно закрыть раньше.` : "QR-код появится после запуска чекина организатором."}</p>
      </div>}
    </section> : !error && <LoadingState label="Загружаем экран чекина…" />}
    {error && <section className="attendance-display-error" role="alert"><Icon name="lock" size={28} /><strong>Не удалось обновить код</strong><p>{error}</p><button className="secondary secondary--fit" type="button" onClick={live.retry}>Повторить</button></section>}
  </main>;
}

function MiniApp() {
  const checkInGuard = useRef(createCheckInGuard());
  const [checkInNotice, setCheckInNotice] = useState<string>();
  const [creditOpen, setCreditOpen] = useState<false | 'list' | 'new' | 'trial'>(() => new URLSearchParams(location.search).get('credit') === 'trial' ? 'trial' : new URLSearchParams(location.search).has('credit') ? 'list' : false);
  const [creditSummary, setCreditSummary] = useState<CreditSummary>();
  const creditSummaryRequestRef = useRef(0);
  const [user, setUser] = useState<User>();
  const [events, setEvents] = useState<EventSummary[]>([]);
  const [eventClock, setEventClock] = useState(Date.now);
  const [courseSeries, setCourseSeries] = useState<Series[] | null>(null);
  const [courseSeriesError, setCourseSeriesError] = useState(false);
  const [courseSeriesRetryKey, setCourseSeriesRetryKey] = useState(0);
  const [homeScheduleExpanded, setHomeScheduleExpanded] = useState(false);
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
  const [eventQuery, setEventQuery] = useState("");
  const [eventFilter, setEventFilter] = useState<"all" | "open" | "limited" | "planned">("all");
  const [editing, setEditing] = useState(false);
  const tg = useMemo(() => telegram(), []);
  const initDataRef = useRef("");
  const launchHandledRef = useRef(false);
  useEffect(() => {
    if (loading) return;
    // Successful CMS auth is not a completed boot until the lazy AdminView
    // chunk has loaded and committed. Auth errors remain terminal UI states.
    if (CMS_PORTAL_MODE && user) return;
    completeBoot(Boolean(!CMS_PORTAL_MODE && (user || consentRequired)));
  }, [consentRequired, loading, user]);
  useEffect(() => {
    if (CMS_PORTAL_MODE || !user?.personal_data_consent.accepted) return;
    let active = true;
    let refreshing = false;
    const refreshExpired = () => {
      const now = Date.now();
      setEventClock(now);
      if (document.visibilityState !== "visible" || refreshing || !events.some((event) => !isCurrentEvent(event, now))) return;
      refreshing = true;
      void api.events().then((items) => { if (active) setEvents(items); })
        .catch(() => { /* Retry on the next tick; expired cards are already hidden. */ })
        .finally(() => { refreshing = false; });
    };
    const timer = window.setInterval(refreshExpired, 30_000);
    document.addEventListener("visibilitychange", refreshExpired);
    return () => { active = false; window.clearInterval(timer); document.removeEventListener("visibilitychange", refreshExpired); };
  }, [events, user?.personal_data_consent.accepted]);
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
      const value = await creditApi<CreditSummary>('/selection-summary');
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
        properties: { result: "success", channel, attendance_id: result.attendance_id,
          awarded_points: result.awarded_points, already_checked_in: result.already_checked_in }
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
  }, [markTabVisited, runCheckIn, tg]);

  useEffect(() => {
    const editableSelector = 'input, textarea, select, [contenteditable="true"]';
    let revealTimer = 0;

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
      setEditing(active instanceof HTMLElement && active.matches(editableSelector));
    };
    const handleFocusIn = (event: FocusEvent) => {
      if (!(event.target instanceof HTMLElement) || !event.target.matches(editableSelector)) return;
      setEditing(true);
      if (event.target.closest(".search-field")) scheduleSearchReveal();
    };
    const handleFocusOut = () => window.setTimeout(syncEditingState, 0);

    document.addEventListener("focusin", handleFocusIn);
    document.addEventListener("focusout", handleFocusOut);
    window.visualViewport?.addEventListener("resize", scheduleSearchReveal);
    return () => {
      window.clearTimeout(revealTimer);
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
    }
    catch (reason) { setError(reason instanceof Error ? reason.message : "Не удалось открыть событие"); }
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
  const visibleHomeEvents = homeScheduleExpanded ? displayedHomeEvents : displayedHomeEvents.slice(0, 1);
  const hiddenHomeEventsCount = Math.max(0, displayedHomeEvents.length - 1);
  const catalogEvents = currentEvents.filter((event) => event.series_id === null || myCourseIds.has(event.series_id));
  const visibleEvents = catalogEvents.filter((event) => {
    const matchesQuery = `${event.title} ${event.summary}`.toLowerCase().includes(eventQuery.trim().toLowerCase());
    return matchesQuery && (eventFilter === "all" || (eventFilter === "open" && event.participation_policy === "open") || (eventFilter === "limited" && event.participation_policy !== "open") || (eventFilter === "planned" && Boolean(event.next_occurrence?.planned)));
  });
  const canAdmin = Boolean(user?.roles.some((assignment) => assignment.role !== "media_editor") || user?.legacy_rights.length);
  const tabs: Tab[] = canAdmin ? ["today", "events", "knowledge", "profile", "admin"] : ["today", "events", "knowledge", "profile"];
  const plannedCount = currentEvents.filter((event) => event.next_occurrence?.planned).length;

  useEffect(() => { if (!CMS_PORTAL_MODE && user?.personal_data_consent.accepted) void api.track("tab_opened", "tab", tab); }, [tab, user]);

  useEffect(() => {
    const nestedViewOwnsBack = Boolean(creditOpen || selectedEvent || (tab === "knowledge" && knowledgeDetailOpen));
    const rootOwnsBack = tab !== "today" && !nestedViewOwnsBack;
    if (!rootOwnsBack) return;
    return acquireTelegramBackButton(() => {
      hapticImpact("light");
      window.history.back();
    }, tg);
  }, [creditOpen, knowledgeDetailOpen, selectedEvent, tab, tg]);

  if (loading) return <main className="state-screen state-screen--loading"><div className="brand-lockup"><BrandLogo /></div><LoadingState label="Собираем твой ITAM…" /></main>;
  const closeExpiredSession = () => {
    hapticImpact("light");
    if (tg) tg.close();
    else window.location.reload();
  };
  if (reauthRequired) return <TelegramSessionExpired onClose={closeExpiredSession} />;
  if (consentRequired || (user && !user.personal_data_consent.accepted)) return <ConsentGate onComplete={async () => {
    if (!user) {
      const session = await within(authenticate(initDataRef.current, true));
      setUser(session.user);
      setEvents(session.events);
      setApplicationsByEvent(Object.fromEntries(session.applications.map((item) => [item.event_id, item])));
      setConsentRequired(false);
      void api.track("consent_accepted", "privacy_consent", undefined, { properties: { result: "accepted" } }).catch(() => undefined);
      if (session.bootstrap_errors.includes("events")) setError("Не удалось загрузить афишу. Проверь соединение и попробуй обновить приложение.");
      return;
    }
    const consent = await within(api.acceptPersonalDataConsent());
    setUser((current) => current ? { ...current, personal_data_consent: consent } : current);
    setConsentRequired(false);
    void api.track("consent_accepted", "privacy_consent", undefined, { properties: { result: "accepted" } }).catch(() => undefined);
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
  }} onSessionExpired={closeExpiredSession} />;
  if (!user) return <main className="state-screen"><div className="state-screen__icon"><Icon name="lock" size={28} /></div><strong>{CMS_PORTAL_MODE ? "Не удалось открыть управление" : "Не удалось открыть Mini App"}</strong><span>{error}</span><button className="secondary secondary--fit" type="button" onClick={retryBoot}>Повторить</button></main>;
  if (CMS_PORTAL_MODE) return <main className="cms-portal-shell"><ChunkErrorBoundary section="cms_admin" title="Не удалось загрузить управление"><Suspense fallback={<LoadingState label="Загружаем управление…" />}><CmsAdminReady user={user} /></Suspense></ChunkErrorBoundary></main>;
  if (!user.profile.public_profile_decided) return <VisibilityGate user={user} onComplete={(profile) => setUser((current) => current ? { ...current, profile } : current)} />;

  const openCredit = (mode: false | 'list' | 'new' | 'trial', source: "today" | "profile") => {
    if (mode) {
      void api.track("academic_credit_opened", "academic_credit", undefined, {
        properties: { section: source, target_type: mode }
      }).catch(() => undefined);
    }
    setCreditOpen(mode);
  };
  const showHomeCreditBanner = Boolean(creditSummary && (creditSummary.available > 0 || creditSummary.pending > 0 || creditSummary.trial_available));
  if (creditOpen) return <ChunkErrorBoundary key={creditOpen} section="student_credit" title="Не удалось загрузить перезачёт" onClose={() => { setCreditOpen(false); void refreshCreditSummary(); }} closeLabel="← В ITAM"><Suspense fallback={<LoadingState label="Загружаем достижения…" />}><StudentCredit trial={creditOpen === 'trial'} startNew={creditOpen === 'new'} onClose={() => { setCreditOpen(false); void refreshCreditSummary(); }} /></Suspense></ChunkErrorBoundary>;
  return (
    <div className={`app-shell${editing ? " app-shell--editing" : ""}`}>
      <header className="topbar"><button className="brand-lockup" type="button" onClick={() => changeTab("today")} aria-label="На главную"><BrandLogo decorative /></button><span className="topbar__context">{tabMeta[tab].label}</span><button aria-label="Открыть сканер QR для чекина" className="scan" onClick={openScanner} type="button"><Icon name="qr" /><span>Чекин</span></button></header>
      {error && <button className="error-banner" onClick={() => setError(undefined)} type="button" role="alert"><span>{error}</span><Icon name="close" size={18} /></button>}
      {checkInNotice && <p className="form-message positive" role="status">{checkInNotice}</p>}
      <main id="main-content">
        <Activity mode={tab === "today" ? "visible" : "hidden"}>
          <section className="page hero-page">
            <div className="hero-copy"><span className="eyebrow">Моё расписание</span><AnimatedHeading onceKey="home-intro">Ближайшие события</AnimatedHeading><p>Занятия ваших курсов и мероприятия, на которые вы записались</p></div>
            {showHomeCreditBanner && creditSummary && (
              <section className="profile-credit-card" aria-labelledby="home-credit-title">
                <div className="profile-credit-card__intro">
                  <span className="profile-credit-card__icon"><Icon name="trophy" /></span>
                  <div>
                    <h2 id="home-credit-title">Перезачёт предметов</h2>
                    <p>{creditSummary.available ? `Можно выбрать предметы по достижениям: ${creditSummary.available}.` : creditSummary.pending ? `Заявки на проверке комиссии: ${creditSummary.pending}.` : "Открыт тестовый выбор предметов."}</p>
                  </div>
                </div>
                <div className="profile-credit-card__actions">
                  <button className="primary" type="button" onClick={() => openCredit(creditSummary.available ? 'list' : creditSummary.trial_available && !creditSummary.pending ? 'trial' : 'list', "today")}>
                    {creditSummary.available ? `Выбрать предметы (${creditSummary.available})` : "Открыть перезачёт"}
                  </button>
                  {creditSummary.accepting && (
                    <button className="secondary" type="button" onClick={() => openCredit('new', "today")}><Icon name="plus" />Подать достижение</button>
                  )}
                </div>
              </section>
            )}
            {courseSeries === null && !courseSeriesError && <LoadingState label="Собираем расписание…" />}
            {courseSeriesError && courseSeries === null && displayedHomeEvents.length === 0 && <EmptyState icon="calendar" title="Не удалось загрузить расписание" text="Проверьте подключение и повторите попытку" action={<button className="secondary secondary--fit" type="button" onClick={() => setCourseSeriesRetryKey((value) => value + 1)}>Повторить</button>} />}
            {courseSeries !== null && displayedHomeEvents.length === 0 && <EmptyState icon="calendar" title="Пока ничего не запланировано" text="Запишитесь на курс или мероприятие — ближайшие даты появятся здесь" action={<button className="secondary secondary--fit" type="button" onClick={() => changeTab("events")}>Открыть афишу</button>} />}
            {displayedHomeEvents.length > 0 && <>
              <SectionHeading title="Занятия и мероприятия" action={<button className="text-action" type="button" onClick={() => changeTab("events")}>Вся афиша <Icon name="chevron" size={16} /></button>} />
              <div className="stack">{visibleHomeEvents.map((event, index) => <EventCard courseRegistered={event.series_id !== null && myCourseIds.has(event.series_id)} event={event} featured={index === 0} key={event.id} onOpen={() => void openEvent(event)} />)}</div>
              {hiddenHomeEventsCount > 0 && <button aria-expanded={homeScheduleExpanded} className="secondary home-schedule-toggle" type="button" onClick={() => { setHomeScheduleExpanded((expanded) => !expanded); hapticSelection(); }}>{homeScheduleExpanded ? "Свернуть" : `Показать ещё ${hiddenHomeEventsCount}`}<Icon name="chevron" size={16} /></button>}
            </>}
          </section>
        </Activity>
        {visitedTabs.has("events") && <Activity mode={tab === "events" ? "visible" : "hidden"}>
          <section className="page">
            <div className="page-title"><span className="eyebrow">Афиша ITAM</span><h1>Мероприятия</h1><p>Лекции, курсы, клубы и большие события семестра</p></div>
            <label className="search-field"><Icon name="search" /><span className="visually-hidden">Поиск по афише</span><input type="search" value={eventQuery} onChange={(event) => setEventQuery(event.target.value)} placeholder="Поиск по названию и описанию" /></label>
              <div className="chips" role="group" aria-label="Фильтры афиши">{([['all', 'Все'], ['open', 'Без регистрации'], ['limited', 'По заявке'], ['planned', 'Мои планы']] as const).map(([id, label]) => <button aria-pressed={eventFilter === id} className={eventFilter === id ? "chip chip--active" : "chip"} type="button" key={id} onClick={() => { setEventFilter(id); hapticSelection(); }}>{label}</button>)}</div>
            <div className="results-summary"><span>{visibleEvents.length} {pluralize(visibleEvents.length, "событие", "события", "событий")}</span>{(eventFilter !== "all" || eventQuery) && <button type="button" onClick={() => { setEventFilter("all"); setEventQuery(""); }}>Сбросить</button>}</div>
            <div className="stack">{visibleEvents.map((event) => <EventCard courseRegistered={event.series_id !== null && myCourseIds.has(event.series_id)} event={event} key={event.id} onOpen={() => void openEvent(event)} />)}</div>
            {!visibleEvents.length && (catalogEvents.length === 0
              ? <EmptyState icon="calendar" title="Пока нет доступных мероприятий" text="Здесь появятся новые мероприятия и занятия курсов, на которые вы записаны" />
              : eventFilter === "planned" && !eventQuery.trim()
                ? <EmptyState icon="bell" title="В планах пока пусто" text="Откройте мероприятие и нажмите «Добавить в планы». Карточка появится здесь и в профиле, а бот напомнит перед началом" action={<button className="secondary secondary--fit" type="button" onClick={() => setEventFilter("all")}>Выбрать мероприятия</button>} />
                : <EmptyState icon="search" title="Ничего не найдено" text="Измените запрос или посмотрите все события" action={<button className="secondary secondary--fit" type="button" onClick={() => { setEventFilter("all"); setEventQuery(""); }}>Показать всё</button>} />)}
          </section>
        </Activity>}
        {visitedTabs.has("knowledge") && <Activity mode={tab === "knowledge" ? "visible" : "hidden"}><KnowledgeView initialArticleId={deepArticleId} key={knowledgeResetKey} onDetailChange={setKnowledgeDetailOpen} /></Activity>}
        {visitedTabs.has("profile") && <Activity mode={tab === "profile" ? "visible" : "hidden"}><ProfileView user={user} events={events} creditSummary={creditSummary} attendanceLocation={attendanceLocation} onAttendanceNavigate={openAttendance} onCredit={(startNew = false) => openCredit(startNew === 'trial' ? 'trial' : startNew ? 'new' : 'list', "profile")} onOpen={(event) => void openEvent(event)} onProfileSaved={(profile) => setUser((current) => current ? { ...current, profile } : current)} /></Activity>}
        {canAdmin && visitedTabs.has("admin") && <Activity mode={tab === "admin" ? "visible" : "hidden"}><ChunkErrorBoundary section="admin_view" title="Не удалось загрузить управление"><Suspense fallback={<LoadingState label="Загружаем управление…" />}><AdminView user={user} /></Suspense></ChunkErrorBoundary></Activity>}
      </main>
      <footer className="partner-footer">
        <span>При поддержке</span>
        <a href="https://timeweb.cloud/" target="_blank" rel="noopener noreferrer" aria-label="Timeweb Cloud — партнёр проекта">
          <img src={`${import.meta.env.BASE_URL}timeweb-cloud-white.svg`} alt="Timeweb Cloud" />
        </a>
      </footer>
      <MainTabbar tabs={tabs} activeTab={tab} plannedCount={plannedCount} onChange={changeTab} />
      {selectedEvent && <EventDialog key={selectedEvent.id} initialFeedbackOpen={eventFeedbackOpen} courseRegistered={selectedEvent.series_id !== null && myCourseIds.has(selectedEvent.series_id)} event={selectedEvent} user={user} tabs={tabs} activeTab={tab} plannedCount={plannedCount} onNavigate={changeTab} initialApplicationFormOpen={launchApplicationEventId() === selectedEvent.id} initialApplication={applicationsByEvent[selectedEvent.id]} onClose={closeEvent} onPlanChanged={updatePlan} onApplicationChanged={updateApplication} />}
    </div>
  );
}

function App() {
  if (ATTENDANCE_DISPLAY_TOKEN) {
    return <AttendanceDisplayPage token={ATTENDANCE_DISPLAY_TOKEN} />;
  }
  return <MiniApp />;
}

export default App;
