import { useEffect, useState } from "react";
import { adminApi as api } from "./api";
import { ApplicationFormBuilder } from "../ApplicationFormBuilder";
import { localValue } from "./helpers";
import type { ApplicationFormField, AttributionCatalog, Campaign, EventSummary, Series } from "../types";
import { Icon, SectionHeading, StatusPill } from "../ui";
import { AttributionFields, ImageUploadField, slugify, useUnsavedChangesGuard } from "./shared";

export function EventCreator({
  campaigns,
  series,
  onCreated,
  presetClub,
}: {
  campaigns: Campaign[];
  series: Series[];
  onCreated: () => void;
  presetClub?: { id: number; title: string };
}) {
  const [title, setTitle] = useState("");
  const [slug, setSlug] = useState("");
  const [slugTouched, setSlugTouched] = useState(false);
  const [summary, setSummary] = useState("");
  const [description, setDescription] = useState("");
  const [coverImageUrl, setCoverImageUrl] = useState("");
  const [eventType, setEventType] = useState("event");
  const [startsAt, setStartsAt] = useState(localValue(24));
  const [endsAt, setEndsAt] = useState(localValue(26));
  const [place, setPlace] = useState("");
  const [placeDetails, setPlaceDetails] = useState("");
  const [policy, setPolicy] =
    useState<EventSummary["participation_policy"]>("open");
  const [capacity, setCapacity] = useState(50);
  const [campaignId, setCampaignId] = useState<string>("");
  const [seriesId, setSeriesId] = useState<string>("");
  const [weeks, setWeeks] = useState(1);
  const [teamRegistration, setTeamRegistration] = useState(false);
  const [approvalRequired, setApprovalRequired] = useState(false);
  const requiresApproval = policy === "application" || (policy === "limited" && approvalRequired);
  const [waitlistEnabled, setWaitlistEnabled] = useState(false);
  const [applicationForm, setApplicationForm] = useState<
    ApplicationFormField[]
  >([]);
  const [capacityUnit, setCapacityUnit] = useState<"people" | "teams">(
    "people",
  );
  const [basePoints, setBasePoints] = useState(1);
  const [bonusPointsLimit, setBonusPointsLimit] = useState(10);
  const [alumniRelevant, setAlumniRelevant] = useState(false);
  const [visibleToParticipants, setVisibleToParticipants] = useState(true);
  const [catalog, setCatalog] = useState<AttributionCatalog>();
  const [origin, setOrigin] = useState("own");
  const [activityTypeId, setActivityTypeId] = useState("");
  const [semesterId, setSemesterId] = useState("");
  const [leadClubId, setLeadClubId] = useState("");
  const [participatingClubIds, setParticipatingClubIds] = useState<number[]>(
    [],
  );
  const [partnerIds, setPartnerIds] = useState<number[]>([]);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string>();
  const isDirty = Boolean(
    title.trim() || summary.trim() || description.trim() || place.trim() || applicationForm.length > 0,
  );
  useUnsavedChangesGuard(isDirty && !busy);

  useEffect(() => {
    void api
      .attributionCatalog()
      .then((value) => {
        setCatalog(value);
        setActivityTypeId(
          String(
            value.activity_types.find((item) => item.slug === "event")?.id ||
              "",
          ),
        );
        setSemesterId(
          String(
            value.semesters.find((item) => item.status === "active")?.id || "",
          ),
        );
        if (presetClub) setLeadClubId(String(presetClub.id));
        else if (value.units.length === 1)
          setLeadClubId(String(value.units[0].id));
      })
      .catch((reason) =>
        setMessage(
          reason instanceof Error
            ? reason.message
            : "Не удалось загрузить справочники",
        ),
      );
  }, [presetClub?.id]);

  const chooseSeries = (value: string) => {
    setSeriesId(value);
    if (!value) {
      setWeeks(1);
      return;
    }
    const selected = series.find((item) => item.id === Number(value));
    if (!selected) return;
    setOrigin(
      selected.attribution.activity_origin === "unknown"
        ? "own"
        : selected.attribution.activity_origin,
    );
    setActivityTypeId(
      selected.attribution.activity_type_id
        ? String(selected.attribution.activity_type_id)
        : "",
    );
    setSemesterId(
      selected.attribution.semester_id
        ? String(selected.attribution.semester_id)
        : "",
    );
    setLeadClubId(
      selected.attribution.lead_club_id
        ? String(selected.attribution.lead_club_id)
        : "",
    );
    setParticipatingClubIds(selected.attribution.participating_club_ids);
    setPartnerIds(selected.attribution.partner_ids);
  };

  const create = async (event: React.FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setMessage(undefined);
    try {
      const firstStart = new Date(startsAt);
      const firstEnd = new Date(endsAt);
      const occurrenceCount = seriesId ? weeks : 1;
      const occurrences = Array.from(
        { length: occurrenceCount },
        (_, index) => ({
          starts_at: new Date(
            firstStart.getTime() + index * 7 * 24 * 3600_000,
          ).toISOString(),
          ends_at: new Date(
            firstEnd.getTime() + index * 7 * 24 * 3600_000,
          ).toISOString(),
          place_name: place,
          place_details: placeDetails,
        }),
      );
      await api.createEvent({
        community_id: 1,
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
        team_registration_enabled: policy !== "open" && teamRegistration,
        waitlist_enabled: policy !== "open" && waitlistEnabled,
        application_form: policy === "open" ? [] : applicationForm,
        activity_origin: origin,
        activity_type_id: Number(activityTypeId),
        semester_id: semesterId ? Number(semesterId) : null,
        lead_club_id: Number(leadClubId),
        participating_club_ids: participatingClubIds,
        partner_ids: partnerIds,
        base_points: basePoints,
        bonus_points_limit: bonusPointsLimit,
        alumni_relevant: alumniRelevant,
        hidden_from_public: !visibleToParticipants,
        occurrences,
      });
      setTitle("");
      setSlug("");
      setSlugTouched(false);
      setSummary("");
      setDescription("");
      setCoverImageUrl("");
      setApplicationForm([]);
      setMessage(
        presetClub
          ? "Черновик создан в разделе «События»"
          : "Черновик создан. Опубликуйте его в списке ниже.",
      );
      onCreated();
    } catch (reason) {
      setMessage(
        reason instanceof Error ? reason.message : "Не удалось создать событие",
      );
    } finally {
      setBusy(false);
    }
  };

  return (
    <details
      className={`admin-disclosure${presetClub ? " club-event-creator" : ""}`}
    >
      <summary>
        <span className="admin-disclosure__icon">
          <Icon name={presetClub ? "calendar" : "plus"} />
        </span>
        <span>
          <strong>
            {presetClub ? "Новое мероприятие клуба" : "Новое мероприятие"}
          </strong>
          <small>
            {presetClub
              ? `${presetClub.title} уже выбран организатором`
              : "Разовое событие или серия занятий"}
          </small>
        </span>
        <Icon className="admin-disclosure__chevron" name="chevron" />
      </summary>
      <form
        className="admin-form admin-form--inside"
        onSubmit={(event) => void create(event)}
      >
        <label>
          Название
          <input
            required
            value={title}
            onChange={(event) => {
              setTitle(event.target.value);
              if (!slugTouched) setSlug(slugify(event.target.value));
            }}
          />
        </label>
        <label>
          Адрес события
          <input
            required
            minLength={2}
            pattern="[a-z0-9][a-z0-9-]+"
            value={slug}
            onChange={(event) => {
              setSlug(event.target.value);
              setSlugTouched(true);
            }}
          />
          <small>
            Только латиница, цифры и дефисы. Нужен для постоянной ссылки.
          </small>
        </label>
        <ImageUploadField
          label="Обложка"
          value={coverImageUrl}
          onChange={setCoverImageUrl}
          hint="JPG, PNG, WebP или GIF · изображение показывается целиком · до 8 МБ"
        />
        <div className="form-grid">
          <label>
            Тип события
            <input
              required
              maxLength={64}
              value={eventType}
              onChange={(event) => setEventType(event.target.value)}
            />
            <small>Например: event, lecture, workshop, hackathon.</small>
          </label>
          <label>
            Краткое описание
            <textarea
              maxLength={500}
              value={summary}
              onChange={(event) => setSummary(event.target.value)}
            />
            <small>Показывается на карточке в афише.</small>
          </label>
        </div>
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
            Начало
            <input
              type="datetime-local"
              required
              value={startsAt}
              onChange={(event) => setStartsAt(event.target.value)}
            />
          </label>
          <label>
            Окончание
            <input
              type="datetime-local"
              required
              value={endsAt}
              onChange={(event) => setEndsAt(event.target.value)}
            />
          </label>
        </div>
        <div className="form-grid">
          <label>
            Место
            <input
              value={place}
              onChange={(event) => setPlace(event.target.value)}
            />
          </label>
          <label>
            Как найти / детали места
            <input
              value={placeDetails}
              onChange={(event) => setPlaceDetails(event.target.value)}
            />
          </label>
        </div>
        <label>
          Кампания
          <select
            value={campaignId}
            onChange={(event) => setCampaignId(event.target.value)}
          >
            <option value="">Без кампании</option>
            {campaigns.map((item) => (
              <option value={item.id} key={item.id}>
                {item.title}
              </option>
            ))}
          </select>
        </label>
        {presetClub ? (
          <div className="club-event-creator__owner">
            <Icon name="users" />
            <span>
              <small>Организатор</small>
              <strong>{presetClub.title}</strong>
            </span>
          </div>
        ) : (
          <>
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
            <label>
              Регулярный курс / серия
              <select
                value={seriesId}
                onChange={(event) => chooseSeries(event.target.value)}
              >
                <option value="">Разовое событие</option>
                {series.map((item) => (
                  <option value={item.id} key={item.id}>
                    {item.title}
                  </option>
                ))}
              </select>
              <small>
                Для курса организаторы, тип и семестр подставятся автоматически.
              </small>
            </label>
            {seriesId && (
              <label>
                Количество еженедельных занятий
                <input
                  type="number"
                  min={1}
                  max={26}
                  value={weeks}
                  onChange={(event) => setWeeks(Number(event.target.value))}
                />
                <small>
                  Первое — в указанную дату, следующие — с интервалом в неделю.
                  До 26 занятий за раз.
                </small>
              </label>
            )}
          </>
        )}
        <fieldset className="admin-fieldset">
          <legend>Видимость и аудитория</legend>
          <label className="checkbox-label option-card">
            <input
              type="checkbox"
              checked={visibleToParticipants}
              onChange={(event) =>
                setVisibleToParticipants(event.target.checked)
              }
            />
            <span>
              <strong>Показывать участникам</strong>
              <small>
                Выключите, чтобы оставить событие только в админке. Скрытый
                черновик не войдёт в массовую публикацию программы.
              </small>
            </span>
          </label>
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
                          event.target.value as "people" | "teams",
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
                Организатор должен подтверждать заявки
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
                  Использовать лист ожидания, когда места закончатся
                </label>
              )}
            </>
          )}
        </fieldset>
        {policy !== "open" && (
          <ApplicationFormBuilder
            value={applicationForm}
            onChange={setApplicationForm}
          />
        )}
        <fieldset className="admin-fieldset">
          <legend>Баллы</legend>
          <div className="form-grid">
            <label>
              За чекин
              <input
                type="number"
                min={0}
                max={1000}
                value={basePoints}
                onChange={(event) => setBasePoints(Number(event.target.value))}
              />
              <small>
                Начисляются автоматически за подтверждённое посещение.
              </small>
            </label>
            <label>
              Лимит бонусов
              <input
                type="number"
                min={0}
                max={1000}
                value={bonusPointsLimit}
                onChange={(event) =>
                  setBonusPointsLimit(Number(event.target.value))
                }
              />
              <small>
                Максимум дополнительных баллов одному участнику за занятие.
              </small>
            </label>
          </div>
        </fieldset>
        <button className="primary" disabled={busy} type="submit">
          <Icon name="plus" />
          {busy ? "Создаём…" : "Создать черновик"}
        </button>
        {message && (
          <p className="form-message" role="status">
            {message}
          </p>
        )}
      </form>
    </details>
  );
}

export function CampaignCreator({ onCreated }: { onCreated: () => void }) {
  const [title, setTitle] = useState("");
  const [slug, setSlug] = useState("");
  const [slugTouched, setSlugTouched] = useState(false);
  const [startsAt, setStartsAt] = useState(localValue(24));
  const [endsAt, setEndsAt] = useState(localValue(24 * 15));
  const [message, setMessage] = useState<string>();
  const create = async (event: React.FormEvent) => {
    event.preventDefault();
    try {
      await api.createCampaign({
        community_id: 1,
        slug,
        title,
        description: "",
        starts_at: new Date(startsAt).toISOString(),
        ends_at: new Date(endsAt).toISOString(),
        status: "draft",
        leaderboard_enabled: true,
      });
      setTitle("");
      setSlug("");
      setSlugTouched(false);
      setMessage("Черновик кампании создан");
      onCreated();
    } catch (reason) {
      setMessage(
        reason instanceof Error
          ? reason.message
          : "Не удалось создать кампанию",
      );
    }
  };
  return (
    <details className="admin-disclosure">
      <summary>
        <span className="admin-disclosure__icon">
          <Icon name="sparkles" />
        </span>
        <span>
          <strong>Новая кампания</strong>
          <small>Фестиваль или марафон мероприятий</small>
        </span>
        <Icon className="admin-disclosure__chevron" name="chevron" />
      </summary>
      <form
        className="admin-form admin-form--inside admin-form--compact"
        onSubmit={(event) => void create(event)}
      >
        <div className="form-grid">
          <label>
            Название
            <input
              required
              value={title}
              onChange={(event) => {
                setTitle(event.target.value);
                if (!slugTouched) setSlug(slugify(event.target.value));
              }}
            />
          </label>
          <label>
            Адрес кампании
            <input
              required
              pattern="[a-z0-9][a-z0-9-]+"
              value={slug}
              onChange={(event) => {
                setSlug(event.target.value);
                setSlugTouched(true);
              }}
            />
          </label>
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
        </div>
        <div className="audience-warning">
          <Icon name="lock" />
          <span>
            <strong>Кампания сохранится как черновик</strong>
            <small>
              Добавьте всю программу и опубликуйте её одной кнопкой ниже.
            </small>
          </span>
        </div>
        <button className="secondary" type="submit">
          <Icon name="plus" />
          Создать черновик
        </button>
        {message && (
          <p className="form-message" role="status">
            {message}
          </p>
        )}
      </form>
    </details>
  );
}

export function CampaignProgramPublisher({
  campaigns,
  events,
  reload,
}: {
  campaigns: Campaign[];
  events: EventSummary[];
  reload: () => void;
}) {
  const [target, setTarget] = useState<Campaign>();
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string>();
  const drafts = campaigns.filter((item) => item.status === "draft");
  const publish = async () => {
    if (!target) return;
    setBusy(true);
    setMessage(undefined);
    try {
      const result = await api.publishCampaignProgram(target.id);
      setMessage(
        `Программа опубликована: ${result.published_event_ids.length} мероприятий`,
      );
      setTarget(undefined);
      reload();
    } catch (reason) {
      setMessage(
        reason instanceof Error
          ? reason.message
          : "Не удалось опубликовать программу",
      );
    } finally {
      setBusy(false);
    }
  };
  if (!drafts.length) return null;
  return (
    <section className="program-publication">
      <SectionHeading
        title="Черновики программ"
        caption="До публикации их видят только администраторы"
      />
      {message && (
        <p className="form-message" role="status">
          {message}
        </p>
      )}
      <div className="admin-list">
        {drafts.map((campaign) => {
          const campaignEvents = events.filter(
            (item) => item.campaign_id === campaign.id,
          );
          const draftCount = campaignEvents.filter(
            (item) => item.status === "draft" && !item.hidden_from_public,
          ).length;
          const hiddenCount = campaignEvents.filter(
            (item) => item.hidden_from_public,
          ).length;
          return (
            <article className="admin-row" key={campaign.id}>
              <div>
                <StatusPill tone="neutral">Черновик</StatusPill>
                <strong>{campaign.title}</strong>
                <small>
                  {campaignEvents.length} мероприятий · {draftCount} к
                  публикации{hiddenCount ? ` · ${hiddenCount} скрыто` : ""}
                </small>
              </div>
              <button
                className="primary primary--fit"
                type="button"
                onClick={() => setTarget(campaign)}
              >
                <Icon name="send" size={16} />
                Опубликовать программу
              </button>
            </article>
          );
        })}
      </div>
      {target && (
        <div
          className="confirm-panel"
          role="alertdialog"
          aria-label="Публикация программы"
        >
          <span className="confirm-panel__icon">
            <Icon name="send" />
          </span>
          <div>
            <strong>Опубликовать «{target.title}»?</strong>
            <p>
              Кампания и готовые видимые черновики появятся в афише. Скрытые
              мероприятия останутся в админке. Рассылка пользователям не
              отправится.
            </p>
            <div className="confirm-panel__actions">
              <button
                className="primary primary--fit"
                disabled={busy}
                type="button"
                onClick={() => void publish()}
              >
                {busy ? "Публикуем…" : "Опубликовать видимые"}
              </button>
              <button
                className="ghost-button"
                disabled={busy}
                type="button"
                onClick={() => setTarget(undefined)}
              >
                Отмена
              </button>
            </div>
          </div>
        </div>
      )}
    </section>
  );
}
