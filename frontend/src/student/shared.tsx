import { attendanceHistoryKey } from "../personalAttendance";
import type { EventSummary, MentorSummary, MentorshipRequest, PublicMemberSummary } from "../types";
import { formatEventTime, Icon, type IconName, StatusPill } from "../ui";

export type Tab = "today" | "events" | "knowledge" | "profile" | "admin";
export type CreditSummary = { available: number; pending: number; trial_available: boolean; accepting?: boolean };

export const KNOWLEDGE_HISTORY_DEPTH_KEY = "itamKnowledgeDepth";
export const APP_TAB_HISTORY_KEY = "itamTab";
export const INITIAL_REQUEST_TIMEOUT_MS = 12_000;

export class RequestTimeoutError extends Error {}

export function pluralize(count: number, one: string, few: string, many: string): string {
  const tens = count % 100;
  const units = count % 10;
  if (tens >= 11 && tens <= 14) return many;
  if (units === 1) return one;
  if (units >= 2 && units <= 4) return few;
  return many;
}

export function within<T>(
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

export function bootFailureOutcome(reason: unknown): "timeout" | "error" {
  return reason instanceof RequestTimeoutError ? "timeout" : "error";
}

export function knowledgeHistoryDepth(state: unknown): number {
  if (!state || typeof state !== "object") return 0;
  const value = (state as Record<string, unknown>)[KNOWLEDGE_HISTORY_DEPTH_KEY];
  return typeof value === "number" && Number.isSafeInteger(value) && value > 0 ? value : 0;
}

export function knowledgeHistoryState(depth: number): Record<string, unknown> {
  const current = window.history.state;
  const state = current && typeof current === "object" ? current as Record<string, unknown> : {};
  return { ...state, [KNOWLEDGE_HISTORY_DEPTH_KEY]: depth };
}

export function tabFromHistoryState(state: unknown): Tab | undefined {
  if (!state || typeof state !== "object") return undefined;
  const value = (state as Record<string, unknown>)[APP_TAB_HISTORY_KEY];
  return value === "today" || value === "events" || value === "knowledge" || value === "profile" || value === "admin"
    ? value
    : undefined;
}

export function tabHistoryState(tab: Tab): Record<string, unknown> {
  const current = window.history.state;
  const state = current && typeof current === "object" ? current as Record<string, unknown> : {};
  return {
    ...state,
    [APP_TAB_HISTORY_KEY]: tab,
    [attendanceHistoryKey]: null,
    [KNOWLEDGE_HISTORY_DEPTH_KEY]: tab === "knowledge" ? knowledgeHistoryDepth(state) : 0
  };
}

export const tabMeta: Record<Tab, { label: string; icon: IconName }> = {
  today: { label: "Сегодня", icon: "home" },
  events: { label: "Афиша", icon: "calendar" },
  knowledge: { label: "Возможности", icon: "compass" },
  profile: { label: "Профиль", icon: "user" },
  admin: { label: "Управление", icon: "admin" }
};

export function MainTabbar({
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
  return (
    <nav className={`tabbar ${tabs.length === 5 ? "tabbar--five" : ""}`} aria-label="Основная навигация">
      {tabs.map((item) => (
        <button
          aria-current={activeTab === item ? "page" : undefined}
          className={activeTab === item ? "tab tab--active" : "tab"}
          key={item}
          onClick={() => onChange(item)}
          type="button"
        >
          <Icon name={tabMeta[item].icon} />
          <span>{tabMeta[item].label}</span>
          {item === "profile" && plannedCount > 0 && <span className="tab__badge">{plannedCount}</span>}
        </button>
      ))}
    </nav>
  );
}

export function ParticipationBadge({ event, courseRegistered = false }: { event: EventSummary; courseRegistered?: boolean }) {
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

export function ParticipationNotice({ event, courseRegistered = false }: { event: EventSummary; courseRegistered?: boolean }) {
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

export function EventCard({ event, onOpen, featured = false, courseRegistered = false }: { event: EventSummary; onOpen: () => void; featured?: boolean; courseRegistered?: boolean }) {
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

export const mentorshipStatusLabels: Record<MentorshipRequest["status"], string> = {
  submitted: "Заявка отправлена",
  matching: "Подбираем ментора",
  contacted: "Передаём контакт",
  accepted: "Менторство началось",
  completed: "Завершено",
  rejected: "Заявка закрыта",
  withdrawn: "Отозвана"
};

export function MentorAvatar({ mentor, large = false }: { mentor: Pick<MentorSummary, "display_name" | "photo_url">; large?: boolean }) {
  return <span className={`mentor-avatar${large ? " mentor-avatar--large" : ""}`} aria-hidden="true"><span>{mentor.display_name.slice(0, 1)}</span>{mentor.photo_url && <img src={mentor.photo_url} alt="" loading={large ? "eager" : "lazy"} decoding="async" onError={(event) => { event.currentTarget.style.display = "none"; }} />}</span>;
}

export function MemberAvatar({ member, large = false }: { member: Pick<PublicMemberSummary, "display_name" | "photo_url">; large?: boolean }) {
  return <span className={`member-avatar${large ? " member-avatar--large" : ""}`} aria-hidden="true"><span>{member.display_name.trim().slice(0, 1).toUpperCase()}</span>{member.photo_url && <img src={member.photo_url} alt="" loading={large ? "eager" : "lazy"} decoding="async" referrerPolicy="no-referrer" onError={(event) => { event.currentTarget.style.display = "none"; }} />}</span>;
}
