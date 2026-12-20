import { useEffect, useMemo, useState } from "react";
import { adminApi as api } from "./api";
import { AttendanceExportButtons } from "../AttendanceExportButtons";
import type { AttributionCatalog, BroadcastPreview, EventDetails, EventSummary, KnowledgeSection, Series } from "../types";
import { EmptyState, formatDateTime, Icon, LoadingState, SectionHeading, StatusPill, statusLabels, statusTone } from "../ui";
import { AttributionFields, slugify } from "./shared";

export function CourseCreator({
  sections,
  catalog,
  onCreated,
}: {
  sections: KnowledgeSection[];
  catalog?: AttributionCatalog;
  onCreated?: () => void;
}) {
  const [title, setTitle] = useState("");
  const [slug, setSlug] = useState("");
  const [slugTouched, setSlugTouched] = useState(false);
  const [summary, setSummary] = useState("");
  const [description, setDescription] = useState("");
  const [chatUrl, setChatUrl] = useState("");
  const [message, setMessage] = useState<string>();
  const [origin, setOrigin] = useState("own");
  const [activityTypeId, setActivityTypeId] = useState("");
  const [semesterId, setSemesterId] = useState("");
  const [leadClubId, setLeadClubId] = useState("");
  const [participatingClubIds, setParticipatingClubIds] = useState<number[]>(
    [],
  );
  const [partnerIds, setPartnerIds] = useState<number[]>([]);
  useEffect(() => {
    if (catalog?.units.length === 1 && !leadClubId) {
      setLeadClubId(String(catalog.units[0].id));
    }
  }, [catalog, leadClubId]);
  useEffect(() => {
    if (!catalog) return;
    setActivityTypeId(
      (current) =>
        current ||
        String(
          catalog.activity_types.find((item) => item.slug === "course")?.id ||
            "",
        ),
    );
    setSemesterId(
      (current) =>
        current ||
        String(
          catalog.semesters.find((item) => item.status === "active")?.id || "",
        ),
    );
  }, [catalog]);
  const create = async (event: React.FormEvent) => {
    event.preventDefault();
    try {
      const attribution = {
        activity_origin: origin,
        activity_type_id: Number(activityTypeId),
        semester_id: semesterId ? Number(semesterId) : null,
        lead_club_id: Number(leadClubId),
        participating_club_ids: participatingClubIds,
        partner_ids: partnerIds,
      };
      const created = await api.createSeries({
        community_id: 1,
        slug,
        title,
        summary,
        description,
        series_type: "course",
        chat_url: chatUrl || null,
        status: "draft",
        ...attribution,
      });
      const courseSection = sections.find((item) => item.slug === "courses");
      if (courseSection)
        await api.createArticle({
          section_id: courseSection.id,
          slug,
          article_type: "course",
          title,
          summary,
          body: description,
          entity_type: "series",
          entity_id: created.id,
          status: "draft",
          ...attribution,
          links: chatUrl
            ? [
                {
                  label: "Чат курса",
                  url: chatUrl,
                  link_type: "chat",
                  sort_order: 0,
                },
              ]
            : [],
        });
      setTitle("");
      setSlug("");
      setSlugTouched(false);
      setSummary("");
      setDescription("");
      setChatUrl("");
      setMessage("Черновик курса создан");
      onCreated?.();
    } catch (reason) {
      setMessage(
        reason instanceof Error ? reason.message : "Не удалось создать курс",
      );
    }
  };
  return (
    <details className="admin-disclosure">
      <summary>
        <span className="admin-disclosure__icon">
          <Icon name="calendar" />
        </span>
        <span>
          <strong>Новый регулярный курс</strong>
          <small>Создаст черновики курса и страницы в базе знаний</small>
        </span>
        <Icon className="admin-disclosure__chevron" name="chevron" />
      </summary>
      <form
        className="admin-form admin-form--inside"
        onSubmit={(event) => void create(event)}
      >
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
          Адрес курса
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
          Краткое описание
          <textarea
            value={summary}
            onChange={(event) => setSummary(event.target.value)}
          />
        </label>
        <label>
          Полное описание
          <textarea
            value={description}
            onChange={(event) => setDescription(event.target.value)}
          />
        </label>
        <label>
          Чат курса
          <input
            type="url"
            value={chatUrl}
            onChange={(event) => setChatUrl(event.target.value)}
            placeholder="https://t.me/..."
          />
        </label>
        <div className="audience-warning">
          <Icon name="lock" />
          <span>
            <strong>Курс останется скрытым</strong>
            <small>
              Добавьте занятия в разделе «События», затем опубликуйте всю
              программу.
            </small>
          </span>
        </div>
        <button className="primary" type="submit">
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

function CourseAdminCard({
  course,
  lessons,
  canCommunicate,
  canAttendance,
  reload,
}: {
  course: Series;
  lessons: EventSummary[];
  canCommunicate: boolean;
  canAttendance: boolean;
  reload: () => void;
}) {
  const [title, setTitle] = useState(course.title);
  const [summary, setSummary] = useState(course.summary);
  const [description, setDescription] = useState(course.description);
  const [chatUrl, setChatUrl] = useState(course.chat_url || "");
  const [message, setMessage] = useState<string>();
  const [broadcast, setBroadcast] = useState("");
  const [attendedOnly, setAttendedOnly] = useState(true);
  const [broadcastStatus, setBroadcastStatus] = useState<string>();
  const [preview, setPreview] = useState<BroadcastPreview>();
  const [publishConfirm, setPublishConfirm] = useState(false);
  const [busy, setBusy] = useState(false);
  const draftLessons = lessons.filter((item) => item.status === "draft").length;
  const save = async (event: React.FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setMessage(undefined);
    try {
      await api.updateSeries(course.id, {
        title,
        summary,
        description,
        chat_url: chatUrl.trim() || null,
      });
      setMessage("Изменения курса сохранены без рассылки");
      reload();
    } catch (reason) {
      setMessage(
        reason instanceof Error ? reason.message : "Не удалось сохранить курс",
      );
    } finally {
      setBusy(false);
    }
  };
  const publish = async () => {
    setBusy(true);
    setMessage(undefined);
    try {
      const result = await api.publishSeriesProgram(course.id);
      setMessage(
        `Курс опубликован: ${result.published_event_ids.length} занятий`,
      );
      setPublishConfirm(false);
      reload();
    } catch (reason) {
      setMessage(
        reason instanceof Error
          ? reason.message
          : "Не удалось опубликовать курс",
      );
    } finally {
      setBusy(false);
    }
  };
  const checkAudience = async () => {
    if (busy || !broadcast.trim()) return;
    setBusy(true);
    setBroadcastStatus(undefined);
    setPreview(undefined);
    try {
      const result = await api.broadcastPreflight("series_members", {
        series_id: course.id,
        attended_only: attendedOnly,
      });
      setPreview(result);
      setBroadcastStatus(
        `Получателей: ${result.recipient_count}. Сообщение ещё не отправлено`,
      );
    } catch (reason) {
      setBroadcastStatus(
        reason instanceof Error
          ? reason.message
          : "Не удалось проверить получателей",
      );
    } finally {
      setBusy(false);
    }
  };
  const send = async () => {
    if (busy || !preview || !preview.recipient_count || !broadcast.trim()) return;
    setBusy(true);
    setBroadcastStatus(undefined);
    try {
      await api.createBroadcast({
        audience: "series_members",
        message: broadcast.trim(),
        send_immediately: true,
        disable_notification: false,
        preview_id: preview.id,
      });
      setBroadcastStatus(
        `Сообщение поставлено в очередь для ${preview.recipient_count} участников`,
      );
      setBroadcast("");
      setPreview(undefined);
    } catch (reason) {
      setBroadcastStatus(
        reason instanceof Error
          ? reason.message
          : "Не удалось отправить сообщение",
      );
      setPreview(undefined);
    } finally {
      setBusy(false);
    }
  };
  return (
    <details className="admin-disclosure course-admin-card">
      <summary>
        <span className="admin-disclosure__icon">
          <Icon name="book" />
        </span>
        <span>
          <strong>{course.title}</strong>
          <small>
            {lessons.length} занятий · {draftLessons} в черновике
          </small>
        </span>
        <StatusPill
          tone={course.status === "published" ? "success" : "neutral"}
        >
          {course.status === "published" ? "Опубликован" : "Черновик"}
        </StatusPill>
        <Icon className="admin-disclosure__chevron" name="chevron" />
      </summary>
      <div className="admin-form admin-form--inside">
        {canAttendance && <AttendanceExportButtons scope="series" resourceId={course.id} label="Посещаемость всего курса" />}
        {message && (
          <p className="form-message" role="status">
            {message}
          </p>
        )}
        <form
          className="admin-form course-editor-form"
          onSubmit={(event) => void save(event)}
        >
          <label>
            Название
            <input
              required
              value={title}
              onChange={(event) => setTitle(event.target.value)}
            />
          </label>
          <label>
            Краткое описание
            <textarea
              maxLength={500}
              value={summary}
              onChange={(event) => setSummary(event.target.value)}
            />
          </label>
          <label>
            Полное описание
            <textarea
              className="large-textarea"
              maxLength={20000}
              value={description}
              onChange={(event) => setDescription(event.target.value)}
            />
          </label>
          <label>
            Чат курса
            <input
              type="url"
              value={chatUrl}
              onChange={(event) => setChatUrl(event.target.value)}
              placeholder="https://t.me/..."
            />
          </label>
          <button className="secondary" disabled={busy} type="submit">
            <Icon name="check" />
            Сохранить без рассылки
          </button>
        </form>
        <section className="course-lessons">
          <strong>Расписание</strong>
          {lessons.map((lesson) => (
            <div className="course-lesson-row" key={lesson.id}>
              <span>
                <strong>{lesson.title}</strong>
                <small>
                  {formatDateTime(lesson.next_occurrence?.starts_at)}
                  {lesson.next_occurrence?.place_name
                    ? ` · ${lesson.next_occurrence.place_name}`
                    : ""}
                </small>
              </span>
              <StatusPill
                tone={lesson.status === "published" ? "success" : "neutral"}
              >
                {lesson.status === "published" ? "Опубликовано" : "Черновик"}
              </StatusPill>
            </div>
          ))}
          {!lessons.length && (
            <p className="inline-hint">
              Добавьте первое занятие в разделе «События» и выберите этот курс.
            </p>
          )}
        </section>
        {course.status === "draft" && (
          <>
            <button
              className="primary primary--fit"
              disabled={busy || !lessons.length}
              type="button"
              onClick={() => setPublishConfirm(true)}
            >
              <Icon name="send" />
              Опубликовать весь курс
            </button>
            {publishConfirm && (
              <div
                className="confirm-panel"
                role="alertdialog"
                aria-label="Публикация курса"
              >
                <span className="confirm-panel__icon">
                  <Icon name="send" />
                </span>
                <div>
                  <strong>Опубликовать курс и все занятия?</strong>
                  <p>
                    Курс, его страница и готовые черновики занятий одновременно
                    станут видны участникам. Рассылка не отправится.
                  </p>
                  <div className="confirm-panel__actions">
                    <button
                      className="primary primary--fit"
                      disabled={busy}
                      type="button"
                      onClick={() => void publish()}
                    >
                      {busy ? "Публикуем…" : "Опубликовать всё"}
                    </button>
                    <button
                      className="ghost-button"
                      disabled={busy}
                      type="button"
                      onClick={() => setPublishConfirm(false)}
                    >
                      Отмена
                    </button>
                  </div>
                </div>
              </div>
            )}
          </>
        )}
        {canCommunicate && (
          <section className="course-broadcast">
            <strong>Сообщение участникам курса</strong>
            <label>
              Получатели
              <select
                value={attendedOnly ? "attendees" : "members"}
                disabled={busy}
                onChange={(event) => {
                  setAttendedOnly(event.target.value === "attendees");
                  setPreview(undefined);
                  setBroadcastStatus(undefined);
                }}
              >
                <option value="attendees">Посетившие курс</option>
                <option value="members">Подписчики и записавшиеся</option>
              </select>
            </label>
            <p className="inline-hint">
              {attendedOnly
                ? "Все, у кого есть хотя бы одно подтверждённое посещение курса. Каждый получит одно сообщение."
                : "Подписчики курса, добавившие занятия в планы и участники с активными заявками."}
            </p>
            <label>
              Текст сообщения
              <textarea
                required
                minLength={1}
                maxLength={4000}
                value={broadcast}
                disabled={busy}
                onChange={(event) => {
                  setBroadcast(event.target.value);
                  setPreview(undefined);
                  setBroadcastStatus(undefined);
                }}
              />
            </label>
            {preview && (
              <div className="audience-warning">
                <Icon name="users" />
                <span>
                  <strong>{preview.recipient_count} получателей</strong>
                  <small>Проверка действует 10 минут.</small>
                </span>
              </div>
            )}
            {broadcastStatus && (
              <p className="form-message" role="status">{broadcastStatus}</p>
            )}
            <div className="confirm-panel__actions">
              {preview ? (
                <button
                  className="danger-button"
                  disabled={busy || !preview.recipient_count}
                  type="button"
                  onClick={() => void send()}
                >
                  {busy
                    ? "Ставим в очередь…"
                    : `Отправить ${preview.recipient_count} участникам`}
                </button>
              ) : (
                <button
                  className="secondary"
                  disabled={busy || !broadcast.trim()}
                  type="button"
                  onClick={() => void checkAudience()}
                >
                  <Icon name="users" />
                  Проверить получателей
                </button>
              )}
            </div>
          </section>
        )}
      </div>
    </details>
  );
}

function CourseWorkspaceEditor({
  courses,
  events,
  canCreate,
  canCommunicate,
  canAttendance,
  reload,
}: {
  courses: Series[];
  events: EventSummary[];
  canCreate: boolean;
  canCommunicate: boolean;
  canAttendance: boolean;
  reload: () => void;
}) {
  const [sections, setSections] = useState<KnowledgeSection[]>([]);
  const [catalog, setCatalog] = useState<AttributionCatalog>();
  const [message, setMessage] = useState<string>();
  useEffect(() => {
    if (!canCreate) return;
    void Promise.all([api.adminSections(), api.attributionCatalog()])
      .then(([nextSections, nextCatalog]) => {
        setSections(nextSections);
        setCatalog(nextCatalog);
      })
      .catch((reason) =>
        setMessage(
          reason instanceof Error
            ? reason.message
            : "Не удалось загрузить форму курса",
        ),
      );
  }, [canCreate]);
  const courseItems = courses.filter((item) => item.series_type === "course");
  return (
    <>
      {message && (
        <p className="form-message" role="status">
          {message}
        </p>
      )}
      {canCreate && (
        <CourseCreator
          sections={sections}
          catalog={catalog}
          onCreated={reload}
        />
      )}
      <div className="audience-warning">
        <Icon name="calendar" />
        <span>
          <strong>Занятия добавляются в разделе «События»</strong>
          <small>
            Выберите курс и создайте одно занятие, произвольные даты или
            еженедельное повторение.
          </small>
        </span>
      </div>
      <SectionHeading
        title="Курсы"
        caption={`${courseItems.length} в доступной области`}
      />
      {courseItems.map((course) => (
        <CourseAdminCard
          course={course}
          lessons={events.filter((item) => item.series_id === course.id)}
          canCommunicate={canCommunicate}
          canAttendance={canAttendance}
          reload={reload}
          key={course.id}
        />
      ))}
      {!courseItems.length && (
        <EmptyState
          icon="book"
          title="Курсов пока нет"
          text={
            canCreate
              ? "Создайте первый черновик курса выше."
              : "Вам ещё не назначили курс."
          }
        />
      )}
    </>
  );
}

function CourseAttendanceSchedule({
  courses,
  events,
  chooseOccurrence,
}: {
  courses: Series[];
  events: EventSummary[];
  chooseOccurrence: (event: EventSummary) => void;
}) {
  const [details, setDetails] = useState<EventDetails[]>([]);
  const [loading, setLoading] = useState(false);
  const [message, setMessage] = useState<string>();
  const courseIds = useMemo(
    () =>
      new Set(
        courses
          .filter((item) => item.series_type === "course")
          .map((item) => item.id),
      ),
    [courses],
  );
  const courseEvents = useMemo(
    () =>
      events.filter(
        (item) => item.series_id !== null && courseIds.has(item.series_id),
      ),
    [courseIds, events],
  );
  useEffect(() => {
    let active = true;
    if (!courseEvents.length) {
      setDetails([]);
      return () => {
        active = false;
      };
    }
    setLoading(true);
    setMessage(undefined);
    void Promise.all(courseEvents.map((item) => api.adminEvent(item.id)))
      .then((items) => {
        if (active) setDetails(items);
      })
      .catch((reason) => {
        if (active)
          setMessage(
            reason instanceof Error
              ? reason.message
              : "Не удалось загрузить занятия",
          );
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [courseEvents]);

  const courseById = useMemo(
    () => new Map(courses.map((item) => [item.id, item.title])),
    [courses],
  );
  const occurrences = useMemo(
    () =>
      details
        .flatMap((event) =>
          event.occurrences.map((occurrence) => ({ event, occurrence })),
        )
        .sort(
          (left, right) =>
            new Date(left.occurrence.starts_at).getTime() -
            new Date(right.occurrence.starts_at).getTime(),
        ),
    [details],
  );

  return (
    <section className="course-attendance-schedule">
      <SectionHeading
        title="Чекин занятий"
        caption="У каждой даты свой QR-код, список посещений и баллы"
      />
      {message && (
        <p className="form-message" role="status">
          {message}
        </p>
      )}
      {loading ? (
        <LoadingState label="Загружаем даты занятий…" />
      ) : (
        <div className="course-occurrence-list">
          {occurrences.map(({ event, occurrence }) => (
            <article className="course-occurrence-row" key={occurrence.id}>
              <span className="course-occurrence-row__date">
                <strong>{formatDateTime(occurrence.starts_at)}</strong>
                <small>{courseById.get(event.series_id || 0) || "Курс"}</small>
              </span>
              <span className="course-occurrence-row__lesson">
                <strong>{event.title}</strong>
                <small>{occurrence.place_name || "Место не указано"}</small>
              </span>
              <StatusPill tone={statusTone(occurrence.status)}>
                {statusLabels[occurrence.status] || occurrence.status}
              </StatusPill>
              <button
                className="secondary course-occurrence-row__checkin"
                disabled={occurrence.status === "cancelled"}
                type="button"
                onClick={() =>
                  chooseOccurrence({ ...event, next_occurrence: occurrence })
                }
              >
                <Icon name="qr" size={16} />
                Чекин
              </button>
            </article>
          ))}
        </div>
      )}
      {!loading && !occurrences.length && (
        <EmptyState
          icon="calendar"
          title="Занятий пока нет"
          text="Добавьте события в курс — каждая дата появится здесь с отдельным чекином."
        />
      )}
    </section>
  );
}

export function CourseWorkspace({
  courses,
  events,
  canCreate,
  canCommunicate,
  canAttendance,
  reload,
  chooseOccurrence,
}: {
  courses: Series[];
  events: EventSummary[];
  canCreate: boolean;
  canCommunicate: boolean;
  canAttendance: boolean;
  reload: () => void;
  chooseOccurrence: (event: EventSummary) => void;
}) {
  return (
    <>
      <CourseWorkspaceEditor
        courses={courses}
        events={events}
        canCreate={canCreate}
        canCommunicate={canCommunicate}
        canAttendance={canAttendance}
        reload={reload}
      />
      {canAttendance && (
        <CourseAttendanceSchedule
          courses={courses}
          events={events}
          chooseOccurrence={chooseOccurrence}
        />
      )}
    </>
  );
}
