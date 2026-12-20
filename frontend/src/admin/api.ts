import type {
  AchievementAward,
  AchievementDefinition,
  AdminClubPageMember,
  AdminMentorshipRequest,
  AdminUserSummary,
  AnalyticsSummary,
  Application,
  AttendanceDisplayLink,
  AttendanceRecord,
  AttendanceResult,
  AttendanceSession,
  AttributionCatalog,
  BroadcastPreview,
  BroadcastSummary,
  BroadcastTestGroup,
  Campaign,
  CheckinSchedule,
  ClubMemberCandidate,
  ConsultantDashboard,
  CoworkingAdminState,
  EventAwardPreview,
  EventDetails,
  EventPlan,
  EventRegistrationExport,
  EventRegistrationSummary,
  EventSummary,
  KnowledgeArticle,
  KnowledgeArticleSummary,
  KnowledgeSection,
  Mentor,
  MentorSummary,
  MentorshipProgramSettings,
  Occurrence,
  OnboardingAdminDashboard,
  PreparedOnboardingStands,
  PrivacyRequest,
  ProgramPublicationResult,
  QrChallenge,
  RoleReviewStatus,
  ScheduledCheckin,
  Series,
  Team,
  TeamApplication,
  UserFeedback,
  UserLookup,
} from "../types";
import type { PreparedDownload } from "../downloads";
import {
  api,
  apiBase,
  ApiError,
  cachedRequest,
  downloadCsv,
  getSessionToken,
  request,
  requestHeaders,
} from "../api";

export { ApiError };

export interface RegistrationConfirmationOverview {
  eligible_recipients: number;
  latest: {
    scheduled_at: string;
    status: string;
    recipient_count: number;
    sent_count: number;
    failed_count: number;
    confirmed: number;
    declined: number;
  } | null;
}

export const adminApi = {
  track: api.track,
  consultantDashboard: (signal: AbortSignal) =>
    request<ConsultantDashboard>("/api/v1/admin/analytics/consultant", { cache: "no-store", signal }),
  adminSections: () => cachedRequest<KnowledgeSection[]>("/api/v1/admin/knowledge/sections"),
  mentors: (query?: string, specialty?: string, admin = false) => {
    const params = new URLSearchParams();
    if (query) params.set("query", query);
    if (specialty) params.set("specialty", specialty);
    const path = `${admin ? "/api/v1/admin/mentors" : "/api/v1/mentors"}${params.size ? `?${params}` : ""}`;
    return admin ? request<MentorSummary[]>(path) : cachedRequest<MentorSummary[]>(path, 60_000);
  },
  adminPrivacyRequests: () =>
    request<PrivacyRequest[]>("/api/v1/admin/privacy-requests"),
  reviewPrivacyRequest: (requestId: number, payload: Record<string, unknown>) =>
    request<PrivacyRequest>(`/api/v1/admin/privacy-requests/${requestId}`, {
      method: "PATCH",
      body: JSON.stringify(payload)
    }),
  adminFeedback: () => request<UserFeedback[]>("/api/v1/admin/feedback"),
  reviewFeedback: (feedbackId: number, payload: Record<string, unknown>) =>
    request<UserFeedback>(`/api/v1/admin/feedback/${feedbackId}`, {
      method: "PATCH",
      body: JSON.stringify(payload)
    }),
  adminEvents: () => cachedRequest<EventSummary[]>("/api/v1/admin/events", 15_000),
  adminOnboarding: () =>
    request<OnboardingAdminDashboard | null>("/api/v1/admin/onboarding"),
  updateOnboarding: (challengeId: number, payload: Record<string, unknown>) =>
    request<OnboardingAdminDashboard>(`/api/v1/admin/onboarding/${challengeId}`, {
      method: "PATCH",
      body: JSON.stringify(payload)
    }),
  prepareOnboardingStands: (challengeId: number, payload: Record<string, unknown>) =>
    request<PreparedOnboardingStands>(`/api/v1/admin/onboarding/${challengeId}/stands/prepare`, {
      method: "POST",
      body: JSON.stringify(payload)
    }),
  issueOnboardingReward: (challengeId: number, userId: number) =>
    request<void>(`/api/v1/admin/onboarding/${challengeId}/participants/${userId}/reward`, {
      method: "POST"
    }),
  revokeOnboardingReward: (challengeId: number, userId: number) =>
    request<void>(`/api/v1/admin/onboarding/${challengeId}/participants/${userId}/reward`, {
      method: "DELETE"
    }),
  attributionCatalog: () =>
    cachedRequest<AttributionCatalog>("/api/v1/admin/attribution/catalog"),
  createOrganizationUnit: (payload: Record<string, unknown>) =>
    request<AttributionCatalog["units"][number]>("/api/v1/admin/attribution/units", {
      method: "POST",
      body: JSON.stringify(payload)
    }),
  createPartner: (payload: Record<string, unknown>) =>
    request<AttributionCatalog["partners"][number]>("/api/v1/admin/attribution/partners", {
      method: "POST",
      body: JSON.stringify(payload)
    }),
  backfillAttribution: (items: Array<Record<string, unknown>>) =>
    request<{ updated: number; entity_ids: number[] }>("/api/v1/admin/attribution/backfill", {
      method: "POST",
      body: JSON.stringify({ items })
    }),
  createEvent: (payload: Record<string, unknown>) =>
    request<EventDetails>("/api/v1/admin/events", {
      method: "POST",
      body: JSON.stringify(payload)
    }),
  adminEvent: (eventId: number) =>
    request<EventDetails>(`/api/v1/admin/events/${eventId}`),
  eventPlans: (eventId: number) =>
    request<EventPlan[]>(`/api/v1/admin/events/${eventId}/plans`),
  exportEventPlans: (eventId: number, format: "csv" | "xlsx", filters: { occurrenceId: string; query: string }) => {
    const params = new URLSearchParams();
    if (filters.occurrenceId) params.set("occurrence_id", filters.occurrenceId);
    if (filters.query.trim()) params.set("query", filters.query.trim());
    return downloadCsv(`/api/v1/admin/events/${eventId}/plans.${format}?${params}`, "Не удалось выгрузить список");
  },
  eventRegistrationLink: (eventId: number) =>
    request<{ url: string }>(`/api/v1/admin/events/${eventId}/registration-link`),
  updateEvent: (eventId: number, payload: Record<string, unknown>) =>
    request<EventDetails>(`/api/v1/admin/events/${eventId}`, {
      method: "PATCH",
      body: JSON.stringify(payload)
    }),
  deleteEvent: (eventId: number) =>
    request<void>(`/api/v1/admin/events/${eventId}`, { method: "DELETE" }),
  createOccurrence: (eventId: number, payload: Record<string, unknown>) =>
    request<Occurrence>(`/api/v1/admin/events/${eventId}/occurrences`, {
      method: "POST",
      body: JSON.stringify(payload)
    }),
  updateOccurrence: (
    occurrenceId: number,
    payload: Record<string, unknown>,
    notifySubscribers = true
  ) =>
    request(`/api/v1/admin/occurrences/${occurrenceId}?notify_subscribers=${notifySubscribers}`, {
      method: "PATCH",
      body: JSON.stringify(payload)
    }),
  campaigns: (admin = false) =>
    cachedRequest<Campaign[]>(admin ? "/api/v1/admin/campaigns" : "/api/v1/campaigns"),
  createCampaign: (payload: Record<string, unknown>) =>
    request<Campaign>("/api/v1/admin/campaigns", {
      method: "POST",
      body: JSON.stringify(payload)
    }),
  updateCampaign: (campaignId: number, payload: Record<string, unknown>) =>
    request<Campaign>(`/api/v1/admin/campaigns/${campaignId}`, {
      method: "PATCH",
      body: JSON.stringify(payload)
    }),
  publishCampaignProgram: (campaignId: number) =>
    request<ProgramPublicationResult<Campaign>>(`/api/v1/admin/campaigns/${campaignId}/publish-program`, {
      method: "POST"
    }),
  series: (admin = false) =>
    cachedRequest<Series[]>(admin ? "/api/v1/admin/series" : "/api/v1/series"),
  createSeries: (payload: Record<string, unknown>) =>
    request<Series>("/api/v1/admin/series", {
      method: "POST",
      body: JSON.stringify(payload)
    }),
  updateSeries: (seriesId: number, payload: Record<string, unknown>) =>
    request<Series>(`/api/v1/admin/series/${seriesId}`, {
      method: "PATCH",
      body: JSON.stringify(payload)
    }),
  publishSeriesProgram: (seriesId: number) =>
    request<ProgramPublicationResult<Series>>(`/api/v1/admin/series/${seriesId}/publish-program`, {
      method: "POST"
    }),
  analytics: (campaignId?: number) =>
    request<AnalyticsSummary>(
      `/api/v1/admin/analytics/summary${campaignId ? `?campaign_id=${campaignId}` : ""}`
    ),
  analyticsCsv: async (
    campaignId?: number,
    filters: Record<string, string | number | undefined> = {}
  ) => {
    const headers = requestHeaders();
    const token = getSessionToken();
    if (token) headers.set("Authorization", `Bearer ${token}`);
    const params = new URLSearchParams();
    if (campaignId) params.set("campaign_id", String(campaignId));
    Object.entries(filters).forEach(([key, value]) => {
      if (value !== undefined && value !== "") params.set(key, String(value));
    });
    const query = params.size ? `?${params}` : "";
    const response = await fetch(`${apiBase}/api/v1/admin/analytics/events.csv${query}`, { headers });
    if (!response.ok) throw new ApiError("Не удалось выгрузить CSV", response.status);
    return response.blob();
  },
  openAttendanceSession: (occurrenceId: number) =>
    request<AttendanceSession>(`/api/v1/admin/occurrences/${occurrenceId}/attendance-sessions`, {
      method: "POST",
      body: JSON.stringify({ duration_seconds: 14400 })
    }),
  openSession: (occurrenceId: number) =>
    request<AttendanceSession | null>(`/api/v1/admin/occurrences/${occurrenceId}/attendance-session`),
  challenge: (sessionId: number, signal?: AbortSignal) =>
    request<QrChallenge>(`/api/v1/admin/attendance-sessions/${sessionId}/challenge`, { signal }),
  scheduledCheckins: (id: number) =>
    request<ScheduledCheckin[]>(`/api/v1/admin/occurrences/${id}/scheduled-checkins`),
  saveScheduledCheckin: (id: number, key: string, schedule: CheckinSchedule) =>
    request<void>(`/api/v1/admin/occurrences/${id}/scheduled-checkins/${key}`, {
      method: "PUT", body: JSON.stringify(schedule),
    }),
  removeScheduledCheckin: (id: number, key: string) =>
    request<void>(`/api/v1/admin/occurrences/${id}/scheduled-checkins/${key}`, { method: "DELETE" }),
  attendanceDisplayLink: (occurrenceId: number) =>
    request<AttendanceDisplayLink | null>(`/api/v1/admin/occurrences/${occurrenceId}/attendance-display-link`),
  createAttendanceDisplayLink: (occurrenceId: number, expiresAt: string) =>
    request<AttendanceDisplayLink>(`/api/v1/admin/occurrences/${occurrenceId}/attendance-display-link`, {
      method: "POST",
      body: JSON.stringify({ expires_at: expiresAt })
    }),
  revokeAttendanceDisplayLink: (occurrenceId: number) =>
    request<void>(`/api/v1/admin/occurrences/${occurrenceId}/attendance-display-link`, {
      method: "DELETE"
    }),
  closeAttendanceSession: (sessionId: number) =>
    request<void>(`/api/v1/admin/attendance-sessions/${sessionId}`, { method: "DELETE" }),
  attendance: (occurrenceId: number) =>
    request<AttendanceRecord[]>(`/api/v1/admin/occurrences/${occurrenceId}/attendance`),
  prepareAttendanceExport: (
    scope: "occurrence" | "event" | "series",
    resourceId: number,
    fileFormat: "csv" | "xlsx",
    layout: "records" | "matrix" = "records",
  ) => request<PreparedDownload>("/api/v1/admin/attendance-exports", {
    method: "POST",
    body: JSON.stringify({ scope, resource_id: resourceId, file_format: fileFormat, ...(layout === "matrix" ? { layout } : {}) }),
  }),
  attendanceCsv: (occurrenceId: number) =>
    downloadCsv(
      `/api/v1/admin/occurrences/${occurrenceId}/attendance.csv`,
      "Не удалось выгрузить посещения"
    ),
  searchUsers: (occurrenceId: number, query: string, signal?: AbortSignal) =>
    request<UserLookup[]>(
      `/api/v1/admin/occurrences/${occurrenceId}/users?query=${encodeURIComponent(query)}`,
      { signal }
    ),
  manualCheckIn: (occurrenceId: number, userId: number) =>
    request<AttendanceResult>(`/api/v1/admin/occurrences/${occurrenceId}/manual-check-in`, {
      method: "POST",
      body: JSON.stringify({ user_id: userId })
    }),
  revokeAttendance: (attendanceId: number, reason: string) =>
    request<void>(`/api/v1/admin/attendance/${attendanceId}/revoke`, {
      method: "POST",
      body: JSON.stringify({ reason })
    }),
  grantBonus: (occurrenceId: number, userId: number, points: number, reason: string) =>
    request(`/api/v1/admin/occurrences/${occurrenceId}/bonus`, {
      method: "POST",
      headers: { "Idempotency-Key": crypto.randomUUID() },
      body: JSON.stringify({ user_id: userId, points, reason })
    }),
  previewEventAward: (eventId: number, selection: { achievement_id: number; audience: "registered" | "attended" | "feedback"; reason: string }) =>
    request<EventAwardPreview>(`/api/v1/admin/events/${eventId}/achievement-preview`, { method: "POST", body: JSON.stringify(selection) }),
  confirmEventAward: (eventId: number, previewId: string) =>
    request<{ recipient_count: number; awarded: number; skipped: number }>(`/api/v1/admin/events/${eventId}/achievement-awards`, { method: "POST", body: JSON.stringify({ preview_id: previewId }) }),
  eventFeedbackLink: (eventId: number) =>
    request<{ url: string }>(`/api/v1/admin/events/${eventId}/feedback-link`),
  registrationConfirmation: (eventId: number, signal?: AbortSignal) =>
    request<RegistrationConfirmationOverview>(`/api/v1/admin/events/${eventId}/registration-confirmation`, { signal }),
  sendRegistrationConfirmation: (eventId: number, requestId: string, expectedRecipients: number) =>
    request<RegistrationConfirmationOverview>(`/api/v1/admin/events/${eventId}/registration-confirmation`, {
      method: "POST",
      body: JSON.stringify({ request_id: requestId, expected_recipients: expectedRecipients }),
    }),
  eventRegistrationSummary: (eventId: number) =>
    request<EventRegistrationSummary>(`/api/v1/admin/events/${eventId}/registrations`, { cache: "no-store" }),
  prepareEventRegistrationExport: (eventId: number) =>
    request<EventRegistrationExport>(`/api/v1/admin/events/${eventId}/registration-export`, { method: "POST", cache: "no-store" }),
  eventApplications: (eventId: number) =>
    request<Application[]>(`/api/v1/admin/events/${eventId}/applications`),
  eventFeedback: (eventId: number) =>
    request<UserFeedback[]>(`/api/v1/admin/events/${eventId}/feedback`),
  eventReportXlsx: (eventId: number) =>
    downloadCsv(
      `/api/v1/admin/events/${eventId}/report.xlsx`,
      "Не удалось выгрузить отчёт в Excel"
    ),
  eventApplicationsCsv: (eventId: number) =>
    downloadCsv(
      `/api/v1/admin/events/${eventId}/applications.csv`,
      "Не удалось выгрузить заявки"
    ),
  eventApplicationsXlsx: (eventId: number) =>
    downloadCsv(
      `/api/v1/admin/events/${eventId}/applications.xlsx`,
      "Не удалось выгрузить заявки в Excel"
    ),
  eventTeams: (eventId: number) =>
    request<Team[]>(`/api/v1/admin/events/${eventId}/teams`),
  organizerCreateTeam: (eventId: number, name: string, captainUserId: number) =>
    request<TeamApplication>(`/api/v1/admin/events/${eventId}/teams`, {
      method: "POST",
      body: JSON.stringify({ name, captain_user_id: captainUserId })
    }),
  addTeamMember: (teamId: number, userId: number) =>
    request<Team>(`/api/v1/admin/teams/${teamId}/members`, {
      method: "POST",
      body: JSON.stringify({ user_id: userId })
    }),
  reviewApplication: (applicationId: number, applicationStatus: string, message?: string) =>
    request<Application>(`/api/v1/admin/applications/${applicationId}`, {
      method: "PATCH",
      body: JSON.stringify({ status: applicationStatus, ...(message ? { message } : {}) })
    }),
  createArticle: (payload: Record<string, unknown>) =>
    request<KnowledgeArticle>("/api/v1/admin/knowledge/articles", {
      method: "POST",
      body: JSON.stringify(payload)
    }),
  updateArticle: (articleId: number, payload: Record<string, unknown>) =>
    request<KnowledgeArticle>(`/api/v1/admin/knowledge/articles/${articleId}`, {
      method: "PATCH",
      body: JSON.stringify(payload)
    }),
  uploadImage: (file: File) =>
    request<{ url: string; content_type: string; size_bytes: number }>("/api/v1/admin/media/images", {
      method: "POST",
      headers: { "Content-Type": file.type || "application/octet-stream" },
      body: file
    }),
  adminArticles: () =>
    cachedRequest<KnowledgeArticleSummary[]>("/api/v1/admin/knowledge/articles"),
  adminArticle: (articleId: number) =>
    request<KnowledgeArticle>(`/api/v1/admin/knowledge/articles/${articleId}`),
  adminClubMembers: (clubId: number) =>
    request<AdminClubPageMember[]>(`/api/v1/admin/clubs/${clubId}/members`),
  clubMemberCandidates: (query: string) =>
    request<ClubMemberCandidate[]>(`/api/v1/admin/clubs/users?query=${encodeURIComponent(query)}`),
  saveClubMember: (clubId: number, userId: number, title: string, sortOrder: number) =>
    request<AdminClubPageMember>(`/api/v1/admin/clubs/${clubId}/members/${userId}`, {
      method: "PUT",
      body: JSON.stringify({ user_id: userId, title, sort_order: sortOrder })
    }),
  removeClubMember: (clubId: number, userId: number) =>
    request<void>(`/api/v1/admin/clubs/${clubId}/members/${userId}`, { method: "DELETE" }),
  createMentor: (payload: Record<string, unknown>) =>
    request<Mentor>("/api/v1/admin/mentors", {
      method: "POST",
      body: JSON.stringify(payload)
    }),
  adminMentor: (mentorId: number) =>
    request<Mentor>(`/api/v1/admin/mentors/${mentorId}`),
  updateMentor: (mentorId: number, payload: Record<string, unknown>) =>
    request<Mentor>(`/api/v1/admin/mentors/${mentorId}`, {
      method: "PATCH",
      body: JSON.stringify(payload)
    }),
  mentorUsers: (query: string) =>
    request<UserLookup[]>(`/api/v1/admin/mentors/users?query=${encodeURIComponent(query)}`),
  adminMentorshipRequests: (status?: string) =>
    request<AdminMentorshipRequest[]>(`/api/v1/admin/mentorship/requests${status ? `?status=${encodeURIComponent(status)}` : ""}`),
  exportMentorshipRequestsCsv: () =>
    downloadCsv("/api/v1/admin/mentorship/requests.csv", "Не удалось выгрузить заявки"),
  exportMentorsCsv: () =>
    downloadCsv("/api/v1/admin/mentors.csv", "Не удалось выгрузить менторов"),
  exportMentorshipEventsCsv: () =>
    downloadCsv("/api/v1/admin/mentorship/events.csv", "Не удалось выгрузить аналитику менторства"),
  prepareMentorshipExport: (kind: "requests" | "mentors" | "events") =>
    request<PreparedDownload>(kind === "events" ? "/api/v1/admin/mentorship-exports" : "/api/v1/admin/mentorship/exports", {
      method: "POST",
      body: JSON.stringify({ kind }),
    }),
  reviewMentorshipRequest: (requestId: number, payload: Record<string, unknown>) =>
    request<AdminMentorshipRequest>(`/api/v1/admin/mentorship/requests/${requestId}`, {
      method: "PATCH",
      body: JSON.stringify(payload)
    }),
  mentorshipSettings: () =>
    request<MentorshipProgramSettings>("/api/v1/admin/mentorship/settings"),
  updateMentorshipSettings: (payload: Record<string, unknown>) =>
    request<MentorshipProgramSettings>("/api/v1/admin/mentorship/settings", {
      method: "PUT",
      body: JSON.stringify(payload)
    }),
  achievements: () =>
    request<AchievementDefinition[]>("/api/v1/admin/achievements?community_id=1"),
  createAchievement: (payload: Record<string, unknown>) =>
    request<AchievementDefinition>("/api/v1/admin/achievements", {
      method: "POST",
      body: JSON.stringify(payload)
    }),
  updateAchievement: (achievementId: number, payload: Record<string, unknown>) =>
    request<AchievementDefinition>(`/api/v1/admin/achievements/${achievementId}`, {
      method: "PATCH",
      body: JSON.stringify(payload)
    }),
  achievementUsers: (query: string) =>
    request<UserLookup[]>(`/api/v1/admin/achievements/users?query=${encodeURIComponent(query)}`),
  userAchievementAwards: (userId: number) =>
    request<AchievementAward[]>(`/api/v1/admin/achievements/users/${userId}/awards`),
  progressAchievement: (achievementId: number, userId: number, reason: string) =>
    request<AchievementAward>(`/api/v1/admin/achievements/${achievementId}/awards`, {
      method: "POST",
      body: JSON.stringify({ user_id: userId, reason })
    }),
  broadcasts: () => request<BroadcastSummary[]>("/api/v1/admin/broadcasts"),
  eventBroadcasts: (eventId: number) =>
    request<BroadcastSummary[]>(`/api/v1/admin/broadcasts/event/${eventId}`),
  broadcastTestGroups: () =>
    request<BroadcastTestGroup[]>("/api/v1/admin/broadcasts/test-groups"),
  createBroadcastTestGroup: (title: string, userIds: number[]) =>
    request<BroadcastTestGroup>("/api/v1/admin/broadcasts/test-groups", {
      method: "POST",
      body: JSON.stringify({ title, user_ids: userIds })
    }),
  broadcastTargets: () => request<{
    clubs: Array<{ id: number; title: string; legacy_key: string | null }>;
    events: Array<{ id: number; title: string; occurrences: Array<{ id: number; starts_at: string }> }>;
  }>("/api/v1/admin/broadcasts/targets"),
  broadcastPreflight: (audience: string, filters: Record<string, number | boolean | string> = {}) =>
    request<BroadcastPreview>("/api/v1/admin/broadcasts/preflight", {
      method: "POST",
      body: JSON.stringify({ audience, ...filters })
    }),
  testBroadcastToSelf: (message: string, disableNotification: boolean, groupId?: number) =>
    request<BroadcastSummary>("/api/v1/admin/broadcasts/test-self", {
      method: "POST",
      body: JSON.stringify({ message, disable_notification: disableNotification, group_id: groupId || null })
    }),
  createBroadcast: (payload: Record<string, unknown>) =>
    request<BroadcastSummary>("/api/v1/admin/broadcasts", {
      method: "POST",
      headers: { "Idempotency-Key": crypto.randomUUID() },
      body: JSON.stringify(payload)
    }),
  cancelBroadcast: (broadcastId: string) =>
    request<void>(`/api/v1/admin/broadcasts/${encodeURIComponent(broadcastId)}`, {
      method: "DELETE"
    }),
  roleUsers: (query: string) =>
    request<AdminUserSummary[]>(
      `/api/v1/admin/roles/users?query=${encodeURIComponent(query)}`
    ),
  grantRole: (payload: Record<string, unknown>) =>
    request("/api/v1/admin/roles", {
      method: "POST",
      body: JSON.stringify(payload)
    }),
  revokeRole: (assignmentId: number) =>
    request<void>(`/api/v1/admin/roles/${assignmentId}`, { method: "DELETE" }),
  revokeLegacyRight: (userId: number, rightName: string) =>
    request<void>(`/api/v1/admin/roles/users/${userId}/legacy-rights/${encodeURIComponent(rightName)}`, { method: "DELETE" }),
  revokeLegacyAdmin: (userId: number) =>
    request<void>(`/api/v1/admin/roles/users/${userId}/legacy-admin`, { method: "DELETE" }),
  roleReviewStatus: () =>
    request<RoleReviewStatus>("/api/v1/admin/roles/reviews/status"),
  recordRoleReview: (note: string) =>
    request<RoleReviewStatus>("/api/v1/admin/roles/reviews", {
      method: "POST",
      body: JSON.stringify({ note })
    }),
  roleExport: async (scopeType?: string, scopeId?: number) => {
    const headers = requestHeaders();
    const token = getSessionToken();
    if (token) headers.set("Authorization", `Bearer ${token}`);
    const params = new URLSearchParams();
    if (scopeType) params.set("scope_type", scopeType);
    if (scopeId) params.set("scope_id", String(scopeId));
    const response = await fetch(`${apiBase}/api/v1/admin/roles/export.csv${params.size ? `?${params}` : ""}`, { headers });
    if (!response.ok) throw new ApiError("Не удалось выгрузить роли", response.status);
    return response.blob();
  },
  coworkingState: () =>
    request<CoworkingAdminState>("/api/v1/admin/coworking"),
  changeCoworkingStatus: (
    payload: { action: "open" | "close" | "gain_control"; duration_minutes?: number; reopen_time?: string; confirmed: boolean },
    idempotencyKey: string
  ) =>
    request<CoworkingAdminState>("/api/v1/admin/coworking/status", {
      method: "POST",
      headers: { "Idempotency-Key": idempotencyKey },
      body: JSON.stringify(payload)
    }),
};
