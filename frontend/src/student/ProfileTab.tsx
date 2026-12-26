import { lazy, Suspense, useEffect, useMemo, useState, type FormEvent } from "react";

import { api } from "../api";
import { ChunkErrorBoundary } from "../ChunkErrorBoundary";
import { api as creditApi } from "../credit/api";
import type { AttendanceLocation } from "../personalAttendance";
import { buildAppealOccurrenceOptions } from "../studentHelpers";
import { hapticNotification } from "../telegram";
import type {
  CollaborationFacets,
  EventSummary,
  MentorshipRequest,
  MyActivity,
  PrivacyRequest,
  PublicAchievement,
  User,
  UserFeedback,
} from "../types";
import { formatDateTime, Icon, LoadingState, SectionHeading, statusLabels } from "../ui";
import { CollaborationPicker } from "./PeopleView";
import { EventCard, mentorshipStatusLabels, pluralize, within, type CreditSummary } from "./shared";

const PersonalAttendance = lazy(() => import("../AttendanceHistoryPage"));

export function ProfileTab({
  user,
  events,
  creditSummary: sharedCreditSummary,
  onOpen,
  onProfileSaved,
  onCredit,
  attendanceLocation,
  onAttendanceNavigate
}: {
  attendanceLocation?: AttendanceLocation;
  onAttendanceNavigate: (location: AttendanceLocation) => void;
  user: User;
  events: EventSummary[];
  creditSummary?: CreditSummary;
  onOpen: (event: EventSummary) => void;
  onProfileSaved: (profile: User["profile"]) => void;
  onCredit: (startNew?: boolean | "trial") => void;
}) {
  const [localCreditSummary, setLocalCreditSummary] = useState<CreditSummary>();
  const creditSummary = sharedCreditSummary ?? localCreditSummary;
  useEffect(() => {
    if (sharedCreditSummary !== undefined) return;
    let active = true;
    creditApi<CreditSummary>("/selection-summary").then((value) => { if (active) setLocalCreditSummary(value); }).catch(() => undefined);
    return () => { active = false; };
  }, [sharedCreditSummary]);

  const [activity, setActivity] = useState<MyActivity>();
  const [pastOccurrences, setPastOccurrences] = useState<EventSummary[]>([]);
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
      past: pastOccurrences,
      planned: activity?.planned,
      catalog: events
    }),
    [activity, pastOccurrences, events]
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
      within(api.privacyRequests()),
      within(api.appealOccurrences()),
    ]).then(([activityItems, achievementItems, requestItems, privacyItems, pastItems]) => {
      if (!active) return;
      if (activityItems.status === "fulfilled") setActivity(activityItems.value);
      if (achievementItems.status === "fulfilled") setAchievements(achievementItems.value);
      if (requestItems.status === "fulfilled") setMentorshipRequests(requestItems.value);
      if (privacyItems.status === "fulfilled") setPrivacyRequests(privacyItems.value);
      if (pastItems.status === "fulfilled") setPastOccurrences(pastItems.value);
      const coreResults = [activityItems, achievementItems, requestItems, privacyItems];
      const failed = coreResults.filter((result) => result.status === "rejected").length;
      if (failed > 0) setError(failed === coreResults.length ? "Не удалось загрузить профиль" : "Часть данных профиля временно недоступна");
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

  const resetAppealForm = () => {
    setAppealOccurrenceId("");
    setAppealManualMode(false);
    setAppealMessage("");
  };

  const createAttendanceAppeal = async (event: FormEvent) => {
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
      resetAppealForm();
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

  const saveDirectoryProfile = async (event: FormEvent) => {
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

  const submitFeedback = async (event: FormEvent) => {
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
  if (attendanceLocation) {
    return (
      <ChunkErrorBoundary key={attendanceLocation.kind} section="personal_attendance" title="Не удалось загрузить посещения">
        <Suspense fallback={<LoadingState label="Загружаем посещения…" />}>
          <PersonalAttendance location={attendanceLocation} onNavigate={onAttendanceNavigate} onBack={() => window.history.back()} />
        </Suspense>
      </ChunkErrorBoundary>
    );
  }
  return (
    <section className="page profile-page">
      <div className="profile-hero"><div className="avatar" aria-hidden="true">{displayName.trim().slice(0, 1).toUpperCase()}{user.photo_url && <img src={user.photo_url} alt="" loading="eager" decoding="async" referrerPolicy="no-referrer" onError={(event) => { event.currentTarget.style.display = "none"; }} />}</div><div><span className="eyebrow">{profile.is_alumni ? "Выпускник ITAM" : "Профиль участника"}</span><h1>{displayName}</h1>{profile.educational_group && <p>Группа {profile.educational_group}</p>}</div></div>
      <section className="profile-credit-card" aria-labelledby="profile-credit-title">
        <div className="profile-credit-card__intro"><span className="profile-credit-card__icon"><Icon name="trophy" /></span><div><h2 id="profile-credit-title">Перезачёт предметов</h2><p>{creditSummary?.available ? `Можно выбрать предметы по достижениям: ${creditSummary.available}.` : creditSummary?.pending ? `Ожидают подтверждения комиссии: ${creditSummary.pending}.` : "Загрузите результат соревнования и подтверждающие материалы."}</p></div></div>
        <div className="profile-credit-card__actions">{!!creditSummary?.available && <button className="primary" type="button" onClick={() => onCredit()}>Выбрать предметы ({creditSummary.available})</button>}{creditSummary?.accepting !== false && <button className={creditSummary?.available ? "secondary" : "primary"} type="button" onClick={() => onCredit(true)}><Icon name="plus" />Подать достижение</button>}<button className="secondary" type="button" onClick={() => onCredit()}>Мои заявки</button>{creditSummary?.trial_available && <button className="secondary" type="button" onClick={() => onCredit("trial")}>🧪 Тест выбора предметов</button>}</div>
      </section>
      <nav className="profile-attendance-nav" aria-label="Мои посещения"><button className="profile-attendance-link" type="button" onClick={() => onAttendanceNavigate({ kind: "events" })}><Icon name="calendar" /><span><strong>Посещения мероприятий</strong><small>Мероприятия, на которых вы отметились</small></span><Icon name="chevron" size={18} /></button><button className="profile-attendance-link" type="button" onClick={() => onAttendanceNavigate({ kind: "courses" })}><Icon name="book" /><span><strong>Посещения курсов</strong><small>Курсы и даты посещённых занятий</small></span><Icon name="chevron" size={18} /></button></nav>
      {error && <p className="form-message error-text" role="alert">{error}</p>}
      {loading && <LoadingState label="Загружаем профиль…" />}
      {achievements.length > 0 && <><SectionHeading title="Мои достижения" caption={`${achievements.length} ${pluralize(achievements.length, "ачивка", "ачивки", "ачивок")}`} /><div className="achievement-grid">{achievements.map((achievement) => <article className="achievement-card" key={achievement.slug}>{achievement.image_url && <img src={achievement.image_url} alt="" loading="lazy" />}<strong>{achievement.title}</strong>{achievement.has_levels && <small className="achievement-card__level">Уровень {achievement.level}{achievement.level_label ? ` · ${achievement.level_label}` : ""}</small>}{achievement.description && <p>{achievement.description}</p>}{achievement.reason && <small className="achievement-card__reason">{achievement.reason}</small>}</article>)}</div></>}
      <div className="privacy-card privacy-card--profile-visibility"><span className="privacy-card__icon"><Icon name="users" /></span><div><strong>Публичный профиль</strong><p>Показывать профиль в поиске участников и на страницах клубов.</p></div><button className={`switch ${profile.public_profile ? "switch--on" : ""}`} type="button" role="switch" aria-label="Публичный профиль" aria-checked={profile.public_profile} disabled={publicSaving} onClick={() => void togglePublic()}><span /></button></div>
      <details className="profile-editor"><summary><span><strong>Анкета профиля</strong><small>Имя, группа, интересы и плашки для знакомств</small></span><Icon name="chevron" size={17} /></summary><form onSubmit={(event) => void saveDirectoryProfile(event)}><label className="checkbox-label option-card"><input type="checkbox" checked={profileAlumni} onChange={(event) => setProfileAlumni(event.target.checked)} /><span><strong>Я выпускник</strong><small>Студенческие массовые уведомления отключатся. Сервисные сообщения по вашим записям сохранятся.</small></span></label><label>Имя в профиле<input maxLength={256} value={profileName} onChange={(event) => setProfileName(event.target.value)} placeholder={telegramName} autoComplete="nickname" /><small>Это имя видят другие участники в профиле и поиске. Можно указать псевдоним.</small></label><label>ФИО<input maxLength={256} value={profileFio} onChange={(event) => setProfileFio(event.target.value)} placeholder="Фамилия, имя и отчество (если есть)" autoComplete="name" /><small>Для организаторов и списков посещаемости. Другие участники не увидят ваше ФИО.</small></label><label>Учебная группа<input maxLength={100} value={profileGroup} onChange={(event) => setProfileGroup(event.target.value)} placeholder="Например, БИВТ-24-1" /></label><label>Коротко о себе<textarea maxLength={2000} value={profileBio} onChange={(event) => setProfileBio(event.target.value)} placeholder="Чем занимаетесь и с какими вопросами к вам можно обратиться" /></label><label>Интересы и темы<input maxLength={500} value={profileTopics} onChange={(event) => setProfileTopics(event.target.value)} placeholder="Python, дизайн, стажировки — через запятую" /><small>По этим темам вас смогут найти другие участники.</small></label><CollaborationPicker legend="Ищу в ITAM" description="Покажем эти запросы заметными плашками в каталоге." customPlaceholder="Например, фотографа" options={collaborationFacets.looking_for} value={profileLookingFor} onChange={setProfileLookingFor} /><CollaborationPicker legend="Могу помочь с" description="Другие участники смогут найти вас по опыту и навыкам." customPlaceholder="Например, видеомонтажом" options={collaborationFacets.can_help_with} value={profileCanHelpWith} onChange={setProfileCanHelpWith} /><button className="secondary" disabled={profileSaving} type="submit"><Icon name="check" />{profileSaving ? "Сохраняем…" : "Сохранить анкету"}</button></form></details>
      {mentorshipRequests.length > 0 && <><SectionHeading title="Менторская программа" caption="Твои заявки" /><div className="mentorship-request-list">{mentorshipRequests.map((item) => <div className="mentorship-request-row" key={item.id}><span className="mentorship-status-card__icon"><Icon name={item.status === "accepted" || item.status === "completed" ? "check" : "clock"} /></span><span><strong>{mentorshipStatusLabels[item.status]}</strong><small>{item.mentor_name || "Подбор ментора"}</small></span>{["submitted", "matching", "contacted", "accepted"].includes(item.status) && <button disabled={withdrawingRequestId === item.id} type="button" onClick={() => void withdrawMentorshipRequest(item.id)}>{withdrawingRequestId === item.id ? "Отзываем…" : "Отозвать"}</button>}</div>)}</div></>}
      {Boolean(activity?.planned.length) && <><SectionHeading title="Ближайшие планы" caption="Бот напомнит перед началом" /><div className="stack">{activity?.planned.map((event) => <EventCard event={event} key={`planned-${event.id}`} onOpen={() => onOpen(event)} />)}</div></>}
      <details
        className="privacy-card privacy-card--appeal"
        onToggle={(event) => {
          if (!event.currentTarget.open && !appealOccurrenceId && !appealMessage.trim()) {
            setAppealManualMode(false);
          }
        }}
      >
        <summary><strong>Оспорить посещение или баллы</strong><Icon name="chevron" size={17} /></summary>
        <form
          className="privacy-appeal-form"
          onSubmit={(event) => void createAttendanceAppeal(event)}
          onReset={resetAppealForm}
        >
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
                    {item.title} · {formatDateTime(item.startsAt)}{item.source === "past" ? " · без отметки" : ""} (#{item.id})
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
