"""Regression checks for the 3.7.6 SQL review migration."""

import re
from pathlib import Path

MIGRATION = Path("supabase/migrations/20261216120000_review_376.sql")
SQL = MIGRATION.read_text(encoding="utf-8")


def _function(name):
    start = SQL.index(f"create or replace function public.{name}(")
    match = re.search(r"\n\$\$;", SQL[start:])
    assert match, f"unterminated function {name}"
    return SQL[start : start + match.end()]


def test_one_new_migration_runs_after_the_support_tickets_migration():
    names = sorted(path.name for path in Path("supabase/migrations").glob("*.sql"))
    assert MIGRATION.name in names
    assert names.index(MIGRATION.name) == len(names) - 1
    assert MIGRATION.name > "20261215220000_support_tickets.sql"
    assert SQL.count("$$") % 2 == 0
    assert SQL.lstrip().lower().startswith("--")
    assert SQL.count("begin;") >= 1 and SQL.count("commit;") >= 1


def test_12_primary_hwid_used_for_login_registration_and_code_checks():
    login = _function("login_licence")
    register = _function("register_device")
    # Primary lookup is used; secondary candidates remain only for legacy data.
    assert "lower(d.hwid) = lower(v_primary)" in login
    assert "lower(d.hwid) = any(v_lower)" not in login
    assert "or lower(v_db_hwid) = any(v_lower)" in login
    assert "lower(btrim(coalesce(b.hwid::text, ''))) = lower(v_primary)" in login
    assert "lower(d.hwid) = lower(v_primary)" in register
    assert "lower(v_code.hwid) <> lower(v_primary)" in register
    assert "any(v_lower)" not in register
    assert "any(v_candidates)" not in login.split("-- 4. Server login", 1)[-1]
    assert "'hwid', v_db_hwid" in login
    assert "'hwid', v_primary" in register


def test_13_register_device_reuses_login_attempt_lockout():
    register = _function("register_device")
    assert "private.login_attempts%rowtype" in register
    assert "from private.login_attempts" in register
    assert "insert into private.login_attempts(" in register
    assert "delete from private.login_attempts" in register
    assert "v_failed_count >= 10 then now() + interval '15 minutes'" in register
    assert "'error', 'rate_limited'" in register
    assert "extensions.digest(lower(v_username) || '|' || lower(v_license_key), 'sha256')" in register


def test_14_request_account_caps_run_before_password_hashing():
    request = _function("request_account")
    hash_at = request.index("extensions.crypt(v_password")
    global_cap = request.index("v_global_count >= 30")
    pending_cap = request.index("v_pending_count >= 200")
    global_query = request.index("where ar.created_at > now() - interval '1 hour'")
    pending_query = request.index("where ar.status = 'pending'")
    assert global_cap < hash_at
    assert pending_cap < hash_at
    assert global_query < hash_at
    assert pending_query < hash_at
    assert "'error', 'rate_limited'" in request
    assert "'error', 'pending_full'" in request


def test_15_licence_row_locked_for_update_before_slot_counting():
    login = _function("login_licence")
    register = _function("register_device")
    for body in (login, register):
        assert "for update" in body
        select_end = body.index("for update")
        count_at = body.index("select count(*) into v_devices_used")
        assert select_end < count_at
    assert "from public.licenses l" in register
    assert "limit 1\n    for update;" in register
    assert "limit 1\n    for update;" in login


def test_16_decide_account_requires_overwrite_for_another_username():
    assert "drop function if exists public.decide_account(" in SQL
    decide = _function("decide_account")
    assert "p_overwrite boolean default false" in decide
    assert "v_existing_username" in decide
    assert "from public.licenses l" in decide
    assert "for update" in decide
    assert "lower(btrim(v_existing_username)) <> lower(v_username)" in decide
    assert "not coalesce(p_overwrite, false)" in decide
    assert "'error', 'licence_belongs_to_other'" in decide
    grants = SQL.split(
        "grant execute on function public.decide_account(", 1
    )[1].split(";", 1)[0]
    assert "to service_role" in grants
    assert "anon" not in grants
    assert "authenticated" not in grants


def test_17_redeem_discount_code_revoked_from_anon():
    assert (
        "revoke all on function public.redeem_discount_code(text, text, text)\n"
        "    from public, anon, authenticated;"
    ) in SQL
    assert "redeem_discount_code(text, text, text)\n    to anon" not in SQL
    assert (
        "grant execute on function public.redeem_discount_code(text, text, text)\n"
        "    to service_role;"
    ) in SQL


def test_09_sql_renewal_url_requires_https():
    renewal = _function("admin_set_renewal")
    assert "v_url !~* '^https://'" in renewal
    assert "https?://" not in renewal


def test_25_list_my_support_tickets_checks_device_and_returns_safe_fields():
    body = _function("list_my_support_tickets")
    assert "p_username text" in body
    assert "p_license_key text" in body
    assert "p_hwid text" in body
    assert "join public.licence_devices d" in body
    assert "lower(d.hwid) = lower(v_hwid)" in body
    assert "l.app_username::text = v_username" in body
    assert "t.license_key = v_license_key" in body
    assert "t.app_username::text = v_username" in body
    for field in (
        "t.ticket_number",
        "t.status",
        "t.owner_reply",
        "t.created_at",
        "t.updated_at",
        "t.closed_at",
    ):
        assert field in body
    for secret in (
        "t.masked_report",
        "t.description",
        "t.license_key,",
        "t.app_username,",
    ):
        assert secret not in body
    assert (
        "grant execute on function public.list_my_support_tickets(text, text, text)\n"
        "    to anon, service_role;"
    ) in SQL
