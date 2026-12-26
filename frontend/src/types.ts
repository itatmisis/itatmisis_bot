export interface RoleAssignment {
  role: string;
  scope_type: string;
  scope_id: number | null;
}

export interface PersonalDataConsentStatus {
  accepted: boolean;
  required_version: string;
  accepted_version: string | null;
  accepted_at: string | null;
  source: "bot_onboarding" | "mini_app_onboarding" | null;
  document_url: string;
}

export interface User {
  id: number;
  first_name: string;
  last_name: string | null;
  username: string | null;
  language_code: string;
  photo_url: string | null;
  is_admin: boolean;
  roles: RoleAssignment[];
  legacy_rights: string[];
  personal_data_consent: PersonalDataConsentStatus;
  profile: {
    public_name: string | null;
    fio: string | null;
    educational_group: string | null;
    bio: string | null;
    communication_topics: string[];
    looking_for: string[];
    can_help_with: string[];
    mentor: boolean;
    is_alumni: boolean;
    public_profile: boolean;
    public_profile_decided: boolean;
    public_achievements: boolean;
  };
}

export interface OnboardingTaskProgress {
  id: "profile" | "club_subscription" | "article_views" | "event_plans" | "stand_checkins";
  title: string;
  current: number;
  required: number;
  completed: boolean;
}

export interface OnboardingStand {
  club_id: number;
  club_title: string;
  club_logo_url: string | null;
  event_id: number;
  event_title: string;
  event_status: string;
  occurrence_id: number | null;
  checked_in_at: string | null;
}

export interface OnboardingProgress {
  challenge_id: number;
  slug: string;
  title: string;
  description: string;
  reward_title: string;
  starts_at: string;
  ends_at: string;
  status: "draft" | "active" | "finished" | "archived";
  enrolled_at: string;
  completed_at: string | null;
  reward_issued_at: string | null;
  tasks: OnboardingTaskProgress[];
  stands: OnboardingStand[];
  completed_tasks: number;
  total_tasks: number;
  completed: boolean;
}

export interface OnboardingParticipant {
  user_id: number;
  display_name: string;
  username: string | null;
  educational_group: string | null;
  enrolled_at: string;
  completed_at: string | null;
  reward_issued_at: string | null;
  completed_tasks: number;
  total_tasks: number;
  profile_completed: boolean;
  club_subscriptions: number;
  article_views: number;
  event_plans: number;
  stand_checkins: number;
}

export interface OnboardingAdminDashboard {
  challenge_id: number;
  campaign_id: number | null;
  slug: string;
  title: string;
  description: string;
  reward_title: string;
  starts_at: string;
  ends_at: string;
  status: "draft" | "active" | "finished" | "archived";
  require_profile_completed: boolean;
  required_club_subscriptions: number;
  required_article_views: number;
  required_event_plans: number;
  required_stand_checkins: number;
  enrolled_count: number;
  completed_count: number;
  awaiting_reward_count: number;
  reward_issued_count: number;
  participants: OnboardingParticipant[];
  stands: OnboardingStand[];
}

export interface PreparedOnboardingStands {
  created_event_ids: number[];
  existing_event_ids: number[];
  stands: OnboardingStand[];
}

export interface ClubPosition {
  club_id: number;
  club_slug: string;
  club_title: string;
  title: string;
  logo_url: string | null;
}

export interface CollaborationTag {
  key: string;
  label: string;
}

export interface CollaborationFacet extends CollaborationTag {
  count: number;
}

export interface CollaborationFacets {
  looking_for: CollaborationFacet[];
  can_help_with: CollaborationFacet[];
}

export interface PublicMemberSummary {
  user_id: number;
  display_name: string;
  username: string | null;
  photo_url: string | null;
  educational_group: string | null;
  bio: string | null;
  communication_topics: string[];
  looking_for: CollaborationTag[];
  can_help_with: CollaborationTag[];
  mentor: boolean;
  club_positions: ClubPosition[];
}

export interface PublicAchievement {
  slug: string;
  title: string;
  description: string;
  image_url: string | null;
  has_levels: boolean;
  level: number;
  level_label: string;
  reason: string;
  awarded_at: string;
}

export interface PublicMemberProfile extends PublicMemberSummary {
  community_roles: string[];
  achievements: PublicAchievement[];
}

export interface AchievementLevel {
  level: number;
  label: string;
  image_url: string | null;
}

export interface AchievementDefinition {
  id: number;
  community_id: number;
  slug: string;
  title: string;
  description: string;
  image_url: string | null;
  visibility: "public" | "private";
  award_mode: "manual" | "automatic";
  rule: Record<string, unknown>;
  status: "draft" | "published" | "archived";
  has_levels: boolean;
  levels: AchievementLevel[];
}

export interface AchievementAwardHistory {
  id: number;
  action: "granted" | "promoted" | "revoked";
  level: number;
  reason: string;
  actor_id: number | null;
  actor_name: string | null;
  created_at: string;
}

export interface AchievementAward {
  id: number;
  achievement_id: number;
  user_id: number;
  reason: string;
  action: "granted" | "promoted";
  current_level: number;
  max_level: number;
  has_levels: boolean;
  achievement_title: string;
  current_level_label: string;
  current_image_url: string | null;
  awarded_at: string;
  revoked_at: string | null;
  history?: AchievementAwardHistory[];
}

export interface ClubPageMember {
  user_id: number;
  display_name: string;
  username: string | null;
  photo_url: string | null;
  educational_group: string | null;
  title: string;
  sort_order: number;
}

export interface AdminClubPageMember extends ClubPageMember {
  assignment_id: number;
  public_profile: boolean;
  visibility_decided: boolean;
}

export interface ClubMemberCandidate {
  user_id: number;
  display_name: string;
  username: string | null;
  photo_url: string | null;
  educational_group: string | null;
  public_profile: boolean;
  visibility_decided: boolean;
}

export interface Occurrence {
  id: number;
  starts_at: string;
  ends_at: string;
  place_name: string;
  place_details: string;
  status: "scheduled" | "moved" | "cancelled" | "completed";
  change_note: string | null;
  planned: boolean;
  attended: boolean;
}

export interface OrganizationUnitSummary {
  id: number;
  slug: string;
  title: string;
  unit_type: "club" | "program" | "platform_unit";
  lifecycle_status: "draft" | "active" | "paused" | "archived";
  logo_url: string | null;
  canonical_url: string | null;
}

export interface PartnerSummary {
  id: number;
  slug: string;
  title: string;
  partner_type: string;
  url: string | null;
  status: string;
}

export interface ActivityAttribution {
  activity_origin: "unknown" | "own" | "partner" | "external";
  activity_type_id: number | null;
  activity_type_title: string | null;
  semester_id: number | null;
  semester_title: string | null;
  lead_club_id: number | null;
  participating_club_ids: number[];
  partner_ids: number[];
  units: OrganizationUnitSummary[];
  partners: PartnerSummary[];
}

export interface AttributionCatalog {
  units: OrganizationUnitSummary[];
  partners: PartnerSummary[];
  activity_types: Array<{ id: number; slug: string; title: string }>;
  semesters: Array<{ id: number; slug: string; title: string; status: string }>;
}

export interface EventSummary {
  id: number;
  community_id: number;
  campaign_id: number | null;
  series_id: number | null;
  series_type?: "course" | "club" | "program" | null;
  series_title?: string | null;
  slug: string;
  title: string;
  summary: string;
  cover_image_url: string | null;
  event_type: string;
  participation_policy: "open" | "application" | "limited";
  capacity: number | null;
  capacity_unit: "people" | "teams";
  approved_places: number;
  remaining_capacity: number | null;
  approval_required: boolean;
  waitlist_enabled: boolean;
  registration_open: boolean;
  alumni_relevant: boolean;
  hidden_from_public: boolean;
  status: string;
  attribution: ActivityAttribution;
  next_occurrence: Occurrence | null;
}

export interface ApplicationFormField {
  id: string;
  label: string;
  type: "text" | "textarea" | "email" | "select" | "team_select";
  required: boolean;
  placeholder: string;
  help_text: string;
  prefill: "none" | "full_name" | "telegram" | "educational_group";
  options: string[];
  email_domain: string | null;
}

export interface EventDetails extends EventSummary {
  awaiting_confirmation_response?: boolean;
  feedback_open?: boolean;
  description: string;
  approval_required: boolean;
  team_registration_enabled: boolean;
  application_form: ApplicationFormField[];
  rejection_message: string;
  waitlist_enabled: boolean;
  base_points: number;
  bonus_points_limit: number;
  occurrences: Occurrence[];
}

export interface KnowledgeSection {
  id: number;
  slug: string;
  title: string;
  description: string;
  sort_order: number;
}

export interface KnowledgeArticleSummary {
  id: number;
  section_id: number;
  section_slug: string;
  slug: string;
  article_type: "club" | "course" | "opportunity" | "about" | "help";
  title: string;
  summary: string;
  updated_at?: string | null;
  cover_image_url: string | null;
  catalog_visible: boolean;
  entity_type: string | null;
  entity_id: number | null;
  status: string;
  subscribed: boolean;
  attribution: ActivityAttribution;
}

export interface KnowledgeArticle extends KnowledgeArticleSummary {
  body: string;
  links: Array<{
    id: number | null;
    label: string;
    url: string;
    link_type: string;
  }>;
}

export interface MentorSummary {
  id: number;
  community_id: number;
  slug: string;
  display_name: string;
  headline: string;
  specialties: string[];
  formats: string[];
  availability_status: "open" | "limited" | "closed";
  status: "draft" | "published" | "archived";
  photo_url: string | null;
  source_url: string | null;
  telegram_user_id?: number | null;
  telegram_user_name?: string | null;
  telegram_username?: string | null;
  sort_order?: number;
}

export interface Mentor extends MentorSummary {
  bio: string;
  work_experience: string;
  help_topics: string;
  audiences: string;
  links: Array<{ label: string; url: string }>;
}

export interface MentorshipRequest {
  id: number;
  mentor_id: number | null;
  mentor_name: string | null;
  mentor_telegram_user_id?: number | null;
  mentor_telegram_username?: string | null;
  user_id: number;
  user_name: string | null;
  user_username: string | null;
  goal: string;
  context: string;
  preferred_format: string;
  status: "submitted" | "matching" | "contacted" | "accepted" | "completed" | "rejected" | "withdrawn";
  admin_note?: string;
  handled_by: number | null;
  created_at: string;
  updated_at: string;
}

export interface MentorshipStageHistoryEntry {
  id: number;
  from_status: MentorshipRequest["status"] | null;
  to_status: MentorshipRequest["status"];
  entered_at: string;
  exited_at: string | null;
}

export interface AdminMentorshipRequest extends MentorshipRequest {
  admin_note: string;
  manager_comment: string;
  stage_history: MentorshipStageHistoryEntry[];
  stage_history_complete: boolean;
}

export interface MentorshipProgramSettings {
  community_id: number;
  notification_chat_id: number | null;
  notification_thread_id: number | null;
  updated_by: number | null;
  updated_at: string | null;
}

export interface PointsAccount {
  balance: number;
  achievement_count: number;
  entries: Array<{
    id: number;
    delta: number;
    reason: string;
    source_type: string;
    created_at: string;
  }>;
}

export interface MyActivity {
  planned: EventSummary[];
  attended: EventSummary[];
}

export interface RoleAssignmentView extends RoleAssignment {
  id: number;
  user_id: number;
  granted_by: number | null;
}

export interface AdminUserSummary {
  id: number;
  display_name: string;
  username: string | null;
  photo_url: string | null;
  educational_group: string | null;
  is_bot_admin: boolean;
  legacy_rights: string[];
  roles: RoleAssignmentView[];
  is_current: boolean;
}

export interface RoleReviewStatus {
  community_id: number;
  active_assignment_count: number;
  last_reviewed_at: string | null;
  last_reviewed_by: number | null;
  last_review_note: string;
}

export interface CoworkingAdminState {
  status: "open" | "close" | "unknown";
  responsible_id: number | null;
  responsible_name: string | null;
  responsible_username: string | null;
  changed_at: string | null;
  reopens_at: string | null;
  auto_closes_at: string | null;
  subscriber_count: number;
  can_gain_control: boolean;
  replayed: boolean;
}

export interface AttendanceResult {
  attendance_id: number;
  occurrence_id: number;
  awarded_points: number;
  already_checked_in: boolean;
}

export interface Application {
  id: number;
  event_id: number;
  user_id: number;
  team_id: number | null;
  team_name: string | null;
  application_type: "individual" | "team";
  status: "submitted" | "approved" | "waitlisted" | "rejected" | "withdrawn";
  declined_by_participant?: boolean;
  awaiting_confirmation_response?: boolean;
  note: string;
  form_answers: Record<string, string>;
  form_snapshot: ApplicationFormField[];
  user_display_name: string | null;
  user_username: string | null;
  user_educational_group: string | null;
  created_at: string;
  reviewed_at: string | null;
  review_message: string;
}

export interface ApplicationFormOptions {
  teams: Array<{ value: string; label: string }>;
}

export interface TeamApplication {
  id: number;
  event_id: number;
  name: string;
  captain_user_id: number;
  status: string;
  member_user_ids: number[];
  application: Application;
}

export interface Team {
  awaiting_confirmation_count?: number;
  id: number;
  event_id: number;
  name: string;
  captain_user_id: number;
  status: string;
  member_user_ids: number[];
}

export interface Campaign {
  id: number;
  community_id: number;
  slug: string;
  title: string;
  description: string;
  starts_at: string;
  ends_at: string;
  status: "draft" | "published" | "active" | "finished" | "archived";
  leaderboard_enabled: boolean;
}

export interface ProgramPublicationResult<T> {
  campaign?: T;
  series?: T;
  published_event_ids: number[];
  published_article_ids?: number[];
}

export interface Series {
  id: number;
  community_id: number;
  slug: string;
  title: string;
  summary: string;
  description: string;
  series_type: "course" | "club" | "program";
  status: "draft" | "published" | "archived";
  teacher_user_id: number | null;
  teacher_name: string | null;
  chat_url: string | null;
  subscribed: boolean;
  upcoming_occurrences: number;
  attribution: ActivityAttribution;
}

export interface AttendanceSession {
  id: number;
  occurrence_id: number;
  status: "open" | "closed";
  opened_at: string;
  closes_at: string;
}

export interface QrChallenge {
  issued_at?: string | null;
  token: string;
  expires_at: string;
  refresh_after_seconds: number;
}

export interface AttendanceDisplayLink {
  occurrence_id: number;
  token: string;
  created_at: string;
  expires_at: string;
  url: string;
}

export interface CheckinSchedule {
  label: string;
  anchor?: "start" | "end";
  offset_minutes?: number;
  duration_minutes: number;
}

export interface ScheduledCheckin extends CheckinSchedule {
  key: string;
  opened_at: string;
  closes_at: string;
  url: string;
}

export interface AttendanceDisplaySnapshot {
  schedule_label?: string | null;
  control_version?: number | null;
  duration_minutes?: number | null;
  accepting_until?: string | null;
  occurrence_id: number;
  event_title: string;
  starts_at: string;
  ends_at: string;
  place_name: string | null;
  checkin_open: boolean;
  challenge: QrChallenge | null;
}

export interface AttendanceRecord {
  checkins?: string[];
  id: number;
  occurrence_id: number;
  user_id: number;
  display_name: string;
  username: string | null;
  educational_group: string | null;
  source: string;
  status: string;
  checked_in_at: string;
}

export interface UserLookup {
  id: number;
  display_name: string;
  username: string | null;
  educational_group: string | null;
}

export interface EventPlan {
  user_id: number;
  display_name: string;
  username: string | null;
  educational_group: string | null;
  occurrence_id: number;
  starts_at: string;
  planned_at: string;
}

export interface AnalyticsSummary {
  period: { days: number | "all"; from_at: string; to_at: string };
  from_at: string;
  to_at: string;
  known_users: number;
  active_users: number;
  planned: number;
  applications: number;
  approved: number;
  attended: number;
  awarded_points: number;
  plan_to_attendance_percent: number | null;
  application_to_attendance_percent: number | null;
  unique_opens: number;
  event_views: number;
  participants_2_plus: number;
  spontaneous_attendance: number;
  checkin_attempts: number;
  checkin_failures: number;
  view_to_plan_percent: number | null;
  confirmed_to_attendance_percent: number | null;
  festival_to_semester_14d_percent: number | null;
  freshness_at: string | null;
  timezone: string;
  sources: Array<{
    source: string;
    medium: string | null;
    attribution_campaign: string | null;
    content: string | null;
    opens: number;
    event_views: number;
    plans: number;
    applications: number;
    attendance: number;
    next_steps: number;
  }>;
  origins: Array<{
    activity_origin: string;
    activities: number;
    views: number;
    planned: number;
    attended: number;
  }>;
  days: Array<{
    day: string;
    views: number;
    plans: number;
    applications: number;
    attendance: number;
  }>;
  events: Array<{
    event_id: number;
    title: string;
    planned: number;
    applications: number;
    approved: number;
    attended: number;
    no_show: number;
    views: number;
    activity_origin: string;
    activity_type_id: number | null;
    activity_type: string | null;
    lead_club_id: number | null;
    lead_club: string | null;
    participating_club_ids: number[];
    partner_ids: number[];
  }>;
}

export interface BroadcastSummary {
  id: string;
  audience: string;
  message: string;
  scheduled_at: string;
  status: string;
  recipient_count: number;
  sent_count: number;
  failed_count: number;
  is_test: boolean;
  alumni_relevant: boolean;
  terminal_failures: Record<string, number>;
}

export interface BroadcastPreview {
  id: string;
  audience: string;
  filters: Record<string, unknown>;
  recipient_count: number;
  excluded_count: number;
  calculated_at: string;
  expires_at: string;
}

export interface BroadcastTestGroup {
  id: number;
  community_id: number;
  title: string;
  member_user_ids: number[];
  created_at: string;
}

export interface PrivacyRequest {
  id: number;
  user_id: number;
  user_name: string | null;
  request_type: "access" | "correction" | "deletion" | "attendance_appeal";
  subject_id: number | null;
  request_message: string;
  status: "submitted" | "in_progress" | "completed" | "rejected";
  handled_by: number | null;
  resolution_note: string;
  created_at: string;
  updated_at: string;
  completed_at: string | null;
}

export interface EventFeedbackRatings {
  overall_rating: number;
  organization_rating: number;
  usefulness_rating: number;
  recommendation_rating: number | null;
}

export interface UserFeedback {
  id: number;
  community_id: number;
  user_id: number;
  user_name: string | null;
  username: string | null;
  event_id: number | null;
  event_title: string | null;
  feedback_type: "feedback" | "bug_report";
  message: string;
  overall_rating: number | null;
  organization_rating: number | null;
  usefulness_rating: number | null;
  recommendation_rating: number | null;
  source: "mini_app_profile" | "mini_app_event";
  status: "new" | "in_progress" | "resolved" | "closed";
  handled_by: number | null;
  resolution_note: string;
  created_at: string;
  updated_at: string;
  resolved_at: string | null;
}

export interface EventRegistrationSummary {
  event_id: number;
  total: number;
  approved: number;
  submitted: number;
  waitlisted: number;
  teams: number;
  confirmed_participation: number;
  declined_participation: number;
}

export interface EventRegistrationExport {
  url: string;
  filename: string;
  expires_in: number;
  summary: EventRegistrationSummary;
}

export interface EventAwardPreview {
  preview_id: string;
  recipient_count: number;
  already_awarded: number;
  to_award: number;
  expires_in: number;
}

export interface ConsultantDashboard {
  usage: Array<{
    week: string;
    surface: "bot" | "mini_app";
    active_users: number;
    actions: number;
  }>;
  incidents: Array<{
    week: string;
    category: "deliveries" | "background_jobs";
    failures: number;
  }>;
}
