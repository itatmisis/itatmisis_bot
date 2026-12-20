ALTER TABLE events
    ADD COLUMN IF NOT EXISTS application_form JSONB NOT NULL DEFAULT '[]'::jsonb;

ALTER TABLE events
    DROP CONSTRAINT IF EXISTS events_application_form_array_check;

ALTER TABLE events
    ADD CONSTRAINT events_application_form_array_check
    CHECK (jsonb_typeof(application_form) = 'array');

ALTER TABLE event_applications
    ADD COLUMN IF NOT EXISTS form_answers JSONB NOT NULL DEFAULT '{}'::jsonb,
    ADD COLUMN IF NOT EXISTS form_snapshot JSONB NOT NULL DEFAULT '[]'::jsonb;

ALTER TABLE event_applications
    DROP CONSTRAINT IF EXISTS event_applications_form_answers_object_check;

ALTER TABLE event_applications
    ADD CONSTRAINT event_applications_form_answers_object_check
    CHECK (jsonb_typeof(form_answers) = 'object');

ALTER TABLE event_applications
    DROP CONSTRAINT IF EXISTS event_applications_form_snapshot_array_check;

ALTER TABLE event_applications
    ADD CONSTRAINT event_applications_form_snapshot_array_check
    CHECK (jsonb_typeof(form_snapshot) = 'array');

-- Enforce required answers in the database too. This prevents older clients or
-- direct legacy registration links from bypassing a configured form.
CREATE OR REPLACE FUNCTION validate_event_application_required_answers()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
DECLARE
    form_field JSONB;
    field_id TEXT;
    answer TEXT;
BEGIN
    FOR form_field IN
        SELECT value
        FROM jsonb_array_elements(
            COALESCE(
                (SELECT application_form FROM events WHERE id = NEW.event_id),
                '[]'::jsonb
            )
        )
    LOOP
        IF COALESCE((form_field ->> 'required')::BOOLEAN, FALSE) THEN
            field_id := form_field ->> 'id';
            answer := NEW.form_answers ->> field_id;
            IF answer IS NULL OR btrim(answer) = '' THEN
                RAISE EXCEPTION 'required application form field is missing: %', field_id
                    USING ERRCODE = '23514';
            END IF;
        END IF;
    END LOOP;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS event_applications_required_answers_trigger
    ON event_applications;

CREATE TRIGGER event_applications_required_answers_trigger
BEFORE INSERT OR UPDATE OF event_id, form_answers ON event_applications
FOR EACH ROW
EXECUTE FUNCTION validate_event_application_required_answers();

-- Keep the ShortHack production setup reproducible with the generic builder.
UPDATE events
SET application_form = $form$[
  {"id":"full_name","label":"ФИО","type":"text","required":true,"placeholder":"Иванов Иван Иванович","help_text":"","prefill":"full_name","options":[],"email_domain":null},
  {"id":"telegram","label":"Телеграм","type":"text","required":true,"placeholder":"@username","help_text":"Нужен для связи по заявке","prefill":"telegram","options":[],"email_domain":null},
  {"id":"educational_group","label":"Учебная группа","type":"text","required":true,"placeholder":"БИВТ-25-1","help_text":"","prefill":"educational_group","options":[],"email_domain":null},
  {"id":"misis_email","label":"Почта МИСИС","type":"email","required":true,"placeholder":"name@edu.misis.ru","help_text":"Только адрес в домене @edu.misis.ru","prefill":"none","options":[],"email_domain":"edu.misis.ru"},
  {"id":"team","label":"Команда","type":"team_select","required":true,"placeholder":"","help_text":"Выберите зарегистрированную команду или укажите, что команды пока нет","prefill":"none","options":[],"email_domain":null},
  {"id":"hackathon_role","label":"Роль на хакатоне","type":"text","required":true,"placeholder":"Например, backend-разработчик","help_text":"","prefill":"none","options":[],"email_domain":null},
  {"id":"hackathon_experience","label":"Опыт участия в хакатонах","type":"textarea","required":true,"placeholder":"Расскажите, в каких хакатонах участвовали и над чем работали. Если опыта нет, так и напишите","help_text":"","prefill":"none","options":[],"email_domain":null}
]$form$::jsonb,
    updated_at = CURRENT_TIMESTAMP
WHERE lower(title) IN ('шортхак', 'short hack', 'short hackathon')
   OR slug IN ('short-hack', 'shorthack');
