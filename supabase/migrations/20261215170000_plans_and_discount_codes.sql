-- Plans, licence dates and discount codes.
--
-- Additive migration for OrbitAutoPilot. Run it after
-- 20261215120000_lock_legacy_licences.sql, in one piece in the Supabase SQL
-- editor. Existing columns are kept; new columns have safe defaults.
--
-- After this migration:
--   * licenses has plan, start_date, end_date, device_limit and status;
--   * discount_codes and discount_redemptions exist and are owner-only;
--   * login_licence and update_licence_heartbeat enforce status and end_date;
--   * redeem_discount_code checks and records a redemption on the server;
--   * admin_* functions are callable only with the service_role key.

begin;

create schema if not exists extensions;
create extension if not exists pgcrypto with schema extensions;

-- 1. Plan and date columns on the existing licence rows.
alter table public.licenses
    add column if not exists plan text not null default 'month';
alter table public.licenses
    add column if not exists start_date date not null default current_date;
alter table public.licenses
    add column if not exists end_date date not null default current_date;
alter table public.licenses
    add column if not exists device_limit integer not null default 1;
alter table public.licenses
    add column if not exists status text not null default 'active';

do $$
begin
    if not exists (
        select 1 from pg_constraint where conname = 'licenses_plan_check'
    ) then
        alter table public.licenses
            add constraint licenses_plan_check
            check (plan in ('week', 'month', 'exam'));
    end if;
    if not exists (
        select 1 from pg_constraint where conname = 'licenses_device_limit_check'
    ) then
        alter table public.licenses
            add constraint licenses_device_limit_check
            check (device_limit >= 1);
    end if;
    if not exists (
        select 1 from pg_constraint where conname = 'licenses_status_check'
    ) then
        alter table public.licenses
            add constraint licenses_status_check
            check (status in ('active', 'expired', 'blocked'));
    end if;
end
$$;

-- Backfill the new end date from the old expiry column. Keep the default date
-- if an old row holds an unparsable value.
do $$
begin
    update public.licenses
    set end_date = (expires_at::timestamptz at time zone 'UTC')::date
    where expires_at is not null
      and btrim(expires_at::text) <> '';
exception when others then
    null;
end
$$;

update public.licenses
set status = 'expired'
where status = 'active'
  and end_date < current_date;

-- 2. Discount codes and the redemption log.
create table if not exists public.discount_codes (
    code text primary key,
    percent integer not null check (percent between 1 and 100),
    max_uses integer not null default 1 check (max_uses >= 1),
    used_count integer not null default 0 check (used_count >= 0),
    expires_at date not null,
    active boolean not null default true,
    created_at timestamptz not null default now()
);

create table if not exists public.discount_redemptions (
    id bigserial primary key,
    code text not null references public.discount_codes(code) on delete cascade,
    license_key text not null,
    username text not null default '',
    redeemed_at timestamptz not null default now(),
    unique (code, license_key)
);

create index if not exists discount_redemptions_license_idx
    on public.discount_redemptions (license_key);

alter table public.discount_codes enable row level security;
alter table public.discount_redemptions enable row level security;

revoke all privileges on table public.discount_codes
    from public, anon, authenticated;
revoke all privileges on table public.discount_redemptions
    from public, anon, authenticated;
grant all privileges on table public.discount_codes to service_role;
grant all privileges on table public.discount_redemptions to service_role;

-- 3. Server-side login: use plan end_date and blocked/expired status too.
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

-- 4. Server-side heartbeat: reject blocked or expired plans too.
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

-- 5. Redeem a discount code. The client can call only this function, and the
--    server re-checks active, expiry, uses and the per-licence redemption row.
create or replace function public.redeem_discount_code(
    p_code text,
    p_username text,
    p_license_key text
)
returns jsonb
language plpgsql
security definer
set search_path = public, pg_temp
as $$
declare
    v_code text := upper(btrim(coalesce(p_code, '')));
    v_username text := btrim(coalesce(p_username, ''));
    v_license_key text := btrim(coalesce(p_license_key, ''));
    v_row public.discount_codes%rowtype;
    v_uses_left integer;
begin
    if v_code = '' or v_username = '' or v_license_key = '' then
        return jsonb_build_object('ok', false, 'error', 'invalid');
    end if;

    if not exists (
        select 1
        from public.licenses l
        where l.license_key::text = v_license_key
          and l.app_username::text = v_username
    ) then
        return jsonb_build_object('ok', false, 'error', 'invalid');
    end if;

    select * into v_row
    from public.discount_codes d
    where upper(d.code) = v_code
    for update;

    if not found then
        return jsonb_build_object('ok', false, 'error', 'invalid');
    end if;

    if not v_row.active then
        return jsonb_build_object('ok', false, 'error', 'inactive');
    end if;

    if v_row.expires_at < current_date then
        return jsonb_build_object('ok', false, 'error', 'expired');
    end if;

    if v_row.max_uses > 0 and v_row.used_count >= v_row.max_uses then
        return jsonb_build_object('ok', false, 'error', 'exhausted');
    end if;

    if exists (
        select 1
        from public.discount_redemptions r
        where upper(r.code) = v_code
          and r.license_key = v_license_key
    ) then
        return jsonb_build_object('ok', false, 'error', 'already_redeemed');
    end if;

    insert into public.discount_redemptions(code, license_key, username)
    values (v_row.code, v_license_key, v_username);

    update public.discount_codes
    set used_count = used_count + 1
    where code = v_row.code;

    v_uses_left := case
        when v_row.max_uses > 0 then greatest(0, v_row.max_uses - v_row.used_count - 1)
        else null
    end;

    return jsonb_build_object(
        'ok', true,
        'code', v_row.code,
        'percent', v_row.percent,
        'uses_left', v_uses_left
    );
exception when unique_violation then
    return jsonb_build_object('ok', false, 'error', 'already_redeemed');
when others then
    return jsonb_build_object('ok', false, 'error', 'server_error');
end;
$$;

-- 6. Admin functions for the owner's script. They require service_role.
create or replace function public.admin_create_licence(
    p_username text,
    p_password text,
    p_license_key text,
    p_plan text,
    p_start_date date,
    p_end_date date,
    p_device_limit integer default 1,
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
    v_limit integer := greatest(1, coalesce(p_device_limit, 1));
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
        'end_date', v_end
    );
exception when unique_violation then
    return jsonb_build_object('ok', false, 'error', 'duplicate');
when others then
    return jsonb_build_object('ok', false, 'error', 'server_error');
end;
$$;

create or replace function public.admin_extend_licence(
    p_license_key text,
    p_end_date date
)
returns jsonb
language plpgsql
security definer
set search_path = public, pg_temp
as $$
declare
    v_key text := btrim(coalesce(p_license_key, ''));
    v_end date := p_end_date;
begin
    if v_key = '' or v_end is null then
        return jsonb_build_object('ok', false, 'error', 'invalid');
    end if;
    update public.licenses
    set end_date = v_end,
        expires_at = (v_end::timestamp + interval '1 day'),
        status = case when status = 'blocked' then 'blocked' else 'active' end
    where license_key::text = v_key;
    if not found then
        return jsonb_build_object('ok', false, 'error', 'not_found');
    end if;
    return jsonb_build_object('ok', true, 'license_key', v_key, 'end_date', v_end);
end;
$$;

create or replace function public.admin_set_licence_status(
    p_license_key text,
    p_status text
)
returns jsonb
language plpgsql
security definer
set search_path = public, pg_temp
as $$
declare
    v_key text := btrim(coalesce(p_license_key, ''));
    v_status text := lower(btrim(coalesce(p_status, '')));
begin
    if v_key = '' or v_status not in ('active', 'expired', 'blocked') then
        return jsonb_build_object('ok', false, 'error', 'invalid');
    end if;
    update public.licenses
    set status = v_status
    where license_key::text = v_key;
    if not found then
        return jsonb_build_object('ok', false, 'error', 'not_found');
    end if;
    return jsonb_build_object('ok', true, 'license_key', v_key, 'status', v_status);
end;
$$;

create or replace function public.admin_create_discount_code(
    p_code text,
    p_percent integer,
    p_max_uses integer,
    p_expires_at date,
    p_active boolean default true
)
returns jsonb
language plpgsql
security definer
set search_path = public, pg_temp
as $$
declare
    v_code text := upper(btrim(coalesce(p_code, '')));
    v_percent integer := p_percent;
    v_max integer := p_max_uses;
begin
    if v_code = '' or v_percent is null or v_percent < 1 or v_percent > 100
       or v_max is null or v_max < 1 or p_expires_at is null then
        return jsonb_build_object('ok', false, 'error', 'invalid');
    end if;
    insert into public.discount_codes(code, percent, max_uses, expires_at, active)
    values (v_code, v_percent, v_max, p_expires_at, coalesce(p_active, true));
    return jsonb_build_object('ok', true, 'code', v_code, 'percent', v_percent);
exception when unique_violation then
    return jsonb_build_object('ok', false, 'error', 'duplicate');
when others then
    return jsonb_build_object('ok', false, 'error', 'server_error');
end;
$$;

create or replace function public.admin_list_licences()
returns jsonb
language sql
security definer
set search_path = public, pg_temp
as $$
    select coalesce(jsonb_agg(row_to_json(row_data)::jsonb order by row_data.license_key), '[]'::jsonb)
    from (
        select
            license_key::text,
            app_username::text,
            ge_email::text,
            plan,
            start_date,
            end_date,
            device_limit,
            status,
            expires_at::text
        from public.licenses
    ) row_data;
$$;

create or replace function public.admin_list_discount_codes()
returns jsonb
language sql
security definer
set search_path = public, pg_temp
as $$
    select coalesce(jsonb_agg(row_to_json(row_data)::jsonb order by row_data.code), '[]'::jsonb)
    from (
        select code, percent, max_uses, used_count, expires_at, active, created_at
        from public.discount_codes
    ) row_data;
$$;

-- 7. Function grants. Admin functions are not callable with a publishable key.
revoke all on function public.redeem_discount_code(text, text, text)
    from public, anon, authenticated;
grant execute on function public.redeem_discount_code(text, text, text)
    to anon, service_role;

revoke all on function public.admin_create_licence(text, text, text, text, date, date, integer, text)
    from public, anon, authenticated;
revoke all on function public.admin_extend_licence(text, date)
    from public, anon, authenticated;
revoke all on function public.admin_set_licence_status(text, text)
    from public, anon, authenticated;
revoke all on function public.admin_create_discount_code(text, integer, integer, date, boolean)
    from public, anon, authenticated;
revoke all on function public.admin_list_licences()
    from public, anon, authenticated;
revoke all on function public.admin_list_discount_codes()
    from public, anon, authenticated;

grant execute on function public.admin_create_licence(text, text, text, text, date, date, integer, text)
    to service_role;
grant execute on function public.admin_extend_licence(text, date)
    to service_role;
grant execute on function public.admin_set_licence_status(text, text)
    to service_role;
grant execute on function public.admin_create_discount_code(text, integer, integer, date, boolean)
    to service_role;
grant execute on function public.admin_list_licences()
    to service_role;
grant execute on function public.admin_list_discount_codes()
    to service_role;

-- Keep the two public login/heartbeat functions on the same allow-list.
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
--   * all new columns exist and have defaults;
--   * discount tables have rowsecurity = true;
--   * admin functions are executable only by service_role;
--   * redeem_discount_code is executable by anon and service_role.
select column_name, data_type, column_default, is_nullable
from information_schema.columns
where table_schema = 'public'
  and table_name = 'licenses'
  and column_name in ('plan', 'start_date', 'end_date', 'device_limit', 'status')
order by column_name;

select tablename, rowsecurity
from pg_tables
where schemaname = 'public'
  and tablename in ('discount_codes', 'discount_redemptions')
order by tablename;
