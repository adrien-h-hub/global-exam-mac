-- Account requests with owner approval.
--
-- Additive migration for OrbitAutoPilot. Run it after
-- 20261215170000_plans_and_discount_codes.sql, in one piece in the Supabase
-- SQL editor. The existing migrations are not edited.
--
-- After this migration:
--   * public.account_requests holds pending, approved, refused and blocked
--     account requests, with hashed passwords only;
--   * public.request_account(...) accepts a new pending request from the
--     publishable key, with throttling and one pending request per username or
--     email;
--   * public.decide_account(...) lets only the service_role approve, refuse or
--     block a request and creates or updates the licence on approval;
--   * login_licence and update_licence_heartbeat refuse accounts that are not
--     approved (pending, refused, blocked).

begin;

create schema if not exists extensions;
create extension if not exists pgcrypto with schema extensions;

-- 1. Account requests. Passwords are stored only as bcrypt hashes.
create table if not exists public.account_requests (
    id bigserial primary key,
    username text not null,
    email text not null,
    password_hash text not null,
    license_key text not null default '',
    desired_plan text not null default 'month',
    message text not null default '',
    status text not null default 'pending',
    created_at timestamptz not null default now(),
    decided_at timestamptz,
    decided_by text,
    decision_note text not null default ''
);

do $$
begin
    if not exists (
        select 1 from pg_constraint where conname = 'account_requests_status_check'
    ) then
        alter table public.account_requests
            add constraint account_requests_status_check
            check (status in ('pending', 'approved', 'refused', 'blocked'));
    end if;
    if not exists (
        select 1 from pg_constraint where conname = 'account_requests_plan_check'
    ) then
        alter table public.account_requests
            add constraint account_requests_plan_check
            check (desired_plan in ('week', 'month', 'exam'));
    end if;
end
$$;

create unique index if not exists account_requests_pending_username_idx
    on public.account_requests (lower(btrim(username)))
    where status = 'pending';

create unique index if not exists account_requests_pending_email_idx
    on public.account_requests (lower(btrim(email)))
    where status = 'pending';

create index if not exists account_requests_status_created_idx
    on public.account_requests (status, created_at desc);

alter table public.account_requests enable row level security;
revoke all privileges on table public.account_requests
    from public, anon, authenticated;
grant all privileges on table public.account_requests to service_role;
grant usage, select on sequence public.account_requests_id_seq to service_role;

-- 2. Private throttle state for request_account. Owner only; never exposed.
create table if not exists private.account_request_attempts (
    attempt_key text primary key,
    request_count integer not null default 0,
    window_started_at timestamptz not null default now()
);

revoke all on table private.account_request_attempts
    from public, anon, authenticated, service_role;

-- 3. A visitor asks for an account. Only the hash is stored.
create or replace function public.request_account(
    p_username text,
    p_email text,
    p_password text,
    p_license_key text,
    p_message text default '',
    p_plan text default 'month'
)
returns jsonb
language plpgsql
security definer
set search_path = public, extensions, pg_temp
as $$
declare
    v_username text := btrim(coalesce(p_username, ''));
    v_email text := lower(btrim(coalesce(p_email, '')));
    v_password text := coalesce(p_password, '');
    v_license_key text := btrim(coalesce(p_license_key, ''));
    v_message text := btrim(coalesce(p_message, ''));
    v_plan text := lower(btrim(coalesce(nullif(p_plan, ''), 'month')));
    v_key_username text;
    v_key_email text;
    v_request_id bigint;
begin
    if v_username = '' or v_email = '' or v_password = '' or v_license_key = '' then
        return jsonb_build_object('ok', false, 'error', 'invalid');
    end if;
    if v_email !~* '^[^[:space:]@]+@[^[:space:]@]+\.[^[:space:]@]+$' then
        return jsonb_build_object('ok', false, 'error', 'invalid_email');
    end if;
    if v_plan not in ('week', 'month', 'exam') then
        return jsonb_build_object('ok', false, 'error', 'invalid_plan');
    end if;
    if char_length(v_username) > 64
       or char_length(v_email) > 254
       or char_length(v_password) > 256
       or char_length(v_license_key) > 128
       or char_length(v_message) > 2000 then
        return jsonb_build_object('ok', false, 'error', 'invalid');
    end if;

    v_key_username := encode(
        extensions.digest('username|' || lower(v_username), 'sha256'), 'hex'
    );
    v_key_email := encode(
        extensions.digest('email|' || lower(v_email), 'sha256'), 'hex'
    );

    if exists (
        select 1
        from private.account_request_attempts a
        where a.attempt_key = any(array[v_key_username, v_key_email])
          and a.window_started_at > now() - interval '1 hour'
          and a.request_count >= 5
    ) then
        return jsonb_build_object('ok', false, 'error', 'rate_limited');
    end if;

    insert into private.account_request_attempts(
        attempt_key, request_count, window_started_at
    )
    select k, 1, now()
    from unnest(array[v_key_username, v_key_email]) as k
    on conflict (attempt_key) do update
    set request_count = case
            when private.account_request_attempts.window_started_at
                 <= now() - interval '1 hour' then 1
            else private.account_request_attempts.request_count + 1
        end,
        window_started_at = case
            when private.account_request_attempts.window_started_at
                 <= now() - interval '1 hour' then now()
            else private.account_request_attempts.window_started_at
        end;

    if exists (
        select 1
        from public.account_requests ar
        where ar.status = 'pending'
          and (
              lower(btrim(ar.username)) = lower(v_username)
              or lower(btrim(ar.email)) = lower(v_email)
          )
    ) then
        return jsonb_build_object('ok', false, 'error', 'pending_exists');
    end if;

    insert into public.account_requests(
        username, email, password_hash, license_key, desired_plan, message, status
    )
    values (
        v_username,
        v_email,
        extensions.crypt(v_password, extensions.gen_salt('bf', 12)),
        v_license_key,
        v_plan,
        v_message,
        'pending'
    )
    returning id into v_request_id;

    return jsonb_build_object(
        'ok', true,
        'status', 'pending',
        'request_id', v_request_id
    );
exception when unique_violation then
    return jsonb_build_object('ok', false, 'error', 'pending_exists');
when others then
    return jsonb_build_object('ok', false, 'error', 'server_error');
end;
$$;

-- 4. Server-side login: use plan end_date and blocked/expired status too.
create or replace function public.login_licence(
    p_username text,
    p_password text,
    p_license_key text,
    p_hwids text[]
)
returns jsonb
language plpgsql
security definer
set search_path = public, extensions, pg_temp
as $$
declare
    v_username text := btrim(coalesce(p_username, ''));
    v_password text := coalesce(p_password, '');
    v_license_input text := btrim(coalesce(p_license_key, ''));
    v_candidates text[];
    v_primary text;
    v_license_key text;
    v_db_username text;
    v_password_hash text;
    v_expires_raw text;
    v_expires timestamptz;
    v_end_date date;
    v_start_date date;
    v_plan text;
    v_device_limit integer;
    v_status text;
    v_days_left integer;
    v_ge_email text;
    v_db_hwid text;
    v_candidate text;
    v_binding_warning boolean := false;
    v_attempt_key text;
    v_attempt private.login_attempts%rowtype;
    v_failed_count integer;
    v_first_failed timestamptz;
    v_locked_until timestamptz;
    v_request_status text;
    v_request_hash text;
    v_license_found boolean := false;
begin
    select coalesce(array_agg(c order by ord), '{}'::text[])
    into v_candidates
    from (
        select btrim(x) as c, ord
        from unnest(coalesce(p_hwids, '{}'::text[])) with ordinality as t(x, ord)
        where btrim(coalesce(x, '')) <> ''
        order by ord
        limit 32
    ) s;

    if coalesce(array_length(v_candidates, 1), 0) = 0 then
        return jsonb_build_object('ok', false, 'error', 'no_hwid');
    end if;
    v_primary := v_candidates[1];

    if v_username = '' or v_password = '' or v_license_input = '' then
        return jsonb_build_object('ok', false, 'error', 'invalid');
    end if;

    if exists (
        select 1
        from public.hwid_blacklist b
        where btrim(coalesce(b.hwid::text, '')) = any(v_candidates)
    ) then
        return jsonb_build_object('ok', false, 'error', 'banned');
    end if;

    v_attempt_key := encode(
        extensions.digest(lower(v_username) || '|' || lower(v_license_input), 'sha256'),
        'hex'
    );

    select * into v_attempt
    from private.login_attempts
    where attempt_key = v_attempt_key;

    if found
       and v_attempt.locked_until is not null
       and v_attempt.locked_until > now() then
        return jsonb_build_object('ok', false, 'error', 'rate_limited');
    end if;

    select
        l.license_key::text,
        l.app_username::text,
        l.password_hash,
        l.expires_at::text,
        l.ge_email::text,
        coalesce(l.hwid::text, ''),
        l.plan,
        l.start_date,
        l.end_date,
        l.device_limit,
        l.status
    into
        v_license_key,
        v_db_username,
        v_password_hash,
        v_expires_raw,
        v_ge_email,
        v_db_hwid,
        v_plan,
        v_start_date,
        v_end_date,
        v_device_limit,
        v_status
    from public.licenses l
    where l.license_key::text = v_license_input
      and l.app_username::text = v_username
    limit 1;
    v_license_found := found;

    select ar.status, ar.password_hash
    into v_request_status, v_request_hash
    from public.account_requests ar
    where lower(btrim(ar.username)) = lower(v_username)
      and ar.license_key::text = v_license_input
    order by ar.id desc
    limit 1;

    if v_password_hash is null and v_request_hash is not null then
        v_password_hash := v_request_hash;
    end if;

    if v_password_hash is null
       or extensions.crypt(v_password, v_password_hash) <> v_password_hash then
        if v_attempt.attempt_key is null
           or v_attempt.first_failed_at < now() - interval '15 minutes' then
            v_failed_count := 1;
            v_first_failed := now();
        else
            v_failed_count := v_attempt.failed_count + 1;
            v_first_failed := v_attempt.first_failed_at;
        end if;

        v_locked_until := case
            when v_failed_count >= 10 then now() + interval '15 minutes'
            else null
        end;

        insert into private.login_attempts(
            attempt_key, failed_count, first_failed_at, locked_until
        )
        values (
            v_attempt_key, v_failed_count, v_first_failed, v_locked_until
        )
        on conflict (attempt_key) do update
        set failed_count = excluded.failed_count,
            first_failed_at = excluded.first_failed_at,
            locked_until = excluded.locked_until;

        return jsonb_build_object('ok', false, 'error', 'invalid');
    end if;

    delete from private.login_attempts where attempt_key = v_attempt_key;

    if v_request_status = 'refused' then
        return jsonb_build_object('ok', false, 'error', 'refused');
    end if;

    if v_request_status = 'blocked' then
        return jsonb_build_object('ok', false, 'error', 'blocked');
    end if;

    if v_request_status = 'pending' then
        return jsonb_build_object('ok', false, 'error', 'pending');
    end if;

    if not v_license_found then
        return jsonb_build_object('ok', false, 'error', 'invalid');
    end if;

    if v_status = 'blocked' then
        return jsonb_build_object('ok', false, 'error', 'blocked');
    end if;

    if v_end_date is null then
        if v_expires_raw is null or btrim(v_expires_raw) = '' then
            return jsonb_build_object('ok', false, 'error', 'bad_expiry');
        end if;
        begin
            v_expires := v_expires_raw::timestamptz;
        exception when others then
            return jsonb_build_object('ok', false, 'error', 'bad_expiry');
        end;
        v_end_date := (v_expires at time zone 'UTC')::date;
    end if;

    if v_status = 'expired' or v_end_date < current_date then
        return jsonb_build_object('ok', false, 'error', 'expired');
    end if;

    v_days_left := greatest(0, v_end_date - current_date);
    v_plan := coalesce(nullif(btrim(v_plan), ''), 'month');
    v_device_limit := greatest(1, coalesce(v_device_limit, 1));

    v_db_hwid := btrim(coalesce(v_db_hwid, ''));

    if v_db_hwid = '' then
        begin
            update public.licenses
            set hwid = v_primary
            where license_key::text = v_license_key
              and app_username::text = v_db_username;
            if not found then
                return jsonb_build_object('ok', false, 'error', 'binding_failed');
            end if;
            v_db_hwid := v_primary;
        exception when others then
            return jsonb_build_object('ok', false, 'error', 'binding_failed');
        end;
    else
        select c into v_candidate
        from unnest(v_candidates) as c
        where lower(c) = lower(v_db_hwid)
        limit 1;

        if v_candidate is not null then
            if lower(v_candidate) <> lower(v_primary) then
                begin
                    update public.licenses
                    set hwid = v_primary
                    where license_key::text = v_license_key
                      and app_username::text = v_db_username;
                    if not found then
                        v_binding_warning := true;
                    else
                        v_db_hwid := v_primary;
                    end if;
                exception when others then
                    v_binding_warning := true;
                end;
            end if;
        elsif v_db_hwid ~ '^[0-9]+$' then
            begin
                update public.licenses
                set hwid = v_primary
                where license_key::text = v_license_key
                  and app_username::text = v_db_username;
                if not found then
                    return jsonb_build_object('ok', false, 'error', 'binding_failed');
                end if;
                v_db_hwid := v_primary;
            exception when others then
                return jsonb_build_object('ok', false, 'error', 'binding_failed');
            end;
        else
            return jsonb_build_object(
                'ok', false,
                'error', 'other_machine',
                'stored_code', left(v_db_hwid, 8) || '...' || right(v_db_hwid, 4)
            );
        end if;
    end if;

    return jsonb_build_object(
        'ok', true,
        'license', jsonb_build_object(
            'license_key', v_license_key,
            'app_username', v_db_username,
            'expires_at', v_expires_raw,
            'ge_email', v_ge_email,
            'hwid', v_db_hwid,
            'plan', v_plan,
            'start_date', v_start_date,
            'end_date', v_end_date,
            'device_limit', v_device_limit,
            'status', v_status,
            'days_left', v_days_left
        ),
        'binding_warning', v_binding_warning
    );
end;
$$;

-- 5. Server-side heartbeat: reject blocked or expired plans too.
create or replace function public.update_licence_heartbeat(
    p_username text,
    p_license_key text,
    p_hwid text,
    p_status text
)
returns jsonb
language plpgsql
security definer
set search_path = public, pg_temp
as $$
declare
    v_username text := btrim(coalesce(p_username, ''));
    v_license_key text := btrim(coalesce(p_license_key, ''));
    v_hwid text := btrim(coalesce(p_hwid, ''));
    v_status text := upper(btrim(coalesce(p_status, '')));
    v_license jsonb;
    v_row_status text;
    v_end_date date;
    v_days_left integer;
    v_request_status text;
begin
    if v_username = '' or v_license_key = '' or v_hwid = '' then
        return jsonb_build_object('ok', false, 'error', 'invalid');
    end if;

    if v_status not in ('FARMING', 'IDLE', 'OFFLINE') then
        return jsonb_build_object('ok', false, 'error', 'invalid_status');
    end if;

    select ar.status
    into v_request_status
    from public.account_requests ar
    where lower(btrim(ar.username)) = lower(v_username)
      and ar.license_key::text = v_license_key
    order by ar.id desc
    limit 1;

    if v_request_status in ('pending', 'refused', 'blocked') then
        return jsonb_build_object('ok', false, 'error', v_request_status);
    end if;

    select l.status, l.end_date
    into v_row_status, v_end_date
    from public.licenses l
    where l.license_key::text = v_license_key
      and l.app_username::text = v_username
      and lower(btrim(coalesce(l.hwid::text, ''))) = lower(v_hwid)
      and not exists (
          select 1
          from public.hwid_blacklist b
          where btrim(coalesce(b.hwid::text, '')) = v_hwid
      )
    limit 1;

    if not found then
        return jsonb_build_object('ok', false, 'error', 'not_authorised');
    end if;

    if v_row_status = 'blocked' then
        return jsonb_build_object('ok', false, 'error', 'blocked');
    end if;

    if v_row_status = 'expired' or v_end_date is null or v_end_date < current_date then
        return jsonb_build_object('ok', false, 'error', 'expired');
    end if;

    v_days_left := greatest(0, v_end_date - current_date);

    select jsonb_build_object(
        'license_key', l.license_key::text,
        'app_username', l.app_username::text,
        'expires_at', l.expires_at::text,
        'ge_email', l.ge_email::text,
        'plan', l.plan,
        'start_date', l.start_date,
        'end_date', l.end_date,
        'device_limit', l.device_limit,
        'status', l.status,
        'days_left', v_days_left
    )
    into v_license
    from public.licenses l
    where l.license_key::text = v_license_key
      and l.app_username::text = v_username
    limit 1;

    update public.active_sessions
    set hwid = v_hwid,
        current_status = v_status,
        last_heartbeat = now()
    where app_username::text = v_username;

    if not found then
        insert into public.active_sessions(
            app_username, hwid, current_status, last_heartbeat
        )
        values (v_username, v_hwid, v_status, now());
    end if;

    return jsonb_build_object('ok', true, 'license', v_license);
exception when others then
    return jsonb_build_object('ok', false, 'error', 'server_error');
end;
$$;

-- 6. Owner decision: approve, refuse or block. Service_role only.
create or replace function public.decide_account(
    p_request_id bigint,
    p_decision text,
    p_license_key text default null,
    p_plan text default null,
    p_start_date date default null,
    p_end_date date default null,
    p_note text default '',
    p_decided_by text default null
)
returns jsonb
language plpgsql
security definer
set search_path = public, extensions, pg_temp
as $$
declare
    v_request public.account_requests%rowtype;
    v_decision text := lower(btrim(coalesce(p_decision, '')));
    v_username text;
    v_email text;
    v_password_hash text;
    v_license_key text;
    v_plan text;
    v_start date;
    v_end date;
    v_note text := btrim(coalesce(p_note, ''));
    v_actor text := coalesce(nullif(btrim(coalesce(p_decided_by, '')), ''), current_user);
begin
    if p_request_id is null
       or v_decision not in ('approved', 'refused', 'blocked') then
        return jsonb_build_object('ok', false, 'error', 'invalid');
    end if;

    select * into v_request
    from public.account_requests
    where id = p_request_id
    for update;

    if not found then
        return jsonb_build_object('ok', false, 'error', 'not_found');
    end if;

    if v_request.status = 'approved' and v_decision = 'blocked' then
        update public.account_requests
        set status = 'blocked',
            decided_at = now(),
            decided_by = v_actor,
            decision_note = case when v_note <> '' then v_note else decision_note end
        where id = v_request.id;

        update public.licenses
        set status = 'blocked'
        where license_key::text = v_request.license_key::text;

        return jsonb_build_object(
            'ok', true,
            'request_id', v_request.id,
            'status', 'blocked'
        );
    end if;

    if v_request.status <> 'pending' then
        return jsonb_build_object('ok', false, 'error', 'already_decided');
    end if;

    if v_decision in ('refused', 'blocked') then
        update public.account_requests
        set status = v_decision,
            decided_at = now(),
            decided_by = v_actor,
            decision_note = v_note
        where id = v_request.id;
        return jsonb_build_object(
            'ok', true,
            'request_id', v_request.id,
            'status', v_decision
        );
    end if;

    v_username := btrim(coalesce(v_request.username, ''));
    v_email := btrim(coalesce(v_request.email, ''));
    v_password_hash := v_request.password_hash;
    v_license_key := coalesce(
        nullif(btrim(coalesce(p_license_key, '')), ''),
        btrim(coalesce(v_request.license_key, ''))
    );
    if v_username = '' or v_password_hash is null or v_password_hash = ''
       or v_license_key = '' then
        return jsonb_build_object('ok', false, 'error', 'missing_fields');
    end if;

    v_plan := lower(btrim(coalesce(
        nullif(p_plan, ''),
        nullif(v_request.desired_plan, ''),
        'month'
    )));
    if v_plan not in ('week', 'month', 'exam') then
        return jsonb_build_object('ok', false, 'error', 'invalid_plan');
    end if;

    v_start := coalesce(p_start_date, current_date);
    if v_plan = 'week' then
        v_end := coalesce(p_end_date, v_start + 7);
    elsif v_plan = 'month' then
        v_end := coalesce(p_end_date, v_start + 30);
    else
        v_end := p_end_date;
        if v_end is null then
            return jsonb_build_object('ok', false, 'error', 'end_date_required');
        end if;
    end if;
    if v_end < v_start then
        return jsonb_build_object('ok', false, 'error', 'end_before_start');
    end if;

    update public.licenses
    set app_username = v_username,
        password_hash = v_password_hash,
        ge_email = v_email,
        expires_at = (v_end::timestamp + interval '1 day'),
        plan = v_plan,
        start_date = v_start,
        end_date = v_end,
        status = 'active'
    where license_key::text = v_license_key;

    if not found then
        insert into public.licenses(
            license_key, app_username, password_hash, ge_email, hwid,
            expires_at, plan, start_date, end_date, device_limit, status
        )
        values (
            v_license_key,
            v_username,
            v_password_hash,
            v_email,
            '',
            (v_end::timestamp + interval '1 day'),
            v_plan,
            v_start,
            v_end,
            1,
            'active'
        );
    end if;

    update public.account_requests
    set status = 'approved',
        license_key = v_license_key,
        desired_plan = v_plan,
        decided_at = now(),
        decided_by = v_actor,
        decision_note = v_note
    where id = v_request.id;

    return jsonb_build_object(
        'ok', true,
        'request_id', v_request.id,
        'status', 'approved',
        'license_key', v_license_key,
        'plan', v_plan,
        'start_date', v_start,
        'end_date', v_end
    );
exception when unique_violation then
    return jsonb_build_object('ok', false, 'error', 'duplicate');
when others then
    return jsonb_build_object('ok', false, 'error', 'server_error');
end;
$$;

-- 7. Owner list helper for the admin script. No password hashes are returned.
create or replace function public.admin_list_account_requests()
returns jsonb
language sql
security definer
set search_path = public, pg_temp
as $$
    select coalesce(
        jsonb_agg(row_to_json(row_data)::jsonb order by row_data.created_at desc),
        '[]'::jsonb
    )
    from (
        select
            id,
            username,
            email,
            license_key,
            desired_plan,
            message,
            status,
            created_at,
            decided_at,
            decided_by,
            decision_note
        from public.account_requests
    ) row_data;
$$;

-- 8. Grants. request_account is public; owner decisions stay service_role only.
revoke all on function public.request_account(text, text, text, text, text, text)
    from public, authenticated;
grant execute on function public.request_account(text, text, text, text, text, text)
    to anon, service_role;

revoke all on function public.decide_account(bigint, text, text, text, date, date, text, text)
    from public, anon, authenticated;
grant execute on function public.decide_account(bigint, text, text, text, date, date, text, text)
    to service_role;

revoke all on function public.admin_list_account_requests()
    from public, anon, authenticated;
grant execute on function public.admin_list_account_requests()
    to service_role;

revoke all on function public.login_licence(text, text, text, text[])
    from public, authenticated;
revoke all on function public.update_licence_heartbeat(text, text, text, text)
    from public, authenticated;
grant execute on function public.login_licence(text, text, text, text[])
    to anon, service_role;
grant execute on function public.update_licence_heartbeat(text, text, text, text)
    to anon, service_role;

commit;

-- Checks to run after the commit. Expected results:
--   * account_requests has rowsecurity = true and statuses pending/approved/refused/blocked;
--   * only service_role can execute decide_account and admin_list_account_requests;
--   * anon and service_role can execute request_account.
select column_name, data_type, is_nullable
from information_schema.columns
where table_schema = 'public'
  and table_name = 'account_requests'
order by ordinal_position;

select tablename, rowsecurity
from pg_tables
where schemaname = 'public'
  and tablename = 'account_requests';
