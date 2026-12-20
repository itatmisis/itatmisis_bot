-- Academic workflows deliberately do not grant any community administrator roles.
CREATE TABLE IF NOT EXISTS ac_access (
    user_id BIGINT PRIMARY KEY REFERENCES telegram_users(id),
    role TEXT NOT NULL CHECK (role IN ('administrator','reviewer','reader')),
    all_students BOOLEAN NOT NULL DEFAULT FALSE,
    groups TEXT[] NOT NULL DEFAULT '{}',
    student_ids UUID[] NOT NULL DEFAULT '{}',
    departments TEXT[] NOT NULL DEFAULT '{}',
    can_download BOOLEAN NOT NULL DEFAULT FALSE,
    created_by BIGINT NOT NULL REFERENCES telegram_users(id),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS ac_campaigns (
    id BIGSERIAL PRIMARY KEY,
    title TEXT NOT NULL,
    config JSONB NOT NULL,
    version INTEGER NOT NULL DEFAULT 1,
    rules_version INTEGER NOT NULL DEFAULT 1,
    selection_open BOOLEAN NOT NULL DEFAULT FALSE,
    opens_at TIMESTAMPTZ,
    closes_at TIMESTAMPTZ,
    open_generation INTEGER NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS ac_students (
    id UUID PRIMARY KEY,
    user_id BIGINT UNIQUE REFERENCES telegram_users(id),
    external_ref TEXT UNIQUE,
    merged_into UUID REFERENCES ac_students(id),
    name TEXT NOT NULL,
    educational_group TEXT NOT NULL,
    department TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS ac_catalog (
    id UUID PRIMARY KEY,
    campaign_id BIGINT NOT NULL REFERENCES ac_campaigns(id),
    kind TEXT NOT NULL CHECK (kind IN ('competition','course')),
    canonical_key TEXT NOT NULL,
    data JSONB NOT NULL,
    verified BOOLEAN NOT NULL DEFAULT FALSE,
    version INTEGER NOT NULL DEFAULT 1,
    created_by BIGINT NOT NULL REFERENCES telegram_users(id),
    UNIQUE(campaign_id,kind,canonical_key)
);
CREATE TABLE IF NOT EXISTS ac_records (
    id UUID PRIMARY KEY,
    campaign_id BIGINT NOT NULL REFERENCES ac_campaigns(id),
    student_id UUID NOT NULL REFERENCES ac_students(id),
    kind TEXT NOT NULL CHECK(kind IN ('achievement','subject')),
    parent_id UUID REFERENCES ac_records(id),
    source TEXT NOT NULL DEFAULT 'student' CHECK(source IN ('student','acm','section','other')),
    import_key TEXT UNIQUE,
    course_key TEXT,
    status TEXT NOT NULL DEFAULT 'draft' CHECK(status IN ('draft','review','revision','rejected','approved','finalized','cancelled')),
    version INTEGER NOT NULL DEFAULT 1,
    data JSONB NOT NULL,
    submitted_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK ((kind='achievement' AND parent_id IS NULL) OR (kind='subject' AND parent_id IS NOT NULL))
);
CREATE INDEX IF NOT EXISTS ac_records_student_idx ON ac_records(student_id,campaign_id,created_at DESC);
CREATE INDEX IF NOT EXISTS ac_records_queue_idx ON ac_records(campaign_id,kind,status);
CREATE UNIQUE INDEX IF NOT EXISTS ac_one_subject_per_victory ON ac_records(parent_id)
    WHERE kind='subject' AND status NOT IN ('cancelled','rejected');
CREATE UNIQUE INDEX IF NOT EXISTS ac_one_victory_per_subject ON ac_records(student_id,campaign_id,course_key)
    WHERE kind='subject' AND status NOT IN ('cancelled','rejected') AND course_key IS NOT NULL;
CREATE TABLE IF NOT EXISTS ac_versions (
    record_id UUID NOT NULL REFERENCES ac_records(id),
    version INTEGER NOT NULL,
    data JSONB NOT NULL,
    actor_id BIGINT NOT NULL REFERENCES telegram_users(id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY(record_id,version)
);
CREATE TABLE IF NOT EXISTS ac_reviews (
    record_id UUID NOT NULL,
    version INTEGER NOT NULL,
    reviewer_id BIGINT NOT NULL REFERENCES telegram_users(id),
    decision TEXT NOT NULL DEFAULT 'pending' CHECK(decision IN ('pending','approve','revision','reject')),
    reason TEXT NOT NULL DEFAULT '',
    changes TEXT NOT NULL DEFAULT '',
    decided_at TIMESTAMPTZ,
    PRIMARY KEY(record_id,version,reviewer_id),
    FOREIGN KEY(record_id,version) REFERENCES ac_versions(record_id,version)
);
CREATE TABLE IF NOT EXISTS ac_checks (
    record_id UUID NOT NULL,
    version INTEGER NOT NULL,
    reviewer_id BIGINT NOT NULL REFERENCES telegram_users(id),
    evidence TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY(record_id,version),
    FOREIGN KEY(record_id,version) REFERENCES ac_versions(record_id,version)
);
CREATE TABLE IF NOT EXISTS ac_files (
    id UUID PRIMARY KEY,
    record_id UUID NOT NULL REFERENCES ac_records(id),
    owner_id BIGINT NOT NULL REFERENCES telegram_users(id),
    name TEXT NOT NULL,
    category TEXT NOT NULL CHECK(category IN ('diploma','presentation','photo','other')),
    content_type TEXT NOT NULL,
    size_bytes INTEGER NOT NULL,
    sha256 TEXT NOT NULL,
    extension TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS ac_audit (
    id BIGSERIAL PRIMARY KEY,
    actor_id BIGINT,
    action TEXT NOT NULL,
    record_id UUID,
    data JSONB NOT NULL DEFAULT '{}',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS ac_outbox (
    id BIGSERIAL PRIMARY KEY,
    event_key TEXT NOT NULL UNIQUE,
    user_id BIGINT NOT NULL REFERENCES telegram_users(id),
    record_id UUID REFERENCES ac_records(id),
    record_version INTEGER,
    expected_status TEXT,
    message TEXT NOT NULL,
    target TEXT NOT NULL DEFAULT 'student',
    state TEXT NOT NULL DEFAULT 'pending' CHECK(state IN ('pending','sending','sent','failed','cancelled')),
    attempts INTEGER NOT NULL DEFAULT 0,
    available_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    locked_at TIMESTAMPTZ,
    last_error TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS ac_exports (
    id UUID PRIMARY KEY,
    campaign_id BIGINT NOT NULL REFERENCES ac_campaigns(id),
    actor_id BIGINT NOT NULL REFERENCES telegram_users(id),
    format TEXT NOT NULL CHECK(format IN ('docx','xlsx','csv','zip')),
    state TEXT NOT NULL DEFAULT 'pending' CHECK(state IN ('pending','running','ready','failed')),
    snapshot JSONB NOT NULL,
    error TEXT,
    locked_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS ac_logins (
    token_hash TEXT PRIMARY KEY,
    poll_hash TEXT NOT NULL UNIQUE,
    user_id BIGINT REFERENCES telegram_users(id),
    expires_at TIMESTAMPTZ NOT NULL,
    consumed_at TIMESTAMPTZ
);

CREATE UNIQUE INDEX IF NOT EXISTS ac_one_victory ON ac_records
    (student_id,campaign_id,(data->>'victory_key'))
    WHERE kind='achievement' AND source='student' AND status NOT IN ('draft','rejected','cancelled');
CREATE TABLE IF NOT EXISTS ac_import_sources (
    sha256 TEXT PRIMARY KEY,
    filename TEXT NOT NULL,
    content BYTEA NOT NULL,
    created_by BIGINT NOT NULL REFERENCES telegram_users(id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ac_outbox_pending ON ac_outbox(available_at,id) WHERE state IN ('pending','sending');
CREATE INDEX IF NOT EXISTS ac_exports_pending ON ac_exports(created_at) WHERE state IN ('pending','running');
