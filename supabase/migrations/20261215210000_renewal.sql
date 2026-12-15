-- Renewal fields: renew_url and renew_message set by the owner on each licence.
--
-- Additive migration for Global Exam Bot. Run it after
-- 20261215200000_owner_panel.sql, in one piece in the Supabase SQL editor.
--
-- After this migration:
--   * licenses.renew_url and licenses.renew_message exist, empty by default;
--   * admin_set_renewal is service_role-only and checks the URL;
--   * login_licence, register_device and update_licence_heartbeat return
--     plan, end_date, days_left, renew_url and renew_message;
--   * an expired login or heartbeat still returns the renewal fields so the
--     login screen can show the renew button without writing to the owner.

begin;

-- 1. Renewal link and message on a licence row.
alter table public.licenses
    add column if not exists renew_url text not null default '';
alter table public.licenses
    add column if not exists renew_message text not null default '';

-- 2. Owner-only update of the renewal fields.
create or replace function public.admin_set_renewal(
    p_license_key text,
    p_renew_url text,
    p_renew_message text
)
returns jsonb
language plpgsql
security definer
set search_path = public, pg_temp
as $$
declare
    v_key text := btrim(coalesce(p_license_key, ''));
    v_url text := btrim(coalesce(p_renew_url, ''));
    v_message text := btrim(coalesce(p_renew_message, ''));
begin
    if v_key = '' then
        return jsonb_build_object('ok', false, 'error', 'invalid');
    end if;

    if length(v_url) > 500 or length(v_message) > 500 then
        return jsonb_build_object('ok', false, 'error', 'too_long');
    end if;

    if v_url <> '' and v_url !~* '^https?://' then
        return jsonb_build_object('ok', false, 'error', 'invalid_url');
    end if;

    update public.licenses
    set renew_url = v_url,
        renew_message = v_message
    where license_key::text = v_key;

    if not found then
        return jsonb_build_object('ok', false, 'error', 'not_found');
    end if;

    return jsonb_build_object(
        'ok', true,
        'license_key', v_key,
        'renew_url', v_url,
        'renew_message', v_message
    );
end;
$$;

-- 3. Login: same device rules as the previous migration, plus renewal fields.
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
    v_is_owner boolean := false;
    v_renew_url text;
    v_renew_message text;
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
        l.status,
        l.is_owner,
        coalesce(l.renew_url, ''),
        coalesce(l.renew_message, '')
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
        v_status,
        v_is_owner,
        v_renew_url,
        v_renew_message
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
        -- Return the renewal fields with the refusal so the login screen can
        -- offer the renew button straight away.
        return jsonb_build_object(
            'ok', false,
            'error', 'expired',
            'plan', coalesce(nullif(btrim(v_plan), ''), 'month'),
            'end_date', v_end_date,
            'days_left', 0,
            'renew_url', coalesce(v_renew_url, ''),
            'renew_message', coalesce(v_renew_message, '')
        );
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
            'days_left', v_days_left,
            'is_owner', coalesce(v_is_owner, false),
            'renew_url', coalesce(v_renew_url, ''),
            'renew_message', coalesce(v_renew_message, '')
        )
    );
end;
$$;

-- 4. Register a new computer: same rules, plus renewal fields in the payload.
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
        return jsonb_build_object(
            'ok', false,
            'error', 'expired',
            'plan', coalesce(nullif(btrim(v_row.plan), ''), 'month'),
            'end_date', v_row.end_date,
            'days_left', 0,
            'renew_url', coalesce(v_row.renew_url, ''),
            'renew_message', coalesce(v_row.renew_message, '')
        );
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
                'days_left', greatest(0, v_row.end_date - current_date),
                'is_owner', coalesce(v_row.is_owner, false),
                'renew_url', coalesce(v_row.renew_url, ''),
                'renew_message', coalesce(v_row.renew_message, '')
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
            'days_left', greatest(0, v_row.end_date - current_date),
            'is_owner', coalesce(v_row.is_owner, false),
            'renew_url', coalesce(v_row.renew_url, ''),
            'renew_message', coalesce(v_row.renew_message, '')
        )
    );
exception when others then
    return jsonb_build_object('ok', false, 'error', 'server_error');
end;
$$;

-- 5. Heartbeat: same running rule, plus plan, end date and renewal fields.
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
    v_plan text;
    v_renew_url text;
    v_renew_message text;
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

    select
        l.status,
        l.end_date,
        coalesce(l.plan, 'month'),
        coalesce(l.renew_url, ''),
        coalesce(l.renew_message, '')
    into v_row_status, v_end_date, v_plan, v_renew_url, v_renew_message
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
        return jsonb_build_object(
            'ok', false,
            'error', 'expired',
            'plan', coalesce(nullif(btrim(v_plan), ''), 'month'),
            'end_date', v_end_date,
            'days_left', 0,
            'renew_url', v_renew_url,
            'renew_message', v_renew_message
        );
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
        'days_left', v_days_left,
        'is_owner', coalesce(l.is_owner, false),
        'renew_url', coalesce(l.renew_url, ''),
        'renew_message', coalesce(l.renew_message, '')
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

-- 6. The owner list carries the renewal fields for the panel.
create or replace function public.admin_list_licences()
returns jsonb
language sql
security definer
set search_path = public, pg_temp
as $$
    select coalesce(
        jsonb_agg(row_to_json(row_data)::jsonb order by row_data.license_key),
        '[]'::jsonb
    )
    from (
        select
            l.license_key::text,
            l.app_username::text,
            l.ge_email::text,
            l.plan,
            l.start_date,
            l.end_date,
            l.device_limit,
            l.status,
            l.expires_at::text,
            coalesce(l.hwid::text, '') as hwid,
            coalesce(l.is_owner, false) as is_owner,
            coalesce(l.renew_url, '') as renew_url,
            coalesce(l.renew_message, '') as renew_message,
            coalesce((
                select jsonb_agg(
                    jsonb_build_object(
                        'hwid', d.hwid::text,
                        'name', d.device_name,
                        'platform', d.platform,
                        'last_seen', d.last_seen,
                        'status', d.last_status
                    )
                    order by d.created_at
                )
                from public.licence_devices d
                where d.license_key = l.license_key::text
            ), '[]'::jsonb) as devices
        from public.licenses l
    ) row_data;
$$;

-- 7. Grants: admin_set_renewal stays owner-only; the app functions stay public.
revoke all on function public.admin_set_renewal(text, text, text)
    from public, anon, authenticated;
grant execute on function public.admin_set_renewal(text, text, text)
    to service_role;

revoke all on function public.admin_list_licences()
    from public, anon, authenticated;
grant execute on function public.admin_list_licences()
    to service_role;

revoke all on function public.login_licence(text, text, text, text[])
    from public, authenticated;
revoke all on function public.register_device(
    text, text, text, text[], text, text, text
) from public, authenticated;
revoke all on function public.update_licence_heartbeat(text, text, text, text)
    from public, authenticated;
grant execute on function public.login_licence(text, text, text, text[])
    to anon, service_role;
grant execute on function public.register_device(
    text, text, text, text[], text, text, text
) to anon, service_role;
grant execute on function public.update_licence_heartbeat(text, text, text, text)
    to anon, service_role;

commit;

-- Checks to run after the commit. Expected results:
--   * licenses.renew_url and licenses.renew_message exist with default '';
--   * admin_set_renewal is executable only by service_role.
select column_name, data_type, column_default, is_nullable
from information_schema.columns
where table_schema = 'public'
  and table_name = 'licenses'
  and column_name in ('renew_url', 'renew_message')
order by column_name;

select p.proname,
       has_function_privilege('anon', p.oid, 'EXECUTE') as anon_exec,
       has_function_privilege('service_role', p.oid, 'EXECUTE') as service_exec
from pg_proc p
join pg_namespace n on n.oid = p.pronamespace
where n.nspname = 'public'
  and p.proname in ('admin_set_renewal', 'admin_list_licences')
order by p.proname;
