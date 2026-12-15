"""Device slots, one-time approval codes and the two-computer limit.

The server does every check; these tests prove the client sends the right
request and shows the right message for each answer.
"""

from pathlib import Path

import pytest

from client.orbit import i18n
from client.orbit.auth import (
    AuthError,
    DeviceNotRegisteredError,
    TooManyRunningError,
    authenticate_license,
    check_saved_licence_details,
    list_devices,
    register_device,
    remove_device,
    report_session_status,
)

ROOT = Path(__file__).resolve().parents[2]
MIGRATIONS = ROOT / "supabase" / "migrations"
MIGRATION = MIGRATIONS / "20261215190000_device_slots_and_approval_codes.sql"

PASSWORD = "secret"
KEY = "KEY-1"
USERNAME = "student"
PRIMARY = "mac-0123456789abcdef"


class Result:
    def __init__(self, data):
        self.data = data


class FakeRPC:
    def __init__(self, client, name, params):
        self.client = client
        self.name = name
        self.params = params

    def execute(self):
        self.client.calls.append((self.name, dict(self.params)))
        responses = self.client.responses.get(self.name)
        if not responses:
            raise AssertionError(f"unexpected RPC: {self.name}")
        if len(responses) > 1:
            return Result(responses.pop(0))
        return Result(responses[0])


class FakeClient:
    def __init__(self, **responses):
        self.responses = {name: list(items) for name, items in responses.items()}
        self.calls = []

    def rpc(self, name, params):
        return FakeRPC(self, name, params)

    def table(self, name):
        raise AssertionError(f"unexpected table access: {name}")


def licence(**overrides):
    row = {
        "license_key": KEY,
        "app_username": USERNAME,
        "expires_at": "2027-01-01 00:00:00+00",
        "ge_email": "student@example.com",
        "hwid": PRIMARY,
        "plan": "month",
        "start_date": "2026-12-01",
        "end_date": "2027-01-01",
        "device_limit": 3,
        "status": "active",
        "days_left": 17,
    }
    row.update(overrides)
    return row


# ---------------------------------------------------------------------------
# A new computer needs an approval code.
# ---------------------------------------------------------------------------


def test_new_computer_without_a_code_asks_for_one():
    client = FakeClient(
        login_licence=[
            {
                "ok": False,
                "error": "device_not_registered",
                "machine_code": PRIMARY,
                "device_limit": 3,
                "devices_used": 1,
            }
        ]
    )
    with pytest.raises(DeviceNotRegisteredError) as caught:
        authenticate_license(client, USERNAME, PASSWORD, KEY, [PRIMARY])
    assert caught.value.machine_code == PRIMARY
    assert caught.value.device_limit == 3
    assert caught.value.devices_used == 1


def test_the_new_computer_message_uses_the_owner_wording():
    french = i18n.translate("fr", "auth.device_not_registered", code=PRIMARY)
    assert "Nouvel ordinateur. Demandez un code d'approbation au propriétaire." in french
    assert PRIMARY in french
    english = i18n.translate("en", "auth.device_not_registered", code=PRIMARY)
    assert "New computer" in english
    assert PRIMARY in english


def test_register_device_without_a_code_is_refused():
    client = FakeClient(register_device=[{"ok": False, "error": "code_required"}])
    with pytest.raises(AuthError) as caught:
        register_device(client, USERNAME, PASSWORD, KEY, [PRIMARY], "")
    assert str(caught.value) == i18n.t("auth.code_required")
    name, params = client.calls[0]
    assert name == "register_device"
    assert params["p_code"] == ""
    assert params["p_hwids"] == [PRIMARY]


def test_register_device_with_a_wrong_code_is_refused():
    client = FakeClient(register_device=[{"ok": False, "error": "bad_code"}])
    with pytest.raises(AuthError) as caught:
        register_device(client, USERNAME, PASSWORD, KEY, [PRIMARY], "AAAA1111")
    assert str(caught.value) == i18n.t("auth.bad_code")


def test_register_device_with_an_expired_code_is_refused():
    client = FakeClient(register_device=[{"ok": False, "error": "code_expired"}])
    with pytest.raises(AuthError) as caught:
        register_device(client, USERNAME, PASSWORD, KEY, [PRIMARY], "AAAA1111")
    assert str(caught.value) == i18n.t("auth.code_expired")


def test_register_device_with_a_used_code_is_refused():
    client = FakeClient(register_device=[{"ok": False, "error": "code_used"}])
    with pytest.raises(AuthError) as caught:
        register_device(client, USERNAME, PASSWORD, KEY, [PRIMARY], "AAAA1111")
    assert str(caught.value) == i18n.t("auth.code_used")


def test_register_device_with_a_code_for_another_computer_is_refused():
    client = FakeClient(register_device=[{"ok": False, "error": "code_other_machine"}])
    with pytest.raises(AuthError) as caught:
        register_device(client, USERNAME, PASSWORD, KEY, [PRIMARY], "AAAA1111")
    assert str(caught.value) == i18n.t("auth.code_other_machine")


def test_register_device_returns_the_licence_after_the_code_is_spent():
    client = FakeClient(register_device=[{"ok": True, "license": licence()}])
    data = register_device(
        client,
        USERNAME,
        PASSWORD,
        KEY,
        [PRIMARY],
        " abcd1234 ",
        device_name="Studio Mac",
        platform="Darwin",
    )
    assert data["device_limit"] == 3
    _name, params = client.calls[0]
    assert params["p_code"] == "abcd1234"
    assert params["p_device_name"] == "Studio Mac"
    assert params["p_platform"] == "Darwin"


# ---------------------------------------------------------------------------
# Slots, the two-computer limit and removal.
# ---------------------------------------------------------------------------


def test_register_device_refuses_a_full_licence():
    client = FakeClient(
        register_device=[
            {"ok": False, "error": "slots_full", "device_limit": 3, "devices_used": 3}
        ]
    )
    with pytest.raises(AuthError) as caught:
        register_device(client, USERNAME, PASSWORD, KEY, [PRIMARY], "AAAA1111")
    assert str(caught.value) == i18n.t("auth.slots_full")


def test_a_third_running_computer_is_refused():
    client = FakeClient(
        update_licence_heartbeat=[
            {"ok": False, "error": "too_many_running", "running": 2}
        ]
    )
    with pytest.raises(TooManyRunningError) as caught:
        report_session_status(client, USERNAME, KEY, PRIMARY, "IDLE")
    assert caught.value.running == 2
    assert str(caught.value) == i18n.t("auth.too_many_running")


def test_the_heartbeat_reports_the_two_computer_limit():
    client = FakeClient(
        update_licence_heartbeat=[
            {"ok": False, "error": "too_many_running", "running": 2}
        ]
    )
    status, details = check_saved_licence_details(client, USERNAME, KEY, PRIMARY)
    assert status == "too_many_running"
    assert details["error"] == "too_many_running"


def test_remove_device_frees_the_slot():
    client = FakeClient(remove_licence_device=[{"ok": True, "device_id": 7}])
    assert remove_device(client, USERNAME, KEY, PRIMARY, 7) is True
    name, params = client.calls[0]
    assert name == "remove_licence_device"
    assert params["p_device_id"] == 7
    assert params["p_hwid"] == PRIMARY


def test_remove_device_reports_a_server_refusal():
    client = FakeClient(remove_licence_device=[{"ok": False, "error": "not_authorised"}])
    assert remove_device(client, USERNAME, KEY, PRIMARY, 7) is False


def test_list_devices_returns_the_rows_and_the_limit():
    devices = [
        {
            "id": 1,
            "name": "Studio Mac",
            "last_seen": "2026-12-15T10:00:00+00:00",
            "running": True,
            "current": True,
        },
        {
            "id": 2,
            "name": "Laptop",
            "last_seen": "2026-12-14T09:00:00+00:00",
            "running": False,
            "current": False,
        },
    ]
    client = FakeClient(
        list_licence_devices=[{"ok": True, "device_limit": 3, "devices": devices}]
    )
    rows, limit = list_devices(client, USERNAME, KEY, PRIMARY)
    assert limit == 3
    assert [row["name"] for row in rows] == ["Studio Mac", "Laptop"]


# ---------------------------------------------------------------------------
# A blocked or expired licence cannot register a device.
# ---------------------------------------------------------------------------


def test_a_blocked_licence_cannot_register_a_device():
    client = FakeClient(register_device=[{"ok": False, "error": "blocked"}])
    with pytest.raises(AuthError) as caught:
        register_device(client, USERNAME, PASSWORD, KEY, [PRIMARY], "AAAA1111")
    assert str(caught.value) == i18n.t("auth.blocked")


def test_an_expired_licence_cannot_register_a_device():
    client = FakeClient(register_device=[{"ok": False, "error": "expired"}])
    with pytest.raises(AuthError) as caught:
        register_device(client, USERNAME, PASSWORD, KEY, [PRIMARY], "AAAA1111")
    assert str(caught.value) == i18n.t("auth.expired")


# ---------------------------------------------------------------------------
# The migration and the owner script.
# ---------------------------------------------------------------------------


def test_the_device_migration_is_a_new_file_with_the_server_checks():
    assert MIGRATION.is_file()
    body = MIGRATION.read_text(encoding="utf-8")
    assert "create table if not exists public.licence_devices" in body
    assert "create table if not exists public.device_approval_codes" in body
    assert "alter column device_limit set default 3" in body
    assert "check (device_limit between 1 and 5)" in body
    assert "interval '24 hours'" in body
    assert "used_at" in body
    assert "interval '2 minutes'" in body
    assert "create or replace function public.register_device" in body
    assert "create or replace function public.list_licence_devices" in body
    assert "create or replace function public.remove_licence_device" in body
    assert "create or replace function public.admin_create_device_code" in body
    assert "grant execute on function public.register_device" in body
    assert "to service_role" in body


def test_the_older_migrations_are_kept():
    names = {path.name for path in MIGRATIONS.glob("*.sql")}
    assert "20261215120000_lock_legacy_licences.sql" in names
    assert "20261215170000_plans_and_discount_codes.sql" in names
    assert MIGRATION.name in names


def test_admin_script_creates_a_device_code():
    from scripts import licence_admin

    args = licence_admin.parse_args(
        ["create-device-code", "--license-key", KEY, "--hwid", PRIMARY]
    )
    name, params = licence_admin.build_rpc(args)
    assert name == "admin_create_device_code"
    assert params["p_hours"] == 24
    assert params["p_hwid"] == PRIMARY


def test_admin_script_sets_a_device_limit_between_one_and_five():
    from scripts import licence_admin

    args = licence_admin.parse_args(
        ["set-device-limit", "--license-key", KEY, "--limit", "5"]
    )
    assert licence_admin.build_rpc(args) == (
        "admin_set_device_limit",
        {"p_license_key": KEY, "p_device_limit": 5},
    )
    bad = licence_admin.parse_args(
        ["set-device-limit", "--license-key", KEY, "--limit", "6"]
    )
    with pytest.raises(licence_admin.AdminError):
        licence_admin.build_rpc(bad)


def test_admin_script_defaults_to_three_slots():
    from scripts import licence_admin

    args = licence_admin.parse_args(
        [
            "create-licence",
            "--username",
            USERNAME,
            "--password",
            PASSWORD,
            "--license-key",
            KEY,
            "--plan",
            "month",
        ]
    )
    _name, params = licence_admin.build_rpc(args)
    assert params["p_device_limit"] == 3


def test_admin_script_lists_and_removes_devices():
    from scripts import licence_admin

    listed = licence_admin.parse_args(["list-devices", "--license-key", KEY])
    assert licence_admin.build_rpc(listed) == (
        "admin_list_licence_devices",
        {"p_license_key": KEY},
    )
    removed = licence_admin.parse_args(
        ["remove-device", "--license-key", KEY, "--hwid", PRIMARY]
    )
    assert licence_admin.build_rpc(removed) == (
        "admin_remove_licence_device",
        {"p_license_key": KEY, "p_hwid": PRIMARY},
    )


# ---------------------------------------------------------------------------
# The app screens and their strings.
# ---------------------------------------------------------------------------


def test_the_app_has_the_devices_view_and_the_approval_flow():
    from client import app

    assert hasattr(app.GlobalExamDashboard, "open_devices")
    assert hasattr(app.GlobalExamDashboard, "_remove_device")
    assert hasattr(app.LoginWindow, "activate_device")
    assert hasattr(app.LoginWindow, "_show_approval")


def test_the_device_strings_exist_in_both_languages():
    keys = (
        "auth.device_not_registered",
        "auth.code_required",
        "auth.bad_code",
        "auth.code_used",
        "auth.code_expired",
        "auth.code_other_machine",
        "auth.slots_full",
        "auth.too_many_running",
        "devices.title",
        "devices.subtitle",
        "devices.empty",
        "devices.current",
        "devices.running",
        "devices.last_seen",
        "devices.remove",
        "devices.remove_confirm",
        "devices.slots",
        "devices.button",
        "login.field.approval",
        "login.approval_activate",
        "login.approval_hint",
    )
    for key in keys:
        for language in ("en", "fr"):
            text = i18n.translate(
                language, key, code="X", when="Y", name="Z", used=1, limit=3
            )
            assert text and text != key, (language, key)


def test_the_offline_heartbeat_keeps_the_device_registered():
    client = FakeClient(update_licence_heartbeat=[{"ok": True, "license": licence()}])
    assert report_session_status(client, USERNAME, KEY, PRIMARY, "OFFLINE") is True
    _name, params = client.calls[0]
    assert params["p_status"] == "OFFLINE"
    assert params["p_hwid"] == PRIMARY
