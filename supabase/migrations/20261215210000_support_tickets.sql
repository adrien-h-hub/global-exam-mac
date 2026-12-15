-- Support tickets: a masked report sent from a signed-in device, with a ticket number.
--
-- Additive migration for Global Exam Bot. Run it after
-- 20261215200000_owner_panel.sql, in one piece in the Supabase SQL editor.
--
-- After this migration:
--   * support_tickets stores one row per ticket with a numeric ticket number;
--   * create_support_ticket(...) accepts a signed-in registered device and
--     allows at most 3 open tickets per licence per UTC day;
--   * admin_list_support_tickets() and admin_close_support_ticket(...) are
--     service_role-only owner functions;
--   * anon and authenticated roles have no direct table access.

begin;

-- 1. Support tickets table.
create table if not exists public.support_tickets (
    ticket_number bigserial primary key,
    license_key text not null,
    app_username text not null,
    app_version text not null default '',
    os text not null default '',
    description text not null default '',
    masked_report jsonb not null default '{}'::jsonb,
    status text not null default 'new'
        check (status in ('new', 'seen', 'closed')),
    owner_reply text not null default '',
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    closed_at timestamptz
);

create index if not exists support_tickets_license_created_idx
    on public.support_tickets (license_key, created_at desc);

create index if not exists support_tickets_status_idx
    on public.support_tickets (status, created_at desc);

-- 2. Lock the table: no direct client access at all.
alter table public.support_tickets enable row level security;

revoke all privileges on table public.support_tickets
    from public, anon, authenticated;
grant all privileges on table public.support_tickets to service_role;

revoke all privileges on sequence public.support_tickets_ticket_number_seq
    from public, anon, authenticated;
grant usage, select on sequence public.support_tickets_ticket_number_seq
    to service_role;

-- 3. Device call: verify the signed-in registered computer, throttle per day.
create or replace function public.create_support_ticket(
    p_username text,
    p_license_key text,
    p_hwid text,
    p_app_version text,
    p_os text,
    p_description text,
    p_report jsonb default '{}'::jsonb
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
    v_app_version text := left(btrim(coalesce(p_app_version, '')), 40);
    v_os text := left(btrim(coalesce(p_os, '')), 120);
    v_description text := left(btrim(coalesce(p_description, '')), 500);
    v_report jsonb := '{}'::jsonb;
    v_status text;
    v_end_date date;
    v_open_count integer;
    v_ticket_number bigint;
begin
    if v_username = '' or v_license_key = '' or v_hwid = '' then
        return jsonb_build_object('ok', false, 'error', 'invalid');
    end if;

    -- The caller must be a registered computer on this active licence.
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

    if p_report is not null and jsonb_typeof(p_report) = 'object' then
        v_report := p_report;
    end if;

    -- Keep the stored masked report bounded.
    if octet_length(v_report::text) > 512000 then
        v_report := jsonb_build_object(
            'truncated', true,
            'summary',
            left(
                coalesce(v_report->>'report_text', v_report->>'summary', ''),
                4000
            )
        );
    end if;

    -- At most 3 open tickets per licence per UTC day.
    select count(*)
    into v_open_count
    from public.support_tickets t
    where t.license_key = v_license_key
      and t.status in ('new', 'seen')
      and t.created_at >= (
          date_trunc('day', now() at time zone 'utc') at time zone 'utc'
      );

    if v_open_count >= 3 then
        return jsonb_build_object('ok', false, 'error', 'rate_limited');
    end if;

    insert into public.support_tickets(
        license_key,
        app_username,
        app_version,
        os,
        description,
        masked_report,
        status
    )
    values (
        v_license_key,
        v_username,
        v_app_version,
        v_os,
        v_description,
        v_report,
        'new'
    )
    returning ticket_number into v_ticket_number;

    return jsonb_build_object(
        'ok', true,
        'ticket_number', v_ticket_number
    );
exception when others then
    return jsonb_build_object('ok', false, 'error', 'server_error');
end;
$$;

-- 4. Owner list: newest first; opening the list marks new tickets as seen.
create or replace function public.admin_list_support_tickets()
returns jsonb
language plpgsql
security definer
set search_path = public, pg_temp
as $$
declare
    v_tickets jsonb;
begin
    update public.support_tickets
    set status = 'seen',
        updated_at = now()
    where status = 'new';

    select coalesce(
        jsonb_agg(row_to_json(row_data)::jsonb order by row_data.created_at desc, row_data.ticket_number desc),
        '[]'::jsonb
    )
    into v_tickets
    from (
        select
            t.ticket_number,
            t.license_key,
            t.app_username,
            t.app_version,
            t.os,
            t.description,
            t.masked_report,
            t.status,
            t.owner_reply,
            t.created_at,
            t.updated_at,
            t.closed_at
        from public.support_tickets t
    ) row_data;

    return v_tickets;
end;
$$;

-- 5. Owner close with optional reply.
create or replace function public.admin_close_support_ticket(
    p_ticket_number bigint,
    p_reply text default ''
)
returns jsonb
language plpgsql
security definer
set search_path = public, pg_temp
as $$
declare
    v_ticket_number bigint := p_ticket_number;
    v_reply text := left(btrim(coalesce(p_reply, '')), 2000);
begin
    if v_ticket_number is null or v_ticket_number < 1 then
        return jsonb_build_object('ok', false, 'error', 'invalid');
    end if;

    update public.support_tickets
    set status = 'closed',
        owner_reply = v_reply,
        closed_at = now(),
        updated_at = now()
    where ticket_number = v_ticket_number;

    if not found then
        return jsonb_build_object('ok', false, 'error', 'not_found');
    end if;

    return jsonb_build_object(
        'ok', true,
        'ticket_number', v_ticket_number,
        'status', 'closed'
    );
end;
$$;

-- 6. Grants: devices call create_support_ticket; only service_role calls admin_*.
revoke all on function public.create_support_ticket(
    text, text, text, text, text, text, jsonb
) from public, authenticated;
grant execute on function public.create_support_ticket(
    text, text, text, text, text, text, jsonb
) to anon, service_role;

revoke all on function public.admin_list_support_tickets()
    from public, anon, authenticated;
grant execute on function public.admin_list_support_tickets()
    to service_role;

revoke all on function public.admin_close_support_ticket(bigint, text)
    from public, anon, authenticated;
grant execute on function public.admin_close_support_ticket(bigint, text)
    to service_role;

commit;

-- Checks to run after the commit. Expected results:
--   * support_tickets has RLS on;
--   * anon and authenticated have no table or function access;
--   * admin_list_support_tickets and admin_close_support_ticket are
--     executable only by service_role.
select tablename, rowsecurity
from pg_tables
where schemaname = 'public'
  and tablename = 'support_tickets';

select p.proname,
       has_function_privilege('anon', p.oid, 'EXECUTE') as anon_exec,
       has_function_privilege('authenticated', p.oid, 'EXECUTE') as auth_exec,
       has_function_privilege('service_role', p.oid, 'EXECUTE') as service_exec
from pg_proc p
join pg_namespace n on n.oid = p.pronamespace
where n.nspname = 'public'
  and p.proname in (
      'create_support_ticket',
      'admin_list_support_tickets',
      'admin_close_support_ticket'
  )
order by p.proname;
