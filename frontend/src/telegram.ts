export interface TelegramWebApp {
  initData: string;
  initDataUnsafe: {
    start_param?: string;
  };
  colorScheme: "light" | "dark";
  platform?: string;
  version?: string;
  themeParams: Record<string, string>;
  ready(): void;
  expand(): void;
  close(): void;
  setHeaderColor?(color: string): void;
  setBackgroundColor?(color: string): void;
  setBottomBarColor?(color: string): void;
  openLink(url: string, options?: { try_instant_view?: boolean }): void;
  openTelegramLink?(url: string): void;
  downloadFile?(
    params: { url: string; file_name: string },
    callback?: (accepted: boolean) => void,
  ): void;
  showAlert(message: string, callback?: () => void): void;
  showConfirm?(message: string, callback?: (confirmed: boolean) => void): void;
  isVersionAtLeast?(version: string): boolean;
  showScanQrPopup(
    params: { text?: string },
    callback: (value: string) => boolean | void
  ): void;
  closeScanQrPopup(): void;
  HapticFeedback?: {
    notificationOccurred(type: "error" | "success" | "warning"): void;
    impactOccurred(style: "light" | "medium" | "heavy"): void;
    selectionChanged?(): void;
  };
  BackButton?: {
    show(): void;
    hide(): void;
    onClick(callback: () => void): void;
    offClick(callback: () => void): void;
  };
}

declare global {
  interface Window {
    Telegram?: {
      WebApp: TelegramWebApp;
    };
    __ITAM_BOOT_TIMINGS__?: {
      appStartedAt?: number;
      readyAt?: number;
    };
  }
}

export function telegram(): TelegramWebApp | undefined {
  return window.Telegram?.WebApp;
}

export function telegramSupports(version: string, app = telegram()): boolean {
  return Boolean(app && (!app.isVersionAtLeast || app.isVersionAtLeast(version)));
}

export function hapticNotification(type: "error" | "success" | "warning"): void {
  if (telegramSupports("6.1")) telegram()?.HapticFeedback?.notificationOccurred(type);
}

export function hapticImpact(style: "light" | "medium" | "heavy" = "light"): void {
  if (telegramSupports("6.1")) telegram()?.HapticFeedback?.impactOccurred(style);
}

export function hapticSelection(): void {
  if (telegramSupports("6.1")) telegram()?.HapticFeedback?.selectionChanged?.();
}

interface BackButtonEntry {
  handler: () => void;
  webApp: TelegramWebApp;
}

const backButtonStack: BackButtonEntry[] = [];

export function acquireTelegramBackButton(
  handler: () => void,
  webApp = telegram(),
): () => void {
  if (!webApp?.BackButton || !telegramSupports("6.1", webApp)) {
    return () => {};
  }
  const previous = backButtonStack[backButtonStack.length - 1];
  if (previous) {
    previous.webApp.BackButton?.offClick(previous.handler);
  }
  const entry: BackButtonEntry = { handler, webApp };
  backButtonStack.push(entry);
  webApp.BackButton.show();
  webApp.BackButton.onClick(handler);

  let released = false;
  return () => {
    if (released) return;
    released = true;
    const index = backButtonStack.lastIndexOf(entry);
    const wasTop = index === backButtonStack.length - 1;
    if (index >= 0) {
      backButtonStack.splice(index, 1);
    }
    webApp.BackButton?.offClick(handler);
    if (!wasTop) return;
    const nextTop = backButtonStack[backButtonStack.length - 1];
    if (nextTop) {
      nextTop.webApp.BackButton?.show();
      nextTop.webApp.BackButton?.onClick(nextTop.handler);
    } else {
      webApp.BackButton?.hide();
    }
  };
}

export function confirmAction(message: string): Promise<boolean> {
  const webApp = telegram();
  if (webApp?.initData && webApp.showConfirm && telegramSupports("6.2", webApp)) {
    return new Promise<boolean>((resolve) => {
      try {
        webApp.showConfirm!(message, (confirmed) => resolve(Boolean(confirmed)));
      } catch {
        resolve(window.confirm(message));
      }
    });
  }
  return Promise.resolve(window.confirm(message));
}

export function launchCheckInToken(): string | undefined {
  const startParam = telegram()?.initDataUnsafe.start_param;
  if (startParam?.startsWith("checkin_")) {
    return startParam.slice("checkin_".length);
  }
  const queryToken = new URLSearchParams(window.location.search).get("checkin");
  return queryToken ?? undefined;
}

export function launchEventId(): number | undefined {
  const startParam = telegram()?.initDataUnsafe.start_param
    || new URLSearchParams(window.location.search).get("tgWebAppStartParam")
    || undefined;
  const rawValue = startParam?.startsWith("event_")
    ? startParam.slice("event_".length)
    : startParam?.startsWith("apply_")
      ? startParam.slice("apply_".length)
    : new URLSearchParams(window.location.search).get("event") || undefined;
  if (!rawValue) return undefined;
  const value = Number(rawValue);
  return Number.isSafeInteger(value) && value > 0 ? value : undefined;
}

export function launchApplicationEventId(): number | undefined {
  const startParam = telegram()?.initDataUnsafe.start_param
    || new URLSearchParams(window.location.search).get("tgWebAppStartParam")
    || undefined;
  if (!startParam?.startsWith("apply_")) return undefined;
  const value = Number(startParam.slice("apply_".length));
  return Number.isSafeInteger(value) && value > 0 ? value : undefined;
}

export function launchArticleId(): number | undefined {
  const startParam = telegram()?.initDataUnsafe.start_param;
  const rawValue = startParam?.startsWith("article_")
    ? startParam.slice("article_".length)
    : new URLSearchParams(window.location.search).get("article") || undefined;
  if (!rawValue) return undefined;
  const value = Number(rawValue);
  return Number.isSafeInteger(value) && value > 0 ? value : undefined;
}

export function launchFeedbackEventId(): number | undefined {
  const startParam = telegram()?.initDataUnsafe?.start_param || new URLSearchParams(window.location.search).get("tgWebAppStartParam");
  const rawValue = startParam?.startsWith("feedback_") ? startParam.slice(9) : new URLSearchParams(window.location.search).get("feedback_event");
  if (!rawValue) return undefined;
  const value = Number(rawValue);
  return Number.isSafeInteger(value) && value > 0 ? value : undefined;
}

export interface LaunchAttribution {
  [key: string]: string | undefined;
  source?: string;
  medium?: string;
  attribution_campaign?: string;
  content?: string;
  delivery_id?: string;
}

const attributionCode = /^[a-z0-9][a-z0-9_.:-]{0,95}$/;

function safeAttributionValue(value: string | null, maxLength: number): string | undefined {
  if (!value) return undefined;
  const normalized = value.trim().toLowerCase().slice(0, maxLength);
  return attributionCode.test(normalized) ? normalized : undefined;
}

export function launchAttribution(): LaunchAttribution {
  const params = new URLSearchParams(window.location.search);
  return {
    source: safeAttributionValue(params.get("source"), 64),
    medium: safeAttributionValue(params.get("medium"), 64),
    attribution_campaign: safeAttributionValue(params.get("campaign"), 96),
    content: safeAttributionValue(params.get("content"), 96),
    delivery_id: safeAttributionValue(params.get("delivery"), 128)
  };
}

export function parseScannedToken(value: string): string | undefined {
  if (value.startsWith("itam-checkin:")) {
    return value.slice("itam-checkin:".length);
  }
  try {
    const url = new URL(value);
    return url.searchParams.get("checkin") ?? undefined;
  } catch {
    return undefined;
  }
}
