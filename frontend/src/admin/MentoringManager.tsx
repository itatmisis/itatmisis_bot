import { useEffect, useMemo, useState } from "react";
import { adminApi as api } from "./api";
import { formatMentorshipDateTime, mentorshipRequestDetails, mentorshipStageLabels } from "../mentorshipAdmin";
import { savePreparedDownload, type PreparedDownload } from "../downloads";
import type { Mentor, MentorSummary, AdminMentorshipRequest, MentorshipProgramSettings, MentorshipRequest, UserLookup } from "../types";
import { telegram } from "../telegram";
import { EmptyState, formatDateTime, Icon, LoadingState, SectionHeading, StatusPill } from "../ui";
import { ImageUploadField, TelegramContactLink, TelegramUserPicker, copyText, slugify, useUnsavedChangesGuard } from "./shared";

function mentorshipDraft(item: MentorshipRequest): string {
  const mentorFirstName = item.mentor_name?.trim().split(/\s+/)[0];
  const contact = item.user_username
    ? `@${item.user_username}`
    : `Telegram ID ${item.user_id}`;
  return [
    `Привет${mentorFirstName ? `, ${mentorFirstName}` : ""}!`,
    "",
    `Тебе поступил новый запрос от менти ${item.user_name || `с Telegram ID ${item.user_id}`}.`,
    `Контакт менти: ${contact}`,
    "",
    `Запрос: ${item.goal.length > 1500 ? `${item.goal.slice(0, 1499).trimEnd()}…` : item.goal}`,
    item.context
      ? `Контекст: ${item.context.length > 1500 ? `${item.context.slice(0, 1499).trimEnd()}…` : item.context}`
      : undefined,
    item.preferred_format
      ? `Предпочтительный формат: ${item.preferred_format}`
      : undefined,
    "",
    "Скажи, пожалуйста, удастся ли связаться?",
  ]
    .filter((line): line is string => line !== undefined)
    .join("\n");
}

type MentoringTab = "requests" | "mentors";

type MentorshipRequestFilter = "all" | MentorshipRequest["status"];

const mentorshipRequestFilters: Array<{
  value: MentorshipRequestFilter;
  label: string;
}> = [
  { value: "all", label: "Все" },
  { value: "submitted", label: "Новые" },
  { value: "matching", label: "Подбор" },
  { value: "contacted", label: "Контакт передан" },
  { value: "accepted", label: "В работе" },
  { value: "completed", label: "Завершённые" },
  { value: "rejected", label: "Отклонённые" },
  { value: "withdrawn", label: "Отозванные" },
];

function mentorLinksText(links: Mentor["links"]): string {
  return links.map((link) => `${link.label} | ${link.url}`).join("\n");
}

function parseMentorLinks(value: string): Mentor["links"] {
  return value
    .split("\n")
    .map((line) => line.trim())
    .filter(Boolean)
    .map((line) => {
      const separator = line.indexOf("|");
      if (separator < 1 || separator === line.length - 1) {
        throw new Error(
          "Укажите каждую ссылку в формате «Подпись | https://…»",
        );
      }
      return {
        label: line.slice(0, separator).trim(),
        url: line.slice(separator + 1).trim(),
      };
    });
}

function MentorAdminRow({
  mentor,
  onUpdated,
}: {
  mentor: MentorSummary;
  onUpdated: (item: MentorSummary) => void;
}) {
  const [detail, setDetail] = useState<Mentor>();
  const [loading, setLoading] = useState(false);
  const [displayName, setDisplayName] = useState(mentor.display_name);
  const [slug, setSlug] = useState(mentor.slug);
  const [headline, setHeadline] = useState(mentor.headline);
  const [specialties, setSpecialties] = useState(mentor.specialties.join(", "));
  const [formats, setFormats] = useState(mentor.formats.join(", "));
  const [bio, setBio] = useState("");
  const [workExperience, setWorkExperience] = useState("");
  const [helpTopics, setHelpTopics] = useState("");
  const [audiences, setAudiences] = useState("");
  const [links, setLinks] = useState("");
  const [photoUrl, setPhotoUrl] = useState(mentor.photo_url || "");
  const [sourceUrl, setSourceUrl] = useState(mentor.source_url || "");
  const [sortOrder, setSortOrder] = useState(mentor.sort_order || 0);
  const [publicationStatus, setPublicationStatus] = useState(mentor.status);
  const [availabilityStatus, setAvailabilityStatus] = useState(
    mentor.availability_status,
  );
  const [telegramUser, setTelegramUser] = useState<UserLookup | undefined>(
    mentor.telegram_user_id
      ? {
          id: mentor.telegram_user_id,
          display_name:
            mentor.telegram_user_name ||
            `Пользователь ${mentor.telegram_user_id}`,
          username: mentor.telegram_username || null,
          educational_group: null,
        }
      : undefined,
  );
  const [message, setMessage] = useState<string>();
  const isDirty = Boolean(
    detail &&
      (displayName !== detail.display_name ||
        slug !== detail.slug ||
        headline !== detail.headline ||
        bio !== detail.bio ||
        workExperience !== detail.work_experience ||
        helpTopics !== detail.help_topics ||
        audiences !== detail.audiences ||
        links !== mentorLinksText(detail.links) ||
        publicationStatus !== detail.status ||
        availabilityStatus !== detail.availability_status),
  );
  useUnsavedChangesGuard(isDirty);

  const applyDetail = (item: Mentor) => {
    setDetail(item);
    setDisplayName(item.display_name);
    setSlug(item.slug);
    setHeadline(item.headline);
    setSpecialties(item.specialties.join(", "));
    setFormats(item.formats.join(", "));
    setBio(item.bio);
    setWorkExperience(item.work_experience);
    setHelpTopics(item.help_topics);
    setAudiences(item.audiences);
    setLinks(mentorLinksText(item.links));
    setPhotoUrl(item.photo_url || "");
    setSourceUrl(item.source_url || "");
    setSortOrder(item.sort_order || 0);
    setPublicationStatus(item.status);
    setAvailabilityStatus(item.availability_status);
    setTelegramUser(
      item.telegram_user_id
        ? {
            id: item.telegram_user_id,
            display_name:
              item.telegram_user_name ||
              `Пользователь ${item.telegram_user_id}`,
            username: item.telegram_username || null,
            educational_group: null,
          }
        : undefined,
    );
  };
  const open = async (event: React.SyntheticEvent<HTMLDetailsElement>) => {
    if (!event.currentTarget.open || detail || loading) return;
    setLoading(true);
    setMessage(undefined);
    try {
      applyDetail(await api.adminMentor(mentor.id));
    } catch (reason) {
      setMessage(
        reason instanceof Error
          ? reason.message
          : "Не удалось загрузить профиль",
      );
    } finally {
      setLoading(false);
    }
  };
  const save = async (event: React.FormEvent) => {
    event.preventDefault();
    try {
      const updated = await api.updateMentor(mentor.id, {
        display_name: displayName,
        slug,
        headline,
        bio,
        work_experience: workExperience,
        help_topics: helpTopics,
        audiences,
        specialties: specialties
          .split(",")
          .map((item) => item.trim())
          .filter(Boolean),
        formats: formats
          .split(",")
          .map((item) => item.trim())
          .filter(Boolean),
        links: parseMentorLinks(links),
        photo_url: photoUrl || null,
        source_url: sourceUrl || null,
        sort_order: sortOrder,
        status: publicationStatus,
        availability_status: availabilityStatus,
        telegram_user_id: telegramUser?.id || null,
      });
      applyDetail(updated);
      onUpdated(updated);
      setMessage("Профиль сохранён");
    } catch (reason) {
      setMessage(
        reason instanceof Error
          ? reason.message
          : "Не удалось сохранить профиль",
      );
    }
  };
  return (
    <details
      className="admin-disclosure mentor-admin-row"
      onToggle={(event) => void open(event)}
    >
      <summary>
        <span className="user-avatar" aria-hidden="true">
          {mentor.display_name.slice(0, 1)}
          {mentor.photo_url && (
            <img src={mentor.photo_url} alt="" loading="lazy" />
          )}
        </span>
        <span>
          <strong>{mentor.display_name}</strong>
          <small>{mentor.headline || "Профиль без описания"}</small>
        </span>
        {mentor.telegram_user_id && (
          <StatusPill tone="success">Telegram привязан</StatusPill>
        )}
        <StatusPill
          tone={mentor.status === "published" ? "success" : "neutral"}
        >
          {mentor.status === "published"
            ? "Опубликован"
            : mentor.status === "draft"
              ? "Черновик"
              : "Архив"}
        </StatusPill>
        <Icon className="admin-disclosure__chevron" name="chevron" />
      </summary>
      {loading ? (
        <LoadingState label="Загружаем профиль…" />
      ) : detail ? (
        <form
          className="admin-form admin-form--inside"
          onSubmit={(event) => void save(event)}
        >
          <fieldset className="admin-fieldset">
            <legend>Публичный профиль</legend>
            <div className="form-grid">
              <label>
                Имя
                <input
                  required
                  minLength={2}
                  value={displayName}
                  onChange={(event) => setDisplayName(event.target.value)}
                />
              </label>
              <label>
                Адрес профиля
                <input
                  required
                  pattern="[a-z0-9][a-z0-9-]+"
                  value={slug}
                  onChange={(event) => setSlug(event.target.value)}
                />
              </label>
            </div>
            <label>
              Короткое описание
              <input
                value={headline}
                onChange={(event) => setHeadline(event.target.value)}
                placeholder="Backend · Golang · Карьера"
              />
            </label>
            <div className="form-grid">
              <label>
                Направления
                <input
                  value={specialties}
                  onChange={(event) => setSpecialties(event.target.value)}
                  placeholder="Backend, Golang, Карьера"
                />
              </label>
              <label>
                Форматы общения
                <input
                  value={formats}
                  onChange={(event) => setFormats(event.target.value)}
                  placeholder="Созвон, Переписка"
                />
              </label>
            </div>
            <ImageUploadField
              avatar
              label="Фотография"
              value={photoUrl}
              onChange={setPhotoUrl}
            />
            <label>
              О менторе
              <textarea
                className="large-textarea"
                value={bio}
                onChange={(event) => setBio(event.target.value)}
              />
            </label>
            <label>
              Опыт
              <textarea
                className="large-textarea"
                value={workExperience}
                onChange={(event) => setWorkExperience(event.target.value)}
              />
            </label>
            <label>
              С чем поможет
              <textarea
                className="large-textarea"
                value={helpTopics}
                onChange={(event) => setHelpTopics(event.target.value)}
              />
            </label>
            <label>
              Для кого
              <textarea
                value={audiences}
                onChange={(event) => setAudiences(event.target.value)}
              />
            </label>
            <label>
              Ссылки
              <textarea
                value={links}
                onChange={(event) => setLinks(event.target.value)}
                placeholder="Telegram | https://t.me/username"
              />
              <small>По одной на строку: подпись | URL</small>
            </label>
            <label>
              Исходная страница, если есть
              <input
                type="url"
                value={sourceUrl}
                onChange={(event) => setSourceUrl(event.target.value)}
              />
            </label>
          </fieldset>
          <fieldset className="admin-fieldset">
            <legend>Telegram ментора</legend>
            <TelegramUserPicker
              selected={telegramUser}
              onChange={setTelegramUser}
            />
          </fieldset>
          <div className="form-grid">
            <label>
              Публикация
              <select
                value={publicationStatus}
                onChange={(event) =>
                  setPublicationStatus(
                    event.target.value as MentorSummary["status"],
                  )
                }
              >
                <option value="draft">Черновик</option>
                <option value="published">Опубликован</option>
                <option value="archived">Архив</option>
              </select>
            </label>
            <label>
              Приём заявок
              <select
                value={availabilityStatus}
                onChange={(event) =>
                  setAvailabilityStatus(
                    event.target.value as MentorSummary["availability_status"],
                  )
                }
              >
                <option value="open">Открыт</option>
                <option value="limited">Мало мест</option>
                <option value="closed">Закрыт</option>
              </select>
            </label>
            <label>
              Порядок в каталоге
              <input
                type="number"
                min={-10000}
                max={10000}
                value={sortOrder}
                onChange={(event) => setSortOrder(Number(event.target.value))}
              />
            </label>
          </div>
          <button className="primary" type="submit">
            <Icon name="check" />
            Сохранить профиль
          </button>
          {message && (
            <p className="form-message" role="status">
              {message}
            </p>
          )}
        </form>
      ) : message ? (
        <p className="form-message" role="alert">
          {message}
        </p>
      ) : null}
    </details>
  );
}

function MentorshipManagerComment({ value, onSave }: {
  value: string;
  onSave: (comment: string) => Promise<boolean>;
}) {
  const [draft, setDraft] = useState(value);
  const [busy, setBusy] = useState(false);
  useEffect(() => setDraft(value), [value]);
  const save = async (event: React.FormEvent) => {
    event.preventDefault();
    if (busy || draft === value) return;
    setBusy(true);
    try {
      await onSave(draft);
    } finally {
      setBusy(false);
    }
  };
  return (
    <form className="mentorship-manager-comment" onSubmit={(event) => void save(event)}>
      <label>
        Комментарий менеджера
        <textarea value={draft} onChange={(event) => setDraft(event.target.value)} maxLength={5000} rows={4} disabled={busy} />
      </label>
      <small>Виден только в админке</small>
      <button className="secondary" type="submit" disabled={busy || draft === value}>
        {busy ? "Сохраняем…" : "Сохранить комментарий"}
      </button>
    </form>
  );
}

export function MentoringManager({
  canEdit,
  canReview,
  mode = "combined",
}: {
  canEdit: boolean;
  canReview: boolean;
  mode?: "catalog" | "requests" | "combined";
}) {
  const [mentors, setMentors] = useState<MentorSummary[]>([]);
  const [requests, setRequests] = useState<AdminMentorshipRequest[]>([]);
  const [name, setName] = useState("");
  const [slug, setSlug] = useState("");
  const [slugTouched, setSlugTouched] = useState(false);
  const [headline, setHeadline] = useState("");
  const [specialties, setSpecialties] = useState("");
  const [formats, setFormats] = useState("");
  const [bio, setBio] = useState("");
  const [workExperience, setWorkExperience] = useState("");
  const [helpTopics, setHelpTopics] = useState("");
  const [audiences, setAudiences] = useState("");
  const [links, setLinks] = useState("");
  const [photoUrl, setPhotoUrl] = useState("");
  const [sourceUrl, setSourceUrl] = useState("");
  const [sortOrder, setSortOrder] = useState(0);
  const [publicationStatus, setPublicationStatus] =
    useState<MentorSummary["status"]>("draft");
  const [availabilityStatus, setAvailabilityStatus] =
    useState<MentorSummary["availability_status"]>("open");
  const [telegramUser, setTelegramUser] = useState<UserLookup>();
  const [message, setMessage] = useState<string>();
  const [copiedRequestId, setCopiedRequestId] = useState<number>();
  const [copiedDetailsId, setCopiedDetailsId] = useState<number>();
  const [mentorshipExport, setMentorshipExport] = useState<PreparedDownload>();
  const [noteDrafts, setNoteDrafts] = useState<Record<number, string>>({});
  const [settings, setSettings] = useState<MentorshipProgramSettings>();
  const [notificationChatId, setNotificationChatId] = useState("");
  const [notificationThreadId, setNotificationThreadId] = useState("");
  const [activeTab, setActiveTab] = useState<MentoringTab>(
    mode === "catalog" ? "mentors" : canReview ? "requests" : "mentors",
  );
  const [requestFilter, setRequestFilter] =
    useState<MentorshipRequestFilter>("all");
  useEffect(() => {
    if (!mentorshipExport) return;
    const timer = window.setTimeout(() => setMentorshipExport(undefined), mentorshipExport.expires_in * 1000);
    return () => window.clearTimeout(timer);
  }, [mentorshipExport]);
  const load = () => {
    const mentorRequest = api.mentors(undefined, undefined, canEdit);
    const requestRequest = canReview && mode !== "catalog"
      ? api.adminMentorshipRequests()
      : Promise.resolve([] as AdminMentorshipRequest[]);
    const settingsRequest = canReview && mode !== "catalog"
      ? api.mentorshipSettings()
      : Promise.resolve(undefined);
    void Promise.all([mentorRequest, requestRequest, settingsRequest])
      .then(([mentorItems, requestItems, loadedSettings]) => {
        setMentors(mentorItems);
        setRequests(requestItems);
        setNoteDrafts(Object.fromEntries(requestItems.map((item) => [item.id, item.admin_note || ""])));
        if (loadedSettings) {
          setSettings(loadedSettings);
          setNotificationChatId(
            loadedSettings.notification_chat_id
              ? String(loadedSettings.notification_chat_id)
              : "",
          );
          setNotificationThreadId(
            loadedSettings.notification_thread_id
              ? String(loadedSettings.notification_thread_id)
              : "",
          );
        }
      })
      .catch((reason) =>
        setMessage(
          reason instanceof Error
            ? reason.message
            : "Не удалось загрузить менторскую программу",
        ),
      );
  };
  useEffect(load, [canEdit, canReview, mode]);
  useEffect(() => {
    if (mode === "catalog") setActiveTab("mentors");
    if (mode === "requests") setActiveTab("requests");
  }, [mode]);
  const create = async (event: React.FormEvent) => {
    event.preventDefault();
    try {
      await api.createMentor({
        community_id: 1,
        slug,
        display_name: name,
        headline,
        bio,
        work_experience: workExperience,
        help_topics: helpTopics,
        audiences,
        specialties: specialties
          .split(",")
          .map((item) => item.trim())
          .filter(Boolean),
        formats: formats
          .split(",")
          .map((item) => item.trim())
          .filter(Boolean),
        links: parseMentorLinks(links),
        availability_status: availabilityStatus,
        status: publicationStatus,
        photo_url: photoUrl || null,
        source_url: sourceUrl || null,
        sort_order: sortOrder,
        telegram_user_id: telegramUser?.id || null,
      });
      setName("");
      setSlug("");
      setSlugTouched(false);
      setHeadline("");
      setSpecialties("");
      setFormats("");
      setBio("");
      setWorkExperience("");
      setHelpTopics("");
      setAudiences("");
      setLinks("");
      setPhotoUrl("");
      setSourceUrl("");
      setSortOrder(0);
      setPublicationStatus("draft");
      setAvailabilityStatus("open");
      setTelegramUser(undefined);
      setMessage(
        publicationStatus === "published"
          ? "Профиль ментора опубликован"
          : "Черновик ментора создан",
      );
      load();
    } catch (reason) {
      setMessage(
        reason instanceof Error ? reason.message : "Не удалось создать ментора",
      );
    }
  };
  const review = async (
    requestId: number,
    payload: Record<string, unknown>,
    successMessage = "Заявка обновлена",
  ) => {
    try {
      const updated = await api.reviewMentorshipRequest(requestId, payload);
      setRequests((items) =>
        items.map((item) => (item.id === requestId ? updated : item)),
      );
      setMessage(successMessage);
      return true;
    } catch (reason) {
      setMessage(
        reason instanceof Error ? reason.message : "Не удалось обновить заявку",
      );
      return false;
    }
  };
  const copyDraft = async (item: MentorshipRequest) => {
    try {
      await copyText(mentorshipDraft(item));
      setCopiedRequestId(item.id);
      window.setTimeout(
        () =>
          setCopiedRequestId((current) =>
            current === item.id ? undefined : current,
          ),
        1800,
      );
    } catch (reason) {
      setMessage(
        reason instanceof Error
          ? reason.message
          : "Не удалось скопировать текст",
      );
    }
  };
  const copyDetails = async (item: AdminMentorshipRequest) => {
    try {
      await copyText(mentorshipRequestDetails(item));
      setCopiedDetailsId(item.id);
      window.setTimeout(() => setCopiedDetailsId((current) => current === item.id ? undefined : current), 1800);
    } catch (reason) {
      setMessage(reason instanceof Error ? reason.message : "Не удалось скопировать заявку. Попробуйте снова");
    }
  };
  const exportCsv = async (kind: "requests" | "mentors" | "events") => {
    setMentorshipExport(undefined);
    try {
      const file = await api.prepareMentorshipExport(kind);
      setMentorshipExport(file);
      const result = await savePreparedDownload(file);
      setMessage(result === "cancelled" ? "Скачивание отменено"
        : result === "opened" ? "Файл открыт в браузере для скачивания"
        : "Скачивание началось");
    } catch (reason) {
      setMessage(reason instanceof Error ? reason.message : "Не удалось скачать CSV");
    }
  };
  const saveSettings = async (event: React.FormEvent) => {
    event.preventDefault();
    const chatId = notificationChatId.trim()
      ? Number(notificationChatId)
      : null;
    const threadId = notificationThreadId.trim()
      ? Number(notificationThreadId)
      : null;
    if (
      (chatId !== null && !Number.isSafeInteger(chatId)) ||
      (threadId !== null && (!Number.isSafeInteger(threadId) || threadId <= 0))
    ) {
      setMessage("Проверьте ID чата и темы");
      return;
    }
    try {
      const updated = await api.updateMentorshipSettings({
        notification_chat_id: chatId,
        notification_thread_id: threadId,
      });
      setSettings(updated);
      setMessage(
        "Канал уведомлений сохранён. Тестовое сообщение не отправлялось.",
      );
    } catch (reason) {
      setMessage(
        reason instanceof Error
          ? reason.message
          : "Не удалось сохранить настройки",
      );
    }
  };
  const activeRequests = requests.filter(
    (item) => !["completed", "rejected", "withdrawn"].includes(item.status),
  );
  const filteredRequests = useMemo(
    () =>
      requestFilter === "all"
        ? requests
        : requests.filter((item) => item.status === requestFilter),
    [requestFilter, requests],
  );
  return (
    <>
      <SectionHeading
        title={mode === "catalog" ? "Менторы" : mode === "requests" ? "Заявки менторства" : "Менторская программа"}
        caption={mode === "catalog" ? "Профили для Mini App и info.itatmisis.ru" : mode === "requests" ? "Рассмотрение запросов и связь с участниками" : "Единые данные для Mini App и info.itatmisis.ru"}
      />
      {message && (
        <p className="form-message" role="status">
          {message}
        </p>
      )}
      {mentorshipExport && (
        <p className="form-message">
          <a
            href={mentorshipExport.url}
            download={mentorshipExport.filename}
            target="_blank"
            rel="noopener noreferrer"
            onClick={(event) => {
              if (!telegram()?.initData) return;
              event.preventDefault();
              void savePreparedDownload(mentorshipExport).then((result) => {
                setMessage(result === "cancelled" ? "Скачивание отменено"
                  : result === "opened" ? "Файл открыт в браузере для скачивания"
                  : "Скачивание началось");
              }).catch(() => setMessage("Не удалось открыть файл. Попробуйте ещё раз."));
            }}
          >Открыть CSV для скачивания · ссылка на 5 минут</a>
        </p>
      )}
      {mode === "combined" && <div
        className="chips admin-filter-chips mentorship-tabs"
        role="tablist"
        aria-label="Раздел менторской программы"
      >
        {canReview && (
          <button
            aria-selected={activeTab === "requests"}
            className={
              activeTab === "requests" ? "chip chip--active" : "chip"
            }
            onClick={() => setActiveTab("requests")}
            role="tab"
            type="button"
          >
            Заявки <span>{requests.length}</span>
          </button>
        )}
        {canEdit && (
          <button
            aria-selected={activeTab === "mentors"}
            className={
              activeTab === "mentors" ? "chip chip--active" : "chip"
            }
            onClick={() => setActiveTab("mentors")}
            role="tab"
            type="button"
          >
            Менторы <span>{mentors.length}</span>
          </button>
        )}
      </div>}
      {canEdit && activeTab === "mentors" && (
        <details className="admin-disclosure">
          <summary>
            <span className="admin-disclosure__icon">
              <Icon name="plus" />
            </span>
            <span>
              <strong>Добавить ментора</strong>
              <small>Создайте черновик или сразу опубликуйте профиль</small>
            </span>
            <Icon className="admin-disclosure__chevron" name="chevron" />
          </summary>
          <form
            className="admin-form admin-form--inside"
            onSubmit={(event) => void create(event)}
          >
            <fieldset className="admin-fieldset">
              <legend>Публичный профиль</legend>
              <div className="form-grid">
                <label>
                  Имя
                  <input
                    required
                    minLength={2}
                    value={name}
                    onChange={(event) => {
                      setName(event.target.value);
                      if (!slugTouched) setSlug(slugify(event.target.value));
                    }}
                  />
                </label>
                <label>
                  Адрес профиля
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
              </div>
              <label>
                Короткое описание
                <input
                  value={headline}
                  onChange={(event) => setHeadline(event.target.value)}
                  placeholder="Backend · Golang · Карьера"
                />
              </label>
              <div className="form-grid">
                <label>
                  Направления
                  <input
                    value={specialties}
                    onChange={(event) => setSpecialties(event.target.value)}
                    placeholder="Backend, Golang, Карьера"
                  />
                </label>
                <label>
                  Форматы общения
                  <input
                    value={formats}
                    onChange={(event) => setFormats(event.target.value)}
                    placeholder="Созвон, Переписка"
                  />
                </label>
              </div>
              <ImageUploadField
                avatar
                label="Фотография"
                value={photoUrl}
                onChange={setPhotoUrl}
              />
              <label>
                О менторе
                <textarea
                  className="large-textarea"
                  value={bio}
                  onChange={(event) => setBio(event.target.value)}
                />
              </label>
              <label>
                Опыт
                <textarea
                  className="large-textarea"
                  value={workExperience}
                  onChange={(event) => setWorkExperience(event.target.value)}
                />
              </label>
              <label>
                С чем поможет
                <textarea
                  className="large-textarea"
                  value={helpTopics}
                  onChange={(event) => setHelpTopics(event.target.value)}
                />
              </label>
              <label>
                Для кого
                <textarea
                  value={audiences}
                  onChange={(event) => setAudiences(event.target.value)}
                />
              </label>
              <label>
                Ссылки
                <textarea
                  value={links}
                  onChange={(event) => setLinks(event.target.value)}
                  placeholder="Telegram | https://t.me/username"
                />
                <small>По одной на строку: подпись | URL</small>
              </label>
              <label>
                Исходная страница, если есть
                <input
                  type="url"
                  value={sourceUrl}
                  onChange={(event) => setSourceUrl(event.target.value)}
                />
              </label>
            </fieldset>
            <fieldset className="admin-fieldset">
              <legend>Telegram ментора</legend>
              <TelegramUserPicker
                selected={telegramUser}
                onChange={setTelegramUser}
              />
            </fieldset>
            <div className="form-grid">
              <label>
                Публикация
                <select
                  value={publicationStatus}
                  onChange={(event) =>
                    setPublicationStatus(
                      event.target.value as MentorSummary["status"],
                    )
                  }
                >
                  <option value="draft">Черновик</option>
                  <option value="published">Опубликован</option>
                  <option value="archived">Архив</option>
                </select>
              </label>
              <label>
                Приём заявок
                <select
                  value={availabilityStatus}
                  onChange={(event) =>
                    setAvailabilityStatus(
                      event.target
                        .value as MentorSummary["availability_status"],
                    )
                  }
                >
                  <option value="open">Открыт</option>
                  <option value="limited">Мало мест</option>
                  <option value="closed">Закрыт</option>
                </select>
              </label>
              <label>
                Порядок в каталоге
                <input
                  type="number"
                  min={-10000}
                  max={10000}
                  value={sortOrder}
                  onChange={(event) => setSortOrder(Number(event.target.value))}
                />
              </label>
            </div>
            <button className="primary" type="submit">
              <Icon name="plus" />
              Создать профиль
            </button>
          </form>
        </details>
      )}
      {canReview && activeTab === "requests" && (
        <>
          <details className="admin-disclosure">
            <summary>
              <span className="admin-disclosure__icon">
                <Icon name="bell" />
              </span>
              <span>
                <strong>Куда отправлять служебные уведомления</strong>
                <small>
                  Менеджеры получают личные сообщения; дополнительно можно
                  указать тему группового чата
                </small>
              </span>
              <Icon className="admin-disclosure__chevron" name="chevron" />
            </summary>
            <form
              className="admin-form admin-form--inside"
              onSubmit={(event) => void saveSettings(event)}
            >
              <div className="form-grid">
                <label>
                  ID группового чата
                  <input
                    inputMode="numeric"
                    value={notificationChatId}
                    onChange={(event) =>
                      setNotificationChatId(event.target.value)
                    }
                    placeholder="Например, -1001234567890"
                  />
                </label>
                <label>
                  ID темы / thread
                  <input
                    disabled={!notificationChatId.trim()}
                    inputMode="numeric"
                    value={notificationThreadId}
                    onChange={(event) =>
                      setNotificationThreadId(event.target.value)
                    }
                    placeholder="Например, 42"
                  />
                </label>
              </div>
              <div className="audience-warning">
                <Icon name="bell" />
                <span>
                  <strong>Проще настроить из Telegram</strong>
                  <small>
                    Добавьте бота в групповой чат и отправьте{" "}
                    <code>/set_mentorship_thread</code> внутри нужной темы. Бот
                    сохранит её без тестовой рассылки. Поля выше — резервный
                    ручной способ.
                  </small>
                </span>
              </div>
              <button className="primary" type="submit">
                <Icon name="check" />
                Сохранить канал уведомлений
              </button>
              {settings?.updated_at && (
                <small>
                  Последнее изменение: {formatDateTime(settings.updated_at)}
                </small>
              )}
            </form>
          </details>
          <SectionHeading
            title="Заявки"
            caption={`${activeRequests.length} активных · ${requests.length} всего`}
          />
          <div className="analytics-actions">
            <button className="secondary" type="button" onClick={() => void exportCsv("requests")}>Скачать все заявки · CSV</button>
            <button className="secondary" type="button" onClick={() => void exportCsv("mentors")}>Скачать всех менторов · CSV</button>
            <button className="secondary" type="button" onClick={() => void exportCsv("events")}>Выгрузить аналитику CSV</button>
          </div>
          <div
            className="chips admin-filter-chips"
            role="group"
            aria-label="Статус заявок"
          >
            {mentorshipRequestFilters.map(({ value, label }) => (
              <button
                aria-pressed={requestFilter === value}
                className={
                  requestFilter === value ? "chip chip--active" : "chip"
                }
                key={value}
                onClick={() => setRequestFilter(value)}
                type="button"
              >
                {label}
                <span>
                  {value === "all"
                    ? requests.length
                    : requests.filter((item) => item.status === value).length}
                </span>
              </button>
            ))}
          </div>
          <div className="admin-list">
            {filteredRequests.map((item) => (
              <article
                className="admin-row mentorship-admin-request"
                key={item.id}
              >
                <div>
                  <StatusPill
                    tone={
                      item.status === "accepted" || item.status === "completed"
                        ? "success"
                        : item.status === "rejected" ||
                            item.status === "withdrawn"
                          ? "neutral"
                          : "warning"
                    }
                  >
                    {mentorshipStageLabels[item.status]}
                  </StatusPill>
                  <div className="mentorship-contact-links">
                    <TelegramContactLink
                      label="Участник"
                      name={item.user_name || `Пользователь ${item.user_id}`}
                      username={item.user_username}
                      userId={item.user_id}
                      unavailableText="Telegram недоступен"
                    />
                    <TelegramContactLink
                      label="Ментор"
                      name={item.mentor_name || "Ментор пока не назначен"}
                      username={item.mentor_telegram_username}
                      userId={item.mentor_telegram_user_id}
                      unavailableText={
                        item.mentor_id
                          ? "Telegram не привязан"
                          : "Сначала назначьте ментора"
                      }
                    />
                  </div>
                  <strong>Заявка № {item.id}</strong>
                  <small>Создана: {formatMentorshipDateTime(item.created_at)}</small>
                  <span>{item.goal}</span>
                  {item.context && <small>{item.context}</small>}
                  {item.preferred_format && <small>Формат: {item.preferred_format}</small>}
                  <button
                    className="secondary copy-mentor-draft"
                    type="button"
                    onClick={() => void copyDraft(item)}
                  >
                    <Icon
                      name={copiedRequestId === item.id ? "check" : "external"}
                      size={15}
                    />
                    {copiedRequestId === item.id
                      ? "Скопировано"
                      : "Скопировать сообщение ментору"}
                  </button>
                  <button
                    className="secondary copy-mentor-draft"
                    type="button"
                    onClick={() => void copyDetails(item)}
                  >
                    <Icon name={copiedDetailsId === item.id ? "check" : "external"} size={15} />
                    {copiedDetailsId === item.id ? "Заявка скопирована" : "Скопировать данные заявки"}
                  </button>
                  <details className="mentorship-stage-history">
                    <summary>История стадий</summary>
                    {!item.stage_history_complete && <p>История неполная: ранние переходы между стадиями не записывались</p>}
                    {item.stage_history.length ? <ol>
                      {item.stage_history.map((stage) => <li key={stage.id}>
                        <strong>{mentorshipStageLabels[stage.to_status]}</strong>
                        <small>Вход: {formatMentorshipDateTime(stage.entered_at)}</small>
                        <small>Выход: {stage.exited_at ? formatMentorshipDateTime(stage.exited_at) : "Еще на стадии"}</small>
                      </li>)}
                    </ol> : <p>Переходы между стадиями пока не записаны</p>}
                  </details>
                </div>
                <div className="mentorship-admin-controls">
                  <label>
                    Ментор
                    <select
                      value={item.mentor_id || ""}
                      onChange={(event) =>
                        void review(item.id, {
                          mentor_id: Number(event.target.value) || null,
                          status: event.target.value ? "contacted" : "matching",
                        })
                      }
                    >
                      <option value="">Подобрать позже</option>
                      {mentors
                        .filter((mentor) => mentor.status === "published")
                        .map((mentor) => (
                          <option value={mentor.id} key={mentor.id}>
                            {mentor.display_name}
                          </option>
                        ))}
                    </select>
                  </label>
                  <label>
                    Статус
                    <select
                      value={item.status}
                      onChange={(event) =>
                        void review(item.id, { status: event.target.value })
                      }
                    >
                      <option value="submitted">Новая</option>
                      <option value="matching">Подбор</option>
                      <option value="contacted">Контакт передан</option>
                      <option value="accepted">В работе</option>
                      <option value="completed">Завершена</option>
                      <option value="rejected">Отклонена</option>
                    </select>
                  </label>
                  <label>
                    Заметка координатора
                    <textarea
                      maxLength={5000}
                      value={noteDrafts[item.id] ?? item.admin_note ?? ""}
                      onChange={(event) => setNoteDrafts((current) => ({ ...current, [item.id]: event.target.value }))}
                      placeholder="Виден только в админке"
                    />
                  </label>
                  <button
                    className="secondary"
                    type="button"
                    disabled={(noteDrafts[item.id] ?? item.admin_note ?? "") === (item.admin_note ?? "")}
                    onClick={() => void review(item.id, { admin_note: noteDrafts[item.id] ?? "" })}
                  >Сохранить заметку</button>
                  <MentorshipManagerComment
                    value={item.manager_comment}
                    onSave={(comment) => review(item.id, { manager_comment: comment }, "Комментарий менеджера сохранён")}
                  />
                </div>
              </article>
            ))}
          </div>
          {!filteredRequests.length && (
            <EmptyState
              icon="users"
              title={
                requests.length
                  ? "Нет заявок с таким статусом"
                  : "Заявок пока нет"
              }
              text={
                requests.length
                  ? "Выберите другой статус"
                  : "Новые заявки из Mini App появятся здесь."
              }
            />
          )}
        </>
      )}
      {canEdit && activeTab === "mentors" && (
        <>
          <SectionHeading
            title="Менторы"
            caption={`${mentors.length} профилей`}
          />
          <div className="analytics-actions">
            <button className="secondary" type="button" onClick={() => void exportCsv("mentors")}>Скачать всех менторов · CSV</button>
          </div>
          <div className="mentor-admin-list">
            {mentors.map((mentor) => (
              <MentorAdminRow
                mentor={mentor}
                key={mentor.id}
                onUpdated={(updated) =>
                  setMentors((items) =>
                    items.map((item) =>
                      item.id === updated.id ? updated : item,
                    ),
                  )
                }
              />
            ))}
          </div>
        </>
      )}
    </>
  );
}
