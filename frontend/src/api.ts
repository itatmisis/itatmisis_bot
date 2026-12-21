import type {
  AttendanceResult,
  Application,
  ApplicationFormOptions,
  EventDetails,
  EventSummary,
  KnowledgeArticle,
  KnowledgeArticleSummary,
  KnowledgeSection,
  Mentor,
  MentorSummary,
  MentorshipRequest,
  MyActivity,
  PrivacyRequest,
  UserFeedback,
  EventFeedbackRatings,
  User,
  PublicMemberSummary,
  PublicMemberProfile,
  PublicAchievement,
  CollaborationFacets,
  ClubPageMember,
  PersonalDataConsentStatus,
  OnboardingProgress,
  Series,
} from "./types";
import type { PreparedDownload } from "./downloads";
import { adminActionErrorProperties } from "./admin/errorTelemetry";

export type CacheInvalidationMode = "invalidate" | "clear";
export type CacheInvalidator = (mode: CacheInvalidationMode) => void;

let token: string | undefined;
export function getSessionToken(): string | undefined { return token; }
export const apiBase = (import.meta.env.VITE_API_BASE_URL || "").replace(/\/$/, "");
const getCache = new Map<string, { expiresAt: number; promise: Promise<unknown> }>();
const cacheInvalidators = new Set<CacheInvalidator>();

export function registerCacheInvalidator(listener: CacheInvalidator): () => void {
  cacheInvalidators.add(listener);
  return () => {
    cacheInvalidators.delete(listener);
  };
}

function notifyCacheInvalidators(mode: CacheInvalidationMode): void {
  for (const listener of cacheInvalidators) {
    try {
      listener(mode);
    } catch {
      // Cache listeners must never break API requests.
    }
  }
}

export function clearGetCache(): void {
  getCache.clear();
  notifyCacheInvalidators("invalidate");
}

export function requestHeaders(initial?: HeadersInit): Headers {
  const headers = new Headers(initial);
  const clientRequestId = window.__ITAM_CLIENT_REQUEST_ID__;
  if (clientRequestId && /^[A-Za-z0-9._:-]{1,64}$/.test(clientRequestId)) {
    headers.set("X-Client-Request-ID", clientRequestId);
  }
  return headers;
}

export class ApiError extends Error {
  readonly status: number;
  readonly code?: string;
  readonly occurrenceId?: number;

  constructor(
    message: string,
    status: number,
    code?: string,
    occurrenceId?: number,
  ) {
    super(message);
    this.status = status;
    this.code = code;
    this.occurrenceId = occurrenceId;
  }
}

export interface BootstrapSession {
  user: User;
  events: EventSummary[];
  applications: Application[];
  bootstrap_errors: string[];
}

function reportAdminActionError(path: string, status: number | null): void {
  const properties = adminActionErrorProperties(path, status);
  if (properties) void api.track("admin_action_error", undefined, undefined, { properties });
}

async function trackedFetch(path: string, options: RequestInit): Promise<Response> {
  let response: Response;
  try {
    response = await fetch(`${apiBase}${path}`, options);
  } catch (error) {
    const aborted = options.signal?.aborted ||
      (error instanceof Error && error.name === "AbortError");
    if (!aborted) reportAdminActionError(path, null);
    throw error;
  }
  if (!response.ok) reportAdminActionError(path, response.status);
  return response;
}

export async function request<T>(path: string, options: RequestInit = {}): Promise<T> {
  const method = (options.method ?? "GET").toUpperCase();
  const headers = requestHeaders(options.headers);
  if (token) headers.set("Authorization", `Bearer ${token}`);
  if (options.body && !headers.has("Content-Type")) headers.set("Content-Type", "application/json");
  const response = await trackedFetch(path, { ...options, headers });
  if (!response.ok) {
    let message = `Ошибка ${response.status}`;
    let code: string | undefined;
    let occurrenceId: number | undefined;
    try {
      const payload = (await response.json()) as { detail?: string; code?: string; occurrence_id?: number };
      if (typeof payload.detail === "string") message = payload.detail;
      if (typeof payload.code === "string" && /^[a-z0-9_]{1,64}$/.test(payload.code)) code = payload.code;
      if (Number.isSafeInteger(payload.occurrence_id) && payload.occurrence_id! > 0) occurrenceId = payload.occurrence_id;
    } catch {
      // The status remains useful when an upstream returns non-JSON.
    }
    throw new ApiError(message, response.status, code, occurrenceId);
  }
  if (
    method !== "GET"
    && path !== "/api/v1/analytics/events"
    && !path.startsWith("/api/v1/me/onboarding/article-views/")
  ) {
    clearGetCache();
  }
  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

async function checkInRequest(checkInToken: string): Promise<AttendanceResult> {
  const controller = new AbortController();
  const timeout = window.setTimeout(() => controller.abort(), 12000);
  try {
    return await request<AttendanceResult>("/api/v1/attendance/check-in", {
      method: "POST", body: JSON.stringify({ token: checkInToken }), signal: controller.signal,
    });
  } finally {
    window.clearTimeout(timeout);
  }
}

export async function downloadCsv(path: string, errorMessage: string): Promise<Blob> {
  const headers = requestHeaders();
  if (token) headers.set("Authorization", `Bearer ${token}`);
  const response = await trackedFetch(path, { headers });
  if (!response.ok) throw new ApiError(errorMessage, response.status);
  return response.blob();
}

export function cachedRequest<T>(path: string, ttlMs = 30_000): Promise<T> {
  const current = getCache.get(path);
  if (current && current.expiresAt > Date.now()) return current.promise as Promise<T>;
  const promise = request<T>(path).catch((error) => {
    if (getCache.get(path)?.promise === promise) getCache.delete(path);
    throw error;
  });
  getCache.set(path, { expiresAt: Date.now() + ttlMs, promise });
  return promise;
}

export async function authenticate(
  initData: string,
  personalDataConsent = false,
  signal?: AbortSignal
): Promise<BootstrapSession> {
  const session = await request<BootstrapSession & { token: string }>("/api/v1/auth/telegram", {
    method: "POST",
    signal,
    body: JSON.stringify({
      init_data: initData,
      ...(personalDataConsent ? { personal_data_consent: true } : {})
    })
  });
  token = session.token;
  getCache.clear();
  notifyCacheInvalidators("clear");
  return {
    user: session.user,
    events: session.events,
    applications: session.applications,
    bootstrap_errors: session.bootstrap_errors
  };
}

export async function resumeCmsSession(signal?: AbortSignal): Promise<User> {
  token = undefined;
  getCache.clear();
  notifyCacheInvalidators("clear");
  return request<User>("/api/v1/auth/me", { signal });
}

export const api = {
  acceptPersonalDataConsent: () =>
    request<PersonalDataConsentStatus>("/api/v1/me/personal-data-consent", {
      method: "POST",
      body: JSON.stringify({ accepted: true })
    }),
  events: () => request<EventSummary[]>("/api/v1/events"),
  event: (id: number, signal?: AbortSignal) => request<EventDetails>(`/api/v1/events/${id}`, { signal }),
  prepareEventCalendar: (eventId: number, occurrenceId: number, signal?: AbortSignal) =>
    request<PreparedDownload & { preview_url?: string }>(
      `/api/v1/events/${eventId}/occurrences/${occurrenceId}/calendar`,
      { method: "POST", signal },
    ),
  plan: (occurrenceId: number, planned: boolean) =>
    request<void>(`/api/v1/occurrences/${occurrenceId}/plan`, {
      method: planned ? "PUT" : "DELETE"
    }),
  sections: () => cachedRequest<KnowledgeSection[]>("/api/v1/knowledge/sections"),
  articles: (section?: string, query?: string) => {
    const params = new URLSearchParams();
    if (section) params.set("section", section);
    if (query) params.set("query", query);
    const path = `/api/v1/knowledge/articles${params.size ? `?${params}` : ""}`;
    return cachedRequest<KnowledgeArticleSummary[]>(path, 60_000);
  },
  article: (id: number) => cachedRequest<KnowledgeArticle>(`/api/v1/knowledge/articles/${id}`, 60_000),
  articleBySlug: (slug: string) =>
    request<KnowledgeArticle>(`/api/v1/knowledge/article-by-slug/${encodeURIComponent(slug)}`),
  mentors: (query?: string, specialty?: string) => {
    const params = new URLSearchParams();
    if (query) params.set("query", query);
    if (specialty) params.set("specialty", specialty);
    const path = `/api/v1/mentors${params.size ? `?${params}` : ""}`;
    return cachedRequest<MentorSummary[]>(path, 60_000);
  },
  mentor: (id: number) => cachedRequest<Mentor>(`/api/v1/mentors/${id}`, 60_000),
  mentorshipRequests: () => cachedRequest<MentorshipRequest[]>("/api/v1/me/mentorship/requests", 30_000),
  submitMentorshipRequest: (payload: Record<string, unknown>) =>
    request<MentorshipRequest>("/api/v1/mentorship/requests", {
      method: "POST",
      body: JSON.stringify(payload)
    }),
  withdrawMentorshipRequest: (requestId: number) =>
    request<void>(`/api/v1/me/mentorship/requests/${requestId}`, { method: "DELETE" }),
  subscribe: (targetType: string, targetId: number, subscribed: boolean) =>
    request<void>(`/api/v1/subscriptions/${targetType}/${targetId}`, {
      method: subscribed ? "PUT" : "DELETE"
    }),
  series: () => cachedRequest<Series[]>("/api/v1/series"),
  activity: (signal?: AbortSignal) => request<MyActivity>("/api/v1/me/activity", { signal }),
  appealOccurrences: (days = 60, signal?: AbortSignal) =>
    request<EventSummary[]>(`/api/v1/me/appeal-occurrences?days=${days}`, { signal }),
  myAchievements: () => request<PublicAchievement[]>("/api/v1/me/achievements"),
  updateProfile: (payload: Record<string, unknown>) =>
    request<User["profile"]>("/api/v1/me/profile", {
      method: "PATCH",
      body: JSON.stringify(payload)
    }),
  decideProfileVisibility: (publicProfile: boolean) =>
    request<User["profile"]>("/api/v1/me/profile/visibility", {
      method: "POST",
      body: JSON.stringify({ public_profile: publicProfile })
    }),
  recordOnboardingArticleView: (articleId: number) =>
    request<OnboardingProgress | null>(`/api/v1/me/onboarding/article-views/${articleId}`, {
      method: "POST"
    }),
  members: (query = "", lookingFor = "", canHelpWith = "") => {
    const params = new URLSearchParams();
    if (query) params.set("query", query);
    if (lookingFor) params.set("looking_for", lookingFor);
    if (canHelpWith) params.set("can_help_with", canHelpWith);
    return request<PublicMemberSummary[]>(`/api/v1/members${params.size ? `?${params}` : ""}`);
  },
  memberFacets: () => cachedRequest<CollaborationFacets>("/api/v1/members/facets", 60_000),
  member: (userId: number) =>
    request<PublicMemberProfile>(`/api/v1/members/${userId}`),
  clubMembers: (clubId: number) =>
    cachedRequest<ClubPageMember[]>(`/api/v1/clubs/${clubId}/members`, 60_000),
  privacyRequests: () => request<PrivacyRequest[]>("/api/v1/me/privacy-requests"),
  createPrivacyRequest: (requestType: string, subjectId?: number, requestMessage = "") =>
    request<PrivacyRequest>("/api/v1/me/privacy-requests", {
      method: "POST",
      body: JSON.stringify({ request_type: requestType, subject_id: subjectId || null, request_message: requestMessage })
    }),
  submitFeedback: (feedbackType: UserFeedback["feedback_type"], message: string, eventId?: number, ratings?: EventFeedbackRatings) =>
    request<UserFeedback>("/api/v1/me/feedback", {
      method: "POST",
      body: JSON.stringify({ feedback_type: feedbackType, message, event_id: eventId || null, ratings })
    }),
  checkIn: checkInRequest,
  applicationFormOptions: (eventId: number) =>
    request<ApplicationFormOptions>(`/api/v1/events/${eventId}/application-form-options`),
  apply: (eventId: number, answers: Record<string, string> = {}, note = "") =>
    request<Application>(`/api/v1/events/${eventId}/applications`, {
      method: "POST",
      body: JSON.stringify({ note, answers })
    }),
  updateApplication: (applicationId: number, answers: Record<string, string>, note = "") =>
    request<Application>(`/api/v1/me/applications/${applicationId}`, {
      method: "PATCH",
      body: JSON.stringify({ note, answers })
    }),
  withdrawApplication: (applicationId: number) =>
    request<void>(`/api/v1/applications/${applicationId}`, { method: "DELETE" }),
  createTeam: (eventId: number, name: string, note = "", answers: Record<string, string> = {}) =>
    request<import("./types").TeamApplication>(`/api/v1/events/${eventId}/teams`, {
      method: "POST",
      body: JSON.stringify({ name, note, answers })
    }),
  applications: () => request<Application[]>("/api/v1/me/applications"),
  track: (
    eventName: string,
    entityType?: string,
    entityId?: number | string,
    options: Record<string, unknown> = {}
  ) =>
    request<void>("/api/v1/analytics/events", {
      method: "POST",
      body: JSON.stringify({
        event_name: eventName,
        schema_version: 1,
        entity_type: entityType,
        entity_id: entityId === undefined ? null : String(entityId),
        properties: {},
        ...options
      })
    }).catch(() => undefined)
};
