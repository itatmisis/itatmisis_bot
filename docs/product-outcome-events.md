# Product outcome telemetry

The Mini App keeps rendering/navigation independent of analytics delivery. All
events use schema version 1 and the existing analytics feature flag. Existing
`academic_credit_*`, `consent_accepted`, `checkin_attempted` and `admin_error`
remain compatible. They are separate series: do not sum them with the new events.

| Canonical event | When / properties |
| --- | --- |
| `perezachet_opened` | Enter the real student credit section, including a direct launch. Ordinary rerenders and the training flow do not count. |
| `perezachet_draft_saved` | An explicit Save draft succeeds, not an intermediate attachment autosave. |
| `perezachet_submitted` | The achievement is accepted for review. |
| `perezachet_subject_submitted` | A real student subject is accepted for review; excludes imports and training. |
| `consent_completed` | Both Mini App onboarding decisions have been persisted. `accepted` and `profile_visible` are booleans. A closed profile still counts; no user-linked event is sent for someone who did not grant consent. |
| `checkin_succeeded` | First successful attendance mark (or first mark for a scheduled session). `channel`: `mini_app_qr`, `bot_photo`, or `manual`; `has_active_application` snapshots an individual or team registration in submitted/approved/waitlisted state for that event. A manual mark is attributed to the attendee, not the organizer. |
| `application_withdrawn` | A committed transition to withdrawn. `event_id` is the event, not the application; `is_team` is a boolean. Replays, confirmations, and a member merely leaving an otherwise active team do not count. |
| `admin_action_error` | An admin API failure. Only a fixed `section`, canonical route `endpoint` and integer `http_status` (or null for a network failure) are stored. No admin user ID, original URL, path/query values, body, headers, or error message. Intentionally aborted requests are excluded. |

Success events for attendance/withdrawal are server-owned. Their DB writes are
best-effort after the HTTP response or Telegram handler and never error the
business action. Organizers cannot generate identified analytics for attendees
without current consent. There is no new DB schema and no backfill.
