import { ConsultantView } from "./ConsultantView";
import { ScheduledCheckins } from "./ScheduledCheckins";
import { useLiveQr } from "./useLiveQr";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { QRCodeSVG } from "qrcode.react";

import { api } from "./api";
import { formatMentorshipDateTime, mentorshipRequestDetails, mentorshipStageLabels } from "./mentorshipAdmin";
import { saveBlob, savePreparedDownload, type PreparedDownload } from "./downloads";
import { AttendanceExportButtons } from "./AttendanceExportButtons";
import { compareAdminEvents, isCurrentEvent, type EventSortOrder } from "./eventSchedule";
import { EventPlansDialog } from "./EventPlansDialog";
import { EventRegistrationsPanel } from "./EventRegistrationsPanel";
import { RegistrationConfirmationPanel } from "./RegistrationConfirmationPanel";
import { roleAppliesToEvent } from "./eventPermissions";
import { EventAchievementPanel } from "./EventAchievementPanel";
import { ApplicationFormBuilder } from "./ApplicationFormBuilder";
import { MarkdownContent } from "./MarkdownContent";
import type {
  AnalyticsSummary,
  AdminUserSummary,
  Application,
  ApplicationFormField,
  AttendanceRecord,
  AttendanceSession,
  AttendanceDisplayLink,
  AttributionCatalog,
  AdminClubPageMember,
  ClubMemberCandidate,
  BroadcastSummary,
  BroadcastTestGroup,
  BroadcastPreview,
  Campaign,
  CoworkingAdminState,
  EventDetails,
  EventPlan,
  EventSummary,
  KnowledgeArticle,
  KnowledgeArticleSummary,
  KnowledgeSection,
  Mentor,
  MentorSummary,
  AdminMentorshipRequest,
  MentorshipProgramSettings,
  MentorshipRequest,
  Occurrence,
  QrChallenge,
  PrivacyRequest,
  UserFeedback,
  RoleReviewStatus,
  Series,
  Team,
  User,
  UserLookup,
  OnboardingAdminDashboard,
  OnboardingParticipant,
  AchievementAward,
  AchievementDefinition,
  AchievementLevel,
} from "./types";
import { telegram } from "./telegram";
import {
  BrandLogo,
  EmptyState,
  formatDateTime,
  Icon,
  type IconName,
  LoadingState,
  SectionHeading,
  StatusPill,
  statusLabels,
  registrationDeclineLabel,
  statusTone,
} from "./ui";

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

const adminQrChallenge = (value: QrChallenge) => value;

function pluralizeRu(
  count: number,
  one: string,
  few: string,
  many: string,
): string {
  const mod100 = count % 100;
  const mod10 = count % 10;
  if (mod100 >= 11 && mod100 <= 14) return many;
  if (mod10 === 1) return one;
  if (mod10 >= 2 && mod10 <= 4) return few;
  return many;
}

function countRu(
  count: number,
  one: string,
  few: string,
  many: string,
): string {
  return `${count} ${pluralizeRu(count, one, few, many)}`;
}

function formatAnalyticsDay(value: string): string {
  const parts = value.split("-").map(Number);
  if (parts.length !== 3 || parts.some((part) => !Number.isFinite(part)))
    return value;
  return new Intl.DateTimeFormat("ru-RU", {
    day: "numeric",
    month: "short",
  }).format(new Date(parts[0], parts[1] - 1, parts[2]));
}

const analyticsOriginLabels: Record<string, string> = {
  own: "Собственные",
  partner: "Партнёрские",
  external: "Внешние",
  unknown: "Не указано",
};

const permissionRoles: Record<string, Set<string>> = {
  eventsRead: new Set([
    "owner",
    "platform_admin",
    "community_manager",
    "content_editor",
    "event_organizer",
    "course_editor",
    "course_teacher",
    "course_admin",
    "analyst",
  ]),
  eventsWrite: new Set([
    "owner",
    "platform_admin",
    "community_manager",
    "content_editor",
    "course_editor",
    "course_teacher",
    "course_admin",
  ]),
  courses: new Set([
    "owner",
    "platform_admin",
    "community_manager",
    "content_editor",
    "course_editor",
    "course_teacher",
    "course_admin",
  ]),
  courseCreate: new Set([
    "owner",
    "platform_admin",
    "community_manager",
    "content_editor",
    "course_admin",
  ]),
  courseCommunicate: new Set([
    "owner",
    "platform_admin",
    "community_manager",
    "course_editor",
    "course_teacher",
    "course_admin",
  ]),
  attendance: new Set([
    "owner",
    "platform_admin",
    "community_manager",
    "event_organizer",
    "course_editor",
    "course_teacher",
    "course_admin",
  ]),
  applications: new Set([
    "owner",
    "platform_admin",
    "community_manager",
    "event_organizer",
  ]),
  analytics: new Set([
    "owner",
    "platform_admin",
    "community_manager",
    "analyst",
  ]),
  content: new Set([
    "owner",
    "platform_admin",
    "community_manager",
    "content_editor",
    "course_editor",
    "course_admin",
  ]),
  broadcasts: new Set(["owner", "platform_admin", "community_manager"]),
  coworking: new Set([
    "owner",
    "platform_admin",
    "community_manager",
    "coworking_manager",
  ]),
  roles: new Set(["owner", "platform_admin"]),
  privacy: new Set(["owner", "platform_admin", "community_manager"]),
  mentoring: new Set([
    "owner",
    "platform_admin",
    "community_manager",
    "mentorship_manager",
  ]),
  achievements: new Set(["owner", "platform_admin", "community_manager"]),
  onboarding: new Set(["owner", "platform_admin", "community_manager"]),
};

function userCan(
  user: User,
  permission: keyof typeof permissionRoles,
  event?: EventSummary,
): boolean {
  if (
    user.roles.some((assignment) =>
      permissionRoles[permission].has(assignment.role) &&
      (!event || roleAppliesToEvent(assignment, event)),
    )
  )
    return true;
  if (
    permission === "broadcasts" &&
    user.legacy_rights.includes("itam_broadcast")
  )
    return true;
  if (permission === "coworking" && user.legacy_rights.includes("coworking"))
    return true;
  return permission === "content" && user.legacy_rights.includes("digest");
}

function ImageUploadField({
  label,
  value,
  onChange,
  hint,
  avatar = false,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  hint?: string;
  avatar?: boolean;
}) {
  const fileInput = useRef<HTMLInputElement>(null);
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState<string>();

  const upload = async (file?: File) => {
    if (!file) return;
    setError(undefined);
    if (file.size > 8 * 1024 * 1024) {
      setError("Файл больше 8 МБ");
      return;
    }
    setUploading(true);
    try {
      const uploaded = await api.uploadImage(file);
      onChange(uploaded.url);
    } catch (reason) {
      setError(
        reason instanceof Error
          ? reason.message
          : "Не получилось загрузить файл",
      );
    } finally {
      setUploading(false);
      if (fileInput.current) fileInput.current.value = "";
    }
  };

  return (
    <fieldset className="image-upload-field">
      <legend>{label}</legend>
      {value && (
        <div
          className={`image-upload-field__preview${avatar ? " image-upload-field__preview--avatar" : ""}`}
        >
          <img src={value} alt="Предпросмотр изображения" />
        </div>
      )}
      <input
        className="visually-hidden"
        ref={fileInput}
        type="file"
        accept="image/jpeg,image/png,image/webp,image/gif"
        onChange={(event) => void upload(event.target.files?.[0])}
      />
      <div className="image-upload-field__actions">
        <button
          className="secondary secondary--fit"
          disabled={uploading}
          type="button"
          onClick={() => fileInput.current?.click()}
        >
          <Icon name="plus" />
          {uploading ? "Загружаем…" : value ? "Заменить файл" : "Выбрать файл"}
        </button>
        {value && (
          <button
            className="ghost-button"
            type="button"
            onClick={() => onChange("")}
          >
            Убрать
          </button>
        )}
      </div>
      <small>{hint || "JPG, PNG, WebP или GIF · до 8 МБ"}</small>
      <details className="image-upload-field__link">
        <summary>Указать ссылку</summary>
        <input
          type="url"
          value={value}
          onChange={(event) => onChange(event.target.value)}
          placeholder="https://…"
        />
      </details>
      {error && (
        <span className="error-text" role="alert">
          {error}
        </span>
      )}
    </fieldset>
  );
}

function localValue(offsetHours: number): string {
  const value = new Date(Date.now() + offsetHours * 3600_000);
  value.setMinutes(Math.ceil(value.getMinutes() / 15) * 15, 0, 0);
  return new Date(value.getTime() - value.getTimezoneOffset() * 60_000)
    .toISOString()
    .slice(0, 16);
}

function localDateTimeValue(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "";
  return new Date(date.getTime() - date.getTimezoneOffset() * 60_000)
    .toISOString()
    .slice(0, 16);
}

function slugify(value: string): string {
  const transliteration: Record<string, string> = {
    а: "a",
    б: "b",
    в: "v",
    г: "g",
    д: "d",
    е: "e",
    ё: "e",
    ж: "zh",
    з: "z",
    и: "i",
    й: "y",
    к: "k",
    л: "l",
    м: "m",
    н: "n",
    о: "o",
    п: "p",
    р: "r",
    с: "s",
    т: "t",
    у: "u",
    ф: "f",
    х: "h",
    ц: "c",
    ч: "ch",
    ш: "sh",
    щ: "sch",
    ъ: "",
    ы: "y",
    ь: "",
    э: "e",
    ю: "yu",
    я: "ya",
  };
  return value
    .toLowerCase()
    .split("")
    .map((letter) => transliteration[letter] ?? letter)
    .join("")
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-|-$/g, "")
    .slice(0, 80);
}

function plainText(value: string): string {
  return value
    .replace(/<[^>]*>/g, " ")
    .replace(/\s+/g, " ")
    .trim();
}

function escapeTelegramHtml(value: string): string {
  return value
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

async function copyText(value: string): Promise<void> {
  if (navigator.clipboard?.writeText) {
    try {
      await navigator.clipboard.writeText(value);
      return;
    } catch {
      // Embedded browsers may expose Clipboard API but reject its use.
      // Continue with the selection-based fallback below.
    }
  }
  const textarea = document.createElement("textarea");
  textarea.value = value;
  textarea.setAttribute("readonly", "");
  textarea.style.position = "fixed";
  textarea.style.opacity = "0";
  document.body.appendChild(textarea);
  textarea.focus({ preventScroll: true });
  textarea.select();
  textarea.setSelectionRange(0, textarea.value.length);
  const copied = document.execCommand("copy");
  textarea.remove();
  if (!copied) throw new Error("Не удалось скопировать текст");
}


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

function TelegramContactLink({
  label,
  name,
  username,
  userId,
  unavailableText,
}: {
  label: string;
  name: string;
  username?: string | null;
  userId?: number | null;
  unavailableText: string;
}) {
  const normalizedUsername = username?.trim().replace(/^@/, "") || null;
  const href = normalizedUsername
    ? `https://t.me/${encodeURIComponent(normalizedUsername)}`
    : userId
      ? `tg://user?id=${userId}`
      : null;
  const content = (
    <>
      <span className="mentorship-contact-link__icon">
        <Icon name="user" size={16} />
      </span>
      <span className="mentorship-contact-link__copy">
        <small>{label}</small>
        <strong>{name}</strong>
        <em>
          {href
            ? normalizedUsername
              ? `@${normalizedUsername}`
              : "Открыть Telegram"
            : unavailableText}
        </em>
      </span>
      {href && (
        <Icon
          className="mentorship-contact-link__external"
          name="external"
          size={15}
        />
      )}
    </>
  );
  if (!href) {
    return (
      <div className="mentorship-contact-link mentorship-contact-link--unavailable">
        {content}
      </div>
    );
  }
  return (
    <a
      className="mentorship-contact-link"
      href={href}
      target={normalizedUsername ? "_blank" : undefined}
      rel={normalizedUsername ? "noreferrer" : undefined}
      aria-label={`${label}: открыть Telegram ${name}`}
      onClick={(event) => {
        if (!normalizedUsername || !telegram()?.openTelegramLink) return;
        event.preventDefault();
        telegram()?.openTelegramLink?.(href);
      }}
    >
      {content}
    </a>
  );
}

function rescheduleBroadcastMessage(
  event: EventSummary,
  previousStart: string,
  nextStart: string,
): string {
  const url = new URL(window.location.href);
  url.hash = "";
  url.search = new URLSearchParams({
    event: String(event.id),
    source: "broadcast",
    medium: "telegram",
    content: "event_rescheduled",
  }).toString();
  const place = event.next_occurrence?.place_name;
  return [
    "⚠️ <b>Мероприятие перенесено</b>",
    "",
    `<b>${escapeTelegramHtml(event.title)}</b>`,
    `Было: ${escapeTelegramHtml(formatDateTime(previousStart))}`,
    `Стало: ${escapeTelegramHtml(formatDateTime(nextStart))}`,
    place ? `Место: ${escapeTelegramHtml(place)}` : undefined,
    "",
    `<a href="${escapeTelegramHtml(url.toString())}">Открыть актуальную карточку</a>`,
  ]
    .filter((line): line is string => line !== undefined)
    .join("\n");
}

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

function AttributionFields({
  catalog,
  origin,
  setOrigin,
  activityTypeId,
  setActivityTypeId,
  semesterId,
  setSemesterId,
  leadClubId,
  setLeadClubId,
  participatingClubIds,
  setParticipatingClubIds,
  partnerIds,
  setPartnerIds,
}: {
  catalog?: AttributionCatalog;
  origin: string;
  setOrigin: (value: string) => void;
  activityTypeId: string;
  setActivityTypeId: (value: string) => void;
  semesterId: string;
  setSemesterId: (value: string) => void;
  leadClubId: string;
  setLeadClubId: (value: string) => void;
  participatingClubIds: number[];
  setParticipatingClubIds: (value: number[]) => void;
  partnerIds: number[];
  setPartnerIds: (value: number[]) => void;
}) {
  const selectedNumbers = (event: React.ChangeEvent<HTMLSelectElement>) =>
    Array.from(event.target.selectedOptions, (option) => Number(option.value));
  const toggleParticipatingClub = (clubId: number, checked: boolean) => {
    setParticipatingClubIds(
      checked
        ? [...participatingClubIds, clubId]
        : participatingClubIds.filter((id) => id !== clubId),
    );
  };
  return (
    <fieldset className="admin-fieldset">
      <legend>Атрибуция активности</legend>
      <p className="inline-hint">
        Эти данные нужны для отчётов и публичной подписи организаторов.
      </p>
      <div className="form-grid">
        <label>
          Происхождение
          <select
            required
            value={origin}
            onChange={(event) => setOrigin(event.target.value)}
          >
            <option value="own">Собственная активность ITAM</option>
            <option value="partner">Совместно с партнёром</option>
            <option value="external">Внешняя возможность</option>
          </select>
        </label>
        <label>
          Тип активности
          <select
            required
            value={activityTypeId}
            onChange={(event) => setActivityTypeId(event.target.value)}
          >
            <option value="">Выберите тип</option>
            {catalog?.activity_types.map((item) => (
              <option key={item.id} value={item.id}>
                {item.title}
              </option>
            ))}
          </select>
        </label>
        <label>
          Семестр
          <select
            value={semesterId}
            onChange={(event) => setSemesterId(event.target.value)}
          >
            <option value="">Определяется кампанией</option>
            {catalog?.semesters.map((item) => (
              <option key={item.id} value={item.id}>
                {item.title}
              </option>
            ))}
          </select>
        </label>
        <label>
          Ведущий клуб / программа
          <select
            required
            value={leadClubId}
            onChange={(event) => {
              setLeadClubId(event.target.value);
              setParticipatingClubIds(
                participatingClubIds.filter(
                  (id) => String(id) !== event.target.value,
                ),
              );
            }}
          >
            <option value="">Выберите владельца</option>
            {catalog?.units.map((item) => (
              <option key={item.id} value={item.id}>
                {item.title}
              </option>
            ))}
          </select>
        </label>
      </div>
      <fieldset className="multi-checkbox-field">
        <legend>Соорганизаторы</legend>
        <div className="multi-checkbox-grid">
          {catalog?.units
            .filter((item) => String(item.id) !== leadClubId)
            .map((item) => {
              const checked = participatingClubIds.includes(item.id);
              return (
                <label
                  className={`multi-checkbox-option${checked ? " multi-checkbox-option--selected" : ""}`}
                  key={item.id}
                >
                  <input
                    type="checkbox"
                    checked={checked}
                    onChange={(event) =>
                      toggleParticipatingClub(item.id, event.target.checked)
                    }
                  />
                  <span>{item.title}</span>
                </label>
              );
            })}
        </div>
        <small>Можно отметить несколько клубов.</small>
      </fieldset>
      <label>
        Партнёры
        <select
          multiple
          required={origin === "partner"}
          value={partnerIds.map(String)}
          onChange={(event) => setPartnerIds(selectedNumbers(event))}
        >
          {catalog?.partners.map((item) => (
            <option key={item.id} value={item.id}>
              {item.title}
            </option>
          ))}
        </select>
        {origin === "partner" && !catalog?.partners.length && (
          <small>
            Сначала добавьте партнёра через backfill/API; партнёрскую активность
            пока нельзя опубликовать.
          </small>
        )}
      </label>
      {origin === "external" && (
        <div className="audience-warning">
          <Icon name="external" />
          <span>
            <strong>Внешняя возможность</strong>
            <small>Именно так карточка будет подписана для участников.</small>
          </span>
        </div>
      )}
    </fieldset>
  );
}

function EventCreator({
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
        approval_required: policy !== "open" && approvalRequired,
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
                  checked={approvalRequired}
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

function CampaignCreator({ onCreated }: { onCreated: () => void }) {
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

function CampaignProgramPublisher({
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

function EventSettingsForm({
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
        approval_required: policy === "open" ? false : approvalRequired,
        team_registration_enabled: policy === "open" ? false : teamRegistration,
        waitlist_enabled: policy === "open" ? false : waitlistEnabled,
        registration_open: policy === "open" ? true : registrationOpen,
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
                  checked={approvalRequired}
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

function EventVisibilityControl({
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

function EventNotificationControl({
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


function EventsManager({
  events,
  campaigns,
  series,
  reload,
  openEvent,
  chooseOccurrence,
  chooseApplications,
  canWrite,
  canAttendance,
  canApplications,
  canBroadcast,
  onOpenBroadcasts,
  view = "current",
}: {
  events: EventSummary[];
  campaigns: Campaign[];
  series: Series[];
  reload: () => void;
  openEvent: (event: EventSummary) => void;
  chooseOccurrence: (event: EventSummary) => void;
  chooseApplications: (event: EventSummary) => void;
  canWrite: boolean;
  canAttendance: boolean;
  canApplications: boolean;
  canBroadcast: boolean;
  onOpenBroadcasts?: () => void;
  view?: "current" | "archive";
}) {
  const archiveMode = view === "archive";
  const [action, setAction] = useState<{
    event: EventSummary;
    type: "archive" | "cancel" | "move" | "delete";
  }>();
  const [moveValue, setMoveValue] = useState("");
  const [showMovedBadge, setShowMovedBadge] = useState(true);
  const [announcement, setAnnouncement] = useState<{
    event: EventSummary;
    previousStart: string;
    nextStart: string;
    message: string;
    preview?: BroadcastPreview;
  }>();
  const [message, setMessage] = useState<string>();
  const [eventMessage, setEventMessage] = useState<{
    eventId: number;
    text: string;
    error?: boolean;
  }>();
  const [busy, setBusy] = useState(false);
  const [copyingLinkEventId, setCopyingLinkEventId] = useState<number>();
  const [copiedLinkEventId, setCopiedLinkEventId] = useState<number>();
  const [registrationLink, setRegistrationLink] = useState<{
    eventId: number;
    url: string;
  }>();
  const [registrationBusyEventId, setRegistrationBusyEventId] = useState<number>();
  const [plansEvent, setPlansEvent] = useState<EventSummary>();
  const [catalog, setCatalog] = useState<AttributionCatalog>();
  const [originFilter, setOriginFilter] = useState("");
  const [clubFilter, setClubFilter] = useState("");
  const [clubRoleFilter, setClubRoleFilter] = useState<
    "any" | "lead" | "participant"
  >("any");
  const [partnerFilter, setPartnerFilter] = useState("");
  const [visibilityFilter, setVisibilityFilter] = useState<
    "all" | "public" | "hidden"
  >("all");
  const [queryFilter, setQueryFilter] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [scheduleFilter, setScheduleFilter] = useState<
    "all" | "upcoming" | "past" | "undated"
  >("all");
  const [campaignFilter, setCampaignFilter] = useState("");
  const [eventTypeFilter, setEventTypeFilter] = useState("");
  const [sortOrder, setSortOrder] = useState<EventSortOrder>("upcoming_first");
  const [pageSize, setPageSize] = useState(10);
  const [currentPage, setCurrentPage] = useState(1);
  const managedEvents = useMemo(
    () =>
      events.filter((event) =>
        archiveMode
          ? event.status === "archived"
          : event.status !== "archived",
      ),
    [archiveMode, events],
  );
  useEffect(() => {
    let active = true;
    void api
      .attributionCatalog()
      .then((items) => {
        if (active) setCatalog(items);
      })
      .catch(() => undefined);
    return () => {
      active = false;
    };
  }, []);
  const units = useMemo(
    () =>
      catalog?.units ??
      Array.from(
        new Map(
          managedEvents
            .flatMap((item) => item.attribution.units)
            .map((item) => [item.id, item]),
        ).values(),
      ),
    [catalog, managedEvents],
  );
  const partners = useMemo(
    () =>
      catalog?.partners ??
      Array.from(
        new Map(
          managedEvents
            .flatMap((item) => item.attribution.partners)
            .map((item) => [item.id, item]),
        ).values(),
      ),
    [catalog, managedEvents],
  );
  const eventTypes = useMemo(
    () => [...new Set(managedEvents.map((item) => item.event_type))].sort(),
    [managedEvents],
  );
  const eventStatuses = useMemo(
    () => [...new Set(managedEvents.map((item) => item.status))].sort(),
    [managedEvents],
  );
  const normalizedQuery = queryFilter.trim().toLocaleLowerCase("ru-RU");
  const filteredEvents = managedEvents.filter((item) => {
    if (
      normalizedQuery &&
      ![
        item.title,
        item.summary,
        item.next_occurrence?.place_name || "",
      ].some((value) =>
        value.toLocaleLowerCase("ru-RU").includes(normalizedQuery),
      )
    )
      return false;
    if (visibilityFilter === "public" && item.hidden_from_public) return false;
    if (visibilityFilter === "hidden" && !item.hidden_from_public) return false;
    if (statusFilter && item.status !== statusFilter) return false;
    if (eventTypeFilter && item.event_type !== eventTypeFilter) return false;
    if (campaignFilter && item.campaign_id !== Number(campaignFilter))
      return false;
    const startsAt = item.next_occurrence
      ? new Date(item.next_occurrence.starts_at).getTime()
      : undefined;
    if (scheduleFilter === "undated" && startsAt !== undefined) return false;
    if (
      scheduleFilter === "upcoming" &&
      !isCurrentEvent(item)
    )
      return false;
    if (
      scheduleFilter === "past" &&
      (startsAt === undefined || isCurrentEvent(item))
    )
      return false;
    if (originFilter && item.attribution.activity_origin !== originFilter)
      return false;
    if (
      partnerFilter &&
      !item.attribution.partner_ids.includes(Number(partnerFilter))
    )
      return false;
    if (!clubFilter) return true;
    const clubId = Number(clubFilter);
    if (clubRoleFilter === "lead")
      return item.attribution.lead_club_id === clubId;
    if (clubRoleFilter === "participant")
      return item.attribution.participating_club_ids.includes(clubId);
    return (
      item.attribution.lead_club_id === clubId ||
      item.attribution.participating_club_ids.includes(clubId)
    );
  });
  const sortTime = Date.now();
  const sortedEvents = [...filteredEvents].sort((left, right) => compareAdminEvents(left, right, sortOrder, sortTime));
  const pageCount = Math.max(1, Math.ceil(sortedEvents.length / pageSize));
  const safePage = Math.min(currentPage, pageCount);
  const pageStart = (safePage - 1) * pageSize;
  const paginatedEvents = sortedEvents.slice(pageStart, pageStart + pageSize);
  useEffect(() => {
    setCurrentPage(1);
  }, [
    queryFilter,
    visibilityFilter,
    statusFilter,
    scheduleFilter,
    campaignFilter,
    eventTypeFilter,
    originFilter,
    clubFilter,
    clubRoleFilter,
    partnerFilter,
    sortOrder,
    pageSize,
  ]);
  useEffect(() => {
    if (currentPage > pageCount) setCurrentPage(pageCount);
  }, [currentPage, pageCount]);
  const hiddenEventsCount = managedEvents.filter(
    (item) => item.hidden_from_public,
  ).length;
  const resetFilters = () => {
    setQueryFilter("");
    setVisibilityFilter("all");
    setStatusFilter("");
    setScheduleFilter("all");
    setCampaignFilter("");
    setEventTypeFilter("");
    setOriginFilter("");
    setClubFilter("");
    setClubRoleFilter("any");
    setPartnerFilter("");
    setSortOrder("upcoming_first");
  };
  const showToParticipants = async (event: EventSummary) => {
    setBusy(true);
    setMessage(undefined);
    try {
      await api.updateEvent(event.id, { hidden_from_public: false });
      setMessage(`«${event.title}» снова видно участникам`);
      reload();
    } catch (reason) {
      setMessage(
        reason instanceof Error
          ? reason.message
          : "Не удалось показать мероприятие",
      );
    } finally {
      setBusy(false);
    }
  };
  const publish = async (event: EventSummary) => {
    setBusy(true);
    setMessage(undefined);
    setEventMessage(undefined);
    try {
      await api.updateEvent(event.id, {
        status: "published",
        hidden_from_public: false,
      });
      setEventMessage({
        eventId: event.id,
        text: `«${event.title}» опубликовано и видно участникам`,
      });
      reload();
    } catch (reason) {
      setEventMessage({
        eventId: event.id,
        text:
          reason instanceof Error
            ? reason.message
            : "Не удалось опубликовать событие",
        error: true,
      });
    } finally {
      setBusy(false);
    }
  };
  const restoreFromArchive = async (event: EventSummary) => {
    setBusy(true);
    setMessage(undefined);
    try {
      await api.updateEvent(event.id, { status: "draft" });
      setMessage(`«${event.title}» возвращено в черновики`);
      reload();
    } catch (reason) {
      setMessage(
        reason instanceof Error
          ? reason.message
          : "Не удалось вернуть мероприятие из архива",
      );
    } finally {
      setBusy(false);
    }
  };
  const copyRegistrationLink = async (event: EventSummary) => {
    setCopyingLinkEventId(event.id);
    setEventMessage(undefined);
    try {
      const result = await api.eventRegistrationLink(event.id);
      setRegistrationLink({ eventId: event.id, url: result.url });
      const opensApplicationForm = result.url.includes("startapp=apply_");
      try {
        await copyText(result.url);
        setCopiedLinkEventId(event.id);
        setEventMessage({
          eventId: event.id,
          text:
            event.status === "published"
              ? opensApplicationForm
                ? "Ссылка скопирована. Она сразу откроет анкету регистрации"
                : "Ссылка скопирована. Она зарегистрирует участника и откроет мероприятие"
              : "Ссылка скопирована. Регистрация заработает после публикации мероприятия",
        });
      } catch {
        setCopiedLinkEventId(undefined);
        setEventMessage({
          eventId: event.id,
          text: "Ссылка готова. Скопируйте её из поля ниже или поделитесь через меню телефона",
        });
      }
    } catch (reason) {
      setEventMessage({
        eventId: event.id,
        text:
          reason instanceof Error
            ? reason.message
            : "Не получилось получить ссылку. Попробуйте снова",
        error: true,
      });
    } finally {
      setCopyingLinkEventId(undefined);
    }
  };
  const copyPreparedRegistrationLink = async () => {
    if (!registrationLink) return;
    try {
      await copyText(registrationLink.url);
      setCopiedLinkEventId(registrationLink.eventId);
      setEventMessage({
        eventId: registrationLink.eventId,
        text: "Ссылка скопирована",
      });
    } catch {
      setEventMessage({
        eventId: registrationLink.eventId,
        text: "Буфер обмена недоступен. Зажмите ссылку в поле и выберите «Копировать»",
        error: true,
      });
    }
  };
  const sharePreparedRegistrationLink = () => {
    if (!registrationLink || typeof navigator.share !== "function") return;
    void navigator
      .share({ url: registrationLink.url, title: "Регистрация на мероприятие" })
      .catch((reason: unknown) => {
        if (reason instanceof DOMException && reason.name === "AbortError") return;
        setEventMessage({
          eventId: registrationLink.eventId,
          text: "Не получилось открыть меню телефона. Скопируйте ссылку из поля",
          error: true,
        });
      });
  };
  const toggleEventRegistration = async (event: EventSummary) => {
    const next = !event.registration_open;
    setRegistrationBusyEventId(event.id);
    setEventMessage(undefined);
    try {
      await api.updateEvent(event.id, { registration_open: next });
      setEventMessage({
        eventId: event.id,
        text: next
          ? `Регистрация на «${event.title}» открыта`
          : `Регистрация на «${event.title}» закрыта`,
      });
      reload();
    } catch (reason) {
      setEventMessage({
        eventId: event.id,
        text:
          reason instanceof Error
            ? reason.message
            : "Не удалось изменить приём заявок",
        error: true,
      });
    } finally {
      setRegistrationBusyEventId(undefined);
    }
  };
  const prepareMove = (event: EventSummary) => {
    const occurrence = event.next_occurrence;
    if (!occurrence) return;
    const current = new Date(occurrence.starts_at);
    setMoveValue(
      new Date(current.getTime() - current.getTimezoneOffset() * 60_000)
        .toISOString()
        .slice(0, 16),
    );
    setShowMovedBadge(true);
    setAnnouncement(undefined);
    setAction({ event, type: "move" });
  };
  const confirmMove = async () => {
    const occurrence = action?.event.next_occurrence;
    if (!occurrence || action?.type !== "move") return;
    const current = new Date(occurrence.starts_at);
    const nextStart = new Date(moveValue);
    if (Number.isNaN(nextStart.getTime())) {
      setMessage("Проверьте дату и время");
      return;
    }
    if (nextStart.getTime() === current.getTime()) {
      setMessage("Укажите новое время — оно совпадает с текущим");
      return;
    }
    const duration = new Date(occurrence.ends_at).getTime() - current.getTime();
    const nextStartIso = nextStart.toISOString();
    setBusy(true);
    try {
      await api.updateOccurrence(
        occurrence.id,
        {
          starts_at: nextStartIso,
          ends_at: new Date(nextStart.getTime() + duration).toISOString(),
          status: showMovedBadge ? "moved" : "scheduled",
          change_note: showMovedBadge
            ? "Мероприятие перенесено организатором"
            : null,
        },
        false,
      );
      if (canBroadcast) {
        setAnnouncement({
          event: action.event,
          previousStart: occurrence.starts_at,
          nextStart: nextStartIso,
          message: rescheduleBroadcastMessage(
            action.event,
            occurrence.starts_at,
            nextStartIso,
          ),
        });
        setMessage("Новое время сохранено. Рассылка ещё не отправлена.");
      } else {
        setMessage(
          "Новое время сохранено без рассылки. Уведомить зарегистрированных может менеджер с доступом к рассылкам.",
        );
      }
      setAction(undefined);
      reload();
    } catch (reason) {
      setMessage(
        reason instanceof Error
          ? reason.message
          : "Не удалось перенести событие",
      );
    } finally {
      setBusy(false);
    }
  };
  const prepareAnnouncement = async () => {
    if (!announcement) return;
    setBusy(true);
    try {
      const occurrence = announcement.event.next_occurrence;
      if (!occurrence) throw new Error("У мероприятия не найдена дата");
      const preview = await api.broadcastPreflight("event_registrants", {
        event_id: announcement.event.id,
        occurrence_id: occurrence.id,
      });
      setAnnouncement({ ...announcement, preview });
      setMessage(
        `Проверьте рассылку: получателей — ${preview.recipient_count}. Сообщение ещё не отправлено.`,
      );
    } catch (reason) {
      setMessage(
        reason instanceof Error
          ? reason.message
          : "Не удалось проверить получателей",
      );
    } finally {
      setBusy(false);
    }
  };
  const sendAnnouncement = async () => {
    if (!announcement?.preview) return;
    setBusy(true);
    try {
      await api.createBroadcast({
        audience: "event_registrants",
        message: announcement.message,
        send_immediately: true,
        disable_notification: false,
        preview_id: announcement.preview.id,
      });
      setMessage(
        `Уведомление поставлено в очередь для ${announcement.preview.recipient_count} зарегистрированных.`,
      );
      setAnnouncement(undefined);
    } catch (reason) {
      setMessage(
        reason instanceof Error
          ? reason.message
          : "Не удалось отправить уведомление",
      );
      setAnnouncement((current) =>
        current ? { ...current, preview: undefined } : current,
      );
    } finally {
      setBusy(false);
    }
  };
  const confirmCancel = async () => {
    const occurrence = action?.event.next_occurrence;
    if (!occurrence || action?.type !== "cancel") return;
    setBusy(true);
    try {
      await api.updateOccurrence(occurrence.id, {
        status: "cancelled",
        change_note: "Мероприятие отменено организатором",
      });
      setMessage("Событие отменено, подписчики получат уведомление");
      setAction(undefined);
      reload();
    } catch (reason) {
      setMessage(
        reason instanceof Error
          ? reason.message
          : "Не удалось отменить событие",
      );
    } finally {
      setBusy(false);
    }
  };
  const confirmDelete = async () => {
    if (!action || action.type !== "delete") return;
    setBusy(true);
    try {
      await api.deleteEvent(action.event.id);
      setMessage("Мероприятие удалено навсегда");
      setAction(undefined);
      reload();
    } catch (reason) {
      setMessage(
        reason instanceof Error
          ? reason.message
          : "Не удалось удалить мероприятие",
      );
      setAction(undefined);
    } finally {
      setBusy(false);
    }
  };
  const confirmArchive = async () => {
    if (!action || action.type !== "archive") return;
    setBusy(true);
    try {
      await api.updateEvent(action.event.id, { status: "archived" });
      setMessage(`«${action.event.title}» перемещено в архив`);
      setAction(undefined);
      reload();
    } catch (reason) {
      setMessage(
        reason instanceof Error
          ? reason.message
          : "Не удалось архивировать мероприятие",
      );
    } finally {
      setBusy(false);
    }
  };
  return (
    <>
      {plansEvent && <EventPlansDialog event={plansEvent} onClose={() => setPlansEvent(undefined)} />}
      {!archiveMode && canWrite && (
        <CampaignProgramPublisher
          campaigns={campaigns}
          events={managedEvents}
          reload={reload}
        />
      )}
      {!archiveMode && canWrite && (
        <>
          <CampaignCreator onCreated={reload} />
          <EventCreator
            campaigns={campaigns}
            series={series}
            onCreated={reload}
          />
        </>
      )}
      <SectionHeading
        title={archiveMode ? "Архив мероприятий" : "Мероприятия"}
        caption={
          sortedEvents.length
            ? `${pageStart + 1}–${Math.min(pageStart + pageSize, sortedEvents.length)} из ${sortedEvents.length} · всего ${managedEvents.length}`
            : `0 из ${managedEvents.length}`
        }
      />
      <div className="form-grid admin-list-filters admin-list-filters--events">
        <label className="admin-list-filters__search">
          Поиск
          <input
            type="search"
            value={queryFilter}
            onChange={(event) => setQueryFilter(event.target.value)}
            placeholder="Название, описание или место"
          />
        </label>
        <label>
          Период
          <select
            value={scheduleFilter}
            onChange={(event) =>
              setScheduleFilter(
                event.target.value as
                  | "all"
                  | "upcoming"
                  | "past"
                  | "undated",
              )
            }
          >
            <option value="all">Все даты</option>
            <option value="upcoming">Предстоящие</option>
            <option value="past">Прошедшие</option>
            <option value="undated">Без даты</option>
          </select>
        </label>
        {!archiveMode && (
          <label>
            Статус
            <select
              value={statusFilter}
              onChange={(event) => setStatusFilter(event.target.value)}
            >
              <option value="">Все статусы</option>
              {eventStatuses.map((status) => (
                <option key={status} value={status}>
                  {statusLabels[status] || status}
                </option>
              ))}
            </select>
          </label>
        )}
        {!archiveMode && (
          <label>
            Видимость
            <select
              value={visibilityFilter}
              onChange={(event) =>
                setVisibilityFilter(
                  event.target.value as "all" | "public" | "hidden",
                )
              }
            >
              <option value="all">Все события</option>
              <option value="public">Видны участникам</option>
              <option value="hidden">Скрытые ({hiddenEventsCount})</option>
            </select>
          </label>
        )}
        <label>
          Кампания
          <select
            value={campaignFilter}
            onChange={(event) => setCampaignFilter(event.target.value)}
          >
            <option value="">Все кампании</option>
            {campaigns.map((campaign) => (
              <option key={campaign.id} value={campaign.id}>
                {campaign.title}
              </option>
            ))}
          </select>
        </label>
        <label>
          Тип
          <select
            value={eventTypeFilter}
            onChange={(event) => setEventTypeFilter(event.target.value)}
          >
            <option value="">Все типы</option>
            {eventTypes.map((eventType) => (
              <option key={eventType} value={eventType}>
                {eventType}
              </option>
            ))}
          </select>
        </label>
        <label>
          Происхождение
          <select
            value={originFilter}
            onChange={(event) => setOriginFilter(event.target.value)}
          >
            <option value="">Все</option>
            <option value="own">Собственные</option>
            <option value="partner">Партнёрские</option>
            <option value="external">Внешние</option>
            <option value="unknown">Не указано</option>
          </select>
        </label>
        <label>
          Клуб / программа
          <select
            value={clubFilter}
            onChange={(event) => setClubFilter(event.target.value)}
          >
            <option value="">Все</option>
            {units.map((item) => (
              <option value={item.id} key={item.id}>
                {item.title}
              </option>
            ))}
          </select>
        </label>
        <label>
          Роль клуба
          <select
            disabled={!clubFilter}
            value={clubRoleFilter}
            onChange={(event) =>
              setClubRoleFilter(
                event.target.value as "any" | "lead" | "participant",
              )
            }
          >
            <option value="any">Любая</option>
            <option value="lead">Ведущий</option>
            <option value="participant">Соорганизатор</option>
          </select>
        </label>
        <label>
          Партнёр
          <select
            value={partnerFilter}
            onChange={(event) => setPartnerFilter(event.target.value)}
          >
            <option value="">Все</option>
            {partners.map((item) => (
              <option value={item.id} key={item.id}>
                {item.title}
              </option>
            ))}
          </select>
        </label>
        <label>
          Сортировка
          <select
            value={sortOrder}
            onChange={(event) =>
              setSortOrder(
                event.target.value as EventSortOrder,
              )
            }
          >
            <option value="upcoming_first">Сначала предстоящие</option>
            <option value="date_asc">По дате: от ранних к поздним</option>
            <option value="date_desc">Сначала поздние</option>
            <option value="title_asc">По названию А–Я</option>
            <option value="title_desc">По названию Я–А</option>
          </select>
        </label>
        <label>
          На странице
          <select
            value={pageSize}
            onChange={(event) => setPageSize(Number(event.target.value))}
          >
            <option value={5}>5 мероприятий</option>
            <option value={10}>10 мероприятий</option>
            <option value={20}>20 мероприятий</option>
          </select>
        </label>
        <button
          className="ghost-button admin-list-filters__reset"
          type="button"
          onClick={resetFilters}
        >
          Сбросить фильтры
        </button>
      </div>
      {message && (
        <p className="form-message" role="status">
          {message}
        </p>
      )}
      {action && (
        <div
          className={`confirm-panel ${action.type === "delete" || action.type === "cancel" ? "confirm-panel--danger" : ""}`}
          role="alertdialog"
          aria-label={
            action.type === "delete"
              ? "Подтверждение удаления"
              : action.type === "archive"
                ? "Подтверждение архивации"
              : action.type === "cancel"
                ? "Подтверждение отмены"
                : "Перенос события"
          }
        >
          <span className="confirm-panel__icon">
            <Icon
              name={
                action.type === "delete"
                  ? "trash"
                  : action.type === "archive"
                    ? "archive"
                  : action.type === "cancel"
                    ? "close"
                    : "clock"
              }
            />
          </span>
          <div>
            <strong>
              {action.type === "delete"
                ? `Удалить «${action.event.title}» навсегда?`
                : action.type === "archive"
                  ? `Перенести «${action.event.title}» в архив?`
                : action.type === "cancel"
                  ? `Отменить «${action.event.title}»?`
                  : `Перенести «${action.event.title}»`}
            </strong>
            <p>
              {action.type === "delete"
                ? "Это действие нельзя отменить. Удалить можно только мероприятие без планов, заявок, команд, чекинов, баллов и назначенных ролей."
                : action.type === "archive"
                  ? "Мероприятие исчезнет из афиши, а запланированные напоминания будут отменены. Заявки, планы, чекины и аналитика сохранятся."
                : action.type === "cancel"
                  ? "Событие исчезнет из актуальной афиши, а подписчики получат уведомление."
                  : "Продолжительность сохранится автоматически. Уведомление не уйдёт без отдельного подтверждения."}
            </p>
            {action.type === "move" && (
              <>
                <label>
                  Новое время начала
                  <input
                    type="datetime-local"
                    required
                    value={moveValue}
                    onChange={(event) => setMoveValue(event.target.value)}
                  />
                </label>
                <label className="checkbox-label confirm-panel__checkbox">
                  <input
                    type="checkbox"
                    checked={showMovedBadge}
                    onChange={(event) =>
                      setShowMovedBadge(event.target.checked)
                    }
                  />
                  <span>
                    Показывать плашку «Перенесено» в карточке мероприятия
                  </span>
                </label>
              </>
            )}
            <div className="confirm-panel__actions">
              <button
                className={
                  action.type === "delete" || action.type === "cancel"
                    ? "danger-button"
                    : "primary primary--fit"
                }
                disabled={busy}
                type="button"
                onClick={() =>
                  void (action.type === "delete"
                    ? confirmDelete()
                    : action.type === "archive"
                      ? confirmArchive()
                      : action.type === "cancel"
                        ? confirmCancel()
                        : confirmMove())
                }
              >
                {busy
                  ? action.type === "delete"
                    ? "Удаляем…"
                    : action.type === "archive"
                      ? "Архивируем…"
                    : "Сохраняем…"
                  : action.type === "delete"
                    ? "Удалить навсегда"
                    : action.type === "archive"
                      ? "Архивировать"
                    : action.type === "cancel"
                      ? "Да, отменить"
                      : "Сохранить новое время"}
              </button>
              <button
                className="ghost-button"
                type="button"
                onClick={() => setAction(undefined)}
              >
                {action.type === "delete" || action.type === "archive"
                  ? "Оставить мероприятие"
                  : "Не менять"}
              </button>
            </div>
          </div>
        </div>
      )}
      {announcement && (
        <div
          className="confirm-panel reschedule-announcement"
          role="alertdialog"
          aria-label="Уведомление о переносе"
        >
          <span className="confirm-panel__icon">
            <Icon name="send" />
          </span>
          <div>
            <strong>Уведомить зарегистрированных?</strong>
            <p>
              Перенос уже сохранён. Сообщение получат только добавившие событие
              в планы и участники с активной заявкой.
            </p>
            <label>
              Текст уведомления
              <textarea
                required
                minLength={1}
                maxLength={4000}
                rows={7}
                value={announcement.message}
                onChange={(event) =>
                  setAnnouncement({
                    ...announcement,
                    message: event.target.value,
                  })
                }
              />
            </label>
            <div className="broadcast-preview">
              <span className="broadcast-preview__avatar">
                <BrandLogo />
              </span>
              <div>
                <strong>ITAM</strong>
                <p>{announcement.message.replace(/<[^>]+>/g, "")}</p>
              </div>
            </div>
            {announcement.preview && (
              <div className="audience-warning reschedule-announcement__audience">
                <Icon name="users" />
                <span>
                  <strong>
                    {announcement.preview.recipient_count} зарегистрированных
                  </strong>
                  <small>
                    Подписчики курса без регистрации на это событие не входят в
                    аудиторию.
                  </small>
                </span>
              </div>
            )}
            <div className="confirm-panel__actions">
              {announcement.preview ? (
                <button
                  className="danger-button"
                  disabled={
                    busy ||
                    announcement.preview.recipient_count === 0 ||
                    !announcement.message.trim()
                  }
                  type="button"
                  onClick={() => void sendAnnouncement()}
                >
                  {busy
                    ? "Ставим в очередь…"
                    : announcement.preview.recipient_count
                      ? `Отправить ${announcement.preview.recipient_count} зарегистрированным`
                      : "Нет получателей"}
                </button>
              ) : (
                <button
                  className="secondary"
                  disabled={busy || !announcement.message.trim()}
                  type="button"
                  onClick={() => void prepareAnnouncement()}
                >
                  <Icon name="users" />
                  {busy ? "Считаем…" : "Проверить получателей"}
                </button>
              )}
              <button
                className="ghost-button"
                disabled={busy}
                type="button"
                onClick={() => setAnnouncement(undefined)}
              >
                Не отправлять
              </button>
            </div>
          </div>
        </div>
      )}
      <div className="admin-list">
        {paginatedEvents.map((event) => (
          <article
            className="admin-row admin-row--stacked admin-event-row"
            key={event.id}
          >
            <div>
              {event.cover_image_url && (
                <img
                  className="admin-event-cover"
                  src={event.cover_image_url}
                  alt=""
                  loading="lazy"
                  decoding="async"
                />
              )}
              <StatusPill tone={statusTone(event.status)}>
                {statusLabels[event.status] || event.status}
              </StatusPill>
              {event.hidden_from_public && (
                <StatusPill tone="warning">Скрыто от участников</StatusPill>
              )}
              {event.next_occurrence?.status === "moved" && (
                <StatusPill tone="warning">Перенесено</StatusPill>
              )}
              {event.attribution.activity_origin === "external" && (
                <StatusPill tone="warning">Внешняя возможность</StatusPill>
              )}
              <strong>{event.title}</strong>
              <small>
                <Icon name="clock" size={14} />
                {formatDateTime(event.next_occurrence?.starts_at)}
              </small>
              {event.next_occurrence?.place_name && (
                <small>
                  <Icon name="location" size={14} />
                  {event.next_occurrence.place_name}
                </small>
              )}
              {event.capacity !== null && (
                <small>
                  {event.remaining_capacity === 0
                    ? event.waitlist_enabled
                      ? "Мест нет · лист ожидания открыт"
                      : "Мест нет · без листа ожидания"
                    : `Осталось: ${event.remaining_capacity} из ${event.capacity} ${event.capacity_unit === "teams" ? "команд" : "мест"}`}
                </small>
              )}
            </div>
            <div className="row-actions">
              <button
                className="primary event-open-button"
                type="button"
                onClick={() => openEvent(event)}
              >
                <Icon name="chevron" size={16} />
                Открыть мероприятие
              </button>
              {archiveMode && canWrite && (
                <button
                  className="button-accent-subtle"
                  disabled={busy}
                  type="button"
                  onClick={() => void restoreFromArchive(event)}
                >
                  <Icon name="arrow" size={16} />
                  Вернуть из архива
                </button>
              )}
              <details className="event-quick-actions">
                <summary>Быстрые действия</summary>
                <div className="row-actions">
              {!archiveMode &&
                canWrite &&
                event.participation_policy !== "open" && (
                  <button
                    className={
                      event.registration_open
                        ? "button-danger-subtle"
                        : "button-accent-subtle"
                    }
                    disabled={registrationBusyEventId === event.id}
                    type="button"
                    onClick={() => void toggleEventRegistration(event)}
                  >
                    <Icon
                      name={event.registration_open ? "close" : "check"}
                      size={16}
                    />
                    {registrationBusyEventId === event.id
                      ? "Сохраняем…"
                      : event.registration_open
                        ? "Закрыть регистрацию"
                        : "Открыть регистрацию"}
                  </button>
                )}
              {!archiveMode && (
                <button
                  disabled={copyingLinkEventId === event.id}
                  type="button"
                  onClick={() => void copyRegistrationLink(event)}
                >
                  <Icon
                    name={
                      copiedLinkEventId === event.id ? "check" : "external"
                    }
                    size={16}
                  />
                  {copiedLinkEventId === event.id
                    ? "Скопировано"
                    : "Скопировать ссылку"}
                </button>
              )}
              {!archiveMode && canWrite && event.hidden_from_public && (
                <button
                  className="button-accent-subtle"
                  disabled={busy}
                  type="button"
                  onClick={() => void showToParticipants(event)}
                >
                  <Icon name="check" size={16} />
                  Показать участникам
                </button>
              )}
              {!archiveMode && canWrite && (
                <button
                  className="button-accent-subtle"
                  type="button"
                  onClick={() => openEvent(event)}
                >
                  <Icon name="admin" size={16} />
                  Администрирование
                </button>
              )}
              {(canAttendance || canApplications) && (
                <button type="button" onClick={() => setPlansEvent(event)}>
                  <Icon name="bell" size={16} />
                  Добавили в планы
                </button>
              )}
              {!archiveMode && canWrite && event.status === "draft" && (
                <button
                  disabled={busy}
                  type="button"
                  onClick={() => void publish(event)}
                >
                  <Icon name="check" size={16} />
                  Опубликовать
                </button>
              )}
              {!archiveMode && canWrite &&
                event.next_occurrence &&
                event.next_occurrence.status !== "cancelled" && (
                  <>
                    <button type="button" onClick={() => prepareMove(event)}>
                      <Icon name="clock" size={16} />
                      Перенести
                    </button>
                    <button
                      className="button-danger-subtle"
                      type="button"
                      onClick={() => setAction({ event, type: "cancel" })}
                    >
                      <Icon name="close" size={16} />
                      Отменить
                    </button>
                  </>
                )}
              {!archiveMode && canWrite && (
                <button
                  className="button-danger-subtle"
                  type="button"
                  onClick={() => setAction({ event, type: "archive" })}
                >
                  <Icon name="archive" size={16} />
                  В архив
                </button>
              )}
              {!archiveMode && canWrite && (
                <button
                  className="button-danger-subtle"
                  type="button"
                  onClick={() => setAction({ event, type: "delete" })}
                >
                  <Icon name="trash" size={16} />
                  Удалить
                </button>
              )}
              {!archiveMode &&
                canApplications &&
                event.participation_policy !== "open" && (
                  <button
                    className="button-accent-subtle"
                    type="button"
                    onClick={() => chooseApplications(event)}
                  >
                    <Icon name="users" size={16} />
                    Заявки участников
                  </button>
                )}
              {!archiveMode && canAttendance && event.next_occurrence && (
                <button
                  className="button-accent-subtle"
                  type="button"
                  onClick={() => chooseOccurrence(event)}
                >
                  <Icon name="qr" size={16} />
                  Чекин и посещения
                </button>
              )}
                </div>
              </details>
            </div>
            {registrationLink?.eventId === event.id && (
              <div className="display-link-panel">
                <label className="display-link-field">
                  Ссылка на регистрацию
                  <input
                    readOnly
                    value={registrationLink.url}
                    onClick={(clickEvent) => clickEvent.currentTarget.select()}
                    onFocus={(focusEvent) => focusEvent.currentTarget.select()}
                  />
                </label>
                <button
                  className="button-accent-subtle"
                  type="button"
                  onClick={() => void copyPreparedRegistrationLink()}
                >
                  <Icon name="external" size={16} />
                  {copiedLinkEventId === event.id ? "Скопировано" : "Копировать ссылку"}
                </button>
                {typeof navigator.share === "function" && (
                  <button
                    className="secondary"
                    type="button"
                    onClick={sharePreparedRegistrationLink}
                  >
                    <Icon name="send" size={16} />
                    Поделиться ссылкой
                  </button>
                )}
                <small>
                  <Icon name="lock" size={14} />
                  Если Telegram не разрешит копирование, зажмите ссылку в поле
                </small>
              </div>
            )}
            {eventMessage?.eventId === event.id && (
              <p
                className={`form-message${eventMessage.error ? " error-text" : ""}`}
                role={eventMessage.error ? "alert" : "status"}
              >
                {eventMessage.text}
              </p>
            )}
          </article>
        ))}
      </div>
      {sortedEvents.length > pageSize && (
        <nav className="admin-pagination" aria-label="Страницы мероприятий">
          <button
            className="secondary"
            disabled={safePage === 1}
            type="button"
            onClick={() => setCurrentPage((page) => Math.max(1, page - 1))}
          >
            Назад
          </button>
          <span>
            Страница {safePage} из {pageCount}
          </span>
          <button
            className="secondary"
            disabled={safePage === pageCount}
            type="button"
            onClick={() =>
              setCurrentPage((page) => Math.min(pageCount, page + 1))
            }
          >
            Далее
          </button>
        </nav>
      )}
      {!managedEvents.length && (
        <EmptyState
          icon={archiveMode ? "archive" : "calendar"}
          title={archiveMode ? "Архив пуст" : "Событий пока нет"}
          text={
            archiveMode
              ? "Архивированные мероприятия появятся здесь"
              : canWrite
                ? "Создайте первое мероприятие в форме выше."
                : "В вашей области управления пока нет событий."
          }
        />
      )}
      {managedEvents.length > 0 && !sortedEvents.length && (
        <EmptyState
          icon="search"
          title="По фильтрам ничего не найдено"
          text="Измените параметры поиска или сбросьте фильтры"
        />
      )}
    </>
  );
}

type EventWorkspaceTab = "information" | "registrations" | "checkin" | "feedback" | "achievements" | "messages" | "reports";
type EventWorkspaceAction = "move" | "cancel" | "archive" | "delete";

function FeedbackRatings({ item }: { item: UserFeedback }) {
  if (item.overall_rating == null) return null;
  return <p>Мероприятие в целом: {item.overall_rating}/5 · Организация: {item.organization_rating}/5 · Полезность содержания: {item.usefulness_rating}/5{item.recommendation_rating != null && <> · Рекомендация: {item.recommendation_rating}/10</>}</p>;
}

function EventWorkspace({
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
          api.eventFeedback(event.id),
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
        message: `${broadcastMessage.trim()}\n\n<a href="${feedbackLink}">Заполнить форму обратной связи</a>`,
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
          <SectionHeading title="Ответы" caption={`${feedback.length} получено`} />
          {!feedback.length && !loadIssues.includes("Обратная связь") && <EmptyState icon="chart" title="Отзывов пока нет" text="Ответы участников появятся здесь после отправки формы." />}
          <div className="admin-list">{feedback.map((item) => <article className="admin-row" key={item.id}><div><strong>{item.user_name || item.user_id}</strong><small>{formatDateTime(item.created_at)}</small><FeedbackRatings item={item} />{item.message && <p>{item.message}</p>}</div></article>)}</div>
        </section>
      )}
    </div>
  );
}

function OrganizerPanel({
  event,
  backLabel,
  onBack,
  embedded = false,
}: {
  event?: EventSummary;
  backLabel: string;
  onBack: () => void;
  embedded?: boolean;
}) {
  const [occurrences, setOccurrences] = useState<Occurrence[]>(
    event?.next_occurrence ? [event.next_occurrence] : [],
  );
  const [occurrenceId, setOccurrenceId] = useState<number | undefined>(
    event?.next_occurrence?.id,
  );
  const occurrence =
    occurrences.find((item) => item.id === occurrenceId) ||
    event?.next_occurrence;
  const [session, setSession] = useState<AttendanceSession | null>();
  const loadChallenge = useCallback((signal: AbortSignal) => api.challenge(session!.id, signal), [session?.id]);
  const liveQr = useLiveQr(session ? String(session.id) : undefined, loadChallenge, adminQrChallenge);
  const challenge = liveQr.valid ? liveQr.value : undefined;
  const [attendance, setAttendance] = useState<AttendanceRecord[]>([]);
  const [bonusPointsLimit, setBonusPointsLimit] = useState<number>();
  const [bonusBusyUserId, setBonusBusyUserId] = useState<number>();
  const [bonusFeedback, setBonusFeedback] = useState<{
    userId: number;
    message: string;
  }>();
  const [query, setQuery] = useState("");
  const [users, setUsers] = useState<UserLookup[]>([]);
  const [message, setMessage] = useState<string>();
  const [revokeTarget, setRevokeTarget] = useState<number>();
  const [displayLink, setDisplayLink] =
    useState<AttendanceDisplayLink | null>();
  const [displayLinkBusy, setDisplayLinkBusy] = useState(false);
  const [displayLinkHours, setDisplayLinkHours] = useState(8);
  const [scheduledOccurrence, setScheduledOccurrence] = useState<number>();

  useEffect(() => {
    if (!event) {
      setOccurrences([]);
      setOccurrenceId(undefined);
      return;
    }
    let active = true;
    const fallback = event.next_occurrence;
    setBonusPointsLimit(undefined);
    setBonusFeedback(undefined);
    setOccurrences(fallback ? [fallback] : []);
    setOccurrenceId(fallback?.id);
    void api
      .adminEvent(event.id)
      .then((details) => {
        if (!active) return;
        const sorted = [...details.occurrences].sort(
          (left, right) =>
            new Date(left.starts_at).getTime() -
            new Date(right.starts_at).getTime(),
        );
        setBonusPointsLimit(details.bonus_points_limit);
        setOccurrences(sorted);
        setOccurrenceId((current) =>
          sorted.some((item) => item.id === current)
            ? current
            : details.next_occurrence?.id || sorted[0]?.id,
        );
      })
      .catch((reason) => {
        if (active)
          setMessage(
            reason instanceof Error
              ? reason.message
              : "Не удалось загрузить даты мероприятия",
          );
      });
    return () => {
      active = false;
    };
  }, [event?.id]);

  const refreshAttendance = async () => {
    if (occurrence) setAttendance(await api.attendance(occurrence.id));
  };

  const openCheckIn = async () => {
    if (!occurrence) return;
    setMessage(undefined);
    try {
      setSession(await api.openAttendanceSession(occurrence.id));
    } catch (reason) {
      // A concurrent organizer may have opened it after the page loaded.
      try {
        const current = await api.openSession(occurrence.id);
        if (current) {
          setSession(current);
          setMessage("Продолжаем уже открытую чекин-сессию");
          return;
        }
      } catch {
        // Preserve the original, more useful failure below.
      }
      setMessage(
        reason instanceof Error ? reason.message : "Не удалось открыть чекин",
      );
    }
  };

  useEffect(() => {
    setSession(undefined);
    setDisplayLink(undefined);
    if (!occurrence) return;
    let current = true;
    void Promise.all([
      api.openSession(occurrence.id).then(value => { if (current) setSession(value); }),
      api.attendance(occurrence.id).then(value => { if (current) setAttendance(value); }),
      api.attendanceDisplayLink(occurrence.id).then(value => { if (current) setDisplayLink(value); }),
    ]).catch(reason => {
      if (current) setMessage(reason instanceof Error ? reason.message : "Не удалось загрузить чекины");
    });
    return () => { current = false; };
  }, [occurrence?.id]);



  useEffect(() => {
    if (!occurrence || (!session && occurrence.id !== scheduledOccurrence)) return;
    const occurrenceId = occurrence.id;
    let stopped = false;
    let loading = false;
    let timer = 0;

    const schedule = () => {
      if (!stopped) timer = window.setTimeout(() => void load(), 2500);
    };
    const load = async () => {
      if (stopped || loading) return;
      if (document.visibilityState === "hidden") {
        schedule();
        return;
      }
      loading = true;
      try {
        const items = await api.attendance(occurrenceId);
        if (!stopped) setAttendance(items);
      } catch {
        // A transient refresh error must not interrupt the live check-in screen.
      } finally {
        loading = false;
        schedule();
      }
    };
    const refreshWhenVisible = () => {
      if (document.visibilityState !== "visible") return;
      window.clearTimeout(timer);
      void load();
    };

    schedule();
    document.addEventListener("visibilitychange", refreshWhenVisible);
    return () => {
      stopped = true;
      window.clearTimeout(timer);
      document.removeEventListener("visibilitychange", refreshWhenVisible);
    };
  }, [occurrence?.id, session?.id, scheduledOccurrence]);

  useEffect(() => {
    if (!occurrence) return;
    const controller = new AbortController();
    const timer = window.setTimeout(() => {
      void api
        .searchUsers(occurrence.id, query, controller.signal)
        .then((items) => setUsers(items))
        .catch((reason) => {
          if ((reason as Error).name !== "AbortError") setUsers([]);
        });
    }, 180);
    return () => {
      controller.abort();
      window.clearTimeout(timer);
    };
  }, [occurrence?.id, query]);

  if (!event || !occurrence)
    return (
      <EmptyState
        icon="qr"
        title="Выберите мероприятие"
        text="Откройте вкладку «События» и нажмите «Чекин» в нужной карточке."
      />
    );

  const manual = async (userId: number) => {
    try {
      await api.manualCheckIn(occurrence.id, userId);
      setMessage("Участник отмечен");
      setQuery("");
      setUsers([]);
      await refreshAttendance();
    } catch (reason) {
      setMessage(
        reason instanceof Error
          ? reason.message
          : "Не удалось отметить участника",
      );
    }
  };
  const revoke = async (record: AttendanceRecord) => {
    try {
      await api.revokeAttendance(record.id, "Исправление организатором");
      setRevokeTarget(undefined);
      setMessage("Посещение и связанные баллы отменены");
      await refreshAttendance();
    } catch (reason) {
      setMessage(
        reason instanceof Error
          ? reason.message
          : "Не удалось отменить посещение",
      );
    }
  };
  const bonus = async (record: AttendanceRecord) => {
    if (bonusBusyUserId !== undefined) return;
    setBonusBusyUserId(record.user_id);
    setBonusFeedback(undefined);
    try {
      await api.grantBonus(
        occurrence.id,
        record.user_id,
        1,
        "Активность на мероприятии",
      );
      setBonusFeedback({
        userId: record.user_id,
        message: "+1 балл начислен",
      });
    } catch (reason) {
      const message = reason instanceof Error ? reason.message : "";
      setBonusFeedback({
        userId: record.user_id,
        message:
          message === "bonus points are disabled for this event"
            ? "Бонусы выключены в настройках мероприятия"
            : message === "event bonus limit would be exceeded"
              ? "Лимит бонусов для участника исчерпан"
              : message || "Не удалось начислить бонус",
      });
    } finally {
      setBonusBusyUserId(undefined);
    }
  };
  const displayUrl = (link: AttendanceDisplayLink) => {
    return link.url;
  };
  const copyDisplayLink = async () => {
    if (!occurrence) return;
    setDisplayLinkBusy(true);
    try {
      const expiresAt = new Date(
        Date.now() + displayLinkHours * 60 * 60 * 1000,
      );
      const link =
        displayLink ||
        (await api.createAttendanceDisplayLink(
          occurrence.id,
          expiresAt.toISOString(),
        ));
      setDisplayLink(link);
      try {
        await copyText(displayUrl(link));
        setMessage("Ссылка на экран QR‑кода скопирована");
      } catch {
        setMessage("Ссылка создана. Скопируйте её из поля ниже");
      }
    } catch (reason) {
      setMessage(
        reason instanceof Error
          ? reason.message
          : "Не получилось создать ссылку. Попробуйте снова",
      );
    } finally {
      setDisplayLinkBusy(false);
    }
  };
  const revokeDisplayLink = async () => {
    if (!occurrence) return;
    setDisplayLinkBusy(true);
    try {
      await api.revokeAttendanceDisplayLink(occurrence.id);
      setDisplayLink(null);
      setMessage(
        "Ссылка отозвана. Открытая по ней страница больше не работает",
      );
    } catch (reason) {
      setMessage(
        reason instanceof Error
          ? reason.message
          : "Не получилось отозвать ссылку. Попробуйте снова",
      );
    } finally {
      setDisplayLinkBusy(false);
    }
  };

  return (
    <>
      {!embedded && <button className="back" type="button" onClick={onBack}>
        <Icon name="arrow" />
        {backLabel}
      </button>}
      <div className="organizer-layout organizer-layout--with-back">
        <section className="organizer-session">
          <div className="organizer-title">
            <span className="eyebrow">Чекин мероприятия</span>
            <h2>{event.title}</h2>
            <p>
              <Icon name="clock" size={16} />
              {formatDateTime(occurrence.starts_at)}
              {occurrence.place_name ? ` · ${occurrence.place_name}` : ""}
            </p>
          </div>
          {occurrences.length > 1 && (
            <label>
              Дата и площадка
              <select
                value={occurrence.id}
                onChange={(changeEvent) =>
                  setOccurrenceId(Number(changeEvent.target.value))
                }
              >
                {occurrences.map((item) => (
                  <option value={item.id} key={item.id}>
                    {formatDateTime(item.starts_at)}
                    {item.place_name ? ` · ${item.place_name}` : ""}
                  </option>
                ))}
              </select>
            </label>
          )}
          <ScheduledCheckins key={occurrence.id} occurrence={occurrence} occurrences={occurrences}
            formatTime={formatDateTime} copyText={copyText} onScheduleLoaded={setScheduledOccurrence}
            manualUrl={displayLink === null ? "" : displayLink?.occurrence_id === occurrence.id ? displayLink.url : undefined} />
          <h3>Разовый чекин</h3>
          {!session ? (
            <div className="session-closed">
              <span>
                <Icon name="qr" size={28} />
              </span>
              <strong>Чекин закрыт</strong>
              <p>
                Откройте сессию, когда участники уже в аудитории. Код начнёт
                обновляться автоматически.
              </p>
              <button
                className="primary"
                type="button"
                onClick={() => void openCheckIn()}
              >
                <Icon name="qr" />
                Открыть чекин
              </button>
            </div>
          ) : (
            <>
              <div className="session-status">
                <span className="live-dot" />
                <strong>Чекин открыт</strong>
                <span>
                  До {formatDateTime(session.closes_at)} · окно приложения можно
                  закрыть
                </span>
              </div>
              {challenge ? (
                <div className="qr-card">
                  <QRCodeSVG
                    value={`itam-checkin:${challenge.token}`}
                    size={260}
                    level="M"
                  />
                  <strong>Наведите камеру Telegram</strong>
                  <span>Скриншот кода быстро перестанет работать</span>
                </div>
              ) : (
                <LoadingState label="Обновляем QR-код…" />
              )}
              {liveQr.error != null && <p className="form-message error-text" role="alert">Не удалось обновить QR-код. Повторяем автоматически. <button type="button" className="ghost-button" onClick={liveQr.retry}>Повторить сейчас</button></p>}
              <button
                className="secondary"
                type="button"
                onClick={() =>
                  void api.closeAttendanceSession(session.id).then(() => {
                    setSession(null);
                    setMessage("Чекин закрыт");
                  })
                }
              >
                <Icon name="close" />
                Закрыть чекин
              </button>
            </>
          )}
          <div className="display-link-panel">
            <div>
              <strong>Экран QR‑кода для браузера</strong>
              <p>
                Откройте ссылку на ноутбуке или проекторе. QR‑код появится после
                запуска чекина и будет обновляться автоматически
              </p>
            </div>
            {!displayLink && (
              <label>
                Срок действия ссылки
                <select
                  value={displayLinkHours}
                  onChange={(event) =>
                    setDisplayLinkHours(Number(event.target.value))
                  }
                >
                  <option value={1}>1 час</option>
                  <option value={4}>4 часа</option>
                  <option value={8}>8 часов</option>
                  <option value={24}>1 день</option>
                  <option value={72}>3 дня</option>
                  <option value={168}>7 дней</option>
                </select>
                <small>
                  После этого ссылка перестанет открывать QR автоматически.
                </small>
              </label>
            )}
            <button
              className="button-accent-subtle"
              disabled={displayLinkBusy}
              type="button"
              onClick={() => void copyDisplayLink()}
            >
              <Icon name="external" size={16} />
              {displayLinkBusy
                ? "Готовим…"
                : displayLink
                  ? "Скопировать ссылку"
                  : "Создать ссылку"}
            </button>
            {displayLink && (
              <>
                <label className="display-link-field">
                  Ссылка на экран
                  <input
                    aria-label="Ссылка на экран QR-кода"
                    onFocus={(event) => event.currentTarget.select()}
                    readOnly
                    value={displayUrl(displayLink)}
                  />
                </label>
                <small>
                  <Icon name="clock" size={14} />
                  Работает до {formatDateTime(displayLink.expires_at)}
                </small>
                <a
                  className="ghost-button"
                  href={displayUrl(displayLink)}
                  target="_blank"
                  rel="noreferrer"
                >
                  <Icon name="external" size={16} />
                  Открыть экран
                </a>
                <button
                  className="button-danger-subtle"
                  disabled={displayLinkBusy}
                  type="button"
                  onClick={() => void revokeDisplayLink()}
                >
                  <Icon name="close" size={16} />
                  Отозвать ссылку
                </button>
                <small>
                  <Icon name="lock" size={14} />
                  Не пересылайте эту ссылку участникам: по ней виден актуальный
                  QR‑код
                </small>
              </>
            )}
          </div>
          {message && (
            <p className="form-message" role="status">
              {message}
            </p>
          )}
        </section>
        <section className="organizer-attendees">
          <div className="admin-heading">
            <div>
              <h2>Посещения</h2>
              <p>
                {
                  attendance.filter((item) => item.status === "confirmed")
                    .length
                }{" "}
                отмечено{session ? " · обновляется автоматически" : ""}
              </p>
            </div>
            {occurrence && <AttendanceExportButtons
              scope="occurrence"
              resourceId={occurrence.id}
              label={event.series_id ? "Посещаемость занятия" : "Посещаемость выбранной даты"}
            />}
          </div>
          <label className="search-field">
            <Icon name="search" />
            <span className="visually-hidden">
              Найти участника для ручной отметки
            </span>
            <input
              value={query}
              onChange={(item) => setQuery(item.target.value)}
              placeholder="Имя, @username, группа или Telegram ID"
            />
          </label>
          {query && users.length === 0 && (
            <p className="inline-hint">По запросу пока ничего не найдено</p>
          )}
          <div className="admin-list compact-list search-results">
            {users.slice(0, 10).map((item) => (
              <article className="admin-row" key={item.id}>
                <div>
                  <strong>{item.display_name}</strong>
                  <small>
                    {[item.educational_group, item.username ? `@${item.username}` : `Telegram ID: ${item.id}`].filter(Boolean).join(" · ")}
                  </small>
                </div>
                <button
                  className="button-accent-subtle"
                  type="button"
                  onClick={() => void manual(item.id)}
                >
                  <Icon name="check" size={16} />
                  Отметить
                </button>
              </article>
            ))}
          </div>
          <div className="admin-list compact-list attendance-list">
            {attendance.map((item) => (
              <article
                className={`admin-row ${item.status === "revoked" ? "row-revoked" : ""}`}
                key={item.id}
              >
                <div>
                  <StatusPill
                    tone={item.status === "confirmed" ? "success" : "neutral"}
                  >
                    {item.status === "confirmed"
                      ? "На мероприятии"
                      : "Отменено"}
                  </StatusPill>
                  <strong>{item.display_name}</strong>
                  <small>
                    {[item.educational_group, item.username ? `@${item.username}` : `Telegram ID: ${item.user_id}`].filter(Boolean).join(" · ")}
                  </small>
                  {Boolean(item.checkins?.length) && <small>{item.checkins!.join(" · ")}</small>}
                  <small>
                    {item.source === "self_qr"
                      ? "Самостоятельно по QR"
                      : "Добавлен организатором"}
                  </small>
                  {bonusFeedback?.userId === item.user_id && (
                    <small role="status">{bonusFeedback.message}</small>
                  )}
                </div>
                {item.status === "confirmed" && (
                  <div className="row-actions">
                    {revokeTarget === item.id ? (
                      <>
                        <button
                          className="danger-button"
                          type="button"
                          onClick={() => void revoke(item)}
                        >
                          Подтвердить
                        </button>
                        <button
                          type="button"
                          onClick={() => setRevokeTarget(undefined)}
                        >
                          Назад
                        </button>
                      </>
                    ) : (
                      <>
                        <button
                          disabled={
                            bonusBusyUserId !== undefined ||
                            bonusPointsLimit === 0
                          }
                          title={
                            bonusPointsLimit === 0
                              ? "Включите бонусные баллы в настройках мероприятия"
                              : undefined
                          }
                          type="button"
                          onClick={() => void bonus(item)}
                        >
                          <Icon name="plus" size={16} />
                          {bonusBusyUserId === item.user_id
                            ? "Начисляем…"
                            : "1 балл"}
                        </button>
                        <button
                          className="button-danger-subtle"
                          type="button"
                          onClick={() => setRevokeTarget(item.id)}
                        >
                          Отменить
                        </button>
                      </>
                    )}
                  </div>
                )}
              </article>
            ))}
          </div>
          {!attendance.length && (
            <EmptyState
              icon="users"
              title="Пока никто не отметился"
              text="Участники появятся здесь сразу после QR или ручного чекина."
            />
          )}
        </section>
      </div>
    </>
  );
}

function ApplicationsManager({
  events,
  initialEventId,
  embedded = false,
  allowTeams = true,
  onChanged,
}: {
  events: EventSummary[];
  initialEventId?: number;
  embedded?: boolean;
  allowTeams?: boolean;
  onChanged?: () => void;
}) {
  const limited = events.filter(
    (event) => event.participation_policy !== "open",
  );
  const [eventId, setEventId] = useState<number | undefined>(initialEventId);
  const [items, setItems] = useState<Application[]>([]);
  const [teams, setTeams] = useState<Team[]>([]);
  const [teamName, setTeamName] = useState("");
  const [memberUserId, setMemberUserId] = useState("");
  const [targetTeamId, setTargetTeamId] = useState("");
  const [filter, setFilter] = useState<
    "all" | "approved" | "submitted" | "waitlisted"
  >("all");
  const [teamFilter, setTeamFilter] = useState("all");
  const [defaultRejectionMessage, setDefaultRejectionMessage] = useState("");
  const [rejectingId, setRejectingId] = useState<number>();
  const [rejectionDraft, setRejectionDraft] = useState("");
  const [message, setMessage] = useState<string>();
  const [loading, setLoading] = useState(false);
  const load = async (id: number) => {
    setLoading(true);
    try {
      const [applications, eventTeams, eventDetails] = await Promise.all([
        api.eventApplications(id),
        api.eventTeams(id),
        api.adminEvent(id),
      ]);
      setItems(applications);
      setTeams(eventTeams);
      setDefaultRejectionMessage(eventDetails.rejection_message);
    } catch (reason) {
      setMessage(
        reason instanceof Error
          ? reason.message
          : "Не удалось загрузить заявки",
      );
    } finally {
      setLoading(false);
    }
  };
  useEffect(() => {
    if (
      initialEventId &&
      limited.some((event) => event.id === initialEventId)
    ) {
      setEventId(initialEventId);
    }
  }, [initialEventId, events]);
  useEffect(() => {
    if (eventId) void load(eventId);
  }, [eventId]);
  const review = async (
    id: number,
    status: "approved" | "waitlisted" | "rejected",
    decisionMessage?: string,
  ) => {
    try {
      await api.reviewApplication(id, status, decisionMessage);
      setMessage(
        status === "approved"
          ? "Участие подтверждено"
          : status === "waitlisted"
            ? "Заявка перемещена в лист ожидания"
            : "Заявка отклонена",
      );
      if (eventId) await load(eventId);
      onChanged?.();
      setRejectingId(undefined);
      setRejectionDraft("");
    } catch (reason) {
      setMessage(
        reason instanceof Error ? reason.message : "Не удалось изменить статус",
      );
    }
  };
  const createTeam = async (application: Application) => {
    if (!eventId) return;
    try {
      await api.organizerCreateTeam(
        eventId,
        teamName || `Команда ${application.user_id}`,
        application.user_id,
      );
      setTeamName("");
      setMessage("Команда создана, пользователь назначен капитаном");
      await load(eventId);
    } catch (reason) {
      setMessage(
        reason instanceof Error ? reason.message : "Не удалось создать команду",
      );
    }
  };
  const addMember = async () => {
    if (!eventId || !targetTeamId || !memberUserId) return;
    try {
      await api.addTeamMember(Number(targetTeamId), Number(memberUserId));
      setMemberUserId("");
      setMessage("Участник добавлен в команду");
      await load(eventId);
    } catch (reason) {
      setMessage(
        reason instanceof Error
          ? reason.message
          : "Не удалось добавить участника",
      );
    }
  };
  const downloadApplications = async (format: "csv" | "xlsx") => {
    if (!eventId) return;
    try {
      const blob =
        format === "xlsx"
          ? await api.eventApplicationsXlsx(eventId)
          : await api.eventApplicationsCsv(eventId);
      const selected = limited.find((event) => event.id === eventId);
      const result = await saveBlob(
        blob,
        `itam-${selected?.slug || eventId}-applications.${format}`,
      );
      setMessage(
        result === "shared"
          ? "Файл передан в выбранное приложение"
          : `Скачивание ${format === "xlsx" ? "Excel" : "CSV"} началось`,
      );
    } catch (reason) {
      setMessage(
        reason instanceof Error
          ? reason.message
          : "Не удалось выгрузить заявки",
      );
    }
  };
  const teamsById = new Map(teams.map((team) => [team.id, team.name]));
  const applicationTeamName = (item: Application): string | null => {
    if (item.team_id)
      return teamsById.get(item.team_id) || `Команда ${item.team_id}`;
    const teamField = item.form_snapshot.find(
      (field) => field.type === "team_select",
    );
    const value = teamField ? item.form_answers[teamField.id]?.trim() : "";
    return value && value !== "__no_team__" && value !== "__custom_team__"
      ? value
      : null;
  };
  const teamNames = Array.from(
    new Set(
      items
        .map(applicationTeamName)
        .filter((value): value is string => Boolean(value)),
    ),
  ).sort((left, right) => left.localeCompare(right, "ru"));
  const withoutTeamCount = items.filter(
    (item) => !applicationTeamName(item),
  ).length;
  const visibleItems = items.filter((item) => {
    if (filter !== "all" && item.status !== filter) return false;
    const teamName = applicationTeamName(item);
    if (teamFilter === "without_team") return teamName === null;
    if (teamFilter.startsWith("team:")) return teamName === teamFilter.slice(5);
    return true;
  });
  return (
    <>
      <SectionHeading
        title="Заявки"
        caption="Ответы, точное время подачи и решение по каждой заявке"
      />
      {!embedded && <>
      <label className="admin-select-card">
        <span>Мероприятие</span>
        <select
          value={eventId || ""}
          onChange={(event) => {
            setEventId(Number(event.target.value) || undefined);
            setTeamFilter("all");
            setRejectingId(undefined);
            setMessage(undefined);
          }}
        >
          <option value="">Выберите мероприятие с регистрацией</option>
          {limited.map((item) => (
            <option value={item.id} key={item.id}>
              {item.title}
            </option>
          ))}
        </select>
      </label>
      </>}
      {!limited.length && (
        <EmptyState
          icon="lock"
          title="Нет мероприятий с регистрацией"
          text="Заявки появятся после публикации события с регистрацией."
        />
      )}
      {eventId && (
        <>
          {!embedded && <>
          <div className="row-actions">
            <button
              className="secondary"
              type="button"
              onClick={() => void downloadApplications("csv")}
            >
              <Icon name="external" />
              Выгрузить CSV
            </button>
            <button
              className="secondary"
              type="button"
              onClick={() => void downloadApplications("xlsx")}
            >
              <Icon name="external" />
              Выгрузить Excel
            </button>
          </div>
          </>}
          <div
            className="chips admin-filter-chips"
            role="group"
            aria-label="Статус заявок"
          >
            {(
              [
                ["all", "Все"],
                ["submitted", "Новые"],
                ["waitlisted", "Ожидают"],
                ["approved", "Приняты"],
              ] as const
            ).map(([id, label]) => (
              <button
                aria-pressed={filter === id}
                className={filter === id ? "chip chip--active" : "chip"}
                key={id}
                type="button"
                onClick={() => setFilter(id)}
              >
                {label}
                <span>
                  {id === "all"
                    ? items.length
                    : items.filter((item) => item.status === id).length}
                </span>
              </button>
            ))}
          </div>
          {allowTeams && <>
          <label className="admin-select-card">
            <span>Команда</span>
            <select
              value={teamFilter}
              onChange={(event) => setTeamFilter(event.target.value)}
            >
              <option value="all">Все команды · {items.length}</option>
              <option value="without_team">
                Без команды · {withoutTeamCount}
              </option>
              {teamNames.map((name) => (
                <option value={`team:${name}`} key={name}>
                  {name} ·{" "}
                  {
                    items.filter((item) => applicationTeamName(item) === name)
                      .length
                  }
                </option>
              ))}
            </select>
          </label>
          </>}
          {message && (
            <p className="form-message" role="status">
              {message}
            </p>
          )}
          {loading ? (
            <LoadingState label="Загружаем заявки…" />
          ) : (
            <div className="admin-list">
              {visibleItems.map((item) => {
                const teamName = applicationTeamName(item);
                const answerRows = item.form_snapshot
                  .map((field) => ({
                    label: field.label,
                    value: item.form_answers[field.id],
                  }))
                  .filter((answer) => answer.value);
                return (
                  <article className="admin-row application-row" key={item.id}>
                    <div className="application-row__identity">
                      <StatusPill tone={statusTone(item.status)}>
                        {item.declined_by_participant
                          ? registrationDeclineLabel(events.find((event) => event.id === eventId)?.approval_required)
                          : item.status === "rejected" ? "Отклонена администратором" : statusLabels[item.status] || item.status}
                      </StatusPill>
                      {item.awaiting_confirmation_response && <StatusPill tone="warning">Ожидает ответа</StatusPill>}
                      <strong>
                        {item.form_answers.full_name || item.user_display_name ||
                          `Пользователь ${item.user_id}`}
                      </strong>
                      <small>
                        <Icon
                          name={
                            item.application_type === "team" ? "users" : "user"
                          }
                          size={14}
                        />
                        {item.user_username
                          ? `@${item.user_username}`
                          : `Telegram ID ${item.user_id}`}
                        {item.user_educational_group
                          ? ` · ${item.user_educational_group}`
                          : ""}
                      </small>
                      <small>
                        <Icon name="clock" size={14} />
                        Подана {formatDateTime(item.created_at)}
                      </small>
                      {allowTeams && <>
                      <small>
                        <Icon name="users" size={14} />
                        {teamName ? `Команда: ${teamName}` : "Без команды"}
                      </small>
                      </>}
                      {item.note && <span>{item.note}</span>}
                    </div>
                    {["submitted", "waitlisted"].includes(item.status) && (
                      <div className="row-actions">
                        {allowTeams && item.application_type === "individual" && (
                          <button
                            onClick={() => void createTeam(item)}
                            type="button"
                          >
                            <Icon name="users" size={16} />
                            Сделать капитаном
                          </button>
                        )}
                        <button
                          className="button-accent-subtle"
                          onClick={() => void review(item.id, "approved")}
                          type="button"
                        >
                          <Icon name="check" size={16} />
                          Принять
                        </button>
                        {item.status !== "waitlisted" && (
                          <button
                            onClick={() => void review(item.id, "waitlisted")}
                            type="button"
                          >
                            В ожидание
                          </button>
                        )}
                        <button
                          className="button-danger-subtle"
                          onClick={() => {
                            setRejectingId(item.id);
                            setRejectionDraft(
                              defaultRejectionMessage ||
                                `Привет! Твоя заявка на мероприятие не прошла отбор. Спасибо за интерес. Следи за афишей — впереди будут новые возможности.`,
                            );
                          }}
                          type="button"
                        >
                          Отклонить
                        </button>
                      </div>
                    )}
                    {rejectingId === item.id && (
                      <div className="application-rejection-editor">
                        <label>
                          Сообщение участнику
                          <textarea
                            autoFocus
                            maxLength={4000}
                            value={rejectionDraft}
                            onChange={(event) =>
                              setRejectionDraft(event.target.value)
                            }
                          />
                          <small>
                            Можно изменить текст только для этой заявки.
                          </small>
                        </label>
                        <div className="row-actions">
                          <button
                            className="danger-button"
                            disabled={!rejectionDraft.trim()}
                            onClick={() =>
                              void review(
                                item.id,
                                "rejected",
                                rejectionDraft.trim(),
                              )
                            }
                            type="button"
                          >
                            Отказать и отправить
                          </button>
                          <button
                            onClick={() => {
                              setRejectingId(undefined);
                              setRejectionDraft("");
                            }}
                            type="button"
                          >
                            Отмена
                          </button>
                        </div>
                      </div>
                    )}
                    {answerRows.length > 0 && (
                      <details className="application-answers" open>
                        <summary>
                          <Icon name="book" size={16} />
                          Ответы · {answerRows.length}
                        </summary>
                        <dl>
                          {answerRows.flatMap((answer, index) => [
                            <dt key={`${index}-label`}>{answer.label}</dt>,
                            <dd key={`${index}-value`}>
                              {answer.value === "__no_team__"
                                ? "Команды пока нет"
                                : answer.value}
                            </dd>,
                          ])}
                        </dl>
                      </details>
                    )}
                  </article>
                );
              })}
            </div>
          )}
          {!loading && !visibleItems.length && (
            <EmptyState
              icon="users"
              title="В этой категории пусто"
              text="Новые заявки появятся здесь автоматически."
            />
          )}
          {teams.length > 0 && (
            <>
              <SectionHeading
                title="Команды"
                caption={`${teams.length} создано`}
              />
              <div className="inline-team-form">
                <label>
                  <span className="visually-hidden">Команда</span>
                  <select
                    value={targetTeamId}
                    onChange={(event) => setTargetTeamId(event.target.value)}
                  >
                    <option value="">Выберите команду</option>
                    {teams.map((team) => (
                      <option value={team.id} key={team.id}>
                        {team.name}
                      </option>
                    ))}
                  </select>
                </label>
                <label>
                  <span className="visually-hidden">Telegram ID участника</span>
                  <input
                    type="number"
                    value={memberUserId}
                    onChange={(event) => setMemberUserId(event.target.value)}
                    placeholder="Telegram ID участника"
                  />
                </label>
                <button type="button" onClick={() => void addMember()}>
                  <Icon name="plus" size={16} />
                  Добавить
                </button>
              </div>
              <div className="admin-list">
                {teams.map((team) => (
                  <article className="admin-row" key={team.id}>
                    <div>
                      <StatusPill tone={statusTone(team.status)}>
                        {statusLabels[team.status] || team.status}
                      </StatusPill>
                      <strong>{team.name}</strong>
                      {(team.awaiting_confirmation_count ?? 0) > 0 && (
                        <StatusPill tone="warning">Ожидают ответа: {team.awaiting_confirmation_count}</StatusPill>
                      )}
                      <small>
                        <Icon name="users" size={14} />
                        {team.member_user_ids.length} участников · капитан{" "}
                        {team.captain_user_id}
                      </small>
                    </div>
                  </article>
                ))}
              </div>
            </>
          )}
        </>
      )}
    </>
  );
}

function AnalyticsPanel({ campaigns }: { campaigns: Campaign[] }) {
  const [campaignId, setCampaignId] = useState<number>();
  const [data, setData] = useState<AnalyticsSummary>();
  const [catalog, setCatalog] = useState<AttributionCatalog>();
  const [originFilter, setOriginFilter] = useState("");
  const [activityTypeFilter, setActivityTypeFilter] = useState("");
  const [clubFilter, setClubFilter] = useState("");
  const [clubRoleFilter, setClubRoleFilter] = useState<
    "any" | "lead" | "participant"
  >("any");
  const [partnerFilter, setPartnerFilter] = useState("");
  useEffect(() => {
    void api.analytics(campaignId).then(setData);
  }, [campaignId]);
  useEffect(() => {
    void api
      .attributionCatalog()
      .then(setCatalog)
      .catch(() => undefined);
  }, []);
  if (!data) return <LoadingState label="Собираем аналитику…" />;
  const metrics: Array<[string, number, IconName, string]> = [
    [
      "Уникальные открытия",
      data.unique_opens,
      "users",
      "Пользователи, открывшие Mini App",
    ],
    [
      "Просмотры событий",
      data.event_views,
      "calendar",
      "Уникальные пользователи с просмотром карточки",
    ],
    ["Добавили в планы", data.planned, "bell", "Уникальные пользователи"],
    ["Подали заявки", data.applications, "book", "Без отозванных заявок"],
    ["Посетили", data.attended, "check", "Уникальные подтверждённые участники"],
    [
      "Посетили 2+",
      data.participants_2_plus,
      "trophy",
      "Два и более подтверждённых посещения",
    ],
    [
      "Пришли спонтанно",
      data.spontaneous_attendance,
      "sparkles",
      "Без плана и одобренной заявки",
    ],
    [
      "Ошибки чекина",
      data.checkin_failures,
      "qr",
      `${data.checkin_attempts} ${pluralizeRu(data.checkin_attempts, "попытка", "попытки", "попыток")} всего`,
    ],
  ];
  const downloadCsv = async () => {
    const blob = await api.analyticsCsv(campaignId, {
      activity_origin: originFilter || undefined,
      activity_type_id: activityTypeFilter || undefined,
      club_id: clubFilter || undefined,
      club_role: clubFilter ? clubRoleFilter : undefined,
      partner_id: partnerFilter || undefined,
    });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = `itam-analytics-${campaignId || "all"}.csv`;
    anchor.click();
    URL.revokeObjectURL(url);
  };
  const percent = (value: number | null) =>
    value === null ? "—" : `${value}%`;
  const visibleEventMetrics = data.events.filter((item) => {
    if (originFilter && item.activity_origin !== originFilter) return false;
    if (
      activityTypeFilter &&
      item.activity_type_id !== Number(activityTypeFilter)
    )
      return false;
    if (partnerFilter && !item.partner_ids.includes(Number(partnerFilter)))
      return false;
    if (!clubFilter) return true;
    const clubId = Number(clubFilter);
    if (clubRoleFilter === "lead") return item.lead_club_id === clubId;
    if (clubRoleFilter === "participant")
      return item.participating_club_ids.includes(clubId);
    return (
      item.lead_club_id === clubId ||
      item.participating_club_ids.includes(clubId)
    );
  });
  return (
    <>
      <div className="admin-heading">
        <div>
          <h2>Аналитика</h2>
          <p>
            От информирования до посещения и следующего шага · московское время
          </p>
          {data.freshness_at && (
            <small>Данные обновлены {formatDateTime(data.freshness_at)}</small>
          )}
        </div>
        <div className="analytics-actions">
          <label>
            <span className="visually-hidden">Кампания</span>
            <select
              value={campaignId || ""}
              onChange={(event) => {
                setData(undefined);
                setCampaignId(Number(event.target.value) || undefined);
              }}
            >
              <option value="">Все события</option>
              {campaigns.map((item) => (
                <option value={item.id} key={item.id}>
                  {item.title}
                </option>
              ))}
            </select>
          </label>
          <button
            className="secondary"
            type="button"
            onClick={() => void downloadCsv()}
          >
            <Icon name="external" />
            CSV
          </button>
        </div>
      </div>
      <details className="metric-definitions">
        <summary>Как считаются показатели</summary>
        <p>
          Пользователи учитываются один раз в каждом показателе. Посещение
          считается после подтверждённой отметки; отменённые отметки
          исключаются. «Спонтанно» означает без плана и одобренной заявки. Один
          просмотр ещё не считается следующим шагом.
        </p>
      </details>
      <div className="metric-grid">
        {metrics.map(([label, value, icon, hint]) => (
          <div className="metric" key={label}>
            <span className="metric__icon">
              <Icon name={icon} />
            </span>
            <span>{label}</span>
            <strong>{value}</strong>
            <small>{hint}</small>
          </div>
        ))}
      </div>
      <div className="conversion-grid">
        <div>
          <span>Просмотр → план</span>
          <strong>{percent(data.view_to_plan_percent)}</strong>
          <div className="progress-track">
            <span
              style={{
                width: `${Math.min(100, data.view_to_plan_percent || 0)}%`,
              }}
            />
          </div>
        </div>
        <div>
          <span>План → посещение</span>
          <strong>{percent(data.plan_to_attendance_percent)}</strong>
          <div className="progress-track">
            <span
              style={{
                width: `${Math.min(100, data.plan_to_attendance_percent || 0)}%`,
              }}
            />
          </div>
        </div>
        <div>
          <span>Подтверждение → посещение</span>
          <strong>{percent(data.confirmed_to_attendance_percent)}</strong>
          <div className="progress-track">
            <span
              style={{
                width: `${Math.min(100, data.confirmed_to_attendance_percent || 0)}%`,
              }}
            />
          </div>
        </div>
        <div>
          <span>Фестиваль → шаг за 14 дней</span>
          <strong>{percent(data.festival_to_semester_14d_percent)}</strong>
          <div className="progress-track">
            <span
              style={{
                width: `${Math.min(100, data.festival_to_semester_14d_percent || 0)}%`,
              }}
            />
          </div>
        </div>
      </div>
      <SectionHeading
        title="Каналы"
        caption="Источник, канал и кампания → открытие → следующий шаг"
      />
      <div className="source-metrics">
        {data.sources.map((item) => (
          <div
            key={[
              item.source,
              item.medium,
              item.attribution_campaign,
              item.content,
            ].join("|")}
          >
            <strong>
              {item.source === "organic"
                ? "Прямые и органические переходы"
                : item.source}
              {item.medium ? ` / ${item.medium}` : ""}
            </strong>
            <small>
              {[item.attribution_campaign, item.content]
                .filter(Boolean)
                .join(" · ") || "без кампании"}
            </small>
            <span>
              {countRu(item.opens, "открытие", "открытия", "открытий")}
            </span>
            <span>
              {countRu(item.event_views, "просмотр", "просмотра", "просмотров")}{" "}
              · {countRu(item.plans, "план", "плана", "планов")}
            </span>
            <span>
              {countRu(item.applications, "заявка", "заявки", "заявок")} ·{" "}
              {countRu(item.attendance, "посещение", "посещения", "посещений")}{" "}
              ·{" "}
              {countRu(
                item.next_steps,
                "следующий шаг",
                "следующих шага",
                "следующих шагов",
              )}
            </span>
          </div>
        ))}
      </div>
      <SectionHeading
        title="Происхождение контента"
        caption="Собственные, партнёрские и внешние активности"
      />
      <div className="source-metrics">
        {data.origins.map((item) => (
          <div key={item.activity_origin}>
            <strong>
              {analyticsOriginLabels[item.activity_origin] ||
                item.activity_origin}
            </strong>
            <span>
              {countRu(
                item.activities,
                "активность",
                "активности",
                "активностей",
              )}
            </span>
            <span>
              {countRu(item.views, "просмотр", "просмотра", "просмотров")} ·{" "}
              {countRu(item.planned, "план", "плана", "планов")}
            </span>
            <span>
              {countRu(item.attended, "посещение", "посещения", "посещений")}
            </span>
          </div>
        ))}
      </div>
      <SectionHeading title="Динамика по дням" caption="Московское время" />
      <div className="source-metrics">
        {data.days.map((item) => (
          <div key={item.day}>
            <strong>{formatAnalyticsDay(item.day)}</strong>
            <span>
              {countRu(item.views, "просмотр", "просмотра", "просмотров")} ·{" "}
              {countRu(item.plans, "план", "плана", "планов")}
            </span>
            <span>
              {countRu(item.applications, "заявка", "заявки", "заявок")} ·{" "}
              {countRu(item.attendance, "посещение", "посещения", "посещений")}
            </span>
          </div>
        ))}
      </div>
      <SectionHeading
        title="По мероприятиям"
        caption={`${visibleEventMetrics.length} из ${data.events.length} · фильтры применяются и к CSV`}
      />
      <div className="form-grid admin-list-filters">
        <label>
          Происхождение
          <select
            value={originFilter}
            onChange={(event) => setOriginFilter(event.target.value)}
          >
            <option value="">Все</option>
            <option value="own">Собственные</option>
            <option value="partner">Партнёрские</option>
            <option value="external">Внешние</option>
            <option value="unknown">Не указано</option>
          </select>
        </label>
        <label>
          Тип
          <select
            value={activityTypeFilter}
            onChange={(event) => setActivityTypeFilter(event.target.value)}
          >
            <option value="">Все</option>
            {catalog?.activity_types.map((item) => (
              <option value={item.id} key={item.id}>
                {item.title}
              </option>
            ))}
          </select>
        </label>
        <label>
          Клуб / программа
          <select
            value={clubFilter}
            onChange={(event) => setClubFilter(event.target.value)}
          >
            <option value="">Все</option>
            {catalog?.units.map((item) => (
              <option value={item.id} key={item.id}>
                {item.title}
              </option>
            ))}
          </select>
        </label>
        <label>
          Роль клуба
          <select
            disabled={!clubFilter}
            value={clubRoleFilter}
            onChange={(event) =>
              setClubRoleFilter(
                event.target.value as "any" | "lead" | "participant",
              )
            }
          >
            <option value="any">Любая</option>
            <option value="lead">Ведущий</option>
            <option value="participant">Соорганизатор</option>
          </select>
        </label>
        <label>
          Партнёр
          <select
            value={partnerFilter}
            onChange={(event) => setPartnerFilter(event.target.value)}
          >
            <option value="">Все</option>
            {catalog?.partners.map((item) => (
              <option value={item.id} key={item.id}>
                {item.title}
              </option>
            ))}
          </select>
        </label>
      </div>
      {visibleEventMetrics.length ? (
        <div
          className="admin-table"
          role="table"
          aria-label="Статистика мероприятий"
        >
          <div className="table-row table-head" role="row">
            <span>Событие</span>
            <span>Просмотры</span>
            <span>Планы</span>
            <span>Пришли</span>
            <span>Не дошли</span>
          </div>
          {visibleEventMetrics.map((item) => (
            <div className="table-row" role="row" key={item.event_id}>
              <strong>
                {item.title}
                <small>
                  {item.lead_club || "Без владельца"} ·{" "}
                  {item.activity_type || "Тип не задан"} ·{" "}
                  {analyticsOriginLabels[item.activity_origin] ||
                    item.activity_origin}
                </small>
              </strong>
              <span>{item.views}</span>
              <span>{item.planned}</span>
              <span className="positive">{item.attended}</span>
              <span className={item.no_show > 0 ? "negative" : ""}>
                {item.no_show}
              </span>
            </div>
          ))}
        </div>
      ) : (
        <EmptyState
          icon="chart"
          title="Пока нет данных"
          text="Метрики появятся после публикации событий и первых действий пользователей."
        />
      )}
    </>
  );
}

function ArticleEditor({
  articleId,
  campaigns,
  series,
  canCreateEvents,
  onClose,
  onSaved,
  onEventCreated,
}: {
  articleId: number;
  campaigns: Campaign[];
  series: Series[];
  canCreateEvents: boolean;
  onClose: () => void;
  onSaved: (article: KnowledgeArticle) => void;
  onEventCreated: () => void;
}) {
  const [article, setArticle] = useState<KnowledgeArticle>();
  const [title, setTitle] = useState("");
  const [summary, setSummary] = useState("");
  const [body, setBody] = useState("");
  const [coverImageUrl, setCoverImageUrl] = useState("");
  const [catalogVisible, setCatalogVisible] = useState(true);
  const [status, setStatus] = useState("draft");
  const [preview, setPreview] = useState(false);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string>();
  const [attributionCatalog, setAttributionCatalog] =
    useState<AttributionCatalog>();
  const [origin, setOrigin] = useState("unknown");
  const [activityTypeId, setActivityTypeId] = useState("");
  const [semesterId, setSemesterId] = useState("");
  const [leadClubId, setLeadClubId] = useState("");
  const [participatingClubIds, setParticipatingClubIds] = useState<number[]>(
    [],
  );
  const [partnerIds, setPartnerIds] = useState<number[]>([]);

  useEffect(() => {
    void Promise.all([api.adminArticle(articleId), api.attributionCatalog()])
      .then(([item, catalog]) => {
        setArticle(item);
        setAttributionCatalog(catalog);
        setTitle(item.title);
        setSummary(item.summary);
        setBody(item.body);
        setCoverImageUrl(item.cover_image_url || "");
        setCatalogVisible(item.catalog_visible);
        setStatus(item.status);
        setOrigin(item.attribution.activity_origin);
        setActivityTypeId(
          item.attribution.activity_type_id
            ? String(item.attribution.activity_type_id)
            : "",
        );
        setSemesterId(
          item.attribution.semester_id
            ? String(item.attribution.semester_id)
            : "",
        );
        setLeadClubId(
          item.attribution.lead_club_id
            ? String(item.attribution.lead_club_id)
            : "",
        );
        setParticipatingClubIds(item.attribution.participating_club_ids);
        setPartnerIds(item.attribution.partner_ids);
      })
      .catch((reason) =>
        setMessage(
          reason instanceof Error
            ? reason.message
            : "Не удалось загрузить материал",
        ),
      );
  }, [articleId]);

  const save = async (event: React.FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setMessage(undefined);
    try {
      const updated = await api.updateArticle(articleId, {
        title,
        summary,
        body,
        cover_image_url: coverImageUrl || null,
        catalog_visible: catalogVisible,
        status,
        activity_origin: origin,
        activity_type_id: activityTypeId ? Number(activityTypeId) : null,
        semester_id: semesterId ? Number(semesterId) : null,
        lead_club_id: leadClubId ? Number(leadClubId) : null,
        participating_club_ids: participatingClubIds,
        partner_ids: partnerIds,
      });
      setArticle(updated);
      onSaved(updated);
      setMessage("Изменения опубликованы в Mini App и на info.itatmisis.ru");
    } catch (reason) {
      setMessage(
        reason instanceof Error
          ? reason.message
          : "Не удалось сохранить материал",
      );
    } finally {
      setBusy(false);
    }
  };

  if (!article)
    return (
      <div className="content-editor">
        <button className="back" onClick={onClose} type="button">
          <Icon name="arrow" />К списку
        </button>
        {message ? (
          <p className="form-message error-text" role="alert">
            {message}
          </p>
        ) : (
          <LoadingState label="Загружаем материал…" />
        )}
      </div>
    );

  const selectedClub =
    article.article_type === "club"
      ? attributionCatalog?.units.find((unit) => unit.id === Number(leadClubId))
      : undefined;

  return (
    <div className="content-editor">
      <button className="back" onClick={onClose} type="button">
        <Icon name="arrow" />К списку материалов
      </button>
      <form className="admin-form" onSubmit={(event) => void save(event)}>
        <div className="content-editor__heading">
          <div>
            <span className="eyebrow">{article.slug}</span>
            <h2>{article.title}</h2>
          </div>
          <StatusPill tone={status === "published" ? "success" : "neutral"}>
            {status === "published"
              ? "Опубликован"
              : status === "draft"
                ? "Черновик"
                : "Архив"}
          </StatusPill>
        </div>
        {article.article_type !== "club" && (
          <AttributionFields
            catalog={attributionCatalog}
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
        )}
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
            value={summary}
            onChange={(event) => setSummary(event.target.value)}
          />
          <small>Показывается на карточке каталога.</small>
        </label>
        <ImageUploadField
          label="Обложка"
          value={coverImageUrl}
          onChange={setCoverImageUrl}
          hint="Иллюстрация появится в каталоге и внутри материала · до 8 МБ"
        />
        <div className="form-grid">
          <label>
            Публикация
            <select
              value={status}
              onChange={(event) => setStatus(event.target.value)}
            >
              <option value="draft">Черновик</option>
              <option value="published">Опубликован</option>
              <option value="archived">Архив</option>
            </select>
          </label>
          <label className="checkbox-label">
            <input
              type="checkbox"
              checked={catalogVisible}
              onChange={(event) => setCatalogVisible(event.target.checked)}
            />
            Показывать карточку в каталоге
          </label>
        </div>
        <label>
          Полный текст в Markdown
          <textarea
            className="large-textarea content-markdown-input"
            value={body}
            onChange={(event) => setBody(event.target.value)}
          />
          <small>
            Поддерживаются заголовки, списки, ссылки, изображения, цитаты и
            таблицы.
          </small>
        </label>
        <button
          className="secondary secondary--fit"
          type="button"
          onClick={() => setPreview((value) => !value)}
        >
          <Icon name="compass" />
          {preview ? "Скрыть предпросмотр" : "Показать предпросмотр"}
        </button>
        {preview && (
          <article className="content-preview">
            {coverImageUrl && (
              <img className="knowledge-cover" src={coverImageUrl} alt="" />
            )}
            <h1>{title}</h1>
            {summary && <p className="knowledge-lead">{summary}</p>}
            <MarkdownContent>{body}</MarkdownContent>
          </article>
        )}
        <button className="primary" disabled={busy} type="submit">
          <Icon name="check" />
          {busy ? "Сохраняем…" : "Сохранить материал"}
        </button>
        {message && (
          <p className="form-message" role="status">
            {message}
          </p>
        )}
      </form>
      {canCreateEvents && selectedClub && (
        <EventCreator
          campaigns={campaigns}
          series={series}
          presetClub={{ id: selectedClub.id, title: selectedClub.title }}
          onCreated={onEventCreated}
        />
      )}
    </div>
  );
}

function ClubTeamsManager() {
  const [catalog, setCatalog] = useState<AttributionCatalog>();
  const [clubId, setClubId] = useState("");
  const [members, setMembers] = useState<AdminClubPageMember[]>([]);
  const [query, setQuery] = useState("");
  const [candidates, setCandidates] = useState<ClubMemberCandidate[]>([]);
  const [selected, setSelected] = useState<ClubMemberCandidate>();
  const [title, setTitle] = useState("");
  const [sortOrder, setSortOrder] = useState(100);
  const [searching, setSearching] = useState(false);
  const [busy, setBusy] = useState(false);
  const [removeTarget, setRemoveTarget] = useState<AdminClubPageMember>();
  const [message, setMessage] = useState<string>();

  const clubs = (catalog?.units || []).filter(
    (unit) => unit.unit_type === "club",
  );
  const loadMembers = async (targetClubId: number) => {
    try {
      setMembers(await api.adminClubMembers(targetClubId));
    } catch (reason) {
      setMessage(
        reason instanceof Error
          ? reason.message
          : "Не удалось загрузить команду клуба",
      );
    }
  };

  useEffect(() => {
    void api
      .attributionCatalog()
      .then((value) => {
        setCatalog(value);
        const first = value.units.find((unit) => unit.unit_type === "club");
        if (first) setClubId(String(first.id));
      })
      .catch((reason) =>
        setMessage(
          reason instanceof Error
            ? reason.message
            : "Не удалось загрузить клубы",
        ),
      );
  }, []);

  useEffect(() => {
    const value = Number(clubId);
    setSelected(undefined);
    setQuery("");
    setCandidates([]);
    setRemoveTarget(undefined);
    if (value) void loadMembers(value);
  }, [clubId]);

  useEffect(() => {
    const normalized = query.trim();
    if (!normalized) {
      setCandidates([]);
      setSearching(false);
      return;
    }
    let active = true;
    setSearching(true);
    const timer = window.setTimeout(() => {
      void api
        .clubMemberCandidates(normalized)
        .then((items) => {
          if (active) setCandidates(items);
        })
        .catch((reason) => {
          if (active)
            setMessage(
              reason instanceof Error
                ? reason.message
                : "Не удалось найти человека",
            );
        })
        .finally(() => {
          if (active) setSearching(false);
        });
    }, 180);
    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [query]);

  const choose = (candidate: ClubMemberCandidate) => {
    const current = members.find(
      (member) => member.user_id === candidate.user_id,
    );
    setSelected(candidate);
    setTitle(current?.title || "");
    setSortOrder(current?.sort_order ?? 100);
    setMessage(undefined);
  };

  const edit = (member: AdminClubPageMember) => {
    choose({
      user_id: member.user_id,
      display_name: member.display_name,
      username: member.username,
      photo_url: member.photo_url,
      educational_group: member.educational_group,
      public_profile: member.public_profile,
      visibility_decided: member.visibility_decided,
    });
    setQuery(member.display_name);
  };

  const save = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!selected || !clubId) return;
    setBusy(true);
    try {
      await api.saveClubMember(
        Number(clubId),
        selected.user_id,
        title.trim(),
        sortOrder,
      );
      await loadMembers(Number(clubId));
      setMessage(`${selected.display_name} добавлен на страницу клуба`);
      setSelected(undefined);
      setQuery("");
      setCandidates([]);
      setTitle("");
      setSortOrder(100);
    } catch (reason) {
      setMessage(
        reason instanceof Error
          ? reason.message
          : "Не удалось сохранить участника",
      );
    } finally {
      setBusy(false);
    }
  };

  const remove = async () => {
    if (!removeTarget || !clubId) return;
    setBusy(true);
    try {
      await api.removeClubMember(Number(clubId), removeTarget.user_id);
      await loadMembers(Number(clubId));
      setMessage(`${removeTarget.display_name} убран со страницы клуба`);
      setRemoveTarget(undefined);
    } catch (reason) {
      setMessage(
        reason instanceof Error
          ? reason.message
          : "Не удалось убрать участника",
      );
    } finally {
      setBusy(false);
    }
  };

  const personMeta = (person: ClubMemberCandidate | AdminClubPageMember) =>
    person.username
      ? `@${person.username}${person.educational_group ? ` · ${person.educational_group}` : ""}`
      : person.educational_group || `Telegram ID ${person.user_id}`;

  return (
    <>
      <SectionHeading
        title="Команды клубов"
        caption="Руководители и другие участники с любыми должностями"
      />
      {message && (
        <p className="form-message" role="status">
          {message}
        </p>
      )}
      <label className="admin-select-card">
        Клуб
        <select
          value={clubId}
          onChange={(event) => setClubId(event.target.value)}
        >
          <option value="" disabled>
            Выберите клуб
          </option>
          {clubs.map((club) => (
            <option key={club.id} value={club.id}>
              {club.title}
            </option>
          ))}
        </select>
      </label>
      {clubId && (
        <section className="club-team-admin">
          <div className="people-picker">
            <div className="people-picker__heading">
              <div>
                <span className="step-number">1</span>
                <strong>Найдите человека</strong>
              </div>
              <small>Можно выбрать любого пользователя бота.</small>
            </div>
            <label className="search-field access-search">
              <Icon name="search" />
              <span className="visually-hidden">Найти участника клуба</span>
              <input
                autoComplete="off"
                type="search"
                value={query}
                onChange={(event) => setQuery(event.target.value)}
                placeholder="Имя, @username, группа или Telegram ID"
              />
            </label>
            <div className="people-results" aria-live="polite">
              {!query.trim() && (
                <div className="picker-placeholder">
                  <Icon name="search" />
                  <span>
                    <strong>Начните поиск</strong>
                    <small>Результаты появятся прямо под полем.</small>
                  </span>
                </div>
              )}
              {query.trim() && searching && (
                <LoadingState label="Ищем человека…" />
              )}
              {query.trim() &&
                !searching &&
                candidates.map((candidate) => (
                  <button
                    aria-pressed={selected?.user_id === candidate.user_id}
                    className={`person-result${selected?.user_id === candidate.user_id ? " person-result--selected" : ""}`}
                    key={candidate.user_id}
                    type="button"
                    onClick={() => choose(candidate)}
                  >
                    <span className="user-avatar" aria-hidden="true">
                      {candidate.display_name.slice(0, 1).toUpperCase()}
                      {candidate.photo_url && (
                        <img
                          src={candidate.photo_url}
                          alt=""
                          loading="lazy"
                          decoding="async"
                          referrerPolicy="no-referrer"
                          onError={(event) => {
                            event.currentTarget.style.display = "none";
                          }}
                        />
                      )}
                    </span>
                    <span>
                      <strong>{candidate.display_name}</strong>
                      <small>{personMeta(candidate)}</small>
                    </span>
                    <span className="person-result__action">
                      {selected?.user_id === candidate.user_id
                        ? "Выбран"
                        : "Выбрать"}
                    </span>
                  </button>
                ))}
              {query.trim() && !searching && !candidates.length && (
                <div className="picker-placeholder">
                  <Icon name="search" />
                  <span>
                    <strong>Никого не нашли</strong>
                    <small>Проверьте написание или Telegram ID.</small>
                  </span>
                </div>
              )}
            </div>
          </div>
          <form
            className="assignment-panel club-position-form"
            onSubmit={(event) => void save(event)}
          >
            <div className="people-picker__heading">
              <div>
                <span className="step-number">2</span>
                <strong>Укажите должность</strong>
              </div>
              <small>
                Например: руководитель, дизайнер, куратор или технический лидер.
              </small>
            </div>
            {selected ? (
              <>
                <div className="selected-person">
                  <span className="user-avatar" aria-hidden="true">
                    {selected.display_name.slice(0, 1).toUpperCase()}
                    {selected.photo_url && (
                      <img
                        src={selected.photo_url}
                        alt=""
                        loading="lazy"
                        decoding="async"
                        referrerPolicy="no-referrer"
                        onError={(event) => {
                          event.currentTarget.style.display = "none";
                        }}
                      />
                    )}
                  </span>
                  <span>
                    <strong>{selected.display_name}</strong>
                    <small>{personMeta(selected)}</small>
                  </span>
                  <button type="button" onClick={() => setSelected(undefined)}>
                    Сменить
                  </button>
                </div>
                {(!selected.visibility_decided || !selected.public_profile) && (
                  <div className="audience-warning">
                    <Icon name="lock" />
                    <span>
                      <strong>Профиль пока не публичный</strong>
                      <small>
                        Должность сохранится, но появится на странице клуба
                        только после согласия пользователя.
                      </small>
                    </span>
                  </div>
                )}
                <label>
                  Должность
                  <input
                    required
                    minLength={2}
                    maxLength={100}
                    value={title}
                    onChange={(event) => setTitle(event.target.value)}
                    placeholder="Например, руководитель клуба"
                  />
                </label>
                <label>
                  Порядок
                  <input
                    required
                    type="number"
                    min={0}
                    max={10000}
                    value={sortOrder}
                    onChange={(event) =>
                      setSortOrder(Number(event.target.value))
                    }
                  />
                  <small>Меньшее число показывается выше.</small>
                </label>
                <button
                  className="primary"
                  disabled={busy || title.trim().length < 2}
                  type="submit"
                >
                  <Icon name="check" />
                  {busy ? "Сохраняем…" : "Сохранить на странице"}
                </button>
              </>
            ) : (
              <div className="assignment-placeholder">
                <Icon name="users" />
                <strong>Человек ещё не выбран</strong>
                <span>Выберите его в результатах поиска слева.</span>
              </div>
            )}
          </form>
        </section>
      )}
      <SectionHeading
        title="Сейчас на странице"
        caption={`${members.length} ${members.length === 1 ? "человек" : "человека"}`}
      />
      <div className="admin-list">
        {members.map((member) => (
          <article
            className="admin-row club-admin-member"
            key={member.assignment_id}
          >
            <span className="user-avatar" aria-hidden="true">
              {member.display_name.slice(0, 1).toUpperCase()}
              {member.photo_url && (
                <img
                  src={member.photo_url}
                  alt=""
                  loading="lazy"
                  decoding="async"
                  referrerPolicy="no-referrer"
                  onError={(event) => {
                    event.currentTarget.style.display = "none";
                  }}
                />
              )}
            </span>
            <div>
              <strong>{member.display_name}</strong>
              <small>
                {member.title} · {personMeta(member)}
              </small>
              {(!member.visibility_decided || !member.public_profile) && (
                <span className="visibility-status">
                  <Icon name="lock" size={13} />
                  Скрыт до согласия пользователя
                </span>
              )}
            </div>
            <div className="row-actions">
              <button type="button" onClick={() => edit(member)}>
                Изменить
              </button>
              <button
                className="button-danger-subtle"
                type="button"
                onClick={() => setRemoveTarget(member)}
              >
                Убрать
              </button>
            </div>
          </article>
        ))}
      </div>
      {!members.length && (
        <EmptyState
          icon="users"
          title="Команда ещё не указана"
          text="Найдите первого участника и добавьте его должность."
        />
      )}
      {removeTarget && (
        <div className="confirm-panel confirm-panel--danger" role="alert">
          <span className="confirm-panel__icon">
            <Icon name="users" />
          </span>
          <div>
            <strong>Убрать {removeTarget.display_name}?</strong>
            <p>
              Человек и должность исчезнут со страницы клуба. Профиль
              пользователя не изменится.
            </p>
            <div className="confirm-panel__actions">
              <button
                className="danger-button"
                disabled={busy}
                onClick={() => void remove()}
                type="button"
              >
                Убрать со страницы
              </button>
              <button
                className="ghost-button"
                disabled={busy}
                onClick={() => setRemoveTarget(undefined)}
                type="button"
              >
                Отмена
              </button>
            </div>
          </div>
        </div>
      )}
    </>
  );
}

function ContentManager({
  campaigns,
  series,
  canCreateEvents,
  canManageMaterials,
  canManageMentors,
  onEventCreated,
}: {
  campaigns: Campaign[];
  series: Series[];
  canCreateEvents: boolean;
  canManageMaterials: boolean;
  canManageMentors: boolean;
  onEventCreated: () => void;
}) {
  const [contentCategory, setContentCategory] = useState<"materials" | "mentors">(
    canManageMaterials ? "materials" : "mentors",
  );
  const [sections, setSections] = useState<KnowledgeSection[]>([]);
  const [articles, setArticles] = useState<KnowledgeArticleSummary[]>([]);
  const [selectedArticleId, setSelectedArticleId] = useState<number>();
  const [sectionId, setSectionId] = useState<number>();
  const [type, setType] = useState("help");
  const [title, setTitle] = useState("");
  const [slug, setSlug] = useState("");
  const [slugTouched, setSlugTouched] = useState(false);
  const [summary, setSummary] = useState("");
  const [body, setBody] = useState("");
  const [coverImageUrl, setCoverImageUrl] = useState("");
  const [catalogVisible, setCatalogVisible] = useState(true);
  const [link, setLink] = useState("");
  const [message, setMessage] = useState<string>();
  const [attributionCatalog, setAttributionCatalog] =
    useState<AttributionCatalog>();
  const [origin, setOrigin] = useState("own");
  const [activityTypeId, setActivityTypeId] = useState("");
  const [semesterId, setSemesterId] = useState("");
  const [leadClubId, setLeadClubId] = useState("");
  const [participatingClubIds, setParticipatingClubIds] = useState<number[]>(
    [],
  );
  const [partnerIds, setPartnerIds] = useState<number[]>([]);
  const load = () => {
    if (!canManageMaterials) return;
    void Promise.all([
      api.adminSections(),
      api.adminArticles(),
      api.attributionCatalog(),
    ])
      .then(([sectionItems, articleItems, catalog]) => {
        setSections(sectionItems);
        setSectionId((current) => current || sectionItems[0]?.id);
        setArticles(articleItems);
        setAttributionCatalog(catalog);
        if (catalog.units.length === 1)
          setLeadClubId(String(catalog.units[0].id));
        setActivityTypeId(
          (current) =>
            current ||
            String(
              catalog.activity_types.find(
                (item) => item.slug === "educational-material",
              )?.id || "",
            ),
        );
        setSemesterId(
          (current) =>
            current ||
            String(
              catalog.semesters.find((item) => item.status === "active")?.id ||
                "",
            ),
        );
      })
      .catch((reason) =>
        setMessage(
          reason instanceof Error
            ? reason.message
            : "Не удалось загрузить контент",
        ),
      );
  };
  useEffect(load, [canManageMaterials]);
  const create = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!sectionId) return;
    try {
      await api.createArticle({
        section_id: sectionId,
        slug,
        article_type: type,
        title,
        summary,
        body,
        cover_image_url: coverImageUrl || null,
        catalog_visible: catalogVisible,
        status: "published",
        activity_origin: origin,
        activity_type_id: Number(activityTypeId),
        semester_id: semesterId ? Number(semesterId) : null,
        lead_club_id: Number(leadClubId),
        participating_club_ids: participatingClubIds,
        partner_ids: partnerIds,
        links: link
          ? [
              {
                label: "Подробнее",
                url: link,
                link_type: "external",
                sort_order: 0,
              },
            ]
          : [],
      });
      setTitle("");
      setSlug("");
      setSlugTouched(false);
      setSummary("");
      setBody("");
      setCoverImageUrl("");
      setCatalogVisible(true);
      setLink("");
      setMessage("Материал опубликован в Mini App и на info.itatmisis.ru");
      load();
    } catch (reason) {
      setMessage(reason instanceof Error ? reason.message : "Ошибка");
    }
  };
  if (contentCategory === "mentors")
    return (
      <>
        <SectionHeading
          title="Контент"
          caption="Управляйте материалами и каталогом менторов по отдельности"
        />
        <div className="chips admin-filter-chips content-category-tabs" role="tablist" aria-label="Категория контента">
          {canManageMaterials && <button className="chip" onClick={() => setContentCategory("materials")} role="tab" aria-selected={false} type="button">Материалы</button>}
          <button className="chip chip--active" role="tab" aria-selected={true} type="button">Менторы</button>
        </div>
        <MentoringManager canEdit={canManageMentors} canReview={false} mode="catalog" />
      </>
    );
  if (selectedArticleId)
    return (
      <ArticleEditor
        articleId={selectedArticleId}
        campaigns={campaigns}
        series={series}
        canCreateEvents={canCreateEvents}
        onEventCreated={onEventCreated}
        onClose={() => setSelectedArticleId(undefined)}
        onSaved={(updated) =>
          setArticles((items) =>
            items.map((item) => (item.id === updated.id ? updated : item)),
          )
        }
      />
    );
  return (
    <>
      <SectionHeading
        title="Контент"
        caption="Материалы для приложения и info.itatmisis.ru"
      />
      {canManageMentors && (
        <div className="chips admin-filter-chips content-category-tabs" role="tablist" aria-label="Категория контента">
          <button className="chip chip--active" role="tab" aria-selected={true} type="button">Материалы</button>
          <button className="chip" onClick={() => setContentCategory("mentors")} role="tab" aria-selected={false} type="button">Менторы</button>
        </div>
      )}
      {message && (
        <p className="form-message" role="status">
          {message}
        </p>
      )}
      <CourseCreator sections={sections} catalog={attributionCatalog} />
      <details className="admin-disclosure">
        <summary>
          <span className="admin-disclosure__icon">
            <Icon name="book" />
          </span>
          <span>
            <strong>Новый материал</strong>
            <small>Клуб, возможность, справка или страница «О нас»</small>
          </span>
          <Icon className="admin-disclosure__chevron" name="chevron" />
        </summary>
        <form
          className="admin-form admin-form--inside"
          onSubmit={(event) => void create(event)}
        >
          <AttributionFields
            catalog={attributionCatalog}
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
          <div className="form-grid">
            <label>
              Раздел
              <select
                value={sectionId}
                onChange={(event) => setSectionId(Number(event.target.value))}
              >
                {sections.map((item) => (
                  <option value={item.id} key={item.id}>
                    {item.title}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Тип
              <select
                value={type}
                onChange={(event) => setType(event.target.value)}
              >
                <option value="club">Клуб</option>
                <option value="course">Курс</option>
                <option value="opportunity">Возможность</option>
                <option value="about">О нас</option>
                <option value="help">Справка</option>
              </select>
            </label>
          </div>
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
            Адрес материала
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
            <small>Показывается на карточке каталога.</small>
          </label>
          <ImageUploadField
            label="Обложка"
            value={coverImageUrl}
            onChange={setCoverImageUrl}
          />
          <label>
            Полный текст в Markdown
            <textarea
              className="large-textarea"
              value={body}
              onChange={(event) => setBody(event.target.value)}
            />
            <small>
              Заголовки, списки, ссылки, изображения, цитаты и таблицы.
            </small>
          </label>
          <label>
            Дополнительная внешняя ссылка
            <input
              type="url"
              value={link}
              onChange={(event) => setLink(event.target.value)}
              placeholder="https://..."
            />
          </label>
          <label className="checkbox-label">
            <input
              type="checkbox"
              checked={catalogVisible}
              onChange={(event) => setCatalogVisible(event.target.checked)}
            />
            Показывать карточку в каталоге
          </label>
          <button className="primary" type="submit">
            <Icon name="send" />
            Опубликовать материал
          </button>
        </form>
      </details>
      <SectionHeading title="Материалы" caption={`${articles.length} в CMS`} />
      <div className="admin-list content-list">
        {articles.map((article) => (
          <button
            className={`content-list__item${article.article_type === "club" ? " content-list__item--logo" : ""}`}
            key={article.id}
            onClick={() => setSelectedArticleId(article.id)}
            type="button"
          >
            {article.cover_image_url ? (
              <img src={article.cover_image_url} alt="" loading="lazy" />
            ) : (
              <span className="content-list__placeholder">
                <Icon name="book" />
              </span>
            )}
            <span>
              <strong>{article.title}</strong>
              <small>{article.summary || article.slug}</small>
            </span>
            <StatusPill
              tone={article.status === "published" ? "success" : "neutral"}
            >
              {article.status === "published"
                ? article.catalog_visible
                  ? "В каталоге"
                  : "По ссылке"
                : article.status === "draft"
                  ? "Черновик"
                  : "Архив"}
            </StatusPill>
            <Icon name="chevron" size={16} />
          </button>
        ))}
      </div>
    </>
  );
}

function TelegramUserPicker({
  selected,
  onChange,
  searchUsers = api.mentorUsers,
  label = "Найти пользователя бота",
  selectLabel = "Привязать",
  clearLabel = "Отвязать",
  helperText = "После привязки новые заявки будут приходить этому ментору в личный чат с кнопками принятия и отказа.",
}: {
  selected?: UserLookup;
  onChange: (user?: UserLookup) => void;
  searchUsers?: (query: string) => Promise<UserLookup[]>;
  label?: string;
  selectLabel?: string;
  clearLabel?: string;
  helperText?: string;
}) {
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<UserLookup[]>([]);
  const [searching, setSearching] = useState(false);
  useEffect(() => {
    const normalized = query.trim();
    if (!normalized) {
      setResults([]);
      setSearching(false);
      return;
    }
    let cancelled = false;
    setSearching(true);
    const timer = window.setTimeout(() => {
      void searchUsers(normalized)
        .then((items) => {
          if (!cancelled) setResults(items);
        })
        .finally(() => {
          if (!cancelled) setSearching(false);
        });
    }, 180);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [query, searchUsers]);
  const meta = (user: UserLookup) =>
    user.username
      ? `@${user.username}${user.educational_group ? ` · ${user.educational_group}` : ""}`
      : user.educational_group || `Telegram ID ${user.id}`;
  return (
    <div className="telegram-binding-picker">
      {selected && (
        <div className="selected-person">
          <span className="user-avatar" aria-hidden="true">
            {selected.display_name.slice(0, 1).toUpperCase()}
          </span>
          <span>
            <strong>{selected.display_name}</strong>
            <small>{meta(selected)}</small>
          </span>
          <button type="button" onClick={() => onChange(undefined)}>
            {clearLabel}
          </button>
        </div>
      )}
      <label>
        {label}
        <input
          autoComplete="off"
          type="search"
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          placeholder="Имя, @username или Telegram ID"
        />
      </label>
      {query.trim() && (
        <div
          className="people-results people-results--compact"
          aria-live="polite"
        >
          {searching && <LoadingState label="Ищем пользователя…" />}
          {!searching &&
            results.map((user) => (
              <button
                className="person-result"
                key={user.id}
                type="button"
                onClick={() => {
                  onChange(user);
                  setQuery("");
                  setResults([]);
                }}
              >
                <span className="user-avatar" aria-hidden="true">
                  {user.display_name.slice(0, 1).toUpperCase()}
                </span>
                <span>
                  <strong>{user.display_name}</strong>
                  <small>{meta(user)}</small>
                </span>
                <span className="person-result__action">{selectLabel}</span>
              </button>
            ))}
          {!searching && !results.length && (
            <div className="picker-placeholder">
              <Icon name="search" />
              <span>
                <strong>Никого не нашли</strong>
                <small>Пользователь должен хотя бы раз открыть бота.</small>
              </span>
            </div>
          )}
        </div>
      )}
      <small>{helperText}</small>
    </div>
  );
}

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

function MentoringManager({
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

function AchievementLevelsEditor({
  levels,
  onChange,
}: {
  levels: AchievementLevel[];
  onChange: (levels: AchievementLevel[]) => void;
}) {
  const update = (index: number, patch: Partial<AchievementLevel>) =>
    onChange(
      levels.map((level, levelIndex) =>
        levelIndex === index ? { ...level, ...patch } : level,
      ),
    );
  return (
    <fieldset className="admin-fieldset achievement-levels-editor">
      <legend>Уровни ачивки</legend>
      <p className="inline-hint">
        При повышении профиль участника получит подпись и изображение нового
        уровня.
      </p>
      <div className="achievement-level-list">
        {levels.map((level, index) => (
          <section className="achievement-level-editor" key={level.level}>
            <header>
              <span className="step-number">{level.level}</span>
              <strong>Уровень {level.level}</strong>
              {levels.length > 1 && index === levels.length - 1 && (
                <button
                  className="ghost-button"
                  type="button"
                  onClick={() => onChange(levels.slice(0, -1))}
                >
                  Удалить уровень
                </button>
              )}
            </header>
            <label>
              Подпись уровня
              <input
                maxLength={100}
                placeholder={`Например, ${level.level === 1 ? "Участник" : "Эксперт"}`}
                value={level.label}
                onChange={(event) =>
                  update(index, { label: event.target.value })
                }
              />
            </label>
            <ImageUploadField
              label="Изображение"
              value={level.image_url || ""}
              onChange={(value) => update(index, { image_url: value || null })}
              hint="Заменит изображение предыдущего уровня в профиле"
            />
          </section>
        ))}
      </div>
      <button
        className="secondary secondary--fit"
        type="button"
        onClick={() =>
          onChange([
            ...levels,
            {
              level: levels.length + 1,
              label: `Уровень ${levels.length + 1}`,
              image_url: null,
            },
          ])
        }
      >
        <Icon name="plus" />
        Добавить уровень
      </button>
    </fieldset>
  );
}

function AchievementAdminRow({
  achievement,
  onUpdated,
}: {
  achievement: AchievementDefinition;
  onUpdated: (achievement: AchievementDefinition) => void;
}) {
  const [title, setTitle] = useState(achievement.title);
  const [description, setDescription] = useState(achievement.description);
  const [visibility, setVisibility] =
    useState<AchievementDefinition["visibility"]>(achievement.visibility);
  const [status, setStatus] =
    useState<AchievementDefinition["status"]>(achievement.status);
  const [hasLevels, setHasLevels] = useState(achievement.has_levels);
  const [levels, setLevels] = useState<AchievementLevel[]>(achievement.levels);
  const [imageUrl, setImageUrl] = useState(
    achievement.image_url || achievement.levels[0]?.image_url || "",
  );
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string>();
  const save = async (event: React.FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setMessage(undefined);
    try {
      const updated = await api.updateAchievement(achievement.id, {
        title: title.trim(),
        description: description.trim(),
        visibility,
        status,
        has_levels: hasLevels,
        image_url: hasLevels ? levels[0]?.image_url || null : imageUrl || null,
        levels: hasLevels ? levels : [],
      });
      onUpdated(updated);
      setMessage("Изменения сохранены");
    } catch (reason) {
      setMessage(
        reason instanceof Error ? reason.message : "Не удалось сохранить ачивку",
      );
    } finally {
      setBusy(false);
    }
  };
  return (
    <details className="admin-disclosure achievement-admin-row">
      <summary>
        <span className="achievement-admin-thumb">
          {(hasLevels ? levels[0]?.image_url || achievement.image_url : imageUrl) ? (
            <img src={(hasLevels ? levels[0]?.image_url || achievement.image_url : imageUrl) || ""} alt="" />
          ) : (
            <Icon name="trophy" />
          )}
        </span>
        <span>
          <strong>{achievement.title}</strong>
          <small>
            {hasLevels ? countRu(levels.length, "уровень", "уровня", "уровней") : "без уровней"} · {status === "published" ? "опубликована" : status === "draft" ? "черновик" : "архив"}
          </small>
        </span>
        <Icon name="chevron" />
      </summary>
      <form className="admin-form admin-form--inside" onSubmit={(event) => void save(event)}>
        <label>
          Название
          <input required minLength={2} maxLength={256} value={title} onChange={(event) => setTitle(event.target.value)} />
        </label>
        <label>
          Описание
          <textarea maxLength={2000} value={description} onChange={(event) => setDescription(event.target.value)} />
        </label>
        <div className="form-grid">
          <label>
            Видимость в профиле
            <select value={visibility} onChange={(event) => setVisibility(event.target.value as AchievementDefinition["visibility"])}>
              <option value="public">Показывать участникам</option>
              <option value="private">Только в админке</option>
            </select>
          </label>
          <label>
            Публикация
            <select value={status} onChange={(event) => setStatus(event.target.value as AchievementDefinition["status"])}>
              <option value="draft">Черновик</option>
              <option value="published">Опубликована</option>
              <option value="archived">Архив</option>
            </select>
          </label>
        </div>
        <label className="checkbox-label option-card">
          <input
            type="checkbox"
            checked={hasLevels}
            onChange={(event) => {
              const enabled = event.target.checked;
              if (!enabled && !imageUrl && levels[0]?.image_url) setImageUrl(levels[0].image_url);
              if (enabled && !levels.length) setLevels([{ level: 1, label: "Первый уровень", image_url: imageUrl || null }]);
              setHasLevels(enabled);
            }}
          />
          <span><strong>Уровни</strong><small>{hasLevels ? "Повторная выдача повышает уровень ачивки" : "Ачивка выдаётся один раз без повышения"}</small></span>
        </label>
        {hasLevels ? (
          <AchievementLevelsEditor levels={levels} onChange={setLevels} />
        ) : (
          <ImageUploadField label="Изображение ачивки" value={imageUrl} onChange={setImageUrl} />
        )}
        <button className="primary" disabled={busy || !title.trim() || (hasLevels && !levels.length)} type="submit">
          <Icon name="check" />
          {busy ? "Сохраняем…" : "Сохранить ачивку"}
        </button>
        {message && <p className="form-message" role="status">{message}</p>}
      </form>
    </details>
  );
}

function AchievementsManager() {
  const [tab, setTab] = useState<"award" | "catalog">("award");
  const [achievements, setAchievements] = useState<AchievementDefinition[]>([]);
  const [selectedUser, setSelectedUser] = useState<UserLookup>();
  const [userAwards, setUserAwards] = useState<AchievementAward[]>([]);
  const [achievementId, setAchievementId] = useState("");
  const [reason, setReason] = useState("");
  const [title, setTitle] = useState("");
  const [slug, setSlug] = useState("");
  const [slugTouched, setSlugTouched] = useState(false);
  const [description, setDescription] = useState("");
  const [hasLevels, setHasLevels] = useState(true);
  const [imageUrl, setImageUrl] = useState("");
  const [levels, setLevels] = useState<AchievementLevel[]>([
    { level: 1, label: "Первый уровень", image_url: null },
  ]);
  const [visibility, setVisibility] = useState<AchievementDefinition["visibility"]>("public");
  const [status, setStatus] = useState<AchievementDefinition["status"]>("draft");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string>();
  const loadAchievements = async () => {
    try {
      setAchievements(await api.achievements());
    } catch (reason) {
      setMessage(reason instanceof Error ? reason.message : "Не удалось загрузить ачивки");
    }
  };
  useEffect(() => { void loadAchievements(); }, []);
  useEffect(() => {
    if (!selectedUser) {
      setUserAwards([]);
      return;
    }
    void api.userAchievementAwards(selectedUser.id)
      .then(setUserAwards)
      .catch((error) => setMessage(error instanceof Error ? error.message : "Не удалось загрузить ачивки участника"));
  }, [selectedUser]);
  const create = async (event: React.FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setMessage(undefined);
    try {
      const created = await api.createAchievement({
        community_id: 1,
        slug,
        title: title.trim(),
        description: description.trim(),
        image_url: hasLevels ? levels[0]?.image_url || null : imageUrl || null,
        visibility,
        award_mode: "manual",
        rule: {},
        status,
        has_levels: hasLevels,
        levels: hasLevels ? levels : [],
      });
      setAchievements((items) => [...items, created].sort((left, right) => left.title.localeCompare(right.title, "ru")));
      setTitle("");
      setSlug("");
      setSlugTouched(false);
      setDescription("");
      setHasLevels(true);
      setImageUrl("");
      setLevels([{ level: 1, label: "Первый уровень", image_url: null }]);
      setStatus("draft");
      setVisibility("public");
      setMessage(created.status === "published" ? "Ачивка опубликована" : "Черновик ачивки создан");
    } catch (reason) {
      setMessage(reason instanceof Error ? reason.message : "Не удалось создать ачивку");
    } finally {
      setBusy(false);
    }
  };
  const progress = async () => {
    if (!selectedUser || !achievementId || reason.trim().length < 2) return;
    setBusy(true);
    setMessage(undefined);
    try {
      const result = await api.progressAchievement(Number(achievementId), selectedUser.id, reason.trim());
      setMessage(result.action === "promoted" ? `Уровень повышен до ${result.current_level}` : "Ачивка выдана");
      setReason("");
      setUserAwards(await api.userAchievementAwards(selectedUser.id));
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "Не удалось выдать ачивку");
    } finally {
      setBusy(false);
    }
  };
  const chosenAchievement = achievements.find((item) => item.id === Number(achievementId));
  const chosenAward = userAwards.find((item) => item.achievement_id === Number(achievementId));
  const nextLevel = chosenAward ? chosenAward.current_level + 1 : 1;
  const atMaximum = Boolean(chosenAchievement && chosenAward && (
    !chosenAchievement.has_levels || nextLevel > chosenAchievement.levels.length
  ));
  return (
    <>
      <SectionHeading title="Ачивки" caption="Каталог, выдача и история" />
      <div className="chips admin-filter-chips" role="tablist" aria-label="Раздел ачивок">
        <button className={tab === "award" ? "chip chip--active" : "chip"} aria-selected={tab === "award"} onClick={() => setTab("award")} role="tab" type="button">Выдача</button>
        <button className={tab === "catalog" ? "chip chip--active" : "chip"} aria-selected={tab === "catalog"} onClick={() => setTab("catalog")} role="tab" type="button">Каталог <span>{achievements.length}</span></button>
      </div>
      {message && <p className="form-message" role="status">{message}</p>}
      {tab === "award" && (
        <>
          <section className="people-picker achievement-user-picker">
            <div className="people-picker__heading"><div><span className="step-number">1</span><strong>Выберите участника</strong></div><small>По имени, @username, группе или Telegram ID.</small></div>
            <TelegramUserPicker
              selected={selectedUser}
              onChange={setSelectedUser}
              searchUsers={api.achievementUsers}
              label="Найти участника"
              selectLabel="Выбрать"
              clearLabel="Сменить"
              helperText="Выберите участника, чтобы выдать ачивку или повысить её уровень."
            />
          </section>
          {selectedUser && (
            <section className="admin-form achievement-award-panel">
              <div className="people-picker__heading"><div><span className="step-number">2</span><strong>Выдайте ачивку</strong></div><small>Для уровневой ачивки повторная выдача повышает уровень.</small></div>
              <label>
                Ачивка
                <select value={achievementId} onChange={(event) => setAchievementId(event.target.value)}>
                  <option value="">Выберите опубликованную ачивку</option>
                  {achievements.filter((item) => item.status === "published").map((item) => (
                    <option key={item.id} value={item.id}>{item.title}</option>
                  ))}
                </select>
              </label>
              <label>
                {chosenAchievement?.has_levels && chosenAward ? "За что повышается уровень" : "За что выдаётся ачивка"}
                <textarea minLength={2} maxLength={1000} value={reason} onChange={(event) => setReason(event.target.value)} placeholder="Например: провёл мастер-класс для участников клуба" />
                <small>Участник увидит эту подпись в своём профиле.</small>
              </label>
              <button className="primary" disabled={busy || !achievementId || reason.trim().length < 2 || atMaximum} type="button" onClick={() => void progress()}>
                <Icon name={chosenAward ? "sparkles" : "trophy"} />
                {chosenAchievement && !chosenAchievement.has_levels
                  ? chosenAward ? "Ачивка уже выдана" : "Выдать ачивку"
                  : atMaximum ? "Максимальный уровень" : chosenAward ? `Повысить до уровня ${nextLevel}` : "Выдать первый уровень"}
              </button>
            </section>
          )}
          {selectedUser && userAwards.length > 0 && (
            <>
              <SectionHeading title="Ачивки участника" caption={`${userAwards.length} активно`} />
              <div className="achievement-award-list">
                {userAwards.map((award) => (
                  <article className="achievement-award-card" key={award.id}>
                    <span className="achievement-admin-thumb">{award.current_image_url ? <img src={award.current_image_url} alt="" /> : <Icon name="trophy" />}</span>
                    <span><strong>{award.achievement_title}</strong>{award.has_levels && <small>Уровень {award.current_level} из {award.max_level}{award.current_level_label ? ` · ${award.current_level_label}` : ""}</small>}<p>{award.reason}</p></span>
                    <details><summary>История · {award.history.length}</summary><ol>{award.history.map((item) => <li key={item.id}><strong>{item.action === "promoted" ? `Повышение до уровня ${item.level}` : item.action === "granted" ? "Ачивка выдана" : "Ачивка отозвана"}</strong><span>{formatDateTime(item.created_at)}{item.actor_name ? ` · ${item.actor_name}` : ""}</span>{item.reason && <p>{item.reason}</p>}</li>)}</ol></details>
                  </article>
                ))}
              </div>
            </>
          )}
        </>
      )}
      {tab === "catalog" && (
        <>
          <details className="admin-disclosure">
            <summary><span className="admin-disclosure__icon"><Icon name="plus" /></span><span><strong>Новая ачивка</strong><small>Добавьте описание, изображение и уровни при необходимости</small></span><Icon name="chevron" /></summary>
            <form className="admin-form admin-form--inside" onSubmit={(event) => void create(event)}>
              <div className="form-grid">
                <label>Название<input required minLength={2} maxLength={256} value={title} onChange={(event) => { setTitle(event.target.value); if (!slugTouched) setSlug(slugify(event.target.value)); }} /></label>
                <label>Адрес ачивки<input required pattern="[a-z0-9][a-z0-9-]+" value={slug} onChange={(event) => { setSlug(event.target.value); setSlugTouched(true); }} /></label>
              </div>
              <label>Описание<textarea maxLength={2000} value={description} onChange={(event) => setDescription(event.target.value)} /></label>
              <div className="form-grid">
                <label>Видимость в профиле<select value={visibility} onChange={(event) => setVisibility(event.target.value as AchievementDefinition["visibility"])}><option value="public">Показывать участникам</option><option value="private">Только в админке</option></select></label>
                <label>Публикация<select value={status} onChange={(event) => setStatus(event.target.value as AchievementDefinition["status"])}><option value="draft">Черновик</option><option value="published">Опубликована</option><option value="archived">Архив</option></select></label>
              </div>
              <label className="checkbox-label option-card">
                <input
                  type="checkbox"
                  checked={hasLevels}
                  onChange={(event) => {
                    const enabled = event.target.checked;
                    if (!enabled && !imageUrl && levels[0]?.image_url) setImageUrl(levels[0].image_url);
                    if (enabled && !levels.length) setLevels([{ level: 1, label: "Первый уровень", image_url: imageUrl || null }]);
                    setHasLevels(enabled);
                  }}
                />
                <span><strong>Уровни</strong><small>{hasLevels ? "Повторная выдача повышает уровень ачивки" : "Ачивка выдаётся один раз без повышения"}</small></span>
              </label>
              {hasLevels ? (
                <AchievementLevelsEditor levels={levels} onChange={setLevels} />
              ) : (
                <ImageUploadField label="Изображение ачивки" value={imageUrl} onChange={setImageUrl} />
              )}
              <button className="primary" disabled={busy || !title.trim() || !slug || (hasLevels && !levels.length)} type="submit"><Icon name="plus" />{busy ? "Создаём…" : "Создать ачивку"}</button>
            </form>
          </details>
          <SectionHeading title="Каталог ачивок" caption={`${achievements.length} создано`} />
          {achievements.map((achievement) => <AchievementAdminRow achievement={achievement} key={achievement.id} onUpdated={(updated) => setAchievements((items) => items.map((item) => item.id === updated.id ? updated : item))} />)}
          {!achievements.length && <EmptyState icon="trophy" title="Ачивок пока нет" text="Создайте первую ачивку и добавьте ей уровни." />}
        </>
      )}
    </>
  );
}

function CourseCreator({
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

function CourseWorkspace({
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

type BackfillCandidate = {
  entity_type: "event" | "series" | "article";
  id: number;
  title: string;
  attribution: EventSummary["attribution"];
};

function AttributionManager() {
  const [catalog, setCatalog] = useState<AttributionCatalog>();
  const [candidates, setCandidates] = useState<BackfillCandidate[]>([]);
  const [selected, setSelected] = useState<string[]>([]);
  const [origin, setOrigin] = useState("own");
  const [activityTypeId, setActivityTypeId] = useState("");
  const [semesterId, setSemesterId] = useState("");
  const [leadClubId, setLeadClubId] = useState("");
  const [participatingClubIds, setParticipatingClubIds] = useState<number[]>(
    [],
  );
  const [partnerIds, setPartnerIds] = useState<number[]>([]);
  const [unitTitle, setUnitTitle] = useState("");
  const [unitSlug, setUnitSlug] = useState("");
  const [unitType, setUnitType] = useState("club");
  const [partnerTitle, setPartnerTitle] = useState("");
  const [partnerSlug, setPartnerSlug] = useState("");
  const [message, setMessage] = useState<string>();

  const load = () => {
    void Promise.all([
      api.attributionCatalog(),
      api.adminEvents(),
      api.series(true),
      api.adminArticles(),
    ])
      .then(([nextCatalog, events, seriesItems, articles]) => {
        setCatalog(nextCatalog);
        setSemesterId(
          (current) =>
            current ||
            String(
              nextCatalog.semesters.find((item) => item.status === "active")
                ?.id || "",
            ),
        );
        setLeadClubId(
          (current) =>
            current ||
            (nextCatalog.units.length === 1
              ? String(nextCatalog.units[0].id)
              : ""),
        );
        const items: BackfillCandidate[] = [
          ...events.map((item) => ({
            entity_type: "event" as const,
            id: item.id,
            title: item.title,
            attribution: item.attribution,
          })),
          ...seriesItems.map((item) => ({
            entity_type: "series" as const,
            id: item.id,
            title: item.title,
            attribution: item.attribution,
          })),
          ...articles
            .filter((item) => !["about", "help"].includes(item.article_type))
            .map((item) => ({
              entity_type: "article" as const,
              id: item.id,
              title: item.title,
              attribution: item.attribution,
            })),
        ];
        setCandidates(
          items.filter(
            (item) =>
              item.attribution.activity_origin === "unknown" ||
              !item.attribution.activity_type_id ||
              !item.attribution.lead_club_id,
          ),
        );
      })
      .catch((reason) =>
        setMessage(
          reason instanceof Error
            ? reason.message
            : "Не удалось загрузить старые материалы",
        ),
      );
  };
  useEffect(load, []);

  const backfill = async (event: React.FormEvent) => {
    event.preventDefault();
    const chosen = candidates.filter((item) =>
      selected.includes(`${item.entity_type}-${item.id}`),
    );
    if (!chosen.length) {
      setMessage("Выберите хотя бы один объект.");
      return;
    }
    try {
      const result = await api.backfillAttribution(
        chosen.map((item) => ({
          entity_type: item.entity_type,
          entity_id: item.id,
          activity_origin: origin,
          activity_type_id: Number(activityTypeId),
          semester_id: semesterId ? Number(semesterId) : null,
          lead_club_id: Number(leadClubId),
          participating_club_ids: participatingClubIds,
          partner_ids: partnerIds,
        })),
      );
      setSelected([]);
      setMessage(
        `Атрибуция сохранена для ${countRu(result.updated, "объекта", "объектов", "объектов")} без изменения адресов.`,
      );
      load();
    } catch (reason) {
      setMessage(
        reason instanceof Error
          ? reason.message
          : "Не удалось заполнить данные",
      );
    }
  };

  const createUnit = async (event: React.FormEvent) => {
    event.preventDefault();
    try {
      await api.createOrganizationUnit({
        community_id: 1,
        slug: unitSlug,
        title: unitTitle,
        unit_type: unitType,
      });
      setUnitTitle("");
      setUnitSlug("");
      setMessage("Каноническая единица создана.");
      load();
    } catch (reason) {
      setMessage(
        reason instanceof Error ? reason.message : "Не удалось создать единицу",
      );
    }
  };

  const createPartner = async (event: React.FormEvent) => {
    event.preventDefault();
    try {
      await api.createPartner({
        community_id: 1,
        slug: partnerSlug,
        title: partnerTitle,
      });
      setPartnerTitle("");
      setPartnerSlug("");
      setMessage("Партнёр добавлен.");
      load();
    } catch (reason) {
      setMessage(
        reason instanceof Error
          ? reason.message
          : "Не удалось добавить партнёра",
      );
    }
  };

  return (
    <>
      <SectionHeading
        title="Атрибуция"
        caption="Клубы, программы, партнёры и старые материалы"
      />
      {message && (
        <p className="form-message" role="status">
          {message}
        </p>
      )}
      <div className="admin-form-grid">
        <form
          className="admin-form"
          onSubmit={(event) => void createUnit(event)}
        >
          <h3>Новый клуб или программа</h3>
          <label>
            Системный адрес
            <input
              required
              pattern="[a-z0-9][a-z0-9_-]+"
              value={unitSlug}
              onChange={(event) => setUnitSlug(event.target.value)}
            />
          </label>
          <label>
            Название
            <input
              required
              value={unitTitle}
              onChange={(event) => {
                setUnitTitle(event.target.value);
                if (!unitSlug)
                  setUnitSlug(slugify(event.target.value).replaceAll("-", "_"));
              }}
            />
          </label>
          <label>
            Тип
            <select
              value={unitType}
              onChange={(event) => setUnitType(event.target.value)}
            >
              <option value="club">Клуб</option>
              <option value="program">Программа</option>
              <option value="platform_unit">Подразделение платформы</option>
            </select>
          </label>
          <button className="secondary" type="submit">
            Добавить
          </button>
        </form>
        <form
          className="admin-form"
          onSubmit={(event) => void createPartner(event)}
        >
          <h3>Новый партнёр</h3>
          <label>
            Название
            <input
              required
              value={partnerTitle}
              onChange={(event) => {
                setPartnerTitle(event.target.value);
                if (!partnerSlug)
                  setPartnerSlug(
                    slugify(event.target.value).replaceAll("-", "_"),
                  );
              }}
            />
          </label>
          <label>
            Системный адрес
            <input
              required
              pattern="[a-z0-9][a-z0-9_-]+"
              value={partnerSlug}
              onChange={(event) => setPartnerSlug(event.target.value)}
            />
          </label>
          <button className="secondary" type="submit">
            Добавить
          </button>
        </form>
      </div>
      <form className="admin-form" onSubmit={(event) => void backfill(event)}>
        <h3>Заполнение старых данных</h3>
        <p className="inline-hint">
          Выберите объекты одной категории и примените проверенную атрибуцию.
          Публичные адреса не меняются.
        </p>
        <div className="admin-list">
          {candidates.map((item) => {
            const key = `${item.entity_type}-${item.id}`;
            return (
              <label className="checkbox-label option-card" key={key}>
                <input
                  type="checkbox"
                  checked={selected.includes(key)}
                  onChange={(event) =>
                    setSelected((values) =>
                      event.target.checked
                        ? [...values, key]
                        : values.filter((id) => id !== key),
                    )
                  }
                />
                <span>
                  <strong>{item.title}</strong>
                  <small>
                    {item.entity_type} · ID {item.id}
                  </small>
                </span>
              </label>
            );
          })}
        </div>
        {!candidates.length && (
          <EmptyState
            icon="check"
            title="Старые данные заполнены"
            text="Все опубликованные объекты имеют минимальную атрибуцию."
          />
        )}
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
        <button className="primary" disabled={!selected.length} type="submit">
          Применить к {selected.length} объектам
        </button>
      </form>
    </>
  );
}

function BroadcastManager() {
  const [items, setItems] = useState<BroadcastSummary[]>([]);
  const [testGroups, setTestGroups] = useState<BroadcastTestGroup[]>([]);
  const [testGroupId, setTestGroupId] = useState("");
  const [testGroupTitle, setTestGroupTitle] = useState("");
  const [testGroupUsers, setTestGroupUsers] = useState("");
  const [audience, setAudience] = useState("");
  const [club, setClub] = useState("");
  const [targetEventId, setTargetEventId] = useState("");
  const [targetOccurrenceId, setTargetOccurrenceId] = useState("");
  const [username, setUsername] = useState("");
  const [targets, setTargets] = useState<Awaited<ReturnType<typeof api.broadcastTargets>>>();
  const [targetsError, setTargetsError] = useState(false);
  const [message, setMessage] = useState("");
  const [scheduledAt, setScheduledAt] = useState(localValue(1));
  const [sendImmediately, setSendImmediately] = useState(false);
  const [silent, setSilent] = useState(false);
  const [alumniRelevant, setAlumniRelevant] = useState(false);
  const studentSegment = audience === "student_segment";
  const personal = audience === "personal_username";
  const targeted = studentSegment || personal;
  const normalizedUsername = username.trim().replace(/^@/, "").toLowerCase();
  const targetEvent = targets?.events.find((event) => String(event.id) === targetEventId);
  const clubFilters: Record<string, string | number> = club.startsWith("bot:")
    ? { legacy_club: club.slice(4) }
    : club ? { club_id: Number(club) } : {};
  const recipientFilters: Record<string, string | number | boolean> = personal
    ? { username: normalizedUsername }
    : studentSegment
      ? { ...clubFilters, ...(targetEventId ? {
          event_id: Number(targetEventId), occurrence_id: Number(targetOccurrenceId),
        } : {}) }
      : { alumni_relevant: audience === "admins" ? false : alumniRelevant };
  const effectiveImmediate = personal || sendImmediately;
  const [status, setStatus] = useState<string>();
  const [confirmImmediate, setConfirmImmediate] = useState(false);
  const [preview, setPreview] = useState<BroadcastPreview>();
  const [busy, setBusy] = useState(false);
  const load = () =>
    void Promise.all([api.broadcasts(), api.broadcastTestGroups()]).then(
      ([broadcasts, groups]) => {
        setItems(broadcasts);
        setTestGroups(groups);
      },
    );
  useEffect(load, []);
  useEffect(() => {
    if (!studentSegment || targets) return;
    let active = true;
    setTargetsError(false);
    void api.broadcastTargets().then(
      (data) => { if (active) setTargets(data); },
      () => { if (active) setTargetsError(true); },
    );
    return () => { active = false; };
  }, [studentSegment, targets]);
  const resetPreview = () => {
    setPreview(undefined);
    setConfirmImmediate(false);
    setStatus(undefined);
  };
  const send = async (event: React.FormEvent) => {
    event.preventDefault();
    setStatus(undefined);
    if (studentSegment && ((!club && !targetEventId) || (targetEventId && !targetOccurrenceId))) {
      setStatus("Выберите клуб или мероприятие с датой.");
      return;
    }
    if (personal && !/^[a-z][a-z0-9_]{3,31}$/.test(normalizedUsername)) {
      setStatus("Укажите корректный Telegram @username.");
      return;
    }
    if (targeted && !message.trim()) {
      setStatus("Напишите сообщение.");
      return;
    }
    const scheduledDate = effectiveImmediate ? undefined : new Date(scheduledAt);
    const scheduledTimestamp = scheduledDate?.getTime();
    if (
      !effectiveImmediate &&
      (!scheduledAt ||
        scheduledTimestamp === undefined ||
        Number.isNaN(scheduledTimestamp) ||
        scheduledTimestamp <= Date.now() + 60_000)
    ) {
      setStatus("Выберите время минимум на минуту позже текущего.");
      return;
    }
    if (
      !preview ||
      preview.audience !== audience ||
      Object.keys(preview.filters).length !== Object.keys(recipientFilters).length ||
      Object.entries(recipientFilters).some(([key, value]) => preview.filters[key] !== value) ||
      new Date(preview.expires_at).getTime() <= Date.now()
    ) {
      setBusy(true);
      try {
        const calculated = await api.broadcastPreflight(audience, recipientFilters);
        setPreview(calculated);
        setConfirmImmediate(false);
        setStatus(
          personal && !calculated.recipient_count
            ? "Адресат не найден среди доступных пользователей бота."
            : `Получателей: ${calculated.recipient_count}. Проверьте аудиторию и текст.`,
        );
      } catch (reason) {
        setStatus(
          reason instanceof Error
            ? reason.message
            : "Не удалось рассчитать аудиторию",
        );
      } finally {
        setBusy(false);
      }
      return;
    }
    if (targeted && preview.recipient_count === 0) return;
    if (effectiveImmediate && !confirmImmediate) {
      setConfirmImmediate(true);
      return;
    }
    try {
      setBusy(true);
      await api.createBroadcast({
        audience,
        message,
        scheduled_at: scheduledDate?.toISOString() || null,
        send_immediately: effectiveImmediate,
        disable_notification: silent,
        preview_id: preview.id,
      });
      setMessage("");
      setAudience("");
      setClub("");
      setTargetEventId("");
      setTargetOccurrenceId("");
      setUsername("");
      setScheduledAt(localValue(1));
      setSendImmediately(false);
      setAlumniRelevant(false);
      setConfirmImmediate(false);
      setPreview(undefined);
      setStatus(
        effectiveImmediate
          ? "Рассылка поставлена на отправку"
          : "Рассылка запланирована",
      );
      load();
    } catch (reason) {
      setPreview(undefined);
      setConfirmImmediate(false);
      setStatus(reason instanceof Error ? reason.message : "Ошибка");
    } finally {
      setBusy(false);
    }
  };
  const testSelf = async () => {
    if (!message.trim()) {
      setStatus("Сначала напишите сообщение.");
      return;
    }
    setBusy(true);
    try {
      await api.testBroadcastToSelf(
        message,
        silent,
        testGroupId ? Number(testGroupId) : undefined,
      );
      setStatus(
        testGroupId
          ? "Тест поставлен в очередь выбранной тестовой группе. Массовая аудитория не затронута."
          : "Тест поставлен в очередь только вам. Массовая аудитория не затронута.",
      );
      load();
    } catch (reason) {
      setStatus(
        reason instanceof Error ? reason.message : "Не удалось отправить тест",
      );
    } finally {
      setBusy(false);
    }
  };
  const cancel = async (id: string) => {
    try {
      await api.cancelBroadcast(id);
      setStatus("Рассылка отменена и не будет отправлена");
      load();
    } catch (reason) {
      setStatus(
        reason instanceof Error
          ? reason.message
          : "Не удалось отменить рассылку",
      );
      load();
    }
  };
  const createTestGroup = async (event: React.FormEvent) => {
    event.preventDefault();
    const userIds = [
      ...new Set(
        testGroupUsers
          .split(/[\s,;]+/)
          .map(Number)
          .filter((id) => Number.isSafeInteger(id) && id > 0),
      ),
    ];
    if (!userIds.length) {
      setStatus("Укажите хотя бы один корректный Telegram ID.");
      return;
    }
    try {
      const created = await api.createBroadcastTestGroup(
        testGroupTitle,
        userIds,
      );
      setTestGroupId(String(created.id));
      setTestGroupTitle("");
      setTestGroupUsers("");
      setStatus("Тестовая группа создана.");
      load();
    } catch (reason) {
      setStatus(
        reason instanceof Error
          ? reason.message
          : "Не удалось создать тестовую группу",
      );
    }
  };
  const audienceLabels: Record<string, string> = {
    all: "Все пользователи",
    admins: "Администраторы",
    coworking: "Коворкинг",
    itam_digest: "Подписчики дайджеста",
    explicit: "Выбранные получатели",
    student_segment: "Студенты по клубу или мероприятию",
    personal_username: `@${normalizedUsername}`,
  };
  return (
    <>
      <SectionHeading
        title="Рассылки"
        caption="Сначала сервер считает аудиторию; тест уходит только вам или выбранной тестовой группе"
      />
      <details className="admin-disclosure">
        <summary>
          <span className="admin-disclosure__icon">
            <Icon name="users" />
          </span>
          <span>
            <strong>Тестовые группы</strong>
            <small>
              {testGroups.length} групп · не входят в статистику массовых
              рассылок
            </small>
          </span>
          <Icon className="admin-disclosure__chevron" name="chevron" />
        </summary>
        <form
          className="admin-form admin-form--inside"
          onSubmit={(event) => void createTestGroup(event)}
        >
          <label>
            Название
            <input
              required
              value={testGroupTitle}
              onChange={(event) => setTestGroupTitle(event.target.value)}
              placeholder="Команда организаторов"
            />
          </label>
          <label>
            Telegram ID участников
            <textarea
              required
              value={testGroupUsers}
              onChange={(event) => setTestGroupUsers(event.target.value)}
              placeholder="123456789, 987654321"
            />
            <small>Разделяйте ID запятой, пробелом или новой строкой.</small>
          </label>
          <button className="secondary" type="submit">
            <Icon name="plus" />
            Создать группу
          </button>
        </form>
      </details>
      <form
        className="admin-form broadcast-form"
        onSubmit={(event) => void send(event)}
      >
        <label>
          Аудитория
          <select
            required
            value={audience}
            onChange={(event) => {
              const nextAudience = event.target.value;
              setAudience(nextAudience);
              if (nextAudience === "admins") setAlumniRelevant(false);
              setConfirmImmediate(false);
              setPreview(undefined);
              setStatus(undefined);
            }}
          >
            <option disabled value="">
              Выберите аудиторию
            </option>
            <option value="student_segment">Студенты по клубу или мероприятию</option>
            <option value="personal_username">Личное сообщение по @username</option>
            <option value="itam_digest">Подписчики дайджеста</option>
            <option value="coworking">Коворкинг</option>
            <option value="admins">Администраторы</option>
            <option value="all">Все пользователи — массовая рассылка</option>
          </select>
        </label>
        {studentSegment && (
          <>
            <label>
              Клуб
              <select disabled={busy || !targets} value={club} onChange={(event) => {
                setClub(event.target.value);
                resetPreview();
              }}>
                <option value="">Без фильтра по клубу</option>
                <optgroup label="Подписки Mini App">
                  {targets?.clubs.map((item) => (
                    <option key={item.id} value={item.id}>{item.title}</option>
                  ))}
                </optgroup>
                <optgroup label="Подписки в меню Telegram-бота">
                  {targets?.clubs.filter((item) => item.legacy_key).map((item) => (
                    <option key={item.id} value={`bot:${item.legacy_key}`}>{item.title} · бот</option>
                  ))}
                </optgroup>
              </select>
            </label>
            <label>
              Мероприятие
              <select disabled={busy || !targets} value={targetEventId} onChange={(event) => {
                setTargetEventId(event.target.value);
                const selected = targets?.events.find((item) => String(item.id) === event.target.value);
                setTargetOccurrenceId(selected?.occurrences.length === 1 ? String(selected.occurrences[0].id) : "");
                resetPreview();
              }}>
                <option value="">Без фильтра по мероприятию</option>
                {targets?.events.map((event) => (
                  <option key={event.id} value={event.id}>{event.title}</option>
                ))}
              </select>
            </label>
            {targetEvent && (
              <label>
                Дата мероприятия
                <select required disabled={busy} value={targetOccurrenceId} onChange={(event) => {
                  setTargetOccurrenceId(event.target.value);
                  resetPreview();
                }}>
                  <option value="">Выберите дату</option>
                  {targetEvent.occurrences.map((occurrence) => (
                    <option key={occurrence.id} value={occurrence.id}>
                      {formatDateTime(occurrence.starts_at)}
                    </option>
                  ))}
                </select>
              </label>
            )}
            <p className="inline-hint">
              Учитываются студенты с указанной учебной группой. Если выбраны клуб и мероприятие,
              сообщение получат только студенты, которые подходят под оба условия.
            </p>
            {targetsError && <p role="alert">Не удалось загрузить клубы и мероприятия. Перевыберите аудиторию.</p>}
          </>
        )}
        {personal && (
          <label>
            Telegram @username получателя
            <input required disabled={busy} value={username} maxLength={33} placeholder="@username"
              autoCapitalize="none" autoComplete="off" onChange={(event) => {
                setUsername(event.target.value);
                resetPreview();
              }} />
            <small>Получатель должен начать диалог с ITAM-ботом.</small>
          </label>
        )}
        {audience === "all" && (
          <div className="audience-warning" role="alert">
            <Icon name="users" />
            <span>
              <strong>Массовая рассылка</strong>
              <small>
                По умолчанию сообщение получат все пользователи бота, кроме
                выпускников. Перед отправкой перепроверьте текст и аудиторию.
              </small>
            </span>
          </div>
        )}
        {audience && audience !== "admins" && !targeted && (
          <label className="checkbox-label option-card">
            <input
              type="checkbox"
              checked={alumniRelevant}
              onChange={(event) => {
                setAlumniRelevant(event.target.checked);
                setConfirmImmediate(false);
                setPreview(undefined);
                setStatus(undefined);
              }}
            />
            <span>
              <strong>Сообщение подходит выпускникам</strong>
              <small>
                Включите, только если информация актуальна и для выпускников.
                Они войдут в рассчитанную аудиторию.
              </small>
            </span>
          </label>
        )}
        <label>
          Сообщение
          <textarea
            className="large-textarea"
            required
            maxLength={4000}
            value={message}
            onChange={(event) => {
              setMessage(event.target.value);
              setConfirmImmediate(false);
            }}
            placeholder="Напишите сообщение так, как его увидит получатель…"
          />
          <small className="character-count">{message.length} / 4000</small>
        </label>
        <div className="broadcast-preview">
          <span className="broadcast-preview__avatar">
            <BrandLogo decorative />
          </span>
          <div>
            <strong>ITAM.Bot</strong>
            <p>{message || "Здесь появится предпросмотр сообщения"}</p>
          </div>
        </div>
        {!personal && <label className="checkbox-label option-card">
          <input
            type="checkbox"
            checked={sendImmediately}
            onChange={(event) => {
              setSendImmediately(event.target.checked);
              setConfirmImmediate(false);
            }}
          />
          <span>
            <strong>Отправить прямо сейчас</strong>
            <small>Используйте только для срочных сообщений</small>
          </span>
        </label>}
        {!effectiveImmediate && (
          <label>
            Время отправки
            <input
              required
              type="datetime-local"
              value={scheduledAt}
              onChange={(event) => setScheduledAt(event.target.value)}
            />
            <small>Минимум на минуту позже текущего времени.</small>
          </label>
        )}
        <label className="checkbox-label option-card">
          <input
            type="checkbox"
            checked={silent}
            onChange={(event) => setSilent(event.target.checked)}
          />
          <span>
            <strong>Без звукового уведомления</strong>
            <small>Сообщение придёт тихо</small>
          </span>
        </label>
        {preview && (
          <div className="confirm-panel">
            <span className="confirm-panel__icon">
              <Icon name="users" />
            </span>
            <div>
              <strong>
                {preview.recipient_count} получателей · «
                {audienceLabels[preview.audience]}»
              </strong>
              <p>
                {!targeted && (preview.filters.alumni_relevant
                  ? "Выпускники включены в аудиторию."
                  : `Выпускники не получат сообщение: исключено ${preview.excluded_count}.`)}{" "}
                Расчёт: {formatDateTime(preview.calculated_at)}. Истекает:{" "}
                {formatDateTime(preview.expires_at)}.
              </p>
            </div>
          </div>
        )}
        {!targeted && <div className="confirm-panel__actions">
          <label>
            Тестовая аудитория
            <select
              value={testGroupId}
              onChange={(event) => setTestGroupId(event.target.value)}
            >
              <option value="">Только я</option>
              {testGroups.map((group) => (
                <option value={group.id} key={group.id}>
                  {group.title} · {group.member_user_ids.length}
                </option>
              ))}
            </select>
          </label>
          <button
            className="secondary"
            disabled={busy || !message.trim()}
            type="button"
            onClick={() => void testSelf()}
          >
            <Icon name="user" />
            Отправить безопасный тест
          </button>
        </div>}
        {confirmImmediate && preview && (
          <div className="confirm-panel confirm-panel--danger">
            <span className="confirm-panel__icon">
              <Icon name="send" />
            </span>
            <div>
              <strong>
                {personal ? `Отправить лично @${normalizedUsername}?` :
                  `Отправить сейчас ${preview.recipient_count} получателям?`}
              </strong>
              <p>
                Аудитория: «{audienceLabels[audience]}». Это действие нельзя
                отменить после начала доставки.
              </p>
              <div className="confirm-panel__actions">
                <button
                  className="danger-button"
                  disabled={busy || preview.recipient_count === 0}
                  type="submit"
                >
                  Подтвердить отправку
                </button>
                <button
                  className="ghost-button"
                  type="button"
                  onClick={() => setConfirmImmediate(false)}
                >
                  Вернуться
                </button>
              </div>
            </div>
          </div>
        )}{" "}
        {!confirmImmediate && (
          <button className="primary" disabled={busy || (targeted && preview?.recipient_count === 0)} type="submit">
            <Icon
              name={preview ? (effectiveImmediate ? "send" : "clock") : "users"}
            />
            {busy
              ? "Проверяем…"
              : !preview
                ? "Рассчитать аудиторию"
                : effectiveImmediate
                  ? "Проверить и отправить"
                  : "Подтвердить расписание"}
          </button>
        )}
        {status && (
          <p className="form-message" role="status">
            {status}
          </p>
        )}
      </form>
      <SectionHeading
        title="Последние рассылки"
        caption={`${items.length} записей`}
      />
      <div className="admin-list">
        {items.map((item) => (
          <article className="admin-row broadcast-row" key={item.id}>
            <div>
              <div className="broadcast-row__meta">
                <StatusPill tone={statusTone(item.status)}>
                  {statusLabels[item.status] || item.status}
                </StatusPill>
                <span>{audienceLabels[item.audience] || item.audience}</span>
                {item.alumni_relevant && (
                  <StatusPill tone="neutral">Для выпускников</StatusPill>
                )}
              </div>
              <strong>{plainText(item.message).slice(0, 120)}</strong>
              <small>
                <Icon name="clock" size={14} />
                {item.status === "queued" &&
                new Date(item.scheduled_at).getTime() > Date.now()
                  ? `Отправится ${formatDateTime(item.scheduled_at)}`
                  : `Время запуска: ${formatDateTime(item.scheduled_at)}`}
              </small>
            </div>
            <div className="delivery-stat">
              <strong>
                {item.sent_count}/{item.recipient_count}
              </strong>
              <small>доставлено</small>
              {item.failed_count > 0 && (
                <details>
                  <summary>{item.failed_count} ошибок</summary>
                  {Object.entries(item.terminal_failures).map(
                    ([reason, count]) => (
                      <small key={reason}>
                        {count} · {reason}
                      </small>
                    ),
                  )}
                </details>
              )}
              {item.status === "queued" && (
                <button
                  className="button-danger-subtle"
                  type="button"
                  onClick={() => void cancel(item.id)}
                >
                  Отменить рассылку
                </button>
              )}
            </div>
          </article>
        ))}
      </div>
      {!items.length && (
        <EmptyState
          icon="send"
          title="Рассылок пока нет"
          text="Запланированные и отправленные сообщения появятся здесь."
        />
      )}
    </>
  );
}

type CoworkingAction = {
  action: "open" | "close" | "gain_control";
  duration_minutes?: number;
  reopen_time?: string;
  idempotencyKey: string;
};

function CoworkingManager() {
  const [state, setState] = useState<CoworkingAdminState>();
  const [pending, setPending] = useState<CoworkingAction>();
  const [customDuration, setCustomDuration] = useState("30");
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string>();

  const load = () => {
    setLoading(true);
    setMessage(undefined);
    void api
      .coworkingState()
      .then(setState)
      .catch((reason) =>
        setMessage(
          reason instanceof Error
            ? reason.message
            : "Не удалось загрузить статус",
        ),
      )
      .finally(() => setLoading(false));
  };
  useEffect(load, []);

  const prepare = (
    action: CoworkingAction["action"],
    timing?: number | string,
  ) => {
    setMessage(undefined);
    setPending({
      action,
      duration_minutes: typeof timing === "number" ? timing : undefined,
      reopen_time: typeof timing === "string" ? timing : undefined,
      idempotencyKey: crypto.randomUUID(),
    });
  };

  const confirm = async () => {
    if (!pending || busy) return;
    setBusy(true);
    setMessage(undefined);
    try {
      const next = await api.changeCoworkingStatus(
        {
          action: pending.action,
          duration_minutes: pending.duration_minutes,
          reopen_time: pending.reopen_time,
          confirmed: true,
        },
        pending.idempotencyKey,
      );
      setState(next);
      setPending(undefined);
      setMessage(
        next.replayed
          ? "Операция уже была выполнена — показан актуальный статус"
          : "Статус обновлён",
      );
    } catch (reason) {
      setMessage(
        reason instanceof Error ? reason.message : "Не удалось изменить статус",
      );
      void api
        .coworkingState()
        .then(setState)
        .catch(() => undefined);
    } finally {
      setBusy(false);
    }
  };

  if (loading && !state)
    return <LoadingState label="Загружаем статус коворкинга…" />;
  const isOpen = state?.status === "open";
  const responsible = state?.responsible_username
    ? `@${state.responsible_username}`
    : state?.responsible_name;
  const pendingDescription =
    pending?.action === "gain_control"
      ? "Подписчикам не придёт немедленное сообщение. Вы станете ответственным, а автозакрытие на 22:00 будет переназначено."
      : `Уведомление получат ${state?.subscriber_count ?? 0} подписчиков коворкинга.`;
  const pendingTitle =
    pending?.action === "open"
      ? "Открыть коворкинг?"
      : pending?.action === "gain_control"
        ? "Взять ответственность?"
        : pending?.duration_minutes === -1
          ? "Закрыть до следующего открытия?"
          : pending?.reopen_time
            ? `Закрыть до ${pending.reopen_time} сегодня, по Москве?`
            : `Закрыть на ${pending?.duration_minutes} минут?`;

  return (
    <>
      <SectionHeading
        title="Коворкинг"
        caption="Единый статус для мини-аппа, бота и уведомлений"
      />
      <div
        className={`coworking-status-card coworking-status-card--${state?.status || "unknown"}`}
      >
        <span className="coworking-status-card__icon">
          <Icon name={isOpen ? "home" : "lock"} size={26} />
        </span>
        <div>
          <StatusPill
            tone={
              isOpen
                ? "success"
                : state?.status === "close"
                  ? "danger"
                  : "neutral"
            }
          >
            {isOpen
              ? "Открыт"
              : state?.status === "close"
                ? "Закрыт"
                : "Статус не задан"}
          </StatusPill>
          <h3>
            {responsible
              ? `Ответственный: ${responsible}`
              : "Ответственный пока не назначен"}
          </h3>
          <p>
            {state?.reopens_at
              ? `Автоматически откроется ${formatDateTime(state.reopens_at)}`
              : state?.auto_closes_at
                ? `Автоматически закроется ${formatDateTime(state.auto_closes_at)}`
                : state?.changed_at
                  ? `Обновлено ${formatDateTime(state.changed_at)}`
                  : "Укажите первый статус коворкинга"}
          </p>
        </div>
        <div className="coworking-subscribers">
          <strong>{state?.subscriber_count ?? 0}</strong>
          <small>подписчиков</small>
        </div>
      </div>
      <div className="audience-warning coworking-warning" role="note">
        <Icon name="bell" />
        <span>
          <strong>Статус связан с рассылкой</strong>
          <small>
            Открытие и закрытие создают уведомление для всех подписчиков
            коворкинга. Сообщение отправится только после отдельного
            подтверждения ниже.
          </small>
        </span>
      </div>
      <div className="coworking-actions">
        {!isOpen && (
          <button
            className="primary"
            type="button"
            onClick={() => prepare("open")}
          >
            <Icon name="home" />
            Открыть коворкинг
          </button>
        )}
        {isOpen && (
          <>
            <div className="coworking-action-group">
              <strong>Закрыть коворкинг</strong>
              <div>
                <button
                  className="secondary"
                  type="button"
                  onClick={() => prepare("close", 30)}
                >
                  На 30 минут
                </button>
                <button
                  className="secondary"
                  type="button"
                  onClick={() => prepare("close", 60)}
                >
                  На 60 минут
                </button>
                <button
                  className="secondary"
                  type="button"
                  onClick={() => prepare("close", -1)}
                >
                  До следующего открытия
                </button>
              </div>
              <form
                className="coworking-custom-duration"
                onSubmit={(event) => {
                  event.preventDefault();
                  const value = customDuration.trim();
                  const duration = Number(value);
                  const clock = /^([0-9]|[01][0-9]|2[0-3]):([0-5][0-9])$/.exec(value);
                  if (clock) {
                    prepare("close", clock[1].padStart(2, "0") + ":" + clock[2]);
                  } else if (/^[0-9]+$/.test(value) && duration >= 1 && duration <= 1440) {
                    prepare("close", duration);
                  } else {
                    setMessage("Введите число минут или время в формате ЧЧ:ММ");
                  }
                }}
              >
                <label>
                  Минуты или время открытия
                  <input
                    type="text"
                    placeholder="Например, 45 или 21:00"
                    value={customDuration}
                    onChange={(event) => setCustomDuration(event.target.value)}
                  />
                </label>
                <button className="secondary" type="submit">
                  Выбрать
                </button>
              </form>
              <small>
                При временном закрытии укажите время открытия не позже 21:00 мск.
              </small>
            </div>
            {state?.can_gain_control && (
              <button
                className="secondary"
                type="button"
                onClick={() => prepare("gain_control")}
              >
                <Icon name="user" />
                Взять ответственность без рассылки
              </button>
            )}
          </>
        )}
      </div>
      {pending && (
        <div
          className="confirm-panel confirm-panel--danger coworking-confirm"
          role="alert"
        >
          <span className="confirm-panel__icon">
            <Icon name={pending.action === "gain_control" ? "user" : "bell"} />
          </span>
          <div>
            <strong>{pendingTitle}</strong>
            <p>{pendingDescription}</p>
            <div className="confirm-panel__actions">
              <button
                className="danger-button"
                type="button"
                disabled={busy}
                onClick={() => void confirm()}
              >
                {busy ? "Выполняем…" : "Да, изменить статус"}
              </button>
              <button
                className="ghost-button"
                type="button"
                disabled={busy}
                onClick={() => setPending(undefined)}
              >
                Отмена
              </button>
            </div>
          </div>
        </div>
      )}
      {message && (
        <p className="form-message" role="status">
          {message}
        </p>
      )}
    </>
  );
}

function PrivacyManager() {
  const [items, setItems] = useState<PrivacyRequest[]>([]);
  const [feedback, setFeedback] = useState<UserFeedback[]>([]);
  const [notes, setNotes] = useState<Record<number, string>>({});
  const [feedbackNotes, setFeedbackNotes] = useState<Record<number, string>>(
    {},
  );
  const [message, setMessage] = useState<string>();
  const load = () =>
    void Promise.all([api.adminPrivacyRequests(), api.adminFeedback()])
      .then(([privacyItems, feedbackItems]) => {
        setItems(privacyItems);
        setFeedback(feedbackItems);
      })
      .catch((reason) =>
        setMessage(
          reason instanceof Error
            ? reason.message
            : "Не удалось загрузить обращения",
        ),
      );
  useEffect(load, []);
  const review = async (
    item: PrivacyRequest,
    status: "in_progress" | "completed" | "rejected",
  ) => {
    try {
      const updated = await api.reviewPrivacyRequest(item.id, {
        status,
        resolution_note: notes[item.id] || item.resolution_note,
      });
      setItems((values) =>
        values.map((value) => (value.id === item.id ? updated : value)),
      );
      setMessage("Статус запроса сохранён в аудит");
    } catch (reason) {
      setMessage(
        reason instanceof Error ? reason.message : "Не удалось обновить запрос",
      );
    }
  };
  const reviewFeedback = async (
    item: UserFeedback,
    status: "in_progress" | "resolved" | "closed",
  ) => {
    try {
      const updated = await api.reviewFeedback(item.id, {
        status,
        resolution_note: feedbackNotes[item.id] || item.resolution_note,
      });
      setFeedback((values) =>
        values.map((value) => (value.id === item.id ? updated : value)),
      );
      setMessage(
        status === "in_progress"
          ? "Обращение взято в работу"
          : "Статус обращения сохранён",
      );
    } catch (reason) {
      setMessage(
        reason instanceof Error
          ? reason.message
          : "Не удалось обновить обращение",
      );
    }
  };
  const typeLabels: Record<string, string> = {
    access: "Доступ к данным",
    attendance_appeal: "Апелляция по посещению / баллам",
    correction: "Исправление данных",
    deletion: "Удаление данных",
  };
  const feedbackStatusLabels: Record<UserFeedback["status"], string> = {
    new: "Новое",
    in_progress: "В работе",
    resolved: "Решено",
    closed: "Закрыто",
  };
  return (
    <>
      <SectionHeading
        title="Фидбэк и ошибки"
        caption="Сообщения, отправленные из профиля"
      />
      {message && (
        <p className="form-message" role="status">
          {message}
        </p>
      )}
      <div className="admin-list">
        {feedback.map((item) => (
          <article
            className="admin-row admin-row--stacked feedback-admin-row"
            key={item.id}
          >
            <div>
              <StatusPill
                tone={
                  item.status === "resolved"
                    ? "success"
                    : item.status === "closed"
                      ? "neutral"
                      : "warning"
                }
              >
                {feedbackStatusLabels[item.status]}
              </StatusPill>
              <strong>
                {item.feedback_type === "bug_report"
                  ? "Ошибка"
                  : "Идея и впечатление"}{" "}
                · {item.user_name || item.user_id}
              </strong>
              <small>
                {formatDateTime(item.created_at)} · пользователь {item.user_id}
                {item.event_title ? ` · ${item.event_title}` : ""}
              </small>
              {item.username && (
                <a
                  className="feedback-admin-contact"
                  href={`https://t.me/${item.username}`}
                  target="_blank"
                  rel="noopener noreferrer"
                >
                  <Icon name="send" size={15} />@{item.username}
                </a>
              )}
              <FeedbackRatings item={item} />
              {item.message && <p className="feedback-admin-message">{item.message}</p>}
            </div>
            <label>
              Комментарий команды
              <textarea
                value={feedbackNotes[item.id] ?? item.resolution_note}
                onChange={(event) =>
                  setFeedbackNotes((values) => ({
                    ...values,
                    [item.id]: event.target.value,
                  }))
                }
                placeholder="Что проверили или исправили"
              />
            </label>
            <div className="row-actions">
              {item.status === "new" && (
                <button
                  type="button"
                  onClick={() => void reviewFeedback(item, "in_progress")}
                >
                  Взять в работу
                </button>
              )}
              {!["resolved", "closed"].includes(item.status) && (
                <>
                  <button
                    className="button-accent-subtle"
                    type="button"
                    onClick={() => void reviewFeedback(item, "resolved")}
                  >
                    <Icon name="check" size={16} />
                    Решено
                  </button>
                  <button
                    type="button"
                    onClick={() => void reviewFeedback(item, "closed")}
                  >
                    Закрыть
                  </button>
                </>
              )}
            </div>
          </article>
        ))}
      </div>
      {!feedback.length && (
        <EmptyState
          icon="send"
          title="Сообщений пока нет"
          text="Фидбэк и сообщения об ошибках появятся здесь."
        />
      )}
      <SectionHeading
        title="Запросы о данных"
        caption="Удаление не выполняется автоматически: сначала проверка и решение ответственного"
      />
      <div className="admin-list">
        {items.map((item) => (
          <article className="admin-row admin-row--stacked" key={item.id}>
            <div>
              <StatusPill
                tone={
                  item.status === "completed"
                    ? "success"
                    : item.status === "rejected"
                      ? "neutral"
                      : "warning"
                }
              >
                {statusLabels[item.status] || item.status}
              </StatusPill>
              <strong>
                {typeLabels[item.request_type]} ·{" "}
                {item.user_name || item.user_id}
              </strong>
              <small>
                {formatDateTime(item.created_at)} · пользователь {item.user_id}
              </small>
              {item.subject_id && (
                <span>Событие / объект: {item.subject_id}</span>
              )}
              {item.request_message && <p>{item.request_message}</p>}
            </div>
            <label>
              Комментарий решения
              <textarea
                value={notes[item.id] ?? item.resolution_note}
                onChange={(event) =>
                  setNotes((values) => ({
                    ...values,
                    [item.id]: event.target.value,
                  }))
                }
                placeholder="Что проверено и какое действие выполнено"
              />
            </label>
            <div className="row-actions">
              {item.status === "submitted" && (
                <button
                  type="button"
                  onClick={() => void review(item, "in_progress")}
                >
                  Взять в работу
                </button>
              )}
              {!["completed", "rejected"].includes(item.status) && (
                <>
                  <button
                    className="button-accent-subtle"
                    type="button"
                    onClick={() => void review(item, "completed")}
                  >
                    <Icon name="check" size={16} />
                    Завершить
                  </button>
                  <button
                    className="button-danger-subtle"
                    type="button"
                    onClick={() => void review(item, "rejected")}
                  >
                    Отклонить
                  </button>
                </>
              )}
            </div>
          </article>
        ))}
      </div>
      {!items.length && (
        <EmptyState
          icon="lock"
          title="Запросов пока нет"
          text="Запросы на доступ, исправление и удаление появятся здесь."
        />
      )}
    </>
  );
}

function RolesManager({
  events,
  campaigns,
  series,
  currentUserId,
}: {
  events: EventSummary[];
  campaigns: Campaign[];
  series: Series[];
  currentUserId?: number;
}) {
  const [query, setQuery] = useState("");
  const [admins, setAdmins] = useState<AdminUserSummary[]>([]);
  const [searchResults, setSearchResults] = useState<AdminUserSummary[]>([]);
  const [selectedUser, setSelectedUser] = useState<AdminUserSummary>();
  const [searching, setSearching] = useState(false);
  const [role, setRole] = useState("event_organizer");
  const [scopeType, setScopeType] = useState("event");
  const [scopeId, setScopeId] = useState("");
  const [message, setMessage] = useState<string>();
  const [grantFeedback, setGrantFeedback] = useState<{
    text: string;
    kind: "success" | "error";
  }>();
  const [granting, setGranting] = useState(false);
  const grantRequest = useRef(0);
  const [revokeTarget, setRevokeTarget] = useState<string>();
  const [review, setReview] = useState<RoleReviewStatus>();
  const [reviewNote, setReviewNote] = useState("");
  const [reviewOpen, setReviewOpen] = useState(false);
  const [catalog, setCatalog] = useState<AttributionCatalog>();

  useEffect(() => {
    grantRequest.current += 1;
    setGrantFeedback(undefined);
    setGranting(false);
  }, [selectedUser?.id, role, scopeType, scopeId]);

  const loadAdmins = async () => {
    try {
      const items = await api.roleUsers("");
      setAdmins(items);
      setSelectedUser((current) =>
        current
          ? items.find((item) => item.id === current.id) || current
          : current,
      );
    } catch (reason) {
      setMessage(
        reason instanceof Error
          ? reason.message
          : "Не удалось загрузить команду",
      );
    }
  };

  useEffect(() => {
    void Promise.all([
      loadAdmins(),
      api
        .roleReviewStatus()
        .then(setReview)
        .catch(() => undefined),
      api
        .attributionCatalog()
        .then(setCatalog)
        .catch(() => undefined),
    ]);
  }, []);

  useEffect(() => {
    const normalized = query.trim();
    if (!normalized) {
      setSearchResults([]);
      setSearching(false);
      return;
    }
    let cancelled = false;
    setSearching(true);
    const timer = window.setTimeout(() => {
      void api
        .roleUsers(normalized)
        .then((items) => {
          if (!cancelled) setSearchResults(items);
        })
        .catch((reason) => {
          if (!cancelled)
            setMessage(reason instanceof Error ? reason.message : "Ошибка");
        })
        .finally(() => {
          if (!cancelled) setSearching(false);
        });
    }, 180);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [query]);

  const scopeOptions = useMemo(() => {
    if (scopeType === "event")
      return events.map((item) => ({ id: item.id, title: item.title }));
    if (scopeType === "series")
      return series.map((item) => ({ id: item.id, title: item.title }));
    if (scopeType === "campaign")
      return campaigns.map((item) => ({ id: item.id, title: item.title }));
    if (scopeType === "club")
      return (catalog?.units || []).map((item) => ({
        id: item.id,
        title: item.title,
      }));
    if (scopeType === "community") return [{ id: 1, title: "Сообщество ITAM" }];
    return [];
  }, [campaigns, catalog, events, scopeType, series]);

  useEffect(() => {
    if (scopeType === "platform") {
      setScopeId("");
      return;
    }
    if (!scopeOptions.some((item) => String(item.id) === scopeId)) {
      setScopeId(scopeOptions[0] ? String(scopeOptions[0].id) : "");
    }
  }, [scopeOptions, scopeType, scopeId]);

  const chooseRole = (nextRole: string) => {
    setRole(nextRole);
    if (
      nextRole === "external_consultant" ||
      nextRole === "coworking_manager" ||
      nextRole === "mentorship_manager" ||
      nextRole === "media_editor"
    ) {
      setScopeType("community");
      setScopeId("1");
    } else if (nextRole === "course_teacher") {
      setScopeType("series");
    } else if (nextRole === "course_admin") {
      setScopeType("community");
      setScopeId("1");
    } else if (nextRole === "owner" || nextRole === "platform_admin") {
      setScopeType("platform");
      setScopeId("");
    }
  };
  const grant = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!selectedUser || granting) return;
    const requestId = ++grantRequest.current;
    setGranting(true);
    setGrantFeedback(undefined);
    try {
      await api.grantRole({
        user_id: selectedUser.id,
        role,
        scope_type: scopeType,
        scope_id: scopeType === "platform" ? null : Number(scopeId),
      });
      if (requestId === grantRequest.current) {
        setGrantFeedback({
          text: `Роль выдана: ${selectedUser.display_name}`,
          kind: "success",
        });
      }
      await loadAdmins();
      if (query.trim()) setSearchResults(await api.roleUsers(query.trim()));
    } catch (reason) {
      if (requestId === grantRequest.current) {
        setGrantFeedback({
          text: reason instanceof Error ? reason.message : "Не удалось выдать роль. Попробуйте ещё раз.",
          kind: "error",
        });
      }
    } finally {
      if (requestId === grantRequest.current) setGranting(false);
    }
  };
  const revoke = async (assignmentId: number) => {
    try {
      await api.revokeRole(assignmentId);
      setRevokeTarget(undefined);
      setMessage("Роль отозвана и записана в аудит");
      await loadAdmins();
    } catch (reason) {
      setMessage(reason instanceof Error ? reason.message : "Ошибка");
    }
  };
  const revokeLegacyRight = async (userId: number, right: string) => {
    try {
      await api.revokeLegacyRight(userId, right);
      setRevokeTarget(undefined);
      setMessage("Старое право отозвано и записано в аудит");
      await loadAdmins();
    } catch (reason) {
      setMessage(reason instanceof Error ? reason.message : "Ошибка");
    }
  };
  const revokeLegacyAdmin = async (userId: number) => {
    try {
      await api.revokeLegacyAdmin(userId);
      setRevokeTarget(undefined);
      setMessage("Доступ к старой админке полностью отозван и записан в аудит");
      await loadAdmins();
    } catch (reason) {
      setMessage(reason instanceof Error ? reason.message : "Ошибка");
    }
  };
  const recordReview = async () => {
    try {
      const result = await api.recordRoleReview(reviewNote);
      setReview(result);
      setReviewNote("");
      setMessage("Ревизия доступов зафиксирована в аудите.");
    } catch (reason) {
      setMessage(
        reason instanceof Error
          ? reason.message
          : "Не удалось зафиксировать ревизию",
      );
    }
  };
  const downloadRoles = async (filtered: boolean) => {
    try {
      const useScope = filtered ? scopeType : undefined;
      const useScopeId =
        filtered && scopeType !== "platform"
          ? Number(scopeId) || undefined
          : undefined;
      const blob = await api.roleExport(useScope, useScopeId);
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = filtered
        ? `itam-roles-${scopeType}-${useScopeId || "all"}.csv`
        : "itam-roles-all.csv";
      anchor.click();
      URL.revokeObjectURL(url);
    } catch (reason) {
      setMessage(
        reason instanceof Error ? reason.message : "Не удалось выгрузить роли",
      );
    }
  };
  const roleLabels: Record<string, string> = {
    analyst: "Аналитик",
    external_consultant: "Внешний консультант",
    community_manager: "Менеджер сообщества",
    content_editor: "Редактор контента",
    media_editor: "Медиаредактор",
    course_admin: "Администратор курсов",
    course_editor: "Редактор курса",
    course_teacher: "Преподаватель курса",
    coworking_manager: "Ответственный за коворкинг",
    event_organizer: "Организатор",
    mentorship_manager: "Менеджер менторской программы",
    owner: "Владелец",
    platform_admin: "Администратор",
  };
  const legacyRightLabels: Record<string, string> = {
    acm_club: "ACM MISIS",
    ai_club: "AI Knowledge Club",
    coworking: "Коворкинг в боте",
    design_club: "Дизайн-клуб",
    digest: "Контент в боте",
    gamedev_club: "Геймдев-клуб",
    hack_club: "Хакатон-клуб",
    itam_broadcast: "Рассылки в боте",
    profiles: "Профили в боте",
    robot_club: "Клуб робототехники",
  };
  const scopeLabels: Record<string, string> = {
    campaign: "кампания",
    club: "клуб / программа",
    community: "сообщество",
    event: "мероприятие",
    platform: "вся платформа",
    series: "курс",
  };
  const selectPerson = (person: AdminUserSummary) => {
    setSelectedUser(person);
    setMessage(undefined);
    window.setTimeout(
      () =>
        document
          .getElementById("role-assignment")
          ?.scrollIntoView({ behavior: "smooth", block: "nearest" }),
      0,
    );
  };

  const personMeta = (person: AdminUserSummary) =>
    person.username
      ? `@${person.username}${person.educational_group ? ` · ${person.educational_group}` : ""}`
      : person.educational_group || `Telegram ID ${person.id}`;

  return (
    <>
      <div className="admin-heading access-heading">
        <div>
          <h2>Команда и роли</h2>
          <p>Сначала выберите человека, затем настройте его доступ.</p>
        </div>
        <div className="row-actions">
          <button
            className="secondary"
            type="button"
            onClick={() => void downloadRoles(false)}
          >
            <Icon name="external" />
            CSV ролей
          </button>
          <button
            className="secondary"
            type="button"
            onClick={() => setReviewOpen((value) => !value)}
          >
            <Icon name="check" />
            Ревизия
          </button>
        </div>
      </div>
      {message && (
        <p className="form-message" role="status">
          {message}
        </p>
      )}
      {reviewOpen && review && (
        <section className="access-review">
          <div>
            <strong>Периодическая ревизия</strong>
            <small>
              {review.last_reviewed_at
                ? `Последняя: ${formatDateTime(review.last_reviewed_at)}`
                : "Ещё не проводилась"}{" "}
              · {review.active_assignment_count} активных назначений
            </small>
            {review.last_review_note && <p>{review.last_review_note}</p>}
          </div>
          <label>
            Комментарий
            <textarea
              value={reviewNote}
              onChange={(event) => setReviewNote(event.target.value)}
              placeholder="Что проверено и какие решения приняты"
            />
          </label>
          <button
            className="secondary"
            type="button"
            onClick={() => void recordReview()}
          >
            <Icon name="check" />
            Зафиксировать
          </button>
        </section>
      )}

      <section className="access-workbench" aria-label="Выдача доступа">
        <div className="people-picker">
          <div className="people-picker__heading">
            <div>
              <span className="step-number">1</span>
              <strong>Найдите человека</strong>
            </div>
            <small>
              Можно искать по имени, username, группе или Telegram ID.
            </small>
          </div>
          <label className="search-field access-search">
            <Icon name="search" />
            <span className="visually-hidden">Найти человека</span>
            <input
              autoComplete="off"
              type="search"
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              placeholder="Начните вводить имя или @username"
            />
          </label>
          <div className="people-results" aria-live="polite">
            {!query.trim() && (
              <div className="picker-placeholder">
                <Icon name="search" />
                <span>
                  <strong>Результаты появятся здесь</strong>
                  <small>
                    Выбранный человек сразу откроется в соседней форме.
                  </small>
                </span>
              </div>
            )}
            {query.trim() && searching && (
              <LoadingState label="Ищем человека…" />
            )}
            {query.trim() &&
              !searching &&
              searchResults.map((person) => (
                <button
                  aria-pressed={selectedUser?.id === person.id}
                  className={`person-result${selectedUser?.id === person.id ? " person-result--selected" : ""}`}
                  key={person.id}
                  type="button"
                  onClick={() => selectPerson(person)}
                >
                  <span className="user-avatar" aria-hidden="true">
                    {person.display_name.slice(0, 1).toUpperCase()}
                    {person.photo_url && (
                      <img
                        src={person.photo_url}
                        alt=""
                        loading="lazy"
                        decoding="async"
                        referrerPolicy="no-referrer"
                        onError={(event) => {
                          event.currentTarget.style.display = "none";
                        }}
                      />
                    )}
                  </span>
                  <span>
                    <strong>{person.display_name}</strong>
                    <small>{personMeta(person)}</small>
                  </span>
                  <span className="person-result__action">
                    {selectedUser?.id === person.id ? "Выбран" : "Выбрать"}
                  </span>
                </button>
              ))}
            {query.trim() && !searching && !searchResults.length && (
              <div className="picker-placeholder">
                <Icon name="search" />
                <span>
                  <strong>Никого не нашли</strong>
                  <small>Проверьте запрос или используйте Telegram ID.</small>
                </span>
              </div>
            )}
          </div>
        </div>

        <form
          className="assignment-panel"
          id="role-assignment"
          onSubmit={(event) => void grant(event)}
        >
          <div className="people-picker__heading">
            <div>
              <span className="step-number">2</span>
              <strong>Настройте доступ</strong>
            </div>
            <small>
              Роль можно добавить, не изменяя уже существующие права.
            </small>
          </div>
          {selectedUser ? (
            <>
              <div className="selected-person">
                <span className="user-avatar" aria-hidden="true">
                  {selectedUser.display_name.slice(0, 1).toUpperCase()}
                  {selectedUser.photo_url && (
                    <img
                      src={selectedUser.photo_url}
                      alt=""
                      loading="lazy"
                      decoding="async"
                      referrerPolicy="no-referrer"
                      onError={(event) => {
                        event.currentTarget.style.display = "none";
                      }}
                    />
                  )}
                </span>
                <span>
                  <strong>{selectedUser.display_name}</strong>
                  <small>{personMeta(selectedUser)}</small>
                </span>
                <button
                  type="button"
                  onClick={() => setSelectedUser(undefined)}
                >
                  Сменить
                </button>
              </div>
              <label>
                Роль
                <select
                  value={role}
                  onChange={(event) => chooseRole(event.target.value)}
                >
                  <option value="event_organizer">
                    Организатор мероприятия
                  </option>
                  <option value="course_teacher">Преподаватель курса</option>
                  <option value="course_admin">Администратор курсов</option>
                  <option value="mentorship_manager">
                    Менеджер менторской программы
                  </option>
                  <option value="coworking_manager">
                    Ответственный за коворкинг
                  </option>
                  <option value="course_editor">Редактор курса</option>
                  <option value="content_editor">Редактор контента</option>
                  <option value="media_editor">Медиаредактор</option>
                  <option value="analyst">Аналитик</option>
                  <option value="external_consultant">Внешний консультант</option>
                  <option value="community_manager">Менеджер сообщества</option>
                  <option value="platform_admin">
                    Администратор платформы
                  </option>
                  <option value="owner">Владелец</option>
                </select>
              </label>
              <label>
                Область доступа
                <select
                  disabled={
                    role === "external_consultant" ||
                    role === "coworking_manager" ||
                    role === "mentorship_manager" ||
                    role === "media_editor" ||
                    role === "course_teacher" ||
                    role === "course_admin" ||
                    role === "owner" ||
                    role === "platform_admin"
                  }
                  value={scopeType}
                  onChange={(event) => setScopeType(event.target.value)}
                >
                  <option value="event">Конкретное мероприятие</option>
                  <option value="series">Курс / серия</option>
                  <option value="campaign">Кампания</option>
                  <option value="club">Клуб / программа</option>
                  <option value="community">Всё сообщество</option>
                  <option value="platform">Вся платформа</option>
                </select>
              </label>
              {scopeType !== "platform" && (
                <label>
                  {scopeLabels[scopeType] || "Объект"}
                  <select
                    required
                    value={scopeId}
                    onChange={(event) => setScopeId(event.target.value)}
                    disabled={
                      role === "external_consultant" ||
                      role === "coworking_manager" ||
                      role === "mentorship_manager" ||
                      role === "media_editor" ||
                      role === "course_admin" ||
                      !scopeOptions.length
                    }
                  >
                    <option value="" disabled>
                      {scopeOptions.length
                        ? "Выберите объект"
                        : "Нет доступных объектов"}
                    </option>
                    {scopeOptions.map((item) => (
                      <option key={item.id} value={item.id}>
                        {item.title}
                      </option>
                    ))}
                  </select>
                  <small>
                    {role === "external_consultant"
                      ? "Сводная аналитика и статистика сбоев. Назначается отдельной учётной записи."
                      : role === "coworking_manager"
                      ? "Доступ только к управлению коворкингом сообщества ITAM."
                      : role === "mentorship_manager"
                        ? "Получает все новые заявки и управляет менторской программой."
                        : role === "media_editor"
                          ? "Создаёт короткие ссылки в Telegram-боте."
                          : role === "course_teacher"
                            ? "Может редактировать только выбранный курс, его занятия и сообщения участникам."
                            : role === "course_admin"
                              ? "Может создавать и управлять всеми курсами сообщества."
                              : "Права будут действовать только в выбранной области."}
                  </small>
                </label>
              )}
              {(role === "owner" || role === "platform_admin") && (
                <div className="audience-warning">
                  <Icon name="lock" />
                  <span>
                    <strong>Доступ ко всей платформе</strong>
                    <small>Проверьте человека и роль перед сохранением.</small>
                  </span>
                </div>
              )}
              <div className="assignment-feedback" role="status" aria-live="polite" aria-atomic="true">
                <span className="assignment-feedback__reserve" aria-hidden="true">
                  {`Роль выдана: ${selectedUser.display_name}`}
                </span>
                {grantFeedback && (
                  <span className={`assignment-feedback__message assignment-feedback__message--${grantFeedback.kind}`}>
                    {grantFeedback.text}
                  </span>
                )}
              </div>
              <button
                className="primary"
                disabled={granting || (scopeType !== "platform" && !scopeId)}
                type="submit"
              >
                <Icon name="plus" />
                {granting ? "Выдаём роль…" : "Выдать роль"}
              </button>
              <button
                className="secondary"
                disabled={scopeType !== "platform" && !scopeId}
                type="button"
                onClick={() => void downloadRoles(true)}
              >
                <Icon name="external" />
                CSV этой области
              </button>
            </>
          ) : (
            <div className="assignment-placeholder">
              <Icon name="users" />
              <strong>Человек ещё не выбран</strong>
              <span>Нажмите «Выбрать» в результатах поиска слева.</span>
            </div>
          )}
        </form>
      </section>

      <SectionHeading
        title="Действующие администраторы"
        caption={`${admins.length} человек · бот и Mini App`}
      />
      <div className="admin-list">
        {admins.map((item) => {
          const legacyAdminKey = `legacy-admin:${item.id}`;
          const isCurrent = item.is_current || item.id === currentUserId;
          return (
            <article className="admin-row role-row" key={item.id}>
              <div>
                <span className="user-avatar" aria-hidden="true">
                  {item.display_name.slice(0, 1).toUpperCase()}
                  {item.photo_url && (
                    <img
                      src={item.photo_url}
                      alt=""
                      loading="lazy"
                      decoding="async"
                      referrerPolicy="no-referrer"
                      onError={(event) => {
                        event.currentTarget.style.display = "none";
                      }}
                    />
                  )}
                </span>
                <span className="role-row__identity">
                  <strong>{item.display_name}</strong>
                  <small>{personMeta(item)}</small>
                </span>
                <button
                  className="role-row__add"
                  type="button"
                  onClick={() => selectPerson(item)}
                >
                  <Icon name="plus" size={15} />
                  Добавить роль
                </button>
                <div className="role-pills">
                  {item.is_bot_admin && (
                    <span className="role-pill role-pill--legacy">
                      <span>
                        <strong>Администратор бота</strong>
                        <small>
                          {isCurrent
                            ? "ваш действующий доступ"
                            : "все права старой админки"}
                        </small>
                      </span>
                      {!isCurrent &&
                        (revokeTarget === legacyAdminKey ? (
                          <span className="role-pill__confirm">
                            <button
                              className="danger-button"
                              type="button"
                              onClick={() => void revokeLegacyAdmin(item.id)}
                            >
                              Отозвать всё
                            </button>
                            <button
                              type="button"
                              onClick={() => setRevokeTarget(undefined)}
                            >
                              Нет
                            </button>
                          </span>
                        ) : (
                          <button
                            type="button"
                            aria-label="Полностью отозвать доступ к старой админке"
                            onClick={() => setRevokeTarget(legacyAdminKey)}
                          >
                            <Icon name="close" size={16} />
                          </button>
                        ))}
                    </span>
                  )}
                  {Array.from(new Set(item.legacy_rights)).map((right) => {
                    const key = `legacy:${item.id}:${right}`;
                    return (
                      <span className="role-pill role-pill--legacy" key={key}>
                        <span>
                          <strong>{legacyRightLabels[right] || right}</strong>
                          <small>право старой админки</small>
                        </span>
                        {!isCurrent &&
                          (revokeTarget === key ? (
                            <span className="role-pill__confirm">
                              <button
                                className="danger-button"
                                type="button"
                                onClick={() =>
                                  void revokeLegacyRight(item.id, right)
                                }
                              >
                                Отозвать
                              </button>
                              <button
                                type="button"
                                onClick={() => setRevokeTarget(undefined)}
                              >
                                Нет
                              </button>
                            </span>
                          ) : (
                            <button
                              type="button"
                              aria-label={`Отозвать старое право ${legacyRightLabels[right] || right}`}
                              onClick={() => setRevokeTarget(key)}
                            >
                              <Icon name="close" size={16} />
                            </button>
                          ))}
                      </span>
                    );
                  })}
                  {item.roles.map((assignment) => {
                    const key = `role:${assignment.id}`;
                    const protectedSelf =
                      isCurrent &&
                      ["owner", "platform_admin"].includes(assignment.role);
                    return (
                      <span className="role-pill" key={assignment.id}>
                        <span>
                          <strong>
                            {roleLabels[assignment.role] || assignment.role}
                          </strong>
                          <small>
                            {scopeLabels[assignment.scope_type] ||
                              assignment.scope_type}
                            {assignment.scope_id
                              ? ` · ${assignment.scope_id}`
                              : ""}
                            {protectedSelf ? " · ваш доступ" : ""}
                          </small>
                        </span>
                        {!protectedSelf &&
                          (revokeTarget === key ? (
                            <span className="role-pill__confirm">
                              <button
                                className="danger-button"
                                type="button"
                                onClick={() => void revoke(assignment.id)}
                              >
                                Отозвать
                              </button>
                              <button
                                type="button"
                                onClick={() => setRevokeTarget(undefined)}
                              >
                                Нет
                              </button>
                            </span>
                          ) : (
                            <button
                              type="button"
                              aria-label={`Отозвать роль ${roleLabels[assignment.role] || assignment.role}`}
                              onClick={() => setRevokeTarget(key)}
                            >
                              <Icon name="close" size={16} />
                            </button>
                          ))}
                      </span>
                    );
                  })}
                </div>
              </div>
            </article>
          );
        })}
      </div>
      {!admins.length && (
        <EmptyState
          icon="admin"
          title="Администраторов пока нет"
          text="Найдите человека выше и выдайте ему роль."
        />
      )}
    </>
  );
}

function participantMatchesOnboardingFilter(
  participant: OnboardingParticipant,
  filter: "all" | "in_progress" | "awaiting_reward" | "issued",
): boolean {
  if (filter === "in_progress") return !participant.completed_at;
  if (filter === "awaiting_reward")
    return Boolean(participant.completed_at && !participant.reward_issued_at);
  if (filter === "issued") return Boolean(participant.reward_issued_at);
  return true;
}

function OnboardingAnalytics({
  dashboard,
}: {
  dashboard: OnboardingAdminDashboard;
}) {
  const total = dashboard.participants.length;
  const taskDefinitions = [
    {
      id: "profile",
      label: "Заполнили профиль",
      enabled: dashboard.require_profile_completed,
      completed: (participant: OnboardingParticipant) =>
        participant.profile_completed,
    },
    {
      id: "club_subscription",
      label: "Подписались на клуб",
      enabled: dashboard.required_club_subscriptions > 0,
      completed: (participant: OnboardingParticipant) =>
        participant.club_subscriptions >= dashboard.required_club_subscriptions,
    },
    {
      id: "article_views",
      label: "Открыли карточки витрины",
      enabled: dashboard.required_article_views > 0,
      completed: (participant: OnboardingParticipant) =>
        participant.article_views >= dashboard.required_article_views,
    },
    {
      id: "event_plans",
      label: "Добавили событие в планы",
      enabled: dashboard.required_event_plans > 0,
      completed: (participant: OnboardingParticipant) =>
        participant.event_plans >= dashboard.required_event_plans,
    },
    {
      id: "stand_checkins",
      label: "Зачекинились у клубов",
      enabled: dashboard.required_stand_checkins > 0,
      completed: (participant: OnboardingParticipant) =>
        participant.stand_checkins >= dashboard.required_stand_checkins,
    },
  ].filter((task) => task.enabled);
  const totalTasks = taskDefinitions.length;
  const taskMetrics = taskDefinitions.map((task) => ({
    ...task,
    count: dashboard.participants.filter(task.completed).length,
  }));
  const distribution = Array.from(
    { length: totalTasks + 1 },
    (_, completedTasks) => ({
      completedTasks,
      count: dashboard.participants.filter(
        (participant) => participant.completed_tasks === completedTasks,
      ).length,
    }),
  );
  const distributionMaximum = Math.max(
    1,
    ...distribution.map((item) => item.count),
  );
  const completionRate =
    total > 0 ? Math.round((dashboard.completed_count / total) * 100) : 0;

  return (
    <section
      className="onboarding-analytics"
      aria-labelledby="onboarding-analytics-title"
    >
      <div className="admin-heading">
        <div>
          <h2 id="onboarding-analytics-title">Аналитика маршрута</h2>
          <p>Прогресс участников на текущий момент</p>
        </div>
      </div>
      <div className="onboarding-admin-stats">
        <div>
          <strong>{dashboard.enrolled_count}</strong>
          <span>начали</span>
        </div>
        <div>
          <strong>{dashboard.completed_count}</strong>
          <span>завершили</span>
        </div>
        <div>
          <strong>{completionRate}%</strong>
          <span>завершили маршрут</span>
        </div>
        <div>
          <strong>{dashboard.awaiting_reward_count}</strong>
          <span>ждут стикеры</span>
        </div>
        <div>
          <strong>{dashboard.reward_issued_count}</strong>
          <span>получили стикеры</span>
        </div>
      </div>
      <div className="onboarding-analytics-grid">
        <section
          className="onboarding-chart"
          aria-labelledby="onboarding-task-chart-title"
        >
          <div className="onboarding-chart__heading">
            <strong id="onboarding-task-chart-title">Выполнение заданий</strong>
            <span>Участники, которые закрыли каждый шаг</span>
          </div>
          <div className="onboarding-bar-list">
            {taskMetrics.map((task) => {
              const percentage =
                total > 0 ? Math.round((task.count / total) * 100) : 0;
              return (
                <div className="onboarding-bar" key={task.id}>
                  <div>
                    <span>{task.label}</span>
                    <strong>
                      {task.count} · {percentage}%
                    </strong>
                  </div>
                  <div
                    className="progress-track"
                    role="img"
                    aria-label={`${task.label}: ${task.count} из ${total}`}
                  >
                    <span style={{ width: `${percentage}%` }} />
                  </div>
                </div>
              );
            })}
          </div>
        </section>
        <section
          className="onboarding-chart"
          aria-labelledby="onboarding-progress-chart-title"
        >
          <div className="onboarding-chart__heading">
            <strong id="onboarding-progress-chart-title">
              Распределение по прогрессу
            </strong>
            <span>Сколько заданий выполнено</span>
          </div>
          <div className="onboarding-distribution">
            {distribution.map((item) => (
              <div
                className="onboarding-distribution__row"
                key={item.completedTasks}
              >
                <span>
                  {item.completedTasks} из {totalTasks}
                </span>
                <div
                  className="onboarding-distribution__track"
                  role="img"
                  aria-label={`${item.completedTasks} из ${totalTasks}: ${countRu(item.count, "участник", "участника", "участников")}`}
                >
                  <span
                    style={{
                      width: `${(item.count / distributionMaximum) * 100}%`,
                    }}
                  />
                </div>
                <strong>{item.count}</strong>
              </div>
            ))}
          </div>
        </section>
      </div>
    </section>
  );
}

function OnboardingManager({
  onEventsChanged,
}: {
  onEventsChanged: () => void;
}) {
  const [dashboard, setDashboard] = useState<OnboardingAdminDashboard | null>();
  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState<
    "all" | "in_progress" | "awaiting_reward" | "issued"
  >("all");
  const [startsAt, setStartsAt] = useState("2026-09-01T09:00");
  const [endsAt, setEndsAt] = useState("2026-09-01T18:00");
  const [placeName, setPlaceName] = useState("");
  const [placeDetails, setPlaceDetails] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string>();

  const load = () => {
    setMessage(undefined);
    void api
      .adminOnboarding()
      .then(setDashboard)
      .catch((reason) =>
        setMessage(
          reason instanceof Error
            ? reason.message
            : "Не удалось загрузить маршрут",
        ),
      );
  };
  useEffect(load, []);

  if (dashboard === undefined)
    return message ? (
      <div className="admin-load-error">
        <EmptyState
          icon="sparkles"
          title="Маршрут не загрузился"
          text="Обновите авторизацию и попробуйте снова."
        />
        <button
          className="secondary secondary--fit"
          type="button"
          onClick={load}
        >
          Повторить
        </button>
      </div>
    ) : (
      <LoadingState label="Загружаем маршрут первого дня…" />
    );
  if (dashboard === null)
    return (
      <EmptyState
        icon="sparkles"
        title="Маршрут ещё не создан"
        text="Добавьте активный маршрут в базе данных перед началом регистрации."
      />
    );

  const normalizedQuery = query.trim().toLocaleLowerCase("ru-RU");
  const participants = dashboard.participants.filter((participant) => {
    const matchesQuery =
      !normalizedQuery ||
      `${participant.display_name} ${participant.username || ""} ${participant.educational_group || ""}`
        .toLocaleLowerCase("ru-RU")
        .includes(normalizedQuery);
    return (
      matchesQuery && participantMatchesOnboardingFilter(participant, filter)
    );
  });

  const prepareStands = async () => {
    setBusy(true);
    setMessage(undefined);
    try {
      const result = await api.prepareOnboardingStands(dashboard.challenge_id, {
        starts_at: new Date(startsAt).toISOString(),
        ends_at: new Date(endsAt).toISOString(),
        place_name: placeName.trim(),
        place_details: placeDetails.trim(),
      });
      setMessage(
        result.created_event_ids.length
          ? `Создано ${result.created_event_ids.length} черновиков. Проверьте их и опубликуйте программу.`
          : "Стойки уже подготовлены. Существующие настройки не изменены.",
      );
      onEventsChanged();
      load();
    } catch (reason) {
      setMessage(
        reason instanceof Error
          ? reason.message
          : "Не удалось подготовить стойки",
      );
    } finally {
      setBusy(false);
    }
  };

  const publishProgram = async () => {
    if (
      !dashboard.campaign_id ||
      !window.confirm(
        "Опубликовать все черновики стоек? После этого они появятся в общей афише.",
      )
    )
      return;
    setBusy(true);
    setMessage(undefined);
    try {
      const result = await api.publishCampaignProgram(dashboard.campaign_id);
      setMessage(
        `Опубликовано ${result.published_event_ids.length} ${pluralizeRu(result.published_event_ids.length, "событие", "события", "событий")}.`,
      );
      onEventsChanged();
      load();
    } catch (reason) {
      setMessage(
        reason instanceof Error
          ? reason.message
          : "Не удалось опубликовать стойки",
      );
    } finally {
      setBusy(false);
    }
  };

  const saveRequirements = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    setBusy(true);
    setMessage(undefined);
    try {
      const updated = await api.updateOnboarding(dashboard.challenge_id, {
        title: String(form.get("title") || "").trim(),
        description: String(form.get("description") || "").trim(),
        reward_title: String(form.get("reward_title") || "").trim(),
        status: String(form.get("status") || "active"),
        required_club_subscriptions: Number(
          form.get("required_club_subscriptions"),
        ),
        required_article_views: Number(form.get("required_article_views")),
        required_event_plans: Number(form.get("required_event_plans")),
        required_stand_checkins: Number(form.get("required_stand_checkins")),
      });
      setDashboard(updated);
      setMessage("Условия маршрута сохранены.");
    } catch (reason) {
      setMessage(
        reason instanceof Error
          ? reason.message
          : "Не удалось сохранить условия",
      );
    } finally {
      setBusy(false);
    }
  };

  const changeReward = async (
    participant: OnboardingParticipant,
    issued: boolean,
  ) => {
    setBusy(true);
    setMessage(undefined);
    try {
      if (issued)
        await api.issueOnboardingReward(
          dashboard.challenge_id,
          participant.user_id,
        );
      else
        await api.revokeOnboardingReward(
          dashboard.challenge_id,
          participant.user_id,
        );
      setMessage(
        issued
          ? `Стикеры выданы: ${participant.display_name}.`
          : `Отметка о выдаче снята: ${participant.display_name}.`,
      );
      load();
    } catch (reason) {
      setMessage(
        reason instanceof Error
          ? reason.message
          : "Не удалось изменить отметку",
      );
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <SectionHeading
        title="Первый день"
        caption="Маршрут знакомства и выдача стикеров"
      />
      {message && (
        <p className="form-message" role="status">
          {message}
        </p>
      )}
      <OnboardingAnalytics dashboard={dashboard} />

      <details
        className="admin-disclosure"
        open={dashboard.stands.length === 0}
      >
        <summary>
          <span className="admin-disclosure__icon">
            <Icon name="qr" />
          </span>
          <span>
            <strong>Стойки клубов</strong>
            <small>Отдельное событие и QR‑код для каждого клуба</small>
          </span>
          <Icon className="admin-disclosure__chevron" name="chevron" />
        </summary>
        <div className="admin-form admin-form--inside">
          <div className="audience-warning">
            <Icon name="lock" />
            <span>
              <strong>Сначала создаются черновики</strong>
              <small>
                Проверьте время и место. Публикация выполняется отдельной
                кнопкой для всей программы.
              </small>
            </span>
          </div>
          <div className="form-grid">
            <label>
              Начало работы стоек
              <input
                type="datetime-local"
                value={startsAt}
                onChange={(event) => setStartsAt(event.target.value)}
              />
            </label>
            <label>
              Окончание
              <input
                type="datetime-local"
                value={endsAt}
                onChange={(event) => setEndsAt(event.target.value)}
              />
            </label>
            <label>
              Место
              <input
                value={placeName}
                onChange={(event) => setPlaceName(event.target.value)}
              />
            </label>
            <label>
              Как найти
              <input
                value={placeDetails}
                onChange={(event) => setPlaceDetails(event.target.value)}
              />
            </label>
          </div>
          <div className="row-actions">
            <button
              className="secondary"
              disabled={
                busy || !startsAt || !endsAt || placeName.trim().length < 2
              }
              type="button"
              onClick={() => void prepareStands()}
            >
              <Icon name="plus" />
              Создать недостающие черновики
            </button>
            {dashboard.stands.length > 0 && (
              <button
                className="primary primary--fit"
                disabled={busy || !dashboard.campaign_id}
                type="button"
                onClick={() => void publishProgram()}
              >
                <Icon name="send" />
                Опубликовать всю программу
              </button>
            )}
          </div>
          <div className="admin-list">
            {dashboard.stands.map((stand) => (
              <div className="admin-row" key={stand.club_id}>
                <div>
                  <strong>{stand.club_title}</strong>
                  <small>
                    {stand.event_title} ·{" "}
                    {stand.event_status === "published"
                      ? "опубликовано"
                      : "черновик"}
                  </small>
                </div>
                <StatusPill
                  tone={
                    stand.event_status === "published" ? "success" : "neutral"
                  }
                >
                  {stand.event_status === "published" ? "Готово" : "Проверить"}
                </StatusPill>
              </div>
            ))}
          </div>
        </div>
      </details>

      <details className="admin-disclosure">
        <summary>
          <span className="admin-disclosure__icon">
            <Icon name="admin" />
          </span>
          <span>
            <strong>Условия маршрута</strong>
            <small>Задания и награда для участника</small>
          </span>
          <Icon className="admin-disclosure__chevron" name="chevron" />
        </summary>
        <form
          className="admin-form admin-form--inside"
          onSubmit={(event) => void saveRequirements(event)}
        >
          <label>
            Название
            <input name="title" defaultValue={dashboard.title} required />
          </label>
          <label>
            Описание
            <textarea name="description" defaultValue={dashboard.description} />
          </label>
          <label>
            Награда
            <input name="reward_title" defaultValue={dashboard.reward_title} />
          </label>
          <div className="form-grid">
            <label>
              Статус
              <select name="status" defaultValue={dashboard.status}>
                <option value="draft">Черновик</option>
                <option value="active">Активен</option>
                <option value="finished">Завершён</option>
                <option value="archived">Архив</option>
              </select>
            </label>
            <label>
              Подписок на клуб
              <input
                name="required_club_subscriptions"
                type="number"
                min={0}
                max={20}
                defaultValue={dashboard.required_club_subscriptions}
              />
            </label>
            <label>
              Карточек витрины
              <input
                name="required_article_views"
                type="number"
                min={0}
                max={20}
                defaultValue={dashboard.required_article_views}
              />
            </label>
            <label>
              Событий в планах
              <input
                name="required_event_plans"
                type="number"
                min={0}
                max={20}
                defaultValue={dashboard.required_event_plans}
              />
            </label>
            <label>
              Разных стоек
              <input
                name="required_stand_checkins"
                type="number"
                min={0}
                max={20}
                defaultValue={dashboard.required_stand_checkins}
              />
            </label>
          </div>
          <button
            className="secondary secondary--fit"
            disabled={busy}
            type="submit"
          >
            <Icon name="check" />
            Сохранить
          </button>
        </form>
      </details>

      <div className="admin-heading">
        <div>
          <h2>Участники</h2>
          <p>
            {participants.length} из {dashboard.participants.length}
          </p>
        </div>
      </div>
      <label className="search-field">
        <Icon name="search" />
        <span className="visually-hidden">Поиск участника</span>
        <input
          type="search"
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          placeholder="Имя, username или группа"
        />
      </label>
      <div
        className="chips admin-filter-chips"
        role="group"
        aria-label="Статус маршрута"
      >
        {(
          [
            ["all", "Все"],
            ["in_progress", "Проходят"],
            ["awaiting_reward", "Ждут стикеры"],
            ["issued", "Выдано"],
          ] as const
        ).map(([value, label]) => (
          <button
            aria-pressed={filter === value}
            className={filter === value ? "chip chip--active" : "chip"}
            key={value}
            onClick={() => setFilter(value)}
            type="button"
          >
            {label}
          </button>
        ))}
      </div>
      <div className="admin-list onboarding-participant-list">
        {participants.map((participant) => (
          <div
            className="admin-row admin-row--stacked onboarding-participant"
            key={participant.user_id}
          >
            <div>
              <strong>{participant.display_name}</strong>
              <small>
                {participant.username
                  ? `@${participant.username}`
                  : `ID ${participant.user_id}`}
                {participant.educational_group
                  ? ` · ${participant.educational_group}`
                  : ""}
              </small>
              <small>
                Профиль {participant.profile_completed ? "✓" : "—"} · клубы{" "}
                {participant.club_subscriptions}/
                {dashboard.required_club_subscriptions} · карточки{" "}
                {participant.article_views}/{dashboard.required_article_views} ·
                планы {participant.event_plans}/{dashboard.required_event_plans}{" "}
                · стойки {participant.stand_checkins}/
                {dashboard.required_stand_checkins}
              </small>
            </div>
            <StatusPill
              tone={
                participant.reward_issued_at
                  ? "success"
                  : participant.completed_at
                    ? "accent"
                    : "neutral"
              }
            >
              {participant.reward_issued_at
                ? "Стикеры выданы"
                : participant.completed_at
                  ? "Маршрут пройден"
                  : `${participant.completed_tasks} из ${participant.total_tasks}`}
            </StatusPill>
            <div className="row-actions">
              {participant.username && (
                <a
                  className="secondary"
                  href={`https://t.me/${participant.username}`}
                  target="_blank"
                  rel="noopener noreferrer"
                >
                  <Icon name="send" />
                  Открыть Telegram
                </a>
              )}
              {participant.completed_at &&
                (participant.reward_issued_at ? (
                  <button
                    disabled={busy}
                    type="button"
                    onClick={() => void changeReward(participant, false)}
                  >
                    Отменить отметку
                  </button>
                ) : (
                  <button
                    className="primary"
                    disabled={busy}
                    type="button"
                    onClick={() => void changeReward(participant, true)}
                  >
                    <Icon name="check" />
                    Выдать стикеры
                  </button>
                ))}
            </div>
          </div>
        ))}
      </div>
      {!participants.length && (
        <EmptyState
          icon="users"
          title="Участники не найдены"
          text="Измените поиск или фильтр."
        />
      )}
    </>
  );
}

export function AdminView({ user }: { user: User }) {
  return user.roles.some(({ role }) => role === "external_consultant")
    ? <ConsultantView />
    : <CommunityAdminView user={user} />;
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
      if (userCan(user, "eventsRead") && eventResult.status === "rejected")
        setError(
          eventResult.reason instanceof Error
            ? eventResult.reason.message
            : "Не удалось загрузить мероприятия",
        );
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
        </div>
      </div>
    </section>
  );
}
