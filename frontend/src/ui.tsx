import { useEffect, useRef, type CSSProperties, type ReactNode } from "react";

const brandLogoUrl = `${import.meta.env.BASE_URL}itam.svg`;

export function BrandLogo({ decorative = false, className = "brand-logo" }: { decorative?: boolean; className?: string }) {
  return <img alt={decorative ? "" : "IT at MISIS"} aria-hidden={decorative || undefined} className={className} src={brandLogoUrl} />;
}

export type IconName =
  | "admin"
  | "archive"
  | "arrow"
  | "bell"
  | "book"
  | "calendar"
  | "chart"
  | "check"
  | "chevron"
  | "clock"
  | "close"
  | "compass"
  | "external"
  | "home"
  | "location"
  | "lock"
  | "minus"
  | "plus"
  | "qr"
  | "search"
  | "send"
  | "sparkles"
  | "trophy"
  | "trash"
  | "user"
  | "users";

const iconPaths: Record<IconName, ReactNode> = {
  archive: <><path d="M4 7h16v14H4V7Z" /><path d="M3 3h18v4H3V3ZM9 11h6" /></>,
  home: <><path d="m3 11 9-8 9 8" /><path d="M5 10v10h14V10" /><path d="M9 20v-6h6v6" /></>,
  calendar: <><rect x="3" y="5" width="18" height="16" rx="3" /><path d="M8 3v4M16 3v4M3 10h18" /></>,
  compass: <><circle cx="12" cy="12" r="9" /><path d="m15.5 8.5-2.1 4.9-4.9 2.1 2.1-4.9 4.9-2.1Z" /></>,
  user: <><circle cx="12" cy="8" r="4" /><path d="M4.5 21a7.5 7.5 0 0 1 15 0" /></>,
  admin: <><path d="M12 3 4.5 6v5.5c0 4.5 3.2 7.8 7.5 9.5 4.3-1.7 7.5-5 7.5-9.5V6L12 3Z" /><path d="m9 12 2 2 4-4" /></>,
  qr: <><rect x="3" y="3" width="7" height="7" rx="1" /><rect x="14" y="3" width="7" height="7" rx="1" /><rect x="3" y="14" width="7" height="7" rx="1" /><path d="M14 14h3v3h-3zM19 14h2M19 18v3M14 19v2h3" /></>,
  location: <><path d="M20 10c0 5-8 11-8 11S4 15 4 10a8 8 0 1 1 16 0Z" /><circle cx="12" cy="10" r="2.5" /></>,
  arrow: <><path d="M19 12H5M11 18l-6-6 6-6" /></>,
  check: <path d="m5 12 4 4L19 6" />,
  lock: <><rect x="4" y="10" width="16" height="11" rx="3" /><path d="M8 10V7a4 4 0 0 1 8 0v3" /></>,
  users: <><path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2" /><circle cx="9" cy="7" r="4" /><path d="M22 21v-2a4 4 0 0 0-3-3.87M16 3.13a4 4 0 0 1 0 7.75" /></>,
  bell: <><path d="M18 8a6 6 0 0 0-12 0c0 7-3 7-3 9h18c0-2-3-2-3-9" /><path d="M10 21h4" /></>,
  search: <><circle cx="11" cy="11" r="7" /><path d="m20 20-4-4" /></>,
  external: <><path d="M14 4h6v6M20 4l-9 9" /><path d="M18 13v6a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h6" /></>,
  clock: <><circle cx="12" cy="12" r="9" /><path d="M12 7v5l3 2" /></>,
  trophy: <><path d="M8 4h8v5a4 4 0 0 1-8 0V4Z" /><path d="M8 6H4v2a4 4 0 0 0 4 4M16 6h4v2a4 4 0 0 1-4 4M12 13v4M8 21h8M9 17h6" /></>,
  trash: <><path d="M4 7h16M9 7V4h6v3M6 7l1 14h10l1-14M10 11v6M14 11v6" /></>,
  book: <><path d="M4 4h6a2 2 0 0 1 2 2v15a3 3 0 0 0-3-3H4V4ZM20 4h-6a2 2 0 0 0-2 2v15a3 3 0 0 1 3-3h5V4Z" /></>,
  plus: <path d="M12 5v14M5 12h14" />,
  minus: <path d="M5 12h14" />,
  close: <path d="m6 6 12 12M18 6 6 18" />,
  chevron: <path d="m9 18 6-6-6-6" />,
  sparkles: <><path d="m12 3 1.2 3.8L17 8l-3.8 1.2L12 13l-1.2-3.8L7 8l3.8-1.2L12 3Z" /><path d="m19 14 .7 2.3L22 17l-2.3.7L19 20l-.7-2.3L16 17l2.3-.7L19 14ZM5 13l.8 2.2L8 16l-2.2.8L5 19l-.8-2.2L2 16l2.2-.8L5 13Z" /></>,
  chart: <><path d="M4 20V10M10 20V4M16 20v-7M22 20H2" /></>,
  send: <><path d="m22 2-7 20-4-9-9-4 20-7Z" /><path d="M22 2 11 13" /></>
};

export function Icon({ name, size = 20, className }: { name: IconName; size?: number; className?: string }) {
  return (
    <svg
      aria-hidden="true"
      className={className}
      fill="none"
      height={size}
      viewBox="0 0 24 24"
      width={size}
      stroke="currentColor"
      strokeLinecap="round"
      strokeLinejoin="round"
      strokeWidth="1.8"
    >
      {iconPaths[name]}
    </svg>
  );
}

export function LoadingState({ label = "Загружаем…" }: { label?: string }) {
  return <div className="loading-state" role="status"><span className="loader" /><span>{label}</span></div>;
}

export function EmptyState({ icon, title, text, action }: { icon: IconName; title: string; text: string; action?: ReactNode }) {
  return (
    <div className="empty-state">
      <span className="empty-state__icon"><Icon name={icon} size={24} /></span>
      <strong>{title}</strong>
      <p>{text}</p>
      {action}
    </div>
  );
}

export function StatusPill({ tone = "neutral", children }: { tone?: "accent" | "danger" | "neutral" | "success" | "warning"; children: ReactNode }) {
  return <span className={`status-pill status-pill--${tone}`}>{children}</span>;
}

export function SectionHeading({ title, caption, action }: { title: string; caption?: string; action?: ReactNode }) {
  return <div className="section-heading"><div><h2>{title}</h2>{caption && <p>{caption}</p>}</div>{action}</div>;
}

function headingGraphemes(value: string): string[] {
  const Segmenter = (Intl as unknown as {
    Segmenter?: new (locale?: string, options?: { granularity: "grapheme" }) => {
      segment(input: string): Iterable<{ segment: string }>;
    };
  }).Segmenter;
  if (!Segmenter) return Array.from(value);
  return Array.from(new Segmenter("ru", { granularity: "grapheme" }).segment(value), ({ segment }) => segment);
}

function headingAnimationPlayed(key: string): boolean {
  try {
    return window.sessionStorage.getItem(`itam:heading-animation:${key}`) === "played";
  } catch {
    return false;
  }
}

function rememberHeadingAnimation(key: string): void {
  try {
    window.sessionStorage.setItem(`itam:heading-animation:${key}`, "played");
  } catch {
    // The reveal still works when Telegram or the browser blocks session storage.
  }
}

export function AnimatedHeading({ children, className, onceKey }: { children: string; className?: string; onceKey?: string }) {
  const ref = useRef<HTMLHeadingElement>(null);
  const shouldAnimate = useRef<boolean | null>(null);
  if (shouldAnimate.current === null) shouldAnimate.current = !onceKey || !headingAnimationPlayed(onceKey);

  useEffect(() => {
    const element = ref.current;
    if (!element) return;
    if (!shouldAnimate.current) return;
    const reveal = () => {
      element.dataset.revealed = "true";
      if (onceKey) rememberHeadingAnimation(onceKey);
    };
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches || !("IntersectionObserver" in window)) {
      reveal();
      return;
    }
    const observer = new IntersectionObserver(([entry]) => {
      if (!entry?.isIntersecting) return;
      reveal();
      observer.disconnect();
    }, { threshold: 0.2 });
    observer.observe(element);
    return () => observer.disconnect();
  }, [children, onceKey]);

  let order = 0;
  const words = children.match(/\S+\s*/gu) || [children];
  return (
    <h1 aria-label={children} className={["serega-gentle", shouldAnimate.current ? "" : "serega-gentle--static", className].filter(Boolean).join(" ")} ref={ref}>
      {words.map((word, wordIndex) => (
        <span aria-hidden="true" className="serega-gentle__word" key={`${word}-${wordIndex}`}>
          {headingGraphemes(word).map((unit) => {
            const unitOrder = order++;
            return <span className="serega-gentle__unit" key={`${unit}-${unitOrder}`} style={{ "--serega-order": unitOrder } as CSSProperties}>{unit}</span>;
          })}
        </span>
      ))}
    </h1>
  );
}

const dateFormatter = new Intl.DateTimeFormat("ru-RU", {
  weekday: "short",
  day: "numeric",
  month: "short"
});

const timeFormatter = new Intl.DateTimeFormat("ru-RU", {
  hour: "2-digit",
  minute: "2-digit"
});

export function formatEventDate(value?: string | null): string {
  if (!value) return "Дата уточняется";
  return dateFormatter.format(new Date(value)).replace(".", "");
}

export function formatEventTime(value?: string | null): string {
  return value ? timeFormatter.format(new Date(value)) : "";
}

export function formatDateTime(value?: string | null): string {
  return value ? `${formatEventDate(value)}, ${formatEventTime(value)}` : "Дата уточняется";
}

export function progressStyle(value: number): CSSProperties {
  return { "--progress": `${Math.min(100, Math.max(0, value))}%` } as CSSProperties;
}

export const applicationLabels: Record<string, string> = {
  approved: "Участие подтверждено",
  rejected: "Заявка отклонена администратором",
  submitted: "Заявка на рассмотрении",
  waitlisted: "В листе ожидания",
  withdrawn: "Заявка отозвана"
};

export function registrationDeclineLabel(approvalRequired?: boolean): string {
  return approvalRequired === undefined ? "Отклонена самим участником"
    : approvalRequired ? "Заявка отклонена самим участником" : "Регистрация отклонена участником";
}

export const statusLabels: Record<string, string> = {
  accepted: "В работе",
  active: "Идёт сейчас",
  approved: "Подтверждено",
  archived: "В архиве",
  cancelled: "Отменено",
  closed: "Закрыто",
  completed: "Завершено",
  completed_with_errors: "Завершено с ошибками",
  draft: "Черновик",
  failed: "Ошибка",
  in_progress: "В работе",
  matching: "Подбираем",
  moved: "Перенесено",
  open: "Открыто",
  pending: "Ожидает",
  published: "Опубликовано",
  queued: "Ожидает отправки",
  rejected: "Отклонено",
  revoked: "Отменено",
  scheduled: "Запланировано",
  submitted: "Новая заявка",
  waitlisted: "Лист ожидания",
  withdrawn: "Отозвано",
  contacted: "Контакт передан"
};

export function statusTone(status: string): "accent" | "danger" | "neutral" | "success" | "warning" {
  if (["active", "approved", "completed", "confirmed", "open", "published"].includes(status)) return "success";
  if (["cancelled", "failed", "rejected", "revoked"].includes(status)) return "danger";
  if (["moved", "pending", "queued", "submitted", "waitlisted"].includes(status)) return "warning";
  return "neutral";
}
