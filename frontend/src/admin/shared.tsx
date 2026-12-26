import { useEffect, useRef, useState } from "react";
import { adminApi as api } from "./api";
import { roleAppliesToEvent } from "../eventPermissions";
import type { AttributionCatalog, EventSummary, QrChallenge, User, UserLookup } from "../types";
import { telegram } from "../telegram";
import { formatDateTime, Icon, LoadingState } from "../ui";

export const adminQrChallenge = (value: QrChallenge) => value;

export function useUnsavedChangesGuard(dirty: boolean): void {
  useEffect(() => {
    if (!dirty) return;
    const handleBeforeUnload = (event: BeforeUnloadEvent) => {
      event.preventDefault();
      event.returnValue = "";
    };
    window.addEventListener("beforeunload", handleBeforeUnload);
    return () => window.removeEventListener("beforeunload", handleBeforeUnload);
  }, [dirty]);
}

export function pluralizeRu(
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

export function countRu(
  count: number,
  one: string,
  few: string,
  many: string,
): string {
  return `${count} ${pluralizeRu(count, one, few, many)}`;
}

export function formatAnalyticsDay(value: string): string {
  const parts = value.split("-").map(Number);
  if (parts.length !== 3 || parts.some((part) => !Number.isFinite(part)))
    return value;
  return new Intl.DateTimeFormat("ru-RU", {
    day: "numeric",
    month: "short",
  }).format(new Date(parts[0], parts[1] - 1, parts[2]));
}

export const analyticsOriginLabels: Record<string, string> = {
  own: "Собственные",
  partner: "Партнёрские",
  external: "Внешние",
  unknown: "Не указано",
};

export const permissionRoles: Record<string, Set<string>> = {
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

export function userCan(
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

export function ImageUploadField({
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

export function localDateTimeValue(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "";
  return new Date(date.getTime() - date.getTimezoneOffset() * 60_000)
    .toISOString()
    .slice(0, 16);
}

export function slugify(value: string): string {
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

export function escapeTelegramHtml(value: string): string {
  return value
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

export async function copyText(value: string): Promise<void> {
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

export function TelegramContactLink({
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

export function TelegramUserPicker({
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

export function AttributionFields({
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

export function rescheduleBroadcastMessage(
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
