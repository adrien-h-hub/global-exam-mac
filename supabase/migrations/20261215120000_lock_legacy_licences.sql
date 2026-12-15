-- Lock down the legacy licence tables used by OrbitAutoPilot 3.5.6 and older.
--
-- Run this as the owner of project tyuwurkhqlyjsirrmucw.
-- Run it in one piece in the Supabase SQL editor.
--
-- The script first copies the four legacy tables into the private schema.
-- It stops if a copy count differs from the live table.
-- Only after the snapshot is safe does it hash passwords and change access.
--
-- After this script:
--   * anon and authenticated cannot read or write the four legacy tables;
--   * row-level security is on and all old policies are removed;
--   * app_password is gone; password_hash holds bcrypt hashes;
--   * login uses public.login_licence(...);
--   * heartbeat uses public.update_licence_heartbeat(...).
--
-- Old 3.5.6 and older clients cannot log in after this script. Publish the updated
-- client at the same time, or tell users to download it.

begin;

create schema if not exists private;
revoke all on schema private from public, anon, authenticated, service_role;

create schema if not exists extensions;
create extension if not exists pgcrypto with schema extensions;

-- Block writes while the snapshot and migration run.
lock table public.licenses, public.active_sessions, public.hwid_blacklist,
    public.app_settings
    in access exclusive mode;

-- 1. Private snapshot. Stop here if any table already has a snapshot name.
create table private.licences_snapshot_20261215 as
select now() as snapshot_at, t.*
from public.licenses t;

create table private.active_sessions_snapshot_20261215 as
select now() as snapshot_at, t.*
from public.active_sessions t;

create table private.hwid_blacklist_snapshot_20261215 as
select now() as snapshot_at, t.*
from public.hwid_blacklist t;

create table private.app_settings_snapshot_20261215 as
select now() as snapshot_at, t.*
from public.app_settings t;

revoke all on table
    private.licences_snapshot_20261215,
    private.active_sessions_snapshot_20261215,
    private.hwid_blacklist_snapshot_20261215,
    private.app_settings_snapshot_20261215
from public, anon, authenticated, service_role;

do $$
declare
    v_source bigint;
    v_copy bigint;
begin
    select count(*) into v_source from public.licenses;
    select count(*) into v_copy from private.licences_snapshot_20261215;
    if v_source <> v_copy then
        raise exception 'licences snapshot count mismatch: live %, snapshot %', v_source, v_copy;
    end if;

    select count(*) into v_source from public.active_sessions;
    select count(*) into v_copy from private.active_sessions_snapshot_20261215;
    if v_source <> v_copy then
        raise exception 'active_sessions snapshot count mismatch: live %, snapshot %', v_source, v_copy;
    end if;

    select count(*) into v_source from public.hwid_blacklist;
    select count(*) into v_copy from private.hwid_blacklist_snapshot_20261215;
    if v_source <> v_copy then
        raise exception 'hwid_blacklist snapshot count mismatch: live %, snapshot %', v_source, v_copy;
    end if;

    select count(*) into v_source from public.app_settings;
    select count(*) into v_copy from private.app_settings_snapshot_20261215;
    if v_source <> v_copy then
        raise exception 'app_settings snapshot count mismatch: live %, snapshot %', v_source, v_copy;
    end if;
end
$$;

-- 2. Hash the old plain-text passwords before removing the column.
alter table public.licenses
    add column if not exists password_hash text;

update public.licenses
set password_hash = extensions.crypt(app_password, extensions.gen_salt('bf', 12))
where password_hash is null
  and app_password is not null
  and app_password <> '';

do $$
declare
    v_missing bigint;
begin
    select count(*) into v_missing
    from public.licenses
    where coalesce(app_password, '') <> ''
      and password_hash is null;
    if v_missing > 0 then
        raise exception 'password hashing left % licence row(s) without a hash', v_missing;
    end if;
end
$$;

alter table public.licenses drop column if exists app_password;

-- 3. Small private table for failed-login throttling.
create table if not exists private.login_attempts (
    attempt_key text primary key,
    failed_count integer not null default 0,
    first_failed_at timestamptz not null default now(),
    locked_until timestamptz
);

revoke all on table private.login_attempts
    from public, anon, authenticated, service_role;

-- 4. Server-side login. It returns no password hash and no full stored HWID.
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
        coalesce(l.hwid::text, '')
    into
        v_license_key,
        v_db_username,
        v_password_hash,
        v_expires_raw,
        v_ge_email,
        v_db_hwid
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

    if v_expires_raw is null or btrim(v_expires_raw) = '' then
        return jsonb_build_object('ok', false, 'error', 'bad_expiry');
    end if;

    begin
        v_expires := v_expires_raw::timestamptz;
    exception when others then
        return jsonb_build_object('ok', false, 'error', 'bad_expiry');
    end;

    if v_expires is null then
        return jsonb_build_object('ok', false, 'error', 'bad_expiry');
    end if;

    if now() > v_expires then
        return jsonb_build_object('ok', false, 'error', 'expired');
    end if;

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
            'hwid', v_db_hwid
        ),
        'binding_warning', v_binding_warning
    );
end;
$$;

-- 5. Server-side heartbeat. The client no longer touches active_sessions.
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
    v_ok boolean;
begin
    if v_username = '' or v_license_key = '' or v_hwid = '' then
        return jsonb_build_object('ok', false, 'error', 'invalid');
    end if;

    if v_status not in ('FARMING', 'IDLE', 'OFFLINE') then
        return jsonb_build_object('ok', false, 'error', 'invalid_status');
    end if;

    select exists (
        select 1
        from public.licenses l
        where l.license_key::text = v_license_key
          and l.app_username::text = v_username
          and lower(btrim(coalesce(l.hwid::text, ''))) = lower(v_hwid)
          and not exists (
              select 1
              from public.hwid_blacklist b
              where btrim(coalesce(b.hwid::text, '')) = v_hwid
          )
    ) into v_ok;

    if not v_ok then
        return jsonb_build_object('ok', false, 'error', 'not_authorised');
    end if;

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

    return jsonb_build_object('ok', true);
exception when others then
    return jsonb_build_object('ok', false, 'error', 'server_error');
end;
$$;

-- 6. Close direct access to all four legacy tables.
do $$
declare
    r record;
begin
    for r in
        select policyname, tablename
        from pg_policies
        where schemaname = 'public'
          and tablename in (
              'licenses', 'active_sessions', 'hwid_blacklist', 'app_settings'
          )
    loop
        execute format(
            'drop policy %I on public.%I',
            r.policyname,
            r.tablename
        );
    end loop;
end
$$;

alter table public.licenses enable row level security;
alter table public.active_sessions enable row level security;
alter table public.hwid_blacklist enable row level security;
alter table public.app_settings enable row level security;

revoke all privileges on table public.licenses
    from public, anon, authenticated;
revoke all privileges on table public.active_sessions
    from public, anon, authenticated;
revoke all privileges on table public.hwid_blacklist
    from public, anon, authenticated;
revoke all privileges on table public.app_settings
    from public, anon, authenticated;

grant all privileges on table public.licenses to service_role;
grant all privileges on table public.active_sessions to service_role;
grant all privileges on table public.hwid_blacklist to service_role;
grant all privileges on table public.app_settings to service_role;

-- 7. Only the two server functions are callable with the publishable key.
-- Close any older public helper functions, such as rls_auto_enable(), to the
-- public roles. The event trigger that owns rls_auto_enable keeps working.
do $$
declare
    r record;
begin
    for r in
        select format(
            '%I.%I(%s)',
            n.nspname,
            p.proname,
            pg_get_function_identity_arguments(p.oid)
        ) as signature
        from pg_proc p
        join pg_namespace n on n.oid = p.pronamespace
        where n.nspname = 'public'
          and p.proname = 'rls_auto_enable'
    loop
        execute format(
            'revoke all on function %s from public, anon, authenticated',
            r.signature
        );
    end loop;
end
$$;

revoke all on function public.login_licence(text, text, text, text[])
    from public, anon, authenticated;
revoke all on function public.update_licence_heartbeat(text, text, text, text)
    from public, anon, authenticated;

grant execute on function public.login_licence(text, text, text, text[])
    to anon, service_role;
grant execute on function public.update_licence_heartbeat(text, text, text, text)
    to anon, service_role;

commit;

-- 8. Checks to run after the commit. Expected results:
--    * all four rowsecurity values are true;
--    * no anon or authenticated row grants remain;
--    * both functions are executable by anon.
select tablename, rowsecurity
from pg_tables
where schemaname = 'public'
  and tablename in (
      'licenses', 'active_sessions', 'hwid_blacklist', 'app_settings'
  )
order by tablename;

select table_name, grantee, privilege_type
from information_schema.role_table_grants
where table_schema = 'public'
  and table_name in (
      'licenses', 'active_sessions', 'hwid_blacklist', 'app_settings'
  )
  and grantee in ('anon', 'authenticated', 'PUBLIC', 'service_role')
order by table_name, grantee, privilege_type;

select routine_name, grantee, privilege_type
from information_schema.role_routine_grants
where routine_schema = 'public'
  and routine_name in ('login_licence', 'update_licence_heartbeat')
order by routine_name, grantee, privilege_type;
