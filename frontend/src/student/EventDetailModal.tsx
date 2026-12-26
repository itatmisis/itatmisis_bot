import { useEffect, useRef, useState, type ChangeEvent } from "react";

import { api } from "../api";
import { EventCalendar } from "../EventCalendar";
import { EventFeedbackForm } from "../EventFeedbackForm";
import { acquireTelegramBackButton, hapticNotification } from "../telegram";
import type { Application, EventDetails, User } from "../types";
import {
  applicationLabels,
  formatEventDate,
  formatEventTime,
  Icon,
  registrationDeclineLabel,
} from "../ui";
import { MainTabbar, ParticipationNotice, type Tab } from "./shared";

export function EventDialog({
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
                  onChange: (changeEvent: ChangeEvent<HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement>) => setApplicationAnswers((answers) => ({ ...answers, [field.id]: changeEvent.target.value }))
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
