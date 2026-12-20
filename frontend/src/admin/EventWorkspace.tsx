import { useCallback, useEffect, useMemo, useState } from "react";
import { adminApi as api } from "./api";
import { saveBlob } from "../downloads";
import { AttendanceExportButtons } from "../AttendanceExportButtons";
import { EventPlansDialog } from "../EventPlansDialog";
import { EventRegistrationsPanel } from "../EventRegistrationsPanel";
import { RegistrationConfirmationPanel } from "../RegistrationConfirmationPanel";
import { EventAchievementPanel } from "../EventAchievementPanel";
import { MarkdownContent } from "../MarkdownContent";
import { FeedbackRatings } from "./FeedbackRatings";
import type { Application, AttendanceRecord, AttributionCatalog, BroadcastPreview, Campaign, EventDetails, EventPlan, EventSummary, UserFeedback, Series, Team } from "../types";
import { EmptyState, formatDateTime, Icon, type IconName, LoadingState, SectionHeading, StatusPill, statusLabels, registrationDeclineLabel, statusTone } from "../ui";
import { copyText, rescheduleBroadcastMessage } from "./shared";
import { OrganizerPanel } from "./OrganizerPanel";
import { ApplicationsManager } from "./ApplicationsManager";
import { EventSettingsForm, EventVisibilityControl, EventNotificationControl } from "./EventSettings";

type EventWorkspaceTab = "information" | "registrations" | "checkin" | "feedback" | "achievements" | "messages" | "reports";

type EventWorkspaceAction = "move" | "cancel" | "archive" | "delete";

export function EventWorkspace({
  event,
  campaigns,
  series,
  canWrite,
  canAttendance,
  canApplications,
  canBroadcast,
  canAchievements,
  onBack,
  onReload,
}: {
  event: EventSummary;
  campaigns: Campaign[];
  series: Series[];
  canWrite: boolean;
  canAttendance: boolean;
  canApplications: boolean;
  canBroadcast: boolean;
  canAchievements: boolean;
  onBack: () => void;
  onReload: () => void;
}) {
  const [tab, setTab] = useState<EventWorkspaceTab>("information");
  const [details, setDetails] = useState<EventDetails>();
  const [applications, setApplications] = useState<Application[]>([]);
  const [teams, setTeams] = useState<Team[]>([]);
  const [plans, setPlans] = useState<EventPlan[]>([]);
  const [attendance, setAttendance] = useState<AttendanceRecord[]>([]);
  const [feedback, setFeedback] = useState<UserFeedback[]>([]);
  const [occurrenceId, setOccurrenceId] = useState<number>();
  const [catalog, setCatalog] = useState<AttributionCatalog>();
  const [settingsRevision, setSettingsRevision] = useState(0);
  const [visited, setVisited] = useState(new Set<EventWorkspaceTab>(["information"]));
  const [feedbackLink, setFeedbackLink] = useState<string>();
  const [loadIssues, setLoadIssues] = useState<string[]>([]);
  const navigate = (next: EventWorkspaceTab) => { setTab(next); setVisited((current) => new Set([...current, next])); };
  const [plansOpen, setPlansOpen] = useState(false);
  const [loading, setLoading] = useState(true);
  const [message, setMessage] = useState<string>();
  const [action, setAction] = useState<EventWorkspaceAction>();
  const [actionBusy, setActionBusy] = useState(false);
  const [exportBusy, setExportBusy] = useState(false);
  const [moveValue, setMoveValue] = useState("");
  const [showMovedBadge, setShowMovedBadge] = useState(true);
  const [registrationLink, setRegistrationLink] = useState<string>();
  const [followupPreview, setFollowupPreview] = useState<BroadcastPreview>();
  const [rescheduleAnnouncement, setRescheduleAnnouncement] = useState<{
    message: string;
    occurrenceId: number;
    preview?: BroadcastPreview;
  }>();
  const [busyUserId, setBusyUserId] = useState<number>();
  const [campaignBusy, setCampaignBusy] = useState(false);
  const [broadcastMessage, setBroadcastMessage] = useState(
    `Спасибо за участие в «${event.title}»! Поделитесь впечатлениями — это поможет сделать следующие встречи лучше.`,
  );

  const load = useCallback(async () => {
    setLoading(true);
    setMessage(undefined);
    try {
      const eventDetails = await api.adminEvent(event.id);
      setDetails(eventDetails);
      setOccurrenceId((current) =>
        current || eventDetails.next_occurrence?.id || eventDetails.occurrences[0]?.id,
      );
      const [applicationResult, teamResult, planResult, attendanceResult, feedbackResult, achievementResult] =
        await Promise.allSettled([
          canApplications ? api.eventApplications(event.id) : Promise.resolve([]),
          canApplications ? api.eventTeams(event.id) : Promise.resolve([]),
          canApplications || canAttendance ? api.eventPlans(event.id) : Promise.resolve([]),
          canAttendance
            ? Promise.all(eventDetails.occurrences.map((item) => api.attendance(item.id))).then((items) => items.flat())
            : Promise.resolve([]),
          canApplications || canAttendance ? api.eventFeedback(event.id) : Promise.resolve([]),
          canWrite ? api.attributionCatalog() : Promise.resolve(undefined),
        ]);
      if (applicationResult.status === "fulfilled") setApplications(applicationResult.value);
      if (teamResult.status === "fulfilled") setTeams(teamResult.value);
      if (planResult.status === "fulfilled") setPlans(planResult.value);
      if (attendanceResult.status === "fulfilled") setAttendance(attendanceResult.value);
      if (feedbackResult.status === "fulfilled") setFeedback(feedbackResult.value.filter((item) => item.feedback_type === "feedback"));
      const results = [applicationResult, teamResult, planResult, attendanceResult, feedbackResult, achievementResult];
      setLoadIssues(results.flatMap((result, index) => result.status === "rejected" ? [["Заявки", "Команды", "Планы", "Посещаемость", "Обратная связь", "Справочники"][index]] : []));
      if (achievementResult.status === "fulfilled") setCatalog(achievementResult.value);
      setSettingsRevision((value) => value + 1);
    } catch (reason) {
      setMessage(reason instanceof Error ? reason.message : "Не удалось загрузить мероприятие");
    } finally {
      setLoading(false);
    }
  }, [event.id, canApplications, canAttendance, canWrite]);

  useEffect(() => { void load(); }, [load]);
  useEffect(() => {
    let active = true;
    void api.eventFeedbackLink(event.id).then((result) => { if (active) setFeedbackLink(result.url); }).catch(() => { if (active) setFeedbackLink(undefined); });
    return () => { active = false; };
  }, [event.id]);
  const saveSettings = async (updated?: EventDetails) => {
    if (updated) { setDetails(updated); setSettingsRevision((value) => value + 1); if (updated.participation_policy === "open" && tab === "registrations") navigate("information"); onReload(); }
    else await refresh();
  };

  const participants = useMemo(() => {
    const rows = new Map<number, {
      userId: number;
      name: string;
      username: string | null;
      group: string | null;
      application?: Application;
      registered: boolean;
      planned?: boolean;
      visits: AttendanceRecord[];
    }>();
    applications.forEach((application) => rows.set(application.user_id, {
      userId: application.user_id,
      name: application.form_answers.full_name || application.user_display_name || application.user_username || String(application.user_id),
      username: application.user_username,
      group: application.user_educational_group,
      application,
      registered: ["submitted", "approved", "waitlisted"].includes(application.status),
      visits: [],
    }));
    plans.forEach((plan) => {
      const row = rows.get(plan.user_id) || {
        userId: plan.user_id,
        name: plan.display_name || plan.username || String(plan.user_id),
        username: plan.username,
        group: plan.educational_group,
        registered: false,
        visits: [],
      };
      row.planned = true;
      rows.set(plan.user_id, row);
    });
    attendance.forEach((visit) => {
      const row = rows.get(visit.user_id) || {
        userId: visit.user_id,
        name: visit.display_name,
        username: visit.username,
        group: visit.educational_group,
        registered: false,
        visits: [],
      };
      row.visits.push(visit);
      rows.set(visit.user_id, row);
    });
    const teamMemberIds = new Set(teams.filter((team) => ["submitted", "approved"].includes(team.status)).flatMap((team) => team.member_user_ids));
    const plannedUserIds = new Set(plans.map((plan) => plan.user_id));
    rows.forEach((row) => {
      if (teamMemberIds.has(row.userId)) row.registered = true;
      if (plannedUserIds.has(row.userId)) row.planned = true;
    });
    return [...rows.values()].sort((left, right) => left.name.localeCompare(right.name, "ru"));
  }, [applications, attendance, plans, teams]);

  const selectedAttendance = attendance.filter(
    (item) => item.occurrence_id === occurrenceId && item.status === "confirmed",
  );
  const eligibleParticipants = participants.filter((participant) =>
    (participant.registered || participant.planned) &&
    (!participant.application || !["rejected", "withdrawn"].includes(participant.application.status)) &&
    participant.visits.some((visit) => visit.occurrence_id === occurrenceId && visit.status === "confirmed"),
  );
  const spontaneousCount = participants.filter(
    (participant) => !participant.registered && participant.visits.some((visit) => visit.status === "confirmed"),
  ).length;
  const selectedOccurrence = details?.occurrences.find((item) => item.id === occurrenceId)
    || details?.next_occurrence
    || details?.occurrences[0];

  const refresh = async (successMessage?: string) => {
    await load();
    onReload();
    if (successMessage) setMessage(successMessage);
  };

  const updateEventFromWorkspace = async (
    payload: Record<string, unknown>,
    successMessage: string,
  ) => {
    setActionBusy(true);
    setMessage(undefined);
    try {
      await api.updateEvent(event.id, payload);
      await refresh(successMessage);
    } catch (reason) {
      setMessage(reason instanceof Error ? reason.message : "Не удалось обновить мероприятие");
    } finally {
      setActionBusy(false);
    }
  };

  const copyRegistrationLink = async () => {
    setActionBusy(true);
    setMessage(undefined);
    try {
      const result = await api.eventRegistrationLink(event.id);
      setRegistrationLink(result.url);
      try {
        await copyText(result.url);
        setMessage("Ссылка на регистрацию скопирована");
      } catch {
        setMessage("Ссылка готова — скопируйте её из поля ниже");
      }
    } catch (reason) {
      setMessage(reason instanceof Error ? reason.message : "Не удалось получить ссылку");
    } finally {
      setActionBusy(false);
    }
  };

  const exportEventReport = async () => {
    setExportBusy(true);
    setMessage(undefined);
    try {
      const blob = await api.eventReportXlsx(event.id);
      const result = await saveBlob(blob, `itam-event-${event.id}-report.xlsx`);
      setMessage(
        result === "shared"
          ? "Excel-отчёт открыт в меню отправки"
          : "Excel-отчёт скачан",
      );
    } catch (reason) {
      setMessage(
        reason instanceof Error
          ? reason.message
          : "Не удалось выгрузить отчёт в Excel",
      );
    } finally {
      setExportBusy(false);
    }
  };

  const prepareMove = () => {
    if (!selectedOccurrence) return;
    const current = new Date(selectedOccurrence.starts_at);
    setMoveValue(
      new Date(current.getTime() - current.getTimezoneOffset() * 60_000)
        .toISOString()
        .slice(0, 16),
    );
    setShowMovedBadge(true);
    setAction("move");
  };

  const confirmWorkspaceAction = async () => {
    if (!action) return;
    setActionBusy(true);
    setMessage(undefined);
    try {
      if (action === "delete") {
        await api.deleteEvent(event.id);
        onReload();
        onBack();
        return;
      }
      if (action === "archive") {
        await api.updateEvent(event.id, { status: "archived" });
        onReload();
        onBack();
        return;
      }
      if (!selectedOccurrence) throw new Error("У мероприятия не найдена дата");
      if (action === "cancel") {
        await api.updateOccurrence(selectedOccurrence.id, {
          status: "cancelled",
          change_note: "Мероприятие отменено организатором",
        });
        setAction(undefined);
        await refresh("Дата отменена, подписчики получат уведомление");
        return;
      }
      const currentStart = new Date(selectedOccurrence.starts_at);
      const nextStart = new Date(moveValue);
      if (Number.isNaN(nextStart.getTime())) throw new Error("Проверьте дату и время");
      if (nextStart.getTime() === currentStart.getTime()) throw new Error("Новое время совпадает с текущим");
      const duration = new Date(selectedOccurrence.ends_at).getTime() - currentStart.getTime();
      const nextStartIso = nextStart.toISOString();
      await api.updateOccurrence(selectedOccurrence.id, {
        starts_at: nextStartIso,
        ends_at: new Date(nextStart.getTime() + duration).toISOString(),
        status: showMovedBadge ? "moved" : "scheduled",
        change_note: showMovedBadge ? "Мероприятие перенесено организатором" : null,
      }, false);
      setAction(undefined);
      if (canBroadcast) {
        setRescheduleAnnouncement({
          occurrenceId: selectedOccurrence.id,
          message: rescheduleBroadcastMessage(details || event, selectedOccurrence.starts_at, nextStartIso),
        });
        await refresh("Новое время сохранено. Рассылка ещё не отправлена.");
      } else {
        await refresh("Новое время сохранено без рассылки");
      }
    } catch (reason) {
      setMessage(reason instanceof Error ? reason.message : "Не удалось выполнить действие");
    } finally {
      setActionBusy(false);
    }
  };

  const prepareRescheduleAnnouncement = async () => {
    if (!rescheduleAnnouncement) return;
    setActionBusy(true);
    try {
      const preview = await api.broadcastPreflight("event_registrants", {
        event_id: event.id,
        occurrence_id: rescheduleAnnouncement.occurrenceId,
      });
      setRescheduleAnnouncement({ ...rescheduleAnnouncement, preview });
    } catch (reason) {
      setMessage(reason instanceof Error ? reason.message : "Не удалось проверить получателей");
    } finally {
      setActionBusy(false);
    }
  };

  const sendRescheduleAnnouncement = async () => {
    if (!rescheduleAnnouncement?.preview) return;
    setActionBusy(true);
    try {
      await api.createBroadcast({
        audience: "event_registrants",
        message: rescheduleAnnouncement.message,
        send_immediately: true,
        disable_notification: false,
        preview_id: rescheduleAnnouncement.preview.id,
      });
      setMessage(`Уведомление поставлено в очередь для ${rescheduleAnnouncement.preview.recipient_count} зарегистрированных`);
      setRescheduleAnnouncement(undefined);
    } catch (reason) {
      setMessage(reason instanceof Error ? reason.message : "Не удалось отправить уведомление");
      setRescheduleAnnouncement((current) => current ? { ...current, preview: undefined } : current);
    } finally {
      setActionBusy(false);
    }
  };

  const grantPoint = async (participant: (typeof participants)[number]) => {
    const visit = participant.visits.find((item) => item.status === "confirmed");
    if (!visit) return;
    setBusyUserId(participant.userId);
    setMessage(undefined);
    try {
      await api.grantBonus(visit.occurrence_id, participant.userId, 1, `Активность на «${event.title}»`);
      setMessage(`+1 балл начислен: ${participant.name}`);
    } catch (reason) {
      setMessage(reason instanceof Error ? reason.message : "Не удалось начислить балл");
    } finally {
      setBusyUserId(undefined);
    }
  };

  const prepareFollowup = async () => {
    if (!occurrenceId || !broadcastMessage.trim()) return;
    setCampaignBusy(true);
    setMessage(undefined);
    try {
      const preview = await api.broadcastPreflight("event_registrants", {
        event_id: event.id,
        occurrence_id: occurrenceId,
        attended_only: true,
      });
      setFollowupPreview(preview);
      setMessage(`Проверьте запуск: получателей — ${preview.recipient_count}. Пока ничего не отправлено.`);
    } catch (reason) {
      setMessage(reason instanceof Error ? reason.message : "Не удалось проверить получателей");
    } finally {
      setCampaignBusy(false);
    }
  };

  const runFollowup = async () => {
    if (!occurrenceId || !followupPreview || !broadcastMessage.trim() || !feedbackLink) return;
    setCampaignBusy(true);
    setMessage(undefined);
    try {
      await api.createBroadcast({
        audience: "event_registrants",
        message: `${broadcastMessage
          .trim()
          .replace(/&/g, "&amp;")
          .replace(/</g, "&lt;")
          .replace(/>/g, "&gt;")}\n\n<a href="${feedbackLink
          .replace(/&/g, "&amp;")
          .replace(/"/g, "&quot;")}">Заполнить форму обратной связи</a>`,
        scheduled_at: null,
        send_immediately: true,
        disable_notification: false,
        preview_id: followupPreview.id,
      });
      const recipientCount = followupPreview.recipient_count;
      setFollowupPreview(undefined);
      await load();
      setMessage(`Рассылка с формой поставлена в очередь: ${recipientCount} получателей`);
    } catch (reason) {
      setMessage(reason instanceof Error ? reason.message : "Не удалось отправить форму");
      setFollowupPreview(undefined);
    } finally {
      setCampaignBusy(false);
    }
  };

  const canRequestConfirmation = Boolean(canApplications && details
    && details.status === "published" && !details.hidden_from_public
    && details.participation_policy !== "open" && (details.capacity !== null || details.approval_required)
    && details.occurrences.some((item) => item.status !== "cancelled" && Date.parse(item.starts_at) > Date.now()));

  if (loading && !details) return <LoadingState label="Собираем страницу мероприятия…" />;
  return (
    <div className="event-workspace">
      {plansOpen && <EventPlansDialog event={event} onClose={() => setPlansOpen(false)} />}
      <button className="back" type="button" onClick={onBack}><Icon name="arrow" />К мероприятиям</button>
      <header className="event-workspace__hero">
        <div><span className="eyebrow">Администрирование мероприятия</span><h1>{details?.title || event.title}</h1>
          <p>{selectedOccurrence ? formatDateTime(selectedOccurrence.starts_at) : "Дата уточняется"}{selectedOccurrence?.place_name ? ` · ${selectedOccurrence.place_name}` : ""}</p>
          <StatusPill tone={statusTone(details?.status || event.status)}>{statusLabels[details?.status || event.status] || event.status}</StatusPill>
        </div>
        <div className="event-workspace__hero-actions">
          {canWrite && details?.status === "archived" && (
            <button className="primary" type="button" disabled={loading || actionBusy}
              onClick={() => void updateEventFromWorkspace({ status: "draft" }, "Мероприятие возвращено в черновики")}>
              <Icon name="arrow" />Вернуть из архива
            </button>
          )}
          <button className="secondary" type="button" disabled={loading} onClick={() => void refresh()}>Обновить данные</button>
        </div>
      </header>
      <nav className="event-admin-nav" aria-label="Разделы администрирования мероприятия">
        {([
          ["information", "Информация", "calendar"],
          ...(details?.participation_policy !== "open" && (canWrite || canApplications) ? [["registrations", "Регистрации", "users"]] : []),
          ...(canAttendance ? [["checkin", "Чекин", "qr"]] : []),
          ["feedback", "Обратная связь", "chart"],
          ...(canAchievements ? [["achievements", "Ачивки", "trophy"]] : []),
          ...(canBroadcast || canRequestConfirmation ? [["messages", "Сообщения", "send"]] : []),
          ...(canAttendance || canApplications ? [["reports", "Отчёты и участники", "book"]] : []),
        ] as Array<[EventWorkspaceTab, string, IconName]>).map(([id, label, icon]) => <button key={id} type="button" className={tab === id ? "event-admin-nav__item event-admin-nav__item--active" : "event-admin-nav__item"} aria-current={tab === id ? "page" : undefined} onClick={() => navigate(id)}><Icon name={icon} size={18} />{label}</button>)}
      </nav>
      {message && <p className="form-message" role="status">{message}</p>}
      {loadIssues.length > 0 && <p className="form-message error-text" role="alert">Не удалось загрузить: {loadIssues.join(", ")}. Обновите данные.</p>}
      {action && (
        <div className={`confirm-panel ${action === "delete" || action === "cancel" ? "confirm-panel--danger" : ""}`} role="alertdialog" aria-label="Подтверждение действия">
          <span className="confirm-panel__icon"><Icon name={action === "delete" ? "trash" : action === "archive" ? "archive" : action === "cancel" ? "close" : "clock"} /></span>
          <div>
            <strong>{action === "delete" ? `Удалить «${event.title}» навсегда?` : action === "archive" ? `Перенести «${event.title}» в архив?` : action === "cancel" ? `Отменить дату ${formatDateTime(selectedOccurrence?.starts_at)}?` : `Перенести дату ${formatDateTime(selectedOccurrence?.starts_at)}`}</strong>
            <p>{action === "delete" ? "Это действие нельзя отменить. Удаление сработает только при отсутствии связанных заявок, планов, чекинов, баллов и ролей." : action === "archive" ? "Мероприятие исчезнет из афиши, но заявки, планы, чекины и аналитика сохранятся." : action === "cancel" ? "Дата исчезнет из актуальной афиши, а подписчики получат уведомление." : "Продолжительность сохранится. Перед отдельной рассылкой можно будет проверить получателей и изменить текст."}</p>
            {action === "move" && <><label>Новое время начала<input type="datetime-local" required value={moveValue} onChange={(changeEvent) => setMoveValue(changeEvent.target.value)} /></label><label className="checkbox-label confirm-panel__checkbox"><input type="checkbox" checked={showMovedBadge} onChange={(changeEvent) => setShowMovedBadge(changeEvent.target.checked)} /><span>Показывать плашку «Перенесено»</span></label></>}
            <div className="confirm-panel__actions"><button className={action === "delete" || action === "cancel" ? "danger-button" : "primary primary--fit"} disabled={actionBusy} type="button" onClick={() => void confirmWorkspaceAction()}>{actionBusy ? "Сохраняем…" : action === "delete" ? "Удалить навсегда" : action === "archive" ? "Архивировать" : action === "cancel" ? "Да, отменить" : "Сохранить новое время"}</button><button className="ghost-button" disabled={actionBusy} type="button" onClick={() => setAction(undefined)}>Не менять</button></div>
          </div>
        </div>
      )}
      {rescheduleAnnouncement && (
        <div className="confirm-panel reschedule-announcement" role="alertdialog" aria-label="Уведомление о переносе">
          <span className="confirm-panel__icon"><Icon name="send" /></span>
          <div><strong>Уведомить зарегистрированных?</strong><p>Перенос уже сохранён. Текст можно изменить до отправки.</p><label>Текст уведомления<textarea maxLength={4000} rows={7} value={rescheduleAnnouncement.message} onChange={(changeEvent) => setRescheduleAnnouncement({ ...rescheduleAnnouncement, message: changeEvent.target.value, preview: undefined })} /></label>
            {rescheduleAnnouncement.preview && <div className="audience-warning"><Icon name="users" /><span><strong>{rescheduleAnnouncement.preview.recipient_count} получателей</strong><small>Рассылка ещё не отправлена</small></span></div>}
            <div className="confirm-panel__actions">{rescheduleAnnouncement.preview ? <button className="danger-button" disabled={actionBusy || !rescheduleAnnouncement.preview.recipient_count} type="button" onClick={() => void sendRescheduleAnnouncement()}>{actionBusy ? "Ставим в очередь…" : `Отправить ${rescheduleAnnouncement.preview.recipient_count} зарегистрированным`}</button> : <button className="secondary" disabled={actionBusy || !rescheduleAnnouncement.message.trim()} type="button" onClick={() => void prepareRescheduleAnnouncement()}><Icon name="users" />{actionBusy ? "Считаем…" : "Проверить получателей"}</button>}<button className="ghost-button" disabled={actionBusy} type="button" onClick={() => setRescheduleAnnouncement(undefined)}>Не отправлять</button></div>
          </div>
        </div>
      )}
      {visited.has("information") && details && <div hidden={tab !== "information"} className="event-admin-section">
        <section><h2>Информация и публикация</h2><p className="inline-hint">Описание, видимость, расписание и изменения события.</p></section>
        {canWrite ? <>
          <EventVisibilityControl event={details} onSaved={saveSettings} />
          {details.status === "draft" && <button className="primary" disabled={actionBusy} type="button" onClick={() => void updateEventFromWorkspace({ status: "published", hidden_from_public: false }, "Мероприятие опубликовано")}>Опубликовать</button>}
          {details.status === "archived" && <button type="button" disabled={actionBusy} onClick={() => void updateEventFromWorkspace({ status: "draft" }, "Мероприятие возвращено в черновики")}>Вернуть в черновики</button>}
          {canWrite && (
            <section className="event-admin-section">
              <h2>Расписание и перенос</h2>
              <div className="event-workspace__danger-content">
                {details.occurrences.length > 0 && (
                  <label>Дата для переноса или отмены<select value={occurrenceId || ""} onChange={(changeEvent) => setOccurrenceId(Number(changeEvent.target.value))}>{details.occurrences.map((item) => <option value={item.id} key={item.id}>{formatDateTime(item.starts_at)}{item.status === "cancelled" ? " · отменено" : ""}</option>)}</select></label>
                )}
                <div className="row-actions">
                  {selectedOccurrence && selectedOccurrence.status !== "cancelled" && <button type="button" onClick={prepareMove}><Icon name="clock" />Перенести дату</button>}
                  {selectedOccurrence && selectedOccurrence.status !== "cancelled" && <button className="button-danger-subtle" type="button" onClick={() => setAction("cancel")}><Icon name="close" />Отменить дату</button>}

                </div>
              </div>
            </section>
          )}
          <EventSettingsForm key={`information:${event.id}`} initial={details} section="information" campaigns={campaigns} series={series} catalog={catalog} onSaved={saveSettings} />
          <details className="event-admin-section"><summary>Архив и удаление</summary><p className="inline-hint">Архив сохраняет заявки и историю. Удаление доступно только для мероприятия без связанных данных.</p><div className="row-actions">
            {details.status !== "archived" && <button className="button-danger-subtle" type="button" onClick={() => setAction("archive")}><Icon name="archive" />В архив</button>}
            <button className="button-danger-subtle" type="button" onClick={() => setAction("delete")}><Icon name="trash" />Удалить</button>
          </div></details>
          {details.participation_policy === "open" && <details className="event-admin-section"><summary>Подключить регистрацию</summary><EventSettingsForm key={`registration-open:${event.id}`} initial={details} section="registration" campaigns={campaigns} series={series} catalog={catalog} onSaved={saveSettings} /></details>}
        </> : <><MarkdownContent>{details.description || details.summary}</MarkdownContent>{details.occurrences.map((item) => <article className="admin-row" key={item.id}><strong>{formatDateTime(item.starts_at)}</strong><span>{item.place_name}</span></article>)}</>}
      </div>}
      {visited.has("registrations") && details && details.participation_policy !== "open" && <div hidden={tab !== "registrations"} className="event-admin-section">
        {(canWrite || canApplications) && <EventRegistrationsPanel key={`registrations:${event.id}:${settingsRevision}`} eventId={event.id} />}
        <button className="secondary" type="button" disabled={actionBusy} onClick={() => void copyRegistrationLink()}><Icon name="external" />Ссылка на регистрацию</button>
        {registrationLink && <label>Ссылка на регистрацию<input readOnly value={registrationLink} onFocus={(e) => e.currentTarget.select()} /></label>}
        {canWrite && <details className="event-admin-section"><summary>Приём заявок и анкета</summary><EventSettingsForm key={`registration:${event.id}`} initial={details} section="registration" campaigns={campaigns} series={series} catalog={catalog} onSaved={saveSettings} /></details>}
        {canApplications && <ApplicationsManager events={[details]} initialEventId={event.id} embedded allowTeams={details.team_registration_enabled || details.application_form.some((field) => field.type === "team_select")} onChanged={() => void refresh()} />}
      </div>}
      {tab === "checkin" && details && canAttendance && <div className="event-admin-section">
        <OrganizerPanel event={details} backLabel="" onBack={() => undefined} embedded />
        <AttendanceExportButtons scope="event" resourceId={event.id} label="Выгрузка посещаемости" />
        {canWrite && <details className="event-admin-section"><summary>Баллы за посещение и бонусы</summary><EventSettingsForm key={`points:${event.id}`} initial={details} section="points" campaigns={campaigns} series={series} onSaved={saveSettings} /></details>}
      </div>}
      {tab === "messages" && details && <div className="event-admin-section">
        {canRequestConfirmation && <RegistrationConfirmationPanel key={event.id} eventId={event.id} />}
        {canBroadcast && <EventNotificationControl event={details} canBroadcast={canBroadcast} />}
      </div>}
      {visited.has("achievements") && details && canAchievements && <div hidden={tab !== "achievements"}><EventAchievementPanel key={event.id} event={details} /></div>}
      {tab === "reports" && details && <section className="event-admin-section"><h2>Отчёты</h2><div className="row-actions">
        {canAttendance && <AttendanceExportButtons scope="event" resourceId={event.id} label="Посещаемость мероприятия" />}
        {canAttendance && canApplications && <button className="secondary" disabled={exportBusy} type="button" onClick={() => void exportEventReport()}>{exportBusy ? "Собираем отчёт…" : "Полный отчёт Excel"}</button>}
        {(canAttendance || canApplications) && <button type="button" onClick={() => setPlansOpen(true)}>Добавили в планы</button>}
      </div></section>}
      {tab === "reports" && (
        <section><SectionHeading title="Участники" caption="Регистрация и фактическое посещение в одной таблице" />
          <div className="event-participant-table">{participants.map((participant) => {
            const came = participant.visits.some((item) => item.status === "confirmed");
            return <article className="admin-row" key={participant.userId}><div><strong>{participant.name}</strong><small>{participant.username ? `@${participant.username}` : participant.group || participant.userId}</small><span className="tag-list"><StatusPill tone={participant.registered ? "accent" : "neutral"}>{participant.application ? (participant.application.declined_by_participant ? registrationDeclineLabel(details?.approval_required)
              : participant.application.status === "rejected" ? "Заявка отклонена администратором"
              : `Заявка: ${statusLabels[participant.application.status] || participant.application.status}`) : participant.registered ? "Зарегистрирован" : participant.planned ? "Добавил в планы" : "Без регистрации"}</StatusPill>{participant.application?.awaiting_confirmation_response && <StatusPill tone="warning">Ожидает ответа</StatusPill>}<StatusPill tone={came ? "success" : "neutral"}>{came ? "Пришёл" : "Не чекинился"}</StatusPill></span></div>{came && canAttendance && <button disabled={busyUserId !== undefined || details?.bonus_points_limit === 0} type="button" onClick={() => void grantPoint(participant)}><Icon name="plus" />{busyUserId === participant.userId ? "Начисляем…" : "1 балл"}</button>}</article>;
          })}</div>
          {!participants.length && <EmptyState icon="users" title="Участников пока нет" text="Заявки и чекины появятся здесь автоматически." />}
        </section>
      )}
      {tab === "feedback" && details && (
        <section className="event-followup">
          <div>
            <h2>Сбор обратной связи</h2>
            <p>Пока идёт сбор отзывов, оставьте мероприятие опубликованным и видимым участникам. Если перевести его в черновик или архив, ссылка на форму перестанет открываться.</p>
            <p>{details.feedback_open
              ? "Открытый сбор включён. После мероприятия отзыв по ссылке может оставить любой пользователь, вошедший в приложение."
              : "Открытый сбор выключен. Отправить отзыв могут только зарегистрированные участники с подтверждённым чекином."} Рассылка формы не выдаёт ачивки.</p>
          </div>
          {feedbackLink && <div className="display-link-panel"><label>Ссылка на форму<input readOnly value={feedbackLink} onFocus={(e) => e.currentTarget.select()} /></label><button type="button" onClick={() => void copyText(feedbackLink).then(() => setMessage("Ссылка на форму скопирована")).catch(() => setMessage("Скопируйте ссылку из поля"))}>Копировать ссылку</button></div>}
          {canBroadcast && <>
          <label>Дата<select value={occurrenceId || ""} onChange={(changeEvent) => { setOccurrenceId(Number(changeEvent.target.value)); setFollowupPreview(undefined); }}>{details.occurrences.map((item) => <option value={item.id} key={item.id}>{formatDateTime(item.starts_at)}</option>)}</select></label>
          <div className="event-followup__audience"><strong>{selectedAttendance.length}</strong><span>подтверждённых чекинов на этой дате. Число получателей будет известно после проверки.</span></div>
          <label>Сообщение<textarea value={broadcastMessage} maxLength={3500} onChange={(changeEvent) => { setBroadcastMessage(changeEvent.target.value); setFollowupPreview(undefined); }} /></label>
          {followupPreview ? (
            <div className="confirm-panel confirm-panel--danger"><span className="confirm-panel__icon"><Icon name="send" /></span><div><strong>Отправить форму {followupPreview.recipient_count} участникам?</strong><p>Отправка начнётся сразу после подтверждения. Остановить её после запуска нельзя.</p><div className="confirm-panel__actions"><button className="danger-button" disabled={campaignBusy || followupPreview.recipient_count === 0 || !feedbackLink} type="button" onClick={() => void runFollowup()}>{campaignBusy ? "Запускаем…" : "Подтвердить отправку"}</button><button className="ghost-button" disabled={campaignBusy} type="button" onClick={() => setFollowupPreview(undefined)}>Изменить</button></div></div></div>
          ) : (
            <button className="primary" disabled={campaignBusy || !broadcastMessage.trim() || !feedbackLink} type="button" onClick={() => void prepareFollowup()}><Icon name="users" />{campaignBusy ? "Проверяем…" : "Проверить получателей"}</button>
          )}
          </>}
          {(canApplications || canAttendance) && (
            <>
              <SectionHeading title="Ответы" caption={`${feedback.length} получено`} />
              {!feedback.length && !loadIssues.includes("Обратная связь") && <EmptyState icon="chart" title="Отзывов пока нет" text="Ответы участников появятся здесь после отправки формы." />}
              <div className="admin-list">{feedback.map((item) => <article className="admin-row" key={item.id}><div><strong>{item.user_name || item.user_id}</strong><small>{formatDateTime(item.created_at)}</small><FeedbackRatings item={item} />{item.message && <p>{item.message}</p>}</div></article>)}</div>
            </>
          )}
        </section>
      )}
    </div>
  );
}
