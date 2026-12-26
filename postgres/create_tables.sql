create table if not exists telegram_users(
    id BIGINT primary key,
    first_name text not null,
    username text,
    last_name text,
    language_code text,
    is_premium bool,
    is_admin bool,
    timestamp timestamp with time zone default current_timestamp
);
create table if not exists coworking(
    id serial primary key,
    status text not null,
    responsible_id BIGINT not null references telegram_users(id),
    duration integer default null,
    created_at timestamp not null default NOW()
);
create table if not exists profiles(
    user_id BIGINT primary key references telegram_users(id) on delete cascade,
    fio text,
    email text,
    educational_group text,
    portfolio_link text,
    majors text [],
    external_links text [],
    skills text [],
    mentor boolean,
    company text
);
create table if not exists subscriptions(
    id BIGINT primary key references telegram_users(id) on delete cascade,
    coworking boolean default false,
    coworking_unavailable_reason text check (coworking_unavailable_reason in ('blocked', 'deactivated')),
    coworking_delivery_updated_at timestamptz,
    hack_club boolean default false,
    design_club boolean default false,
    gamedev_club boolean default false,
    ai_club boolean default false,
    robot_club boolean default false,
    acm_club boolean default false,
    itam_digest boolean default false
);
create table if not exists clubs(
    id serial primary key,
    name text not null,
    description text not null,
    chat_link text not null,
    created_at timestamp not null default NOW()
);
create table if not exists admin_invite_codes(
    id serial primary key,
    code text,
    rights_ids BIGINT [] not null,
    admin_id BIGINT not null REFERENCES telegram_users(id) on DELETE CASCADE,
    user_id BIGINT REFERENCES telegram_users(id) on DELETE CASCADE,
    created_at TIMESTAMP WITH TIME zone not null default CURRENT_TIMESTAMP,
    expires_at TIMESTAMP WITH TIME zone not null
        default (CURRENT_TIMESTAMP + INTERVAL '30 minutes'),
    activated_at TIMESTAMP WITH TIME zone
);
create table if not exists admin_rights(
    id serial primary key,
    name text not null
);
create table if not exists admin_rights_users(
    id serial primary key,
    user_id BIGINT not null REFERENCES telegram_users(id) on DELETE CASCADE,
    right_id BIGINT not null REFERENCES admin_rights(id) on DELETE CASCADE
);
create table if not exists clubs_additional_links(
    id serial primary key,
    club_id BIGINT not null REFERENCES clubs(id) on DELETE CASCADE,
    link text not null,
    button_name text not null,
    created_at timestamp not null default NOW()
);
create table if not exists scheduled_jobs(
    id text primary key,
    kind text not null,
    run_at timestamp with time zone not null,
    payload jsonb not null default '{}'::jsonb,
    status text not null default 'pending'
        check (status in ('pending', 'running', 'failed')),
    attempts integer not null default 0,
    locked_at timestamp with time zone,
    last_error text,
    created_at timestamp with time zone not null default current_timestamp,
    updated_at timestamp with time zone not null default current_timestamp
);
create index if not exists scheduled_jobs_due_idx
    on scheduled_jobs (run_at)
    where status = 'pending';
create table if not exists admin_audit_log(
    id bigserial primary key,
    actor_id BIGINT references telegram_users(id) on delete set null,
    action text not null,
    entity_type text not null,
    entity_id text,
    details jsonb not null default '{}'::jsonb,
    created_at timestamp with time zone not null default current_timestamp
);
create index if not exists admin_audit_log_actor_created_idx
    on admin_audit_log (actor_id, created_at desc);
create index if not exists admin_audit_log_action_created_idx
    on admin_audit_log (action, created_at desc);
create table if not exists broadcasts(
    id text primary key,
    created_by BIGINT references telegram_users(id) on delete set null,
    audience text not null,
    message text not null,
    disable_notification boolean not null default false,
    scheduled_at timestamp with time zone not null,
    status text not null default 'queued'
        check (status in (
            'queued', 'running', 'completed', 'completed_with_errors',
            'cancelled', 'failed'
        )),
    recipient_count integer not null default 0,
    sent_count integer not null default 0,
    failed_count integer not null default 0,
    started_at timestamp with time zone,
    completed_at timestamp with time zone,
    created_at timestamp with time zone not null default current_timestamp,
    updated_at timestamp with time zone not null default current_timestamp
);
create index if not exists broadcasts_status_scheduled_idx
    on broadcasts (status, scheduled_at);
create table if not exists broadcast_deliveries(
    broadcast_id text not null references broadcasts(id) on delete cascade,
    user_id BIGINT not null,
    status text not null default 'pending'
        check (status in ('pending', 'sending', 'sent', 'failed')),
    attempts integer not null default 0,
    locked_at timestamp with time zone,
    sent_at timestamp with time zone,
    last_error text,
    primary key (broadcast_id, user_id)
);
create index if not exists broadcast_deliveries_pending_idx
    on broadcast_deliveries (broadcast_id, status, attempts);
