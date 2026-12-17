CREATE TABLE event_registration_confirmation_recipients (
    broadcast_id TEXT NOT NULL REFERENCES broadcasts(id) ON DELETE CASCADE,
    user_id BIGINT NOT NULL REFERENCES telegram_users(id) ON DELETE CASCADE,
    event_id BIGINT NOT NULL REFERENCES events(id) ON DELETE CASCADE,
    occurrence_id BIGINT NOT NULL REFERENCES event_occurrences(id) ON DELETE CASCADE,
    -- Application IDs change on resubmission. Keep the original ID to reject stale buttons.
    application_id BIGINT NOT NULL,
    team_id BIGINT,
    captain BOOLEAN NOT NULL,
    response TEXT CHECK (response IN ('confirmed', 'declined')),
    responded_at TIMESTAMPTZ,
    withdrawal_recipients BIGINT[] NOT NULL DEFAULT '{}',
    PRIMARY KEY (broadcast_id, user_id)
);

CREATE INDEX event_registration_confirmations_event_idx
    ON event_registration_confirmation_recipients (event_id, broadcast_id);

CREATE INDEX event_registration_confirmations_application_idx
    ON event_registration_confirmation_recipients (application_id, user_id);
