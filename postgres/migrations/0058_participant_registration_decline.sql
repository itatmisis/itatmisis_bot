ALTER TABLE event_applications
    ADD COLUMN declined_by_participant boolean NOT NULL DEFAULT false;
