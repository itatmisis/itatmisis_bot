-- Manual conditions are shared by one student's ACM applications in one semester.
-- They never cast achievement votes, change applications, or send messages.
CREATE TABLE IF NOT EXISTS ac_acm_checks (
    campaign_id BIGINT NOT NULL REFERENCES ac_campaigns(id),
    student_id UUID NOT NULL REFERENCES ac_students(id),
    version INTEGER NOT NULL CHECK (version > 0),
    participation TEXT NOT NULL CHECK (participation IN ('pending','passed','failed')),
    attendance TEXT NOT NULL CHECK (attendance IN ('pending','passed','failed')),
    practice TEXT NOT NULL CHECK (practice IN ('pending','passed','failed')),
    note TEXT NOT NULL DEFAULT '' CHECK (length(note) <= 1000),
    updated_by BIGINT NOT NULL REFERENCES telegram_users(id),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (campaign_id,student_id)
);
