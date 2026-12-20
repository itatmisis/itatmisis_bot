CREATE TABLE IF NOT EXISTS telegram_users (
    id BIGINT PRIMARY KEY,
    first_name TEXT NOT NULL,
    username TEXT,
    last_name TEXT,
    language_code TEXT,
    is_premium BOOLEAN,
    is_admin BOOLEAN
);

CREATE TABLE IF NOT EXISTS coworking (
    id SERIAL PRIMARY KEY,
    status TEXT NOT NULL,
    responsible_id BIGINT NOT NULL REFERENCES telegram_users(id),
    duration INTEGER DEFAULT NULL,
    created_at TIMESTAMP NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS profiles (
    user_id BIGINT PRIMARY KEY REFERENCES telegram_users(id) ON DELETE CASCADE,
    fio TEXT,
    email TEXT,
    educational_group TEXT,
    portfolio_link TEXT,
    majors TEXT[],
    external_links TEXT[],
    skills TEXT[],
    mentor BOOLEAN,
    company TEXT
);

CREATE TABLE IF NOT EXISTS subscriptions (
    id BIGINT PRIMARY KEY REFERENCES telegram_users(id) ON DELETE CASCADE,
    coworking BOOLEAN DEFAULT FALSE,
    hack_club BOOLEAN DEFAULT FALSE,
    design_club BOOLEAN DEFAULT FALSE,
    gamedev_club BOOLEAN DEFAULT FALSE,
    ai_club BOOLEAN DEFAULT FALSE,
    robot_club BOOLEAN DEFAULT FALSE,
    itam_digest BOOLEAN DEFAULT FALSE
);

CREATE TABLE IF NOT EXISTS clubs (
    id SERIAL PRIMARY KEY,
    name TEXT NOT NULL,
    description TEXT NOT NULL,
    chat_link TEXT NOT NULL,
    created_at TIMESTAMP NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS admin_invite_codes (
    id SERIAL PRIMARY KEY,
    code TEXT,
    rights_ids BIGINT[] NOT NULL,
    admin_id BIGINT NOT NULL REFERENCES telegram_users(id) ON DELETE CASCADE,
    user_id BIGINT REFERENCES telegram_users(id) ON DELETE CASCADE,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    activated_at TIMESTAMP WITH TIME ZONE
);

CREATE TABLE IF NOT EXISTS admin_rights (
    id SERIAL PRIMARY KEY,
    name TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS admin_rights_users (
    id SERIAL PRIMARY KEY,
    user_id BIGINT NOT NULL REFERENCES telegram_users(id) ON DELETE CASCADE,
    right_id BIGINT NOT NULL REFERENCES admin_rights(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS clubs_additional_links (
    id SERIAL PRIMARY KEY,
    club_id BIGINT NOT NULL REFERENCES clubs(id) ON DELETE CASCADE,
    link TEXT NOT NULL,
    button_name TEXT NOT NULL,
    created_at TIMESTAMP NOT NULL DEFAULT NOW()
);
