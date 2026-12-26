// Mirror backend route templates in community/admin_telemetry.py. Never
// derive an emitted endpoint or section from arbitrary path components.
const adminPrefix = "/api/v1/admin/";
const templates = `
achievements
achievements/awards/{award_id}
achievements/users
achievements/users/{user_id}/awards
achievements/{achievement_id}
achievements/{achievement_id}/awards
analytics/consultant
analytics/events.csv
analytics/summary
analytics/usage
applications/{application_id}
attendance-exports
attendance-sessions/{session_id}
attendance-sessions/{session_id}/challenge
attendance/{attendance_id}/revoke
attribution/backfill
attribution/catalog
attribution/partners
attribution/units
broadcasts
broadcasts/event/{event_id}
broadcasts/preflight
broadcasts/targets
broadcasts/test-groups
broadcasts/test-self
broadcasts/{broadcast_id}
campaigns
campaigns/{campaign_id}
campaigns/{campaign_id}/publish-program
clubs/users
clubs/{club_id}/members
clubs/{club_id}/members/{user_id}
coworking
coworking/status
events
events/{event_id}
events/{event_id}/achievement-awards
events/{event_id}/achievement-preview
events/{event_id}/applications
events/{event_id}/applications.csv
events/{event_id}/applications.xlsx
events/{event_id}/feedback
events/{event_id}/feedback-link
events/{event_id}/occurrences
events/{event_id}/plans
events/{event_id}/plans.csv
events/{event_id}/plans.xlsx
events/{event_id}/registration-confirmation
events/{event_id}/registration-export
events/{event_id}/registration-link
events/{event_id}/registrations
events/{event_id}/report.xlsx
events/{event_id}/teams
feedback
feedback/{feedback_id}
knowledge/articles
knowledge/articles/{article_id}
knowledge/sections
media/images
mentors
mentors.csv
mentors/export.csv
mentors/users
mentors/{mentor_id}
mentorship-exports
mentorship/events.csv
mentorship/exports
mentorship/requests
mentorship/requests.csv
mentorship/requests/export.csv
mentorship/requests/{request_id}
mentorship/settings
occurrences/{occurrence_id}
occurrences/{occurrence_id}/attendance
occurrences/{occurrence_id}/attendance-display-link
occurrences/{occurrence_id}/attendance-session
occurrences/{occurrence_id}/attendance-sessions
occurrences/{occurrence_id}/attendance.csv
occurrences/{occurrence_id}/bonus
occurrences/{occurrence_id}/manual-check-in
occurrences/{occurrence_id}/scheduled-checkins
occurrences/{occurrence_id}/scheduled-checkins/{key}
occurrences/{occurrence_id}/users
onboarding
onboarding/{challenge_id}
onboarding/{challenge_id}/participants/{user_id}/reward
onboarding/{challenge_id}/stands/prepare
privacy-requests
privacy-requests/{request_id}
roles
roles/export.csv
roles/reviews
roles/reviews/status
roles/users
roles/users/{user_id}/legacy-admin
roles/users/{user_id}/legacy-rights/{right_name}
roles/{assignment_id}
series
series/{series_id}
series/{series_id}/publish-program
teams/{team_id}/members
`.trim().split("\n");

function sectionFor(template: string): string {
  const resource = template.split("/", 1)[0].split(".", 1)[0];
  switch (resource) {
    case "attendance-exports":
    case "attendance-sessions":
      return "attendance";
    case "mentors":
    case "mentorship-exports":
      return "mentorship";
    case "applications":
    case "teams":
      return "events";
    case "occurrences":
      return template.split("/").length > 2 ? "attendance" : "events";
    default:
      return resource;
  }
}

export function adminActionErrorProperties(path: string, status: number | null) {
  if (!path.startsWith(adminPrefix) || (status !== null && (!Number.isInteger(status) || status < 400 || status > 599))) return;
  const relativePath = path.slice(adminPrefix.length).split(/[?#]/, 1)[0];
  const parts = relativePath.split("/");
  // Exact routes win over parameterized siblings (e.g. /roles/users).
  const template = templates.includes(relativePath) ? relativePath : templates.find((candidate) => {
    const expected = candidate.split("/");
    return expected.length === parts.length && expected.every((segment, i) =>
      segment === parts[i] || (segment.startsWith("{") && Boolean(parts[i]))
    );
  });
  if (!template) return;
  return { section: sectionFor(template), endpoint: adminPrefix + template, http_status: status };
}
