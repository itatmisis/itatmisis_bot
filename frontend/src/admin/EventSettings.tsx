import { useCallback, useEffect, useState } from "react";
import { adminApi as api } from "./api";
import { ApplicationFormBuilder } from "../ApplicationFormBuilder";
import { localValue, plainText } from "./helpers";
import type { ApplicationFormField, AttributionCatalog, BroadcastSummary, BroadcastPreview, Campaign, EventDetails, EventSummary, Occurrence, Series } from "../types";
import { telegram } from "../telegram";
import { BrandLogo, EmptyState, formatDateTime, Icon, StatusPill, statusLabels, statusTone } from "../ui";
import { AttributionFields, ImageUploadField, escapeTelegramHtml, localDateTimeValue, useUnsavedChangesGuard } from "./shared";

type EventNotificationPreset =
  | "reminder"
  | "place_change"
  | "time_change"
  | "custom";

type EventNotificationTiming = "now" | "before" | "at";

function eventBroadcastUrl(eventId: number, content: string): string {
  const url = new URL(window.location.href);
  url.hash = "";
  url.search = new URLSearchParams({
    event: String(eventId),
    source: "broadcast",
    medium: "telegram",
    content,
  }).toString();
  return url.toString();
}

function eventNotificationMessage(
  event: EventSummary,
  occurrence: Occurrence,
  preset: EventNotificationPreset,
): string {
  const title = escapeTelegramHtml(event.title);
  const startsAt = escapeTelegramHtml(formatDateTime(occurrence.starts_at));
  const place = escapeTelegramHtml(
    occurrence.place_name || "место будет уточнено",
  );
  const link = escapeTelegramHtml(
    eventBroadcastUrl(event.id, `event_${preset}`),
  );
  const details = [
    `<b>${title}</b>`,
    `${startsAt} · ${place}`,
    "",
    `<a href="${link}">Открыть мероприятие</a>`,
  ];
  if (preset === "place_change") {
    return [
      "📍 <b>Изменилась аудитория</b>",
      "",
      `<b>${title}</b>`,
      `Новое место: ${place}`,
      `Начало: ${startsAt}`,
      "",
      `<a href="${link}">Открыть актуальную карточку</a>`,
    ].join("\n");
  }
  if (preset === "time_change") {
    return [
      "🕒 <b>Изменилось время мероприятия</b>",
      "",
      `<b>${title}</b>`,
      `Новое время: ${startsAt}`,
      `Место: ${place}`,
      "",
      `<a href="${link}">Открыть актуальную карточку</a>`,
    ].join("\n");
  }
  if (preset === "custom") {
    return [...details].join("\n");
  }
  return ["⏰ <b>Скоро начнём</b>", "", ...details].join("\n");
}

function OccurrenceSettingsForm({
  occurrence,
  onSaved,
}: {
  occurrence: Occurrence;
  onSaved: () => Promise<void>;
}) {
  const [startsAt, setStartsAt] = useState(
    localDateTimeValue(occurrence.starts_at),
  );
  const [endsAt, setEndsAt] = useState(localDateTimeValue(occurrence.ends_at));
  const [placeName, setPlaceName] = useState(occurrence.place_name);
  const [placeDetails, setPlaceDetails] = useState(occurrence.place_details);
  const [status, setStatus] = useState<Occurrence["status"]>(occurrence.status);
  const [changeNote, setChangeNote] = useState(occurrence.change_note || "");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string>();
  const isDirty =
    startsAt !== localDateTimeValue(occurrence.starts_at) ||
    endsAt !== localDateTimeValue(occurrence.ends_at) ||
    placeName !== occurrence.place_name ||
    placeDetails !== occurrence.place_details ||
    status !== occurrence.status ||
    changeNote !== (occurrence.change_note || "");
  useUnsavedChangesGuard(isDirty && !busy);

  const save = async (formEvent: React.FormEvent) => {
    formEvent.preventDefault();
    setBusy(true);
    setMessage(undefined);
    try {
      await api.updateOccurrence(
        occurrence.id,
        {
          starts_at: new Date(startsAt).toISOString(),
          ends_at: new Date(endsAt).toISOString(),
          place_name: placeName,
          place_details: placeDetails,
          status,
          change_note: changeNote.trim() || null,
        },
        false,
      );
      await onSaved();
      setMessage("Дата и место сохранены без рассылки");
    } catch (reason) {
      setMessage(
        reason instanceof Error
          ? reason.message
          : "Не удалось сохранить занятие",
      );
    } finally {
      setBusy(false);
    }
  };

  return (
    <form
      className="occurrence-settings"
      onSubmit={(formEvent) => void save(formEvent)}
    >
      <div className="occurrence-settings__heading">
        <div>
          <strong>{formatDateTime(occurrence.starts_at)}</strong>
          <small>Занятие #{occurrence.id}</small>
        </div>
        <StatusPill tone={statusTone(occurrence.status)}>
          {statusLabels[occurrence.status] || occurrence.status}
        </StatusPill>
      </div>
      <div className="form-grid">
        <label>
          Начало
          <input
            required
            type="datetime-local"
            value={startsAt}
            onChange={(event) => setStartsAt(event.target.value)}
          />
        </label>
        <label>
          Окончание
          <input
            required
            type="datetime-local"
            value={endsAt}
            onChange={(event) => setEndsAt(event.target.value)}
          />
        </label>
        <label>
          Место
          <input
            maxLength={256}
            value={placeName}
            onChange={(event) => setPlaceName(event.target.value)}
          />
        </label>
        <label>
          Как найти / детали места
          <input
            maxLength={1000}
            value={placeDetails}
            onChange={(event) => setPlaceDetails(event.target.value)}
          />
        </label>
        <label>
          Статус
          <select
            value={status}
            onChange={(event) =>
              setStatus(event.target.value as Occurrence["status"])
            }
          >
            <option value="scheduled">Запланировано</option>
            <option value="moved">Перенесено</option>
            <option value="cancelled">Отменено</option>
            <option value="completed">Завершено</option>
          </select>
        </label>
        <label>
          Пояснение об изменении
          <input
            maxLength={1000}
            value={changeNote}
            onChange={(event) => setChangeNote(event.target.value)}
            placeholder="Например, новая аудитория"
          />
        </label>
      </div>
      <button className="secondary" disabled={busy} type="submit">
        <Icon name="check" />
        {busy ? "Сохраняем…" : "Сохранить занятие"}
      </button>
      {message && (
        <p className="form-message" role="status">
          {message}
        </p>
      )}
    </form>
  );
}

export function EventSettingsForm({
  initial,
  campaigns,
  series,
  catalog,
  onSaved,
  section,
}: {
  section: "information" | "registration" | "points";
  initial: EventDetails;
  campaigns: Campaign[];
  series: Series[];
  catalog?: AttributionCatalog;
  onSaved: (updated?: EventDetails) => Promise<void>;
}) {
  const [title, setTitle] = useState(initial.title);
  const [slug, setSlug] = useState(initial.slug);
  const [summary, setSummary] = useState(initial.summary);
  const [description, setDescription] = useState(initial.description);
  const [coverImageUrl, setCoverImageUrl] = useState(
    initial.cover_image_url || "",
  );
  const [eventType, setEventType] = useState(initial.event_type);
  const [campaignId, setCampaignId] = useState(
    initial.campaign_id ? String(initial.campaign_id) : "",
  );
  const [seriesId, setSeriesId] = useState(
    initial.series_id ? String(initial.series_id) : "",
  );
  const [eventStatus, setEventStatus] = useState(initial.status);
  const [policy, setPolicy] = useState<EventSummary["participation_policy"]>(
    initial.participation_policy,
  );
  const [capacity, setCapacity] = useState(initial.capacity || 50);
  const [capacityUnit, setCapacityUnit] = useState<
    EventSummary["capacity_unit"]
  >(initial.capacity_unit);
  const [approvalRequired, setApprovalRequired] = useState(
    initial.approval_required,
  );
  const [teamRegistration, setTeamRegistration] = useState(
    initial.team_registration_enabled,
  );
  const requiresApproval = policy === "application" || (policy === "limited" && approvalRequired);
  const [waitlistEnabled, setWaitlistEnabled] = useState(
    initial.waitlist_enabled,
  );
  const [registrationOpen, setRegistrationOpen] = useState(
    initial.registration_open,
  );
  useEffect(() => { setEventStatus(initial.status); }, [initial.status]);
  useEffect(() => { setRegistrationOpen(initial.registration_open); }, [initial.registration_open]);
  const [rejectionMessage, setRejectionMessage] = useState(
    initial.rejection_message,
  );
  const [applicationForm, setApplicationForm] = useState<
    ApplicationFormField[]
  >(initial.application_form);
  const [basePoints, setBasePoints] = useState(initial.base_points);
  const [bonusPointsLimit, setBonusPointsLimit] = useState(
    initial.bonus_points_limit,
  );
  const [alumniRelevant, setAlumniRelevant] = useState(initial.alumni_relevant);
  const [origin, setOrigin] = useState<string>(
    initial.attribution.activity_origin,
  );
  const [activityTypeId, setActivityTypeId] = useState(
    initial.attribution.activity_type_id
      ? String(initial.attribution.activity_type_id)
      : "",
  );
  const [semesterId, setSemesterId] = useState(
    initial.attribution.semester_id
      ? String(initial.attribution.semester_id)
      : "",
  );
  const [leadClubId, setLeadClubId] = useState(
    initial.attribution.lead_club_id
      ? String(initial.attribution.lead_club_id)
      : "",
  );
  const [participatingClubIds, setParticipatingClubIds] = useState(
    initial.attribution.participating_club_ids,
  );
  const [partnerIds, setPartnerIds] = useState(initial.attribution.partner_ids);
  const [newStartsAt, setNewStartsAt] = useState(localValue(24 * 7));
  const [newEndsAt, setNewEndsAt] = useState(localValue(24 * 7 + 2));
  const [newPlace, setNewPlace] = useState(
    initial.occurrences.at(-1)?.place_name || "",
  );
  const [newPlaceDetails, setNewPlaceDetails] = useState(
    initial.occurrences.at(-1)?.place_details || "",
  );
  const [busy, setBusy] = useState(false);
  const [addingOccurrence, setAddingOccurrence] = useState(false);
  const [registrationBusy, setRegistrationBusy] = useState(false);
  const [message, setMessage] = useState<string>();

  const saveEvent = async (formEvent: React.FormEvent) => {
    formEvent.preventDefault();
    setBusy(true);
    setMessage(undefined);
    try {
      const payload: Record<string, unknown> = {
        campaign_id: campaignId ? Number(campaignId) : null,
        series_id: seriesId ? Number(seriesId) : null,
        slug,
        title,
        summary,
        description,
        cover_image_url: coverImageUrl || null,
        event_type: eventType,
        participation_policy: policy,
        capacity: policy === "limited" ? capacity : null,
        capacity_unit: policy === "limited" ? capacityUnit : "people",
        approval_required: requiresApproval,
        team_registration_enabled: policy === "open" ? false : teamRegistration,
        waitlist_enabled: policy === "open" ? false : waitlistEnabled,
        registration_open: registrationOpen,
        rejection_message: policy === "open" ? "" : rejectionMessage,
        application_form: policy === "open" ? [] : applicationForm,
        base_points: basePoints,
        bonus_points_limit: bonusPointsLimit,
        alumni_relevant: alumniRelevant,
        activity_origin: origin,
        activity_type_id: activityTypeId ? Number(activityTypeId) : null,
        semester_id: semesterId ? Number(semesterId) : null,
        lead_club_id: leadClubId ? Number(leadClubId) : null,
        participating_club_ids: participatingClubIds,
        partner_ids: partnerIds,
      };
      if (eventStatus !== initial.status) payload.status = eventStatus;
      const fields = section === "registration"
        ? ["participation_policy", "capacity", "capacity_unit", "approval_required", "team_registration_enabled", "waitlist_enabled", "registration_open", "rejection_message", "application_form"]
        : section === "points" ? ["base_points", "bonus_points_limit"]
        : ["campaign_id", "series_id", "slug", "title", "summary", "description", "cover_image_url", "event_type", "status", "alumni_relevant", "activity_origin", "activity_type_id", "semester_id", "lead_club_id", "participating_club_ids", "partner_ids"];
      const updated = await api.updateEvent(initial.id, Object.fromEntries(Object.entries(payload).filter(([key]) => fields.includes(key))));
      await onSaved(updated);
      setMessage(section === "information" ? "Информация о мероприятии сохранена" : section === "registration" ? "Настройки регистрации сохранены" : "Настройки баллов сохранены");
    } catch (reason) {
      setMessage(
        reason instanceof Error
          ? reason.message
          : "Не удалось сохранить мероприятие",
      );
    } finally {
      setBusy(false);
    }
  };

  const addOccurrence = async (formEvent: React.FormEvent) => {
    formEvent.preventDefault();
    setAddingOccurrence(true);
    setMessage(undefined);
    try {
      await api.createOccurrence(initial.id, {
        starts_at: new Date(newStartsAt).toISOString(),
        ends_at: new Date(newEndsAt).toISOString(),
        place_name: newPlace,
        place_details: newPlaceDetails,
      });
      await onSaved();
      setMessage("Новое занятие добавлено");
    } catch (reason) {
      setMessage(
        reason instanceof Error
          ? reason.message
          : "Не удалось добавить занятие",
      );
    } finally {
      setAddingOccurrence(false);
    }
  };

  const toggleRegistration = async () => {
    const next = !registrationOpen;
    setRegistrationBusy(true);
    setMessage(undefined);
    try {
      await api.updateEvent(initial.id, { registration_open: next });
      setRegistrationOpen(next);
      setMessage(
        next
          ? "Регистрация снова открыта"
          : "Регистрация закрыта. Новые заявки больше не принимаются",
      );
    } catch (reason) {
      setMessage(
        reason instanceof Error
          ? reason.message
          : "Не удалось изменить приём заявок",
      );
    } finally {
      setRegistrationBusy(false);
    }
  };

  return (
    <div className="event-settings">
      <form
        className="admin-form admin-form--inside"
        onSubmit={(formEvent) => void saveEvent(formEvent)}
      >
        {section === "information" && <>
        <fieldset className="admin-fieldset">
          <legend>Основное</legend>
          <label>
            Название
            <input
              required
              minLength={2}
              maxLength={256}
              value={title}
              onChange={(event) => setTitle(event.target.value)}
            />
          </label>
          <ImageUploadField
            label="Обложка"
            value={coverImageUrl}
            onChange={setCoverImageUrl}
            hint="JPG, PNG, WebP или GIF · изображение показывается целиком · до 8 МБ"
          />
          <div className="form-grid">
            <label>
              Постоянный адрес
              <input
                required
                minLength={2}
                maxLength={80}
                pattern="[a-z0-9][a-z0-9-]+"
                value={slug}
                onChange={(event) => setSlug(event.target.value)}
              />
              <small>Латиница, цифры и дефисы.</small>
            </label>
            <label>
              Тип события
              <input
                required
                maxLength={64}
                value={eventType}
                onChange={(event) => setEventType(event.target.value)}
              />
            </label>
          </div>
          <label>
            Краткое описание
            <textarea
              maxLength={500}
              value={summary}
              onChange={(event) => setSummary(event.target.value)}
            />
            <small>Показывается на карточке в афише.</small>
          </label>
          <label>
            Описание
            <textarea
              className="large-textarea"
              maxLength={20000}
              value={description}
              onChange={(event) => setDescription(event.target.value)}
            />
            <small>Полный текст откроется в карточке мероприятия.</small>
          </label>
          <div className="form-grid">
            <label>
              Кампания
              <select
                value={campaignId}
                onChange={(event) => setCampaignId(event.target.value)}
              >
                <option value="">Без кампании</option>
                {campaigns.map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.title}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Курс / серия
              <select
                value={seriesId}
                onChange={(event) => setSeriesId(event.target.value)}
              >
                <option value="">Разовое мероприятие</option>
                {series.map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.title}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Статус
              <select
                value={eventStatus}
                onChange={(event) => setEventStatus(event.target.value)}
              >
                <option value="draft">Черновик</option>
                <option value="published">Опубликовано</option>
                <option value="cancelled">Отменено</option>
              </select>
            </label>
          </div>
        </fieldset>
        <fieldset className="admin-fieldset">
          <legend>Аудитория</legend>
          <label className="checkbox-label option-card">
            <input
              type="checkbox"
              checked={alumniRelevant}
              onChange={(event) => setAlumniRelevant(event.target.checked)}
            />
            <span>
              <strong>Подходит выпускникам</strong>
              <small>На карточке появится отметка «Для выпускников».</small>
            </span>
          </label>
        </fieldset>
        <details className="event-admin-section"><summary>Организаторы и отчётность</summary>
        <AttributionFields
          catalog={catalog}
          origin={origin}
          setOrigin={setOrigin}
          activityTypeId={activityTypeId}
          setActivityTypeId={setActivityTypeId}
          semesterId={semesterId}
          setSemesterId={setSemesterId}
          leadClubId={leadClubId}
          setLeadClubId={setLeadClubId}
          participatingClubIds={participatingClubIds}
          setParticipatingClubIds={setParticipatingClubIds}
          partnerIds={partnerIds}
          setPartnerIds={setPartnerIds}
        />
        </details>
        </>}
        {section === "registration" && <>
        <fieldset className="admin-fieldset">
          <legend>Регистрация</legend>
          <label>
            Участие
            <select
              value={policy}
              onChange={(event) => {
                const next = event.target
                  .value as EventSummary["participation_policy"];
                setPolicy(next);
                if (next === "open") {
                  setApprovalRequired(false);
                  setTeamRegistration(false);
                  setWaitlistEnabled(false);
                }
              }}
            >
              <option value="open">
                Открытое — можно прийти без регистрации
              </option>
              <option value="application">По заявке — без лимита</option>
              <option value="limited">По заявке — места ограничены</option>
            </select>
          </label>
          {policy !== "open" && (
            <>
              {policy === "limited" && (
                <div className="form-grid">
                  <label>
                    Количество мест
                    <input
                      required
                      type="number"
                      min={1}
                      max={100000}
                      value={capacity}
                      onChange={(event) =>
                        setCapacity(Number(event.target.value))
                      }
                    />
                  </label>
                  <label>
                    Считать вместимость
                    <select
                      value={capacityUnit}
                      onChange={(event) =>
                        setCapacityUnit(
                          event.target.value as EventSummary["capacity_unit"],
                        )
                      }
                    >
                      <option value="people">По людям</option>
                      <option value="teams">По командам</option>
                    </select>
                  </label>
                </div>
              )}
              <label className="checkbox-label">
                <input
                  type="checkbox"
                  checked={requiresApproval}
                  disabled={policy === "application"}
                  onChange={(event) =>
                    setApprovalRequired(event.target.checked)
                  }
                />
                Организатор подтверждает заявки
              </label>
              <label className="checkbox-label">
                <input
                  type="checkbox"
                  checked={teamRegistration}
                  onChange={(event) =>
                    setTeamRegistration(event.target.checked)
                  }
                />
                Разрешить командные заявки
              </label>
              {policy === "limited" && (
                <label className="checkbox-label">
                  <input
                    type="checkbox"
                    checked={waitlistEnabled}
                    onChange={(event) =>
                      setWaitlistEnabled(event.target.checked)
                    }
                  />
                  Включить лист ожидания
                </label>
              )}
            </>
          )}
        </fieldset>
        {policy !== "open" && (
          <>
            <fieldset className="admin-fieldset">
              <legend>Приём заявок</legend>
              <div className="registration-control">
                <div>
                  <strong>
                    {registrationOpen
                      ? "Регистрация открыта"
                      : "Регистрация завершена"}
                  </strong>
                  <small>
                    {registrationOpen
                      ? "Участники могут подавать новые заявки."
                      : "Новые заявки недоступны. Уже поданные остаются в системе."}
                  </small>
                </div>
                <button
                  className={
                    registrationOpen
                      ? "button-danger-subtle"
                      : "button-accent-subtle"
                  }
                  disabled={registrationBusy}
                  onClick={() => void toggleRegistration()}
                  type="button"
                >
                  {registrationBusy
                    ? "Сохраняем…"
                    : registrationOpen
                      ? "Закрыть регистрацию"
                      : "Открыть регистрацию"}
                </button>
              </div>
              <label>
                Сообщение при отказе
                <textarea
                  className="large-textarea"
                  maxLength={4000}
                  value={rejectionMessage}
                  onChange={(event) => setRejectionMessage(event.target.value)}
                  placeholder="Напишите участнику, что произошло и где искать следующие возможности"
                />
                <small>
                  Это сообщение подставится при отказе. Перед отправкой его можно
                  изменить для конкретного участника.
                </small>
              </label>
            </fieldset>
            <ApplicationFormBuilder
              value={applicationForm}
              onChange={setApplicationForm}
            />
          </>
        )}
        </>}
        {section === "points" && <>
        <fieldset className="admin-fieldset">
          <legend>Баллы</legend>
          <div className="form-grid">
            <label>
              Баллы за посещение
              <input
                required
                type="number"
                min={0}
                max={1000}
                value={basePoints}
                onChange={(event) => setBasePoints(Number(event.target.value))}
              />
              <small>
                Начисляются после подтверждённого чекина. Уже выданные баллы не
                пересчитываются.
              </small>
            </label>
            <label>
              Лимит бонусных баллов
              <input
                required
                type="number"
                min={0}
                max={1000}
                value={bonusPointsLimit}
                onChange={(event) =>
                  setBonusPointsLimit(Number(event.target.value))
                }
              />
              <small>
                Максимум, который организатор может дополнительно выдать одному
                участнику.
              </small>
            </label>
          </div>
        </fieldset>
        </>}
        <button className="primary primary--fit" disabled={busy} type="submit">
          <Icon name="check" />
          {busy ? "Сохраняем…" : section === "information" ? "Сохранить информацию" : section === "registration" ? "Сохранить регистрацию" : "Сохранить баллы"}
        </button>
      </form>
      {section === "information" && <section className="event-settings__schedule">
        <div>
          <h4>Расписание и места</h4>
          <p className="inline-hint">
            Изменения здесь сохраняются без рассылки. Для переноса с
            уведомлением зарегистрированных используйте кнопку «Перенести дату» в этом разделе.
          </p>
        </div>
        {initial.occurrences.map((occurrence) => (
          <details key={`${occurrence.id}:${occurrence.starts_at}:${occurrence.status}`} className="event-admin-section">
            <summary>{formatDateTime(occurrence.starts_at)} · {occurrence.place_name || "Место уточняется"} · {statusLabels[occurrence.status] || occurrence.status}</summary>
            <OccurrenceSettingsForm occurrence={occurrence} onSaved={() => onSaved()} />
          </details>
        ))}
        <details className="event-admin-section"><summary>Добавить дату</summary>
        <form
          className="occurrence-settings occurrence-settings--new"
          onSubmit={(formEvent) => void addOccurrence(formEvent)}
        >
          <div className="occurrence-settings__heading">
            <div>
              <strong>Добавить занятие</strong>
              <small>Для курса или события с несколькими датами</small>
            </div>
            <Icon name="plus" />
          </div>
          <div className="form-grid">
            <label>
              Начало
              <input
                required
                type="datetime-local"
                value={newStartsAt}
                onChange={(event) => setNewStartsAt(event.target.value)}
              />
            </label>
            <label>
              Окончание
              <input
                required
                type="datetime-local"
                value={newEndsAt}
                onChange={(event) => setNewEndsAt(event.target.value)}
              />
            </label>
            <label>
              Место
              <input
                maxLength={256}
                value={newPlace}
                onChange={(event) => setNewPlace(event.target.value)}
              />
            </label>
            <label>
              Как найти / детали места
              <input
                maxLength={1000}
                value={newPlaceDetails}
                onChange={(event) => setNewPlaceDetails(event.target.value)}
              />
            </label>
          </div>
          <button
            className="secondary"
            disabled={addingOccurrence}
            type="submit"
          >
            <Icon name="plus" />
            {addingOccurrence ? "Добавляем…" : "Добавить занятие"}
          </button>
        </form>
        </details>
      </section>}
      {message && <p className="form-message" role="status">{message}</p>}
    </div>
  );
}

export function EventVisibilityControl({
  event,
  onSaved,
}: {
  event: EventDetails;
  onSaved: (updated?: EventDetails) => Promise<void>;
}) {
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string>();
  const setVisible = async (visible: boolean) => {
    setBusy(true);
    setMessage(undefined);
    try {
      const updated = await api.updateEvent(event.id, {
        hidden_from_public: !visible,
      });
      await onSaved(updated);
      setMessage(
        visible
          ? "Мероприятие снова видно участникам"
          : "Мероприятие скрыто от участников",
      );
    } catch (reason) {
      setMessage(
        reason instanceof Error
          ? reason.message
          : "Не удалось изменить видимость",
      );
    } finally {
      setBusy(false);
    }
  };
  return (
    <section className="event-visibility-control">
      <label className="checkbox-label option-card">
        <input
          type="checkbox"
          checked={!event.hidden_from_public}
          disabled={busy}
          onChange={(changeEvent) =>
            void setVisible(changeEvent.target.checked)
          }
        />
        <span>
          <strong>Показывать участникам</strong>
          <small>
            Выключите, чтобы скрыть событие из афиши, планов и профилей. В
            админке и аналитике оно останется.
          </small>
        </span>
      </label>
      {message && (
        <p className="form-message" role="status">
          {message}
        </p>
      )}
    </section>
  );
}

export function EventNotificationControl({
  event,
  canBroadcast,
  onOpenBroadcasts,
}: {
  event: EventDetails;
  canBroadcast: boolean;
  onOpenBroadcasts?: () => void;
}) {
  const initialOccurrence = event.next_occurrence || event.occurrences[0];
  const [occurrenceId, setOccurrenceId] = useState<number | undefined>(
    initialOccurrence?.id,
  );
  const [preset, setPreset] =
    useState<EventNotificationPreset>("reminder");
  const [timing, setTiming] = useState<EventNotificationTiming>("before");
  const [hoursBefore, setHoursBefore] = useState("2");
  const [scheduledAt, setScheduledAt] = useState(localValue(1));
  const [message, setMessage] = useState(() =>
    initialOccurrence
      ? eventNotificationMessage(event, initialOccurrence, "reminder")
      : "",
  );
  const [preview, setPreview] = useState<BroadcastPreview>();
  const [status, setStatus] = useState<string>();
  const [scheduledBroadcastCreated, setScheduledBroadcastCreated] =
    useState(false);
  const [eventBroadcasts, setEventBroadcasts] = useState<BroadcastSummary[]>([]);
  const [broadcastsLoading, setBroadcastsLoading] = useState(true);
  const [broadcastsError, setBroadcastsError] = useState(false);
  const [busy, setBusy] = useState(false);
  const occurrence =
    event.occurrences.find((item) => item.id === occurrenceId) ||
    initialOccurrence;
  const queuedBroadcasts = eventBroadcasts
    .filter((item) => item.status === "queued")
    .sort(
      (first, second) =>
        new Date(first.scheduled_at).getTime() -
        new Date(second.scheduled_at).getTime(),
    );
  const runningBroadcasts = eventBroadcasts.filter(
    (item) => item.status === "running",
  );

  const loadEventBroadcasts = useCallback(async () => {
    if (!canBroadcast) {
      setBroadcastsLoading(false);
      return;
    }
    setBroadcastsLoading(true);
    setBroadcastsError(false);
    try {
      setEventBroadcasts(await api.eventBroadcasts(event.id));
    } catch {
      setBroadcastsError(true);
    } finally {
      setBroadcastsLoading(false);
    }
  }, [canBroadcast, event.id]);

  useEffect(() => {
    void loadEventBroadcasts();
  }, [loadEventBroadcasts]);

  const resetConfirmation = () => {
    setPreview(undefined);
    setStatus(undefined);
  };
  const selectOccurrence = (nextOccurrenceId: number) => {
    const nextOccurrence = event.occurrences.find(
      (item) => item.id === nextOccurrenceId,
    );
    setOccurrenceId(nextOccurrenceId);
    resetConfirmation();
    if (nextOccurrence)
      setMessage(eventNotificationMessage(event, nextOccurrence, preset));
  };
  const selectPreset = (nextPreset: EventNotificationPreset) => {
    setPreset(nextPreset);
    resetConfirmation();
    if (occurrence)
      setMessage(eventNotificationMessage(event, occurrence, nextPreset));
  };
  const resolveSchedule = () => {
    if (timing === "now")
      return { sendImmediately: true, scheduledDate: undefined };
    if (!occurrence) throw new Error("Выберите дату мероприятия");
    if (timing === "before") {
      const hours = Number(hoursBefore);
      if (!Number.isFinite(hours) || hours < 0.5 || hours > 720)
        throw new Error("Укажите от 0,5 до 720 часов до начала");
      const scheduledDate = new Date(
        new Date(occurrence.starts_at).getTime() - hours * 60 * 60 * 1000,
      );
      if (scheduledDate.getTime() <= Date.now() + 60_000)
        throw new Error(
          "Выбранное время уже прошло. Уменьшите интервал или отправьте сообщение сейчас",
        );
      return { sendImmediately: false, scheduledDate };
    }
    const scheduledDate = new Date(scheduledAt);
    if (
      !scheduledAt ||
      Number.isNaN(scheduledDate.getTime()) ||
      scheduledDate.getTime() <= Date.now() + 60_000
    )
      throw new Error("Выберите время минимум на минуту позже текущего");
    return { sendImmediately: false, scheduledDate };
  };
  const confirmationScheduleDate = (() => {
    if (!preview || timing === "now") return undefined;
    try {
      return resolveSchedule().scheduledDate;
    } catch {
      return undefined;
    }
  })();
  const prepare = async () => {
    setStatus(undefined);
    if (!occurrence) {
      setStatus("Добавьте дату мероприятия перед настройкой уведомления");
      return;
    }
    if (!message.trim()) {
      setStatus("Напишите текст уведомления");
      return;
    }
    try {
      resolveSchedule();
      setBusy(true);
      const calculated = await api.broadcastPreflight("event_registrants", {
        event_id: event.id,
        occurrence_id: occurrence.id,
      });
      setPreview(calculated);
      setStatus(
        `Получателей: ${calculated.recipient_count}. Проверьте текст и время перед отправкой`,
      );
    } catch (reason) {
      setStatus(
        reason instanceof Error
          ? reason.message
          : "Не удалось проверить получателей",
      );
    } finally {
      setBusy(false);
    }
  };
  const send = async () => {
    if (!preview || !occurrence) return;
    if (new Date(preview.expires_at).getTime() <= Date.now()) {
      setPreview(undefined);
      setStatus("Расчёт аудитории устарел. Проверьте получателей ещё раз");
      return;
    }
    try {
      const schedule = resolveSchedule();
      setBusy(true);
      await api.createBroadcast({
        audience: "event_registrants",
        message,
        scheduled_at: schedule.scheduledDate?.toISOString() || null,
        send_immediately: schedule.sendImmediately,
        disable_notification: false,
        preview_id: preview.id,
      });
      await loadEventBroadcasts();
      setPreview(undefined);
      setScheduledBroadcastCreated(!schedule.sendImmediately);
      setStatus(
        schedule.sendImmediately
          ? "Отправка уведомления началась"
          : `Уведомление отправится автоматически ${formatDateTime(schedule.scheduledDate?.toISOString())}. До начала отправки его можно отменить в разделе «Рассылки»`,
      );
    } catch (reason) {
      setPreview(undefined);
      setStatus(
        reason instanceof Error
          ? reason.message
          : "Не удалось создать уведомление",
      );
    } finally {
      setBusy(false);
    }
  };
  const cancelScheduledBroadcast = async (broadcastId: string) => {
    try {
      setBusy(true);
      await api.cancelBroadcast(broadcastId);
      await loadEventBroadcasts();
      setScheduledBroadcastCreated(false);
      setStatus("Запланированное уведомление отменено и не будет отправлено");
    } catch (reason) {
      setStatus(
        reason instanceof Error
          ? reason.message
          : "Не удалось отменить уведомление",
      );
      await loadEventBroadcasts();
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="event-notifications">
      <div className="event-notifications__heading">
        <span className="event-notifications__icon">
          <Icon name="bell" />
        </span>
        <div>
          <h3>Уведомления участникам</h3>
          <p>
            Автоматические напоминания отправляются за 24 часа и за 1 час до
            начала. Здесь можно подготовить дополнительное сообщение.
          </p>
        </div>
      </div>
      {!canBroadcast ? (
        <div className="audience-warning" role="note">
          <Icon name="lock" />
          <span>
            <strong>Доступен только просмотр</strong>
            <small>
              Дополнительные уведомления отправляет менеджер с правом на
              рассылки этого мероприятия.
            </small>
          </span>
        </div>
      ) : !occurrence ? (
        <EmptyState
          icon="calendar"
          title="Сначала добавьте дату"
          text="После этого появятся настройка времени и предпросмотр уведомления"
        />
      ) : (
        <div className="event-notifications__form">
          <section
            className={`event-broadcast-state${queuedBroadcasts.length || runningBroadcasts.length ? " event-broadcast-state--active" : ""}`}
            aria-label="Статус дополнительного уведомления"
          >
            <span className="event-broadcast-state__icon">
              <Icon
                name={
                  runningBroadcasts.length
                    ? "send"
                    : queuedBroadcasts.length
                      ? "clock"
                      : "bell"
                }
              />
            </span>
            <div className="event-broadcast-state__body">
              {broadcastsLoading ? (
                <>
                  <strong>Проверяем расписание</strong>
                  <small>Загружаем запланированные уведомления</small>
                </>
              ) : broadcastsError ? (
                <>
                  <strong>Не получилось проверить расписание</strong>
                  <small>Обновите статус, чтобы не создать повторную рассылку</small>
                  <button
                    className="secondary"
                    type="button"
                    onClick={() => void loadEventBroadcasts()}
                  >
                    Обновить статус
                  </button>
                </>
              ) : runningBroadcasts.length ? (
                runningBroadcasts.map((broadcast) => (
                  <div key={broadcast.id} className="event-broadcast-state__item">
                    <strong>Уведомление отправляется сейчас</strong>
                    <small>
                      Отправлено {broadcast.sent_count} из {broadcast.recipient_count}.
                      Начавшуюся рассылку остановить нельзя
                    </small>
                  </div>
                ))
              ) : queuedBroadcasts.length ? (
                queuedBroadcasts.map((broadcast) => (
                  <div key={broadcast.id} className="event-broadcast-state__item">
                    <strong>
                      Запланировано на {formatDateTime(broadcast.scheduled_at)}
                    </strong>
                    <small>
                      Сейчас сообщение не отправляется. В указанное время оно
                      автоматически уйдёт {broadcast.recipient_count} получателям
                    </small>
                    <button
                      className="secondary"
                      disabled={busy}
                      type="button"
                      onClick={() => void cancelScheduledBroadcast(broadcast.id)}
                    >
                      Отменить запланированное
                    </button>
                  </div>
                ))
              ) : (
                <>
                  <strong>Дополнительное уведомление не запланировано</strong>
                  <small>
                    «Проверить получателей» только рассчитывает аудиторию. Чтобы
                    поставить сообщение в очередь, после проверки нажмите
                    «Поставить в расписание»
                  </small>
                </>
              )}
            </div>
          </section>
          {event.occurrences.length > 1 && (
            <label>
              Дата мероприятия
              <select
                value={occurrence.id}
                onChange={(changeEvent) =>
                  selectOccurrence(Number(changeEvent.target.value))
                }
              >
                {event.occurrences.map((item) => (
                  <option key={item.id} value={item.id}>
                    {formatDateTime(item.starts_at)} ·{" "}
                    {item.place_name || "место не указано"}
                  </option>
                ))}
              </select>
            </label>
          )}
          <label>
            Шаблон
            <select
              value={preset}
              onChange={(changeEvent) =>
                selectPreset(
                  changeEvent.target.value as EventNotificationPreset,
                )
              }
            >
              <option value="reminder">Напоминание</option>
              <option value="place_change">Изменилась аудитория</option>
              <option value="time_change">Изменилось время</option>
              <option value="custom">Свой текст</option>
            </select>
            <small>Любой шаблон можно изменить перед отправкой</small>
          </label>
          <label>
            Текст уведомления
            <textarea
              className="large-textarea"
              required
              maxLength={4000}
              value={message}
              onChange={(changeEvent) => {
                setMessage(changeEvent.target.value);
                resetConfirmation();
              }}
            />
            <small className="character-count">{message.length} / 4000</small>
          </label>
          <div className="broadcast-preview">
            <span className="broadcast-preview__avatar">
              <BrandLogo decorative />
            </span>
            <div>
              <strong>ITAM.Bot</strong>
              <p>{plainText(message) || "Здесь появится текст уведомления"}</p>
            </div>
          </div>
          <label>
            Время отправки
            <select
              value={timing}
              onChange={(changeEvent) => {
                setTiming(
                  changeEvent.target.value as EventNotificationTiming,
                );
                resetConfirmation();
              }}
            >
              <option value="before">За несколько часов до начала</option>
              <option value="at">В выбранное время</option>
              <option value="now">Сейчас</option>
            </select>
          </label>
          {timing === "before" && (
            <label>
              Часов до начала
              <input
                type="number"
                min={0.5}
                max={720}
                step={0.5}
                value={hoursBefore}
                onChange={(changeEvent) => {
                  setHoursBefore(changeEvent.target.value);
                  resetConfirmation();
                }}
              />
              <small>
                Например, 2 — отправить за 2 часа до начала
              </small>
            </label>
          )}
          {timing === "at" && (
            <label>
              Дата и время
              <input
                type="datetime-local"
                value={scheduledAt}
                onChange={(changeEvent) => {
                  setScheduledAt(changeEvent.target.value);
                  resetConfirmation();
                }}
              />
            </label>
          )}
          <div className="audience-warning" role="note">
            <Icon name="users" />
            <span>
              <strong>Кому придёт сообщение</strong>
              <small>
                Добавившим эту дату в планы и участникам с активной заявкой.
                Отклонённые и отозванные заявки не входят в аудиторию.
              </small>
            </span>
          </div>
          {preview && (
            <div
              className={`confirm-panel event-notifications__confirm${timing === "now" ? " confirm-panel--danger" : ""}`}
            >
              <span className="confirm-panel__icon">
                <Icon name={timing === "now" ? "send" : "clock"} />
              </span>
              <div>
                <strong>
                  {timing === "now"
                    ? `Отправить сейчас ${preview.recipient_count} получателям?`
                    : `Запланировать на ${confirmationScheduleDate ? formatDateTime(confirmationScheduleDate.toISOString()) : "выбранное время"}?`}
                </strong>
                {timing === "now" ? (
                  <p>
                    Отправка начнётся сразу после подтверждения. Остановить её
                    после запуска нельзя.
                  </p>
                ) : (
                  <p>
                    Сообщение пока не отправится. Оно будет ждать указанного
                    времени и отправится автоматически. До начала отправки его
                    можно отменить в разделе «Рассылки». Получателей: {preview.recipient_count}.
                  </p>
                )}
                <div className="confirm-panel__actions">
                  <button
                    className={timing === "now" ? "danger-button" : "primary"}
                    disabled={busy || preview.recipient_count === 0}
                    type="button"
                    onClick={() => void send()}
                  >
                    <Icon name={timing === "now" ? "send" : "clock"} />
                    {busy
                      ? "Сохраняем…"
                      : timing === "now"
                        ? "Начать отправку"
                        : "Поставить в расписание"}
                  </button>
                  <button
                    className="ghost-button"
                    disabled={busy}
                    type="button"
                    onClick={() => setPreview(undefined)}
                  >
                    Изменить
                  </button>
                </div>
              </div>
            </div>
          )}
          {!preview && (
            <button
              className="secondary"
              disabled={busy || !message.trim()}
              type="button"
              onClick={() => void prepare()}
            >
              <Icon name="users" />
              {busy ? "Проверяем…" : "Проверить получателей"}
            </button>
          )}
          {status && (
            <div className="event-notifications__status">
              <p className="form-message" role="status">
                {status}
              </p>
              {scheduledBroadcastCreated && onOpenBroadcasts && (
                <button
                  className="secondary"
                  type="button"
                  onClick={onOpenBroadcasts}
                >
                  <Icon name="clock" />
                  Открыть расписание рассылок
                </button>
              )}
            </div>
          )}
        </div>
      )}
    </section>
  );
}
