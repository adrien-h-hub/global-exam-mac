-- Security and robustness fixes from the v3.7.3 code review follow-up.
--
-- Additive migration for Global Exam Bot 3.7.6. Run it after
-- 20261215220000_support_tickets.sql, in one piece in the Supabase SQL editor.
-- The applied migrations are not edited.
--
-- After this migration:
--   * login, slot registration and approval-code checks use the primary HWID;
--     secondary candidates remain only for the legacy single-HWID migration;
--   * register_device shares the private.login_attempts lockout table;
--   * request_account has a global hourly cap and a pending-row cap checked
--     before the password is hashed;
--   * register_device and login lock the licence row before counting slots;
--   * decide_account refuses to overwrite another username's licence unless
--     p_overwrite is true;
--   * admin_set_renewal accepts only https:// renewal URLs;
--   * redeem_discount_code is no longer executable by anon;
--   * list_my_support_tickets(...) returns a device's own ticket status,
--     owner reply and dates.

begin;

-- 1. Renewal link: HTTPS only.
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

    if v_url <> '' and v_url !~* '^https://' then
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

-- 2. Decide account requests with an explicit overwrite flag.
-- The old 8-argument overload must be dropped so it cannot bypass the check.
drop function if exists public.decide_account(
    bigint, text, text, text, date, date, text, text
);

create or replace function public.decide_account(
    p_request_id bigint,
    p_decision text,
    p_license_key text default null,
    p_plan text default null,
    p_start_date date default null,
    p_end_date date default null,
    p_note text default '',
    p_decided_by text default null,
    p_overwrite boolean default false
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
    v_existing_username text;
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

    -- Never take over a licence that already belongs to another username
    -- unless the caller explicitly passed p_overwrite = true.
    select l.app_username::text into v_existing_username
    from public.licenses l
    where l.license_key::text = v_license_key
    for update;

    if found
       and btrim(coalesce(v_existing_username, '')) <> ''
       and lower(btrim(v_existing_username)) <> lower(v_username)
       and not coalesce(p_overwrite, false) then
        return jsonb_build_object(
            'ok', false,
            'error', 'licence_belongs_to_other',
            'existing_username', v_existing_username
        );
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

-- 3. Account requests: global hourly cap and pending-row cap before hashing.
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
    v_global_count integer;
    v_pending_count integer;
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

    -- Global hourly cap (30 requests/hour) and pending-row cap (200 rows).
    -- Both checks run before the password is bcrypt-hashed below.
    select count(*) into v_global_count
    from public.account_requests ar
    where ar.created_at > now() - interval '1 hour';
    if v_global_count >= 30 then
        return jsonb_build_object('ok', false, 'error', 'rate_limited');
    end if;

    select count(*) into v_pending_count
    from public.account_requests ar
    where ar.status = 'pending';
    if v_pending_count >= 200 then
        return jsonb_build_object('ok', false, 'error', 'pending_full');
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

-- 4. Server login: primary HWID for device checks; secondary candidates only
-- for the legacy single-HWID migration; lock the licence row for slot updates.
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

    -- Kept only for the legacy single-HWID migration check below.
    select coalesce(array_agg(lower(c)), '{}'::text[]) into v_lower
    from unnest(v_candidates) c;

    if v_username = '' or v_password = '' or v_license_input = '' then
        return jsonb_build_object('ok', false, 'error', 'invalid');
    end if;

    if exists (
        select 1
        from public.hwid_blacklist b
        where lower(btrim(coalesce(b.hwid::text, ''))) = lower(v_primary)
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
    limit 1
    for update;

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
      and lower(d.hwid) = lower(v_primary)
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

-- 5. Register a new computer: primary HWID, shared login lockout, licence row
-- lock before slot counting/insertion, and approval code bound to primary HWID.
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
    v_primary text;
    v_row public.licenses%rowtype;
    v_code public.device_approval_codes%rowtype;
    v_devices_used integer;
    v_limit integer;
    v_device_id bigint;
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

    if v_username = '' or v_password = '' or v_license_key = '' then
        return jsonb_build_object('ok', false, 'error', 'invalid');
    end if;

    v_attempt_key := encode(
        extensions.digest(lower(v_username) || '|' || lower(v_license_key), 'sha256'),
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

    select * into v_row
    from public.licenses l
    where l.license_key::text = v_license_key
      and l.app_username::text = v_username
    limit 1
    for update;

    if not found
       or v_row.password_hash is null
       or extensions.crypt(v_password, v_row.password_hash) <> v_row.password_hash then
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
        where lower(btrim(coalesce(b.hwid::text, ''))) = lower(v_primary)
    ) then
        return jsonb_build_object('ok', false, 'error', 'banned');
    end if;

    select d.id into v_device_id
    from public.licence_devices d
    where d.license_key = v_license_key
      and lower(d.hwid) = lower(v_primary)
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

    if lower(v_code.hwid) <> lower(v_primary) then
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

-- 6. Device ticket follow-up: verified device sees only ticket number, status,
-- owner reply and dates.
create or replace function public.list_my_support_tickets(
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
    v_status text;
    v_end_date date;
    v_tickets jsonb;
begin
    if v_username = '' or v_license_key = '' or v_hwid = '' then
        return jsonb_build_object('ok', false, 'error', 'invalid');
    end if;

    -- The caller must be a registered computer on this licence.
    select l.status, l.end_date
    into v_status, v_end_date
    from public.licenses l
    join public.licence_devices d
      on d.license_key = l.license_key::text
     and lower(d.hwid) = lower(v_hwid)
    where l.license_key::text = v_license_key
      and l.app_username::text = v_username
    limit 1;

    if not found then
        return jsonb_build_object('ok', false, 'error', 'not_authorised');
    end if;

    if coalesce(v_status, '') = 'blocked' then
        return jsonb_build_object('ok', false, 'error', 'blocked');
    end if;

    if coalesce(v_status, '') = 'expired'
       or v_end_date is null
       or v_end_date < current_date then
        return jsonb_build_object('ok', false, 'error', 'expired');
    end if;

    select coalesce(
        jsonb_agg(row_to_json(row_data)::jsonb order by row_data.created_at desc, row_data.ticket_number desc),
        '[]'::jsonb
    )
    into v_tickets
    from (
        select
            t.ticket_number,
            t.status,
            t.owner_reply,
            t.created_at,
            t.updated_at,
            t.closed_at
        from public.support_tickets t
        where t.license_key = v_license_key
          and t.app_username::text = v_username
    ) row_data;

    return jsonb_build_object('ok', true, 'tickets', v_tickets);
exception when others then
    return jsonb_build_object('ok', false, 'error', 'server_error');
end;
$$;

-- 7. Grants and revokes.
revoke all on function public.admin_set_renewal(text, text, text)
    from public, anon, authenticated;
grant execute on function public.admin_set_renewal(text, text, text)
    to service_role;

revoke all on function public.request_account(text, text, text, text, text, text)
    from public, authenticated;
grant execute on function public.request_account(text, text, text, text, text, text)
    to anon, service_role;

revoke all on function public.decide_account(
    bigint, text, text, text, date, date, text, text, boolean
) from public, anon, authenticated;
grant execute on function public.decide_account(
    bigint, text, text, text, date, date, text, text, boolean
) to service_role;

revoke all on function public.login_licence(text, text, text, text[])
    from public, authenticated;
revoke all on function public.register_device(
    text, text, text, text[], text, text, text
) from public, authenticated;
grant execute on function public.login_licence(text, text, text, text[])
    to anon, service_role;
grant execute on function public.register_device(
    text, text, text, text[], text, text, text
) to anon, service_role;

revoke all on function public.redeem_discount_code(text, text, text)
    from public, anon, authenticated;
grant execute on function public.redeem_discount_code(text, text, text)
    to service_role;

revoke all on function public.list_my_support_tickets(text, text, text)
    from public, authenticated;
grant execute on function public.list_my_support_tickets(text, text, text)
    to anon, service_role;

commit;

-- Checks to run after the commit. Expected results:
--   * request_account checks caps before extensions.crypt;
--   * anon has no execute privilege on redeem_discount_code;
--   * anon can execute list_my_support_tickets;
--   * only service_role can execute decide_account with the overwrite flag.
select p.proname,
       pg_get_function_identity_arguments(p.oid) as args,
       has_function_privilege('anon', p.oid, 'EXECUTE') as anon_exec,
       has_function_privilege('service_role', p.oid, 'EXECUTE') as service_exec
from pg_proc p
join pg_namespace n on n.oid = p.pronamespace
where n.nspname = 'public'
  and p.proname in (
      'admin_set_renewal',
      'request_account',
      'decide_account',
      'login_licence',
      'register_device',
      'redeem_discount_code',
      'list_my_support_tickets'
  )
order by p.proname, args;
