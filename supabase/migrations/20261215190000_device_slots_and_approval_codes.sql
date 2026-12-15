-- Device slots, one-time approval codes and per-device heartbeats.
--
-- Additive migration for Global Exam Bot. Run it after
-- 20261215170000_plans_and_discount_codes.sql, in one piece in the Supabase SQL
-- editor. The two older migrations are not changed.
--
-- After this migration:
--   * a licence has 3 device slots by default, and the owner can set 1 to 5;
--   * the first computer that signs in registers itself;
--   * any other computer needs a one-time approval code from the owner;
--   * a code is bound to one machine code, expires after 24 hours and is spent
--     on first use;
--   * at most 2 registered computers may run the app at the same time;
--   * the app can list and remove its own devices;
--   * a blocked or expired licence cannot register a device;
--   * admin_* functions stay callable only with the service_role key.

begin;

create schema if not exists extensions;
create extension if not exists pgcrypto with schema extensions;

-- 1. Three slots by default, 1 to 5 per licence.
alter table public.licenses alter column device_limit set default 3;

update public.licenses
set device_limit = 3
where device_limit is null or device_limit < 1;

update public.licenses
set device_limit = 5
where device_limit > 5;

alter table public.licenses drop constraint if exists licenses_device_limit_check;
alter table public.licenses
    add constraint licenses_device_limit_check
    check (device_limit between 1 and 5);

-- 2. Registered computers. One row per licence and machine code.
create table if not exists public.licence_devices (
    id bigserial primary key,
    license_key text not null,
    hwid text not null,
    device_name text not null default '',
    platform text not null default '',
    created_at timestamptz not null default now(),
    last_seen timestamptz not null default now(),
    last_status text not null default 'OFFLINE',
    unique (license_key, hwid)
);

create index if not exists licence_devices_license_idx
    on public.licence_devices (license_key);

-- 3. One-time approval codes. The owner creates one for a machine code.
create table if not exists public.device_approval_codes (
    code text primary key,
    license_key text not null,
    hwid text not null,
    created_at timestamptz not null default now(),
    expires_at timestamptz not null default (now() + interval '24 hours'),
    used_at timestamptz
);

create index if not exists device_approval_codes_license_idx
    on public.device_approval_codes (license_key);

-- 4. Same lock-down as the legacy tables: no direct client access.
alter table public.licence_devices enable row level security;
alter table public.device_approval_codes enable row level security;

revoke all privileges on table public.licence_devices
    from public, anon, authenticated;
revoke all privileges on table public.device_approval_codes
    from public, anon, authenticated;
grant all privileges on table public.licence_devices to service_role;
grant all privileges on table public.device_approval_codes to service_role;

-- 5. Login: the first computer registers itself, another needs a code.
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
    v_lower text[];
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
    v_device_id bigint;
    v_devices_used integer;
    v_attempt_key text;
    v_attempt private.login_attempts%rowtype;
    v_failed_count integer;
    v_first_failed timestamptz;
    v_locked_until timestamptz;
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

    select coalesce(array_agg(lower(c)), '{}'::text[]) into v_lower
    from unnest(v_candidates) c;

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

    if not found
       or v_password_hash is null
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
    v_device_limit := least(5, greatest(1, coalesce(v_device_limit, 3)));

    -- The first computer on a licence registers itself. A licence already
    -- bound to another machine keeps that binding and needs a code.
    select count(*) into v_devices_used
    from public.licence_devices d
    where d.license_key = v_license_key;

    if v_devices_used = 0
       and (btrim(coalesce(v_db_hwid, '')) = ''
            or lower(v_db_hwid) = any(v_lower)) then
        insert into public.licence_devices (license_key, hwid)
        values (v_license_key, v_primary)
        on conflict (license_key, hwid) do nothing;
    end if;

    select d.id into v_device_id
    from public.licence_devices d
    where d.license_key = v_license_key
      and lower(d.hwid) = any(v_lower)
    limit 1;

    if v_device_id is null then
        select count(*) into v_devices_used
        from public.licence_devices d
        where d.license_key = v_license_key;

        return jsonb_build_object(
            'ok', false,
            'error', 'device_not_registered',
            'machine_code', v_primary,
            'device_limit', v_device_limit,
            'devices_used', v_devices_used
        );
    end if;

    update public.licence_devices
    set last_seen = now(),
        last_status = 'IDLE'
    where id = v_device_id;

    -- Keep the old single-value binding for the owner's list and old clients.
    if btrim(coalesce(v_db_hwid, '')) = '' then
        update public.licenses
        set hwid = v_primary
        where license_key::text = v_license_key
          and app_username::text = v_db_username;
        v_db_hwid := v_primary;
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
        )
    );
end;
$$;

-- 6. Register a new computer with a one-time approval code.
create or replace function public.register_device(
    p_username text,
    p_password text,
    p_license_key text,
    p_hwids text[],
    p_code text,
    p_device_name text default '',
    p_platform text default ''
)
returns jsonb
language plpgsql
security definer
set search_path = public, extensions, pg_temp
as $$
declare
    v_username text := btrim(coalesce(p_username, ''));
    v_password text := coalesce(p_password, '');
    v_license_key text := btrim(coalesce(p_license_key, ''));
    v_code_input text := upper(btrim(coalesce(p_code, '')));
    v_candidates text[];
    v_lower text[];
    v_primary text;
    v_row public.licenses%rowtype;
    v_code public.device_approval_codes%rowtype;
    v_devices_used integer;
    v_limit integer;
    v_device_id bigint;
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

    select coalesce(array_agg(lower(c)), '{}'::text[]) into v_lower
    from unnest(v_candidates) c;

    if v_username = '' or v_password = '' or v_license_key = '' then
        return jsonb_build_object('ok', false, 'error', 'invalid');
    end if;

    select * into v_row
    from public.licenses l
    where l.license_key::text = v_license_key
      and l.app_username::text = v_username
    limit 1;

    if not found
       or v_row.password_hash is null
       or extensions.crypt(v_password, v_row.password_hash) <> v_row.password_hash then
        return jsonb_build_object('ok', false, 'error', 'invalid');
    end if;

    -- A blocked or expired licence cannot register a device.
    if v_row.status = 'blocked' then
        return jsonb_build_object('ok', false, 'error', 'blocked');
    end if;

    if v_row.status = 'expired'
       or v_row.end_date is null
       or v_row.end_date < current_date then
        return jsonb_build_object('ok', false, 'error', 'expired');
    end if;

    if exists (
        select 1
        from public.hwid_blacklist b
        where btrim(coalesce(b.hwid::text, '')) = any(v_candidates)
    ) then
        return jsonb_build_object('ok', false, 'error', 'banned');
    end if;

    select d.id into v_device_id
    from public.licence_devices d
    where d.license_key = v_license_key
      and lower(d.hwid) = any(v_lower)
    limit 1;

    -- Already registered: nothing to spend.
    if v_device_id is not null then
        update public.licence_devices
        set last_seen = now()
        where id = v_device_id;

        return jsonb_build_object(
            'ok', true,
            'license', jsonb_build_object(
                'license_key', v_row.license_key::text,
                'app_username', v_row.app_username::text,
                'expires_at', v_row.expires_at::text,
                'ge_email', v_row.ge_email::text,
                'hwid', v_primary,
                'plan', v_row.plan,
                'start_date', v_row.start_date,
                'end_date', v_row.end_date,
                'device_limit', least(5, greatest(1, coalesce(v_row.device_limit, 3))),
                'status', v_row.status,
                'days_left', greatest(0, v_row.end_date - current_date)
            )
        );
    end if;

    v_limit := least(5, greatest(1, coalesce(v_row.device_limit, 3)));

    select count(*) into v_devices_used
    from public.licence_devices d
    where d.license_key = v_license_key;

    if v_devices_used >= v_limit then
        return jsonb_build_object(
            'ok', false,
            'error', 'slots_full',
            'device_limit', v_limit,
            'devices_used', v_devices_used
        );
    end if;

    if v_code_input = '' then
        return jsonb_build_object('ok', false, 'error', 'code_required');
    end if;

    select * into v_code
    from public.device_approval_codes c
    where upper(c.code) = v_code_input
    for update;

    if not found or v_code.license_key <> v_license_key then
        return jsonb_build_object('ok', false, 'error', 'bad_code');
    end if;

    if v_code.used_at is not null then
        return jsonb_build_object('ok', false, 'error', 'code_used');
    end if;

    if v_code.expires_at <= now() then
        return jsonb_build_object('ok', false, 'error', 'code_expired');
    end if;

    if not (lower(v_code.hwid) = any(v_lower)) then
        return jsonb_build_object('ok', false, 'error', 'code_other_machine');
    end if;

    insert into public.licence_devices (license_key, hwid, device_name, platform)
    values (
        v_license_key,
        v_primary,
        left(btrim(coalesce(p_device_name, '')), 80),
        left(btrim(coalesce(p_platform, '')), 40)
    )
    on conflict (license_key, hwid) do nothing;

    update public.device_approval_codes
    set used_at = now()
    where code = v_code.code;

    return jsonb_build_object(
        'ok', true,
        'license', jsonb_build_object(
            'license_key', v_row.license_key::text,
            'app_username', v_row.app_username::text,
            'expires_at', v_row.expires_at::text,
            'ge_email', v_row.ge_email::text,
            'hwid', v_primary,
            'plan', v_row.plan,
            'start_date', v_row.start_date,
            'end_date', v_row.end_date,
            'device_limit', v_limit,
            'status', v_row.status,
            'days_left', greatest(0, v_row.end_date - current_date)
        )
    );
exception when others then
    return jsonb_build_object('ok', false, 'error', 'server_error');
end;
$$;

-- 7. Heartbeat: real last-seen time per device, and at most 2 running.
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
    v_device_id bigint;
    v_running integer;
begin
    if v_username = '' or v_license_key = '' or v_hwid = '' then
        return jsonb_build_object('ok', false, 'error', 'invalid');
    end if;

    if v_status not in ('FARMING', 'IDLE', 'OFFLINE') then
        return jsonb_build_object('ok', false, 'error', 'invalid_status');
    end if;

    select l.status, l.end_date
    into v_row_status, v_end_date
    from public.licenses l
    where l.license_key::text = v_license_key
      and l.app_username::text = v_username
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

    if exists (
        select 1
        from public.hwid_blacklist b
        where btrim(coalesce(b.hwid::text, '')) = v_hwid
    ) then
        return jsonb_build_object('ok', false, 'error', 'not_authorised');
    end if;

    select d.id into v_device_id
    from public.licence_devices d
    where d.license_key = v_license_key
      and lower(d.hwid) = lower(v_hwid)
    limit 1;

    if v_device_id is null then
        return jsonb_build_object('ok', false, 'error', 'device_not_registered');
    end if;

    -- Two computers may run the app at the same time. A device counts as
    -- running while its last heartbeat is fresh and it did not report OFFLINE.
    if v_status in ('FARMING', 'IDLE') then
        select count(*) into v_running
        from public.licence_devices d
        where d.license_key = v_license_key
          and d.id <> v_device_id
          and d.last_status in ('FARMING', 'IDLE')
          and d.last_seen > now() - interval '2 minutes';

        if v_running >= 2 then
            return jsonb_build_object(
                'ok', false,
                'error', 'too_many_running',
                'running', v_running
            );
        end if;
    end if;

    update public.licence_devices
    set last_seen = now(),
        last_status = v_status
    where id = v_device_id;

    v_days_left := greatest(0, v_end_date - current_date);

    select jsonb_build_object(
        'license_key', l.license_key::text,
        'app_username', l.app_username::text,
        'expires_at', l.expires_at::text,
        'ge_email', l.ge_email::text,
        'plan', l.plan,
        'start_date', l.start_date,
        'end_date', l.end_date,
        'device_limit', least(5, greatest(1, coalesce(l.device_limit, 3))),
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

-- 8. The app lists its own devices. Only a registered computer may ask.
create or replace function public.list_licence_devices(
    p_username text,
    p_license_key text,
    p_hwid text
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
    v_limit integer;
    v_devices jsonb;
begin
    if v_username = '' or v_license_key = '' or v_hwid = '' then
        return jsonb_build_object('ok', false, 'error', 'invalid');
    end if;

    if not exists (
        select 1
        from public.licence_devices d
        join public.licenses l
          on l.license_key::text = d.license_key
         and l.app_username::text = v_username
        where d.license_key = v_license_key
          and lower(d.hwid) = lower(v_hwid)
    ) then
        return jsonb_build_object('ok', false, 'error', 'not_authorised');
    end if;

    select least(5, greatest(1, coalesce(l.device_limit, 3)))
    into v_limit
    from public.licenses l
    where l.license_key::text = v_license_key
      and l.app_username::text = v_username
    limit 1;

    select coalesce(jsonb_agg(row_to_json(row_data)::jsonb order by row_data.created_at), '[]'::jsonb)
    into v_devices
    from (
        select
            d.id,
            d.device_name as name,
            d.platform,
            d.created_at,
            d.last_seen,
            d.last_status,
            (d.last_status in ('FARMING', 'IDLE')
             and d.last_seen > now() - interval '2 minutes') as running,
            (lower(d.hwid) = lower(v_hwid)) as current
        from public.licence_devices d
        where d.license_key = v_license_key
    ) row_data;

    return jsonb_build_object(
        'ok', true,
        'device_limit', coalesce(v_limit, 3),
        'devices', v_devices
    );
end;
$$;

-- 9. Remove a device from the app. The slot becomes free.
create or replace function public.remove_licence_device(
    p_username text,
    p_license_key text,
    p_hwid text,
    p_device_id bigint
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
begin
    if v_username = '' or v_license_key = '' or v_hwid = '' or p_device_id is null then
        return jsonb_build_object('ok', false, 'error', 'invalid');
    end if;

    if not exists (
        select 1
        from public.licence_devices d
        join public.licenses l
          on l.license_key::text = d.license_key
         and l.app_username::text = v_username
        where d.license_key = v_license_key
          and lower(d.hwid) = lower(v_hwid)
    ) then
        return jsonb_build_object('ok', false, 'error', 'not_authorised');
    end if;

    delete from public.licence_devices d
    where d.id = p_device_id
      and d.license_key = v_license_key;

    if not found then
        return jsonb_build_object('ok', false, 'error', 'not_found');
    end if;

    return jsonb_build_object('ok', true, 'device_id', p_device_id);
end;
$$;

-- 10. Owner functions. They require the service_role key.
create or replace function public.admin_create_device_code(
    p_license_key text,
    p_hwid text,
    p_hours integer default 24
)
returns jsonb
language plpgsql
security definer
set search_path = public, extensions, pg_temp
as $$
declare
    v_key text := btrim(coalesce(p_license_key, ''));
    v_hwid text := btrim(coalesce(p_hwid, ''));
    v_hours integer := least(168, greatest(1, coalesce(p_hours, 24)));
    v_status text;
    v_end_date date;
    v_code text;
    v_expires timestamptz;
begin
    if v_key = '' or v_hwid = '' then
        return jsonb_build_object('ok', false, 'error', 'invalid');
    end if;

    select l.status, l.end_date
    into v_status, v_end_date
    from public.licenses l
    where l.license_key::text = v_key
    limit 1;

    if not found then
        return jsonb_build_object('ok', false, 'error', 'not_found');
    end if;

    if v_status = 'blocked' then
        return jsonb_build_object('ok', false, 'error', 'blocked');
    end if;

    if v_status = 'expired' or v_end_date is null or v_end_date < current_date then
        return jsonb_build_object('ok', false, 'error', 'expired');
    end if;

    if exists (
        select 1
        from public.licence_devices d
        where d.license_key = v_key
          and lower(d.hwid) = lower(v_hwid)
    ) then
        return jsonb_build_object('ok', false, 'error', 'already_registered');
    end if;

    loop
        v_code := upper(substr(encode(extensions.gen_random_bytes(6), 'hex'), 1, 8));
        exit when not exists (
            select 1 from public.device_approval_codes c where c.code = v_code
        );
    end loop;

    v_expires := now() + make_interval(hours => v_hours);

    insert into public.device_approval_codes(code, license_key, hwid, expires_at)
    values (v_code, v_key, v_hwid, v_expires);

    return jsonb_build_object(
        'ok', true,
        'code', v_code,
        'license_key', v_key,
        'hwid', v_hwid,
        'expires_at', v_expires
    );
exception when others then
    return jsonb_build_object('ok', false, 'error', 'server_error');
end;
$$;

create or replace function public.admin_list_licence_devices(
    p_license_key text
)
returns jsonb
language sql
security definer
set search_path = public, pg_temp
as $$
    select coalesce(jsonb_agg(row_to_json(row_data)::jsonb order by row_data.created_at), '[]'::jsonb)
    from (
        select
            d.id,
            d.license_key,
            d.hwid,
            d.device_name as name,
            d.platform,
            d.created_at,
            d.last_seen,
            d.last_status
        from public.licence_devices d
        where d.license_key = btrim(coalesce(p_license_key, ''))
    ) row_data;
$$;

create or replace function public.admin_remove_licence_device(
    p_license_key text,
    p_hwid text
)
returns jsonb
language plpgsql
security definer
set search_path = public, pg_temp
as $$
declare
    v_key text := btrim(coalesce(p_license_key, ''));
    v_hwid text := btrim(coalesce(p_hwid, ''));
begin
    if v_key = '' or v_hwid = '' then
        return jsonb_build_object('ok', false, 'error', 'invalid');
    end if;

    delete from public.licence_devices d
    where d.license_key = v_key
      and lower(d.hwid) = lower(v_hwid);

    if not found then
        return jsonb_build_object('ok', false, 'error', 'not_found');
    end if;

    return jsonb_build_object('ok', true, 'license_key', v_key, 'hwid', v_hwid);
end;
$$;

create or replace function public.admin_set_device_limit(
    p_license_key text,
    p_device_limit integer
)
returns jsonb
language plpgsql
security definer
set search_path = public, pg_temp
as $$
declare
    v_key text := btrim(coalesce(p_license_key, ''));
    v_limit integer := p_device_limit;
begin
    if v_key = '' or v_limit is null or v_limit < 1 or v_limit > 5 then
        return jsonb_build_object('ok', false, 'error', 'invalid');
    end if;

    update public.licenses
    set device_limit = v_limit
    where license_key::text = v_key;

    if not found then
        return jsonb_build_object('ok', false, 'error', 'not_found');
    end if;

    return jsonb_build_object('ok', true, 'license_key', v_key, 'device_limit', v_limit);
end;
$$;

-- 11. admin_create_licence now defaults to 3 slots and clamps to 1..5.
create or replace function public.admin_create_licence(
    p_username text,
    p_password text,
    p_license_key text,
    p_plan text,
    p_start_date date,
    p_end_date date,
    p_device_limit integer default 3,
    p_ge_email text default null
)
returns jsonb
language plpgsql
security definer
set search_path = public, extensions, pg_temp
as $$
declare
    v_username text := btrim(coalesce(p_username, ''));
    v_password text := coalesce(p_password, '');
    v_key text := btrim(coalesce(p_license_key, ''));
    v_plan text := lower(btrim(coalesce(p_plan, 'month')));
    v_start date := coalesce(p_start_date, current_date);
    v_end date := p_end_date;
    v_limit integer := least(5, greatest(1, coalesce(p_device_limit, 3)));
begin
    if v_username = '' or v_password = '' or v_key = '' then
        return jsonb_build_object('ok', false, 'error', 'invalid');
    end if;
    if v_plan not in ('week', 'month', 'exam') then
        return jsonb_build_object('ok', false, 'error', 'invalid_plan');
    end if;
    if v_plan = 'week' then
        v_end := coalesce(v_end, v_start + 7);
    elsif v_plan = 'month' then
        v_end := coalesce(v_end, v_start + 30);
    elsif v_end is null then
        return jsonb_build_object('ok', false, 'error', 'end_date_required');
    end if;
    if v_end < v_start then
        return jsonb_build_object('ok', false, 'error', 'end_before_start');
    end if;

    insert into public.licenses (
        license_key, app_username, password_hash, ge_email, hwid, expires_at,
        plan, start_date, end_date, device_limit, status
    )
    values (
        v_key,
        v_username,
        extensions.crypt(v_password, extensions.gen_salt('bf', 12)),
        nullif(btrim(coalesce(p_ge_email, '')), ''),
        '',
        (v_end::timestamp + interval '1 day'),
        v_plan,
        v_start,
        v_end,
        v_limit,
        'active'
    );
    return jsonb_build_object(
        'ok', true,
        'license_key', v_key,
        'plan', v_plan,
        'start_date', v_start,
        'end_date', v_end,
        'device_limit', v_limit
    );
exception when unique_violation then
    return jsonb_build_object('ok', false, 'error', 'duplicate');
when others then
    return jsonb_build_object('ok', false, 'error', 'server_error');
end;
$$;

-- 12. Grants. The app may call only the four device functions.
revoke all on function public.login_licence(text, text, text, text[])
    from public, authenticated;
revoke all on function public.update_licence_heartbeat(text, text, text, text)
    from public, authenticated;
revoke all on function public.register_device(text, text, text, text[], text, text, text)
    from public, authenticated;
revoke all on function public.list_licence_devices(text, text, text)
    from public, authenticated;
revoke all on function public.remove_licence_device(text, text, text, bigint)
    from public, authenticated;

grant execute on function public.login_licence(text, text, text, text[])
    to anon, service_role;
grant execute on function public.update_licence_heartbeat(text, text, text, text)
    to anon, service_role;
grant execute on function public.register_device(text, text, text, text[], text, text, text)
    to anon, service_role;
grant execute on function public.list_licence_devices(text, text, text)
    to anon, service_role;
grant execute on function public.remove_licence_device(text, text, text, bigint)
    to anon, service_role;

revoke all on function public.admin_create_device_code(text, text, integer)
    from public, anon, authenticated;
revoke all on function public.admin_list_licence_devices(text)
    from public, anon, authenticated;
revoke all on function public.admin_remove_licence_device(text, text)
    from public, anon, authenticated;
revoke all on function public.admin_set_device_limit(text, integer)
    from public, anon, authenticated;
revoke all on function public.admin_create_licence(text, text, text, text, date, date, integer, text)
    from public, anon, authenticated;

grant execute on function public.admin_create_device_code(text, text, integer)
    to service_role;
grant execute on function public.admin_list_licence_devices(text)
    to service_role;
grant execute on function public.admin_remove_licence_device(text, text)
    to service_role;
grant execute on function public.admin_set_device_limit(text, integer)
    to service_role;
grant execute on function public.admin_create_licence(text, text, text, text, date, date, integer, text)
    to service_role;

commit;

-- Checks to run after the commit. Expected results:
--   * device_limit defaults to 3 and stays between 1 and 5;
--   * licence_devices and device_approval_codes have rowsecurity = true;
--   * the four device functions are executable by anon and service_role;
--   * the admin_* functions are executable only by service_role.
select column_name, column_default
from information_schema.columns
where table_schema = 'public'
  and table_name = 'licenses'
  and column_name = 'device_limit';

select tablename, rowsecurity
from pg_tables
where schemaname = 'public'
  and tablename in ('licence_devices', 'device_approval_codes')
order by tablename;

select routine_name, grantee
from information_schema.role_routine_grants
where routine_schema = 'public'
  and routine_name in (
      'login_licence', 'update_licence_heartbeat', 'register_device',
      'list_licence_devices', 'remove_licence_device',
      'admin_create_device_code', 'admin_list_licence_devices',
      'admin_remove_licence_device', 'admin_set_device_limit'
  )
order by routine_name, grantee;
