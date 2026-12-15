import json

import pytest

from client.orbit import auth
from scripts import licence_admin


def test_load_credentials_uses_environment_and_rejects_missing():
    url, key = licence_admin.load_credentials(
        env={
            "SUPABASE_URL": "https://example.supabase.co",
            "SUPABASE_SERVICE_ROLE_KEY": "service-key",
        }
    )
    assert (url, key) == ("https://example.supabase.co", "service-key")
    with pytest.raises(licence_admin.AdminError):
        licence_admin.load_credentials(env={})
    with pytest.raises(licence_admin.AdminError):
        licence_admin.load_credentials(
            env={"SUPABASE_URL": "http://example.supabase.co", "SUPABASE_KEY": "k"}
        )


def test_load_credentials_reads_json_and_key_value_files(tmp_path):
    json_file = tmp_path / "keys.json"
    json_file.write_text(
        json.dumps(
            {
                "SUPABASE_URL": "https://file.supabase.co",
                "SUPABASE_SERVICE_KEY": "file-key",
            }
        ),
        encoding="utf-8",
    )
    assert licence_admin.load_credentials(env={}, key_file=str(json_file)) == (
        "https://file.supabase.co",
        "file-key",
    )
    env_file = tmp_path / "keys.env"
    env_file.write_text(
        "SUPABASE_URL=https://env.supabase.co\n"
        + "SUPABASE_" + "KEY='env-key'\n",
        encoding="utf-8",
    )
    assert licence_admin.load_credentials(env={}, key_file=str(env_file)) == (
        "https://env.supabase.co",
        "env-key",
    )


def test_create_licence_parses_plan_dates_and_device_limit():
    args = licence_admin.parse_args(
        [
            "create-licence",
            "--username",
            "student",
            "--password",
            "pw",
            "--license-key",
            "KEY-1",
            "--plan",
            "week",
            "--start",
            "2026-12-01",
            "--device-limit",
            "2",
            "--ge-email",
            "student@example.com",
        ]
    )
    name, params = licence_admin.build_rpc(args)
    assert name == "admin_create_licence"
    assert params["p_plan"] == "week"
    assert params["p_start_date"] == "2026-12-01"
    assert params["p_end_date"] == "2026-12-08"
    assert params["p_device_limit"] == 2
    assert params["p_ge_email"] == "student@example.com"


def test_exam_plan_requires_an_explicit_end_date():
    args = licence_admin.parse_args(
        [
            "create-licence",
            "--username",
            "student",
            "--password",
            "pw",
            "--license-key",
            "KEY-1",
            "--plan",
            "exam",
            "--start",
            "2026-12-01",
        ]
    )
    with pytest.raises(licence_admin.AdminError, match="--end"):
        licence_admin.build_rpc(args)
    args.end = "2027-03-15"
    name, params = licence_admin.build_rpc(args)
    assert name == "admin_create_licence"
    assert params["p_end_date"] == "2027-03-15"


def test_extend_block_and_unblock_commands_map_to_rpcs():
    args = licence_admin.parse_args(
        ["extend-licence", "--license-key", "KEY-1", "--end", "2027-01-31"]
    )
    assert licence_admin.build_rpc(args) == (
        "admin_extend_licence",
        {"p_license_key": "KEY-1", "p_end_date": "2027-01-31"},
    )
    args = licence_admin.parse_args(["block-licence", "--license-key", "KEY-1"])
    assert licence_admin.build_rpc(args) == (
        "admin_set_licence_status",
        {"p_license_key": "KEY-1", "p_status": "blocked"},
    )
    args = licence_admin.parse_args(["unblock-licence", "--license-key", "KEY-1"])
    assert licence_admin.build_rpc(args) == (
        "admin_set_licence_status",
        {"p_license_key": "KEY-1", "p_status": "active"},
    )


def test_create_code_normalises_code_and_validates_values():
    args = licence_admin.parse_args(
        [
            "create-code",
            "--code",
            "welcome20",
            "--percent",
            "20",
            "--max-uses",
            "10",
            "--expires",
            "2027-01-31",
        ]
    )
    name, params = licence_admin.build_rpc(args)
    assert name == "admin_create_discount_code"
    assert params["p_code"] == "WELCOME20"
    assert params["p_percent"] == 20
    assert params["p_max_uses"] == 10
    assert params["p_active"] is True
    bad = licence_admin.parse_args(
        [
            "create-code",
            "--code",
            "X",
            "--percent",
            "101",
            "--max-uses",
            "1",
            "--expires",
            "2027-01-31",
        ]
    )
    with pytest.raises(licence_admin.AdminError):
        licence_admin.build_rpc(bad)


def test_list_commands_and_fake_execution(capsys):
    args = licence_admin.parse_args(["list-licences"])
    assert licence_admin.build_rpc(args) == ("admin_list_licences", {})
    calls = []

    class Response:
        data = {"ok": True, "rows": []}

    class Rpc:
        def execute(self):
            return Response()

    class Client:
        def rpc(self, name, params):
            calls.append((name, params))
            return Rpc()

    code = licence_admin.main(
        ["list-codes"],
        env={
            "SUPABASE_URL": "https://example.supabase.co",
            "SUPABASE_SERVICE_ROLE_KEY": "service-key",
        },
        client_factory=lambda url, key: Client(),
    )
    assert code == 0
    assert calls == [("admin_list_discount_codes", {})]
    assert '"ok": true' in capsys.readouterr().out


def test_auth_checks_saved_licence_plan_state_and_calls_redeem():
    class Result:
        def __init__(self, data):
            self.data = data

    class Rpc:
        def __init__(self, client, name, params):
            self.client = client
            self.name = name
            self.params = params

        def execute(self):
            self.client.calls.append((self.name, dict(self.params)))
            if self.name == "update_licence_heartbeat":
                return Result(self.client.heartbeat)
            if self.name == "redeem_discount_code":
                return Result(self.client.redeem)
            raise AssertionError(self.name)

    class Client:
        def __init__(self, heartbeat, redeem=None):
            self.heartbeat = heartbeat
            self.redeem = redeem
            self.calls = []

        def rpc(self, name, params):
            return Rpc(self, name, params)

    valid = Client(
        {
            "ok": True,
            "license": {
                "plan": "month",
                "end_date": "2026-12-31",
                "status": "active",
            },
        }
    )
    status, data = auth.check_saved_licence_details(valid, "u", "k", "h")
    assert status == "valid"
    assert data["plan"] == "month"
    assert auth.check_saved_licence(valid, "u", "k", "h") == "valid"

    blocked = Client({"ok": False, "error": "blocked"})
    assert auth.check_saved_licence_details(blocked, "u", "k", "h")[0] == "blocked"
    assert auth.check_saved_licence(blocked, "u", "k", "h") == "invalid"
    expired = Client({"ok": False, "error": "expired"})
    assert auth.check_saved_licence_details(expired, "u", "k", "h")[0] == "expired"

    redeem_client = Client({"ok": True}, {"ok": True, "percent": 20})
    assert auth.redeem_discount_code(redeem_client, "WELCOME20", "u", "k") == {
        "ok": True,
        "percent": 20,
    }
    assert redeem_client.calls == [
        (
            "redeem_discount_code",
            {"p_code": "WELCOME20", "p_username": "u", "p_license_key": "k"},
        )
    ]


def test_sql_migration_has_unique_redemption_and_server_checks():
    from pathlib import Path

    sql = Path("supabase/migrations/20261215170000_plans_and_discount_codes.sql").read_text(
        encoding="utf-8"
    )
    assert "unique (code, license_key)" in sql
    assert "redeem_discount_code" in sql
    assert "already_redeemed" in sql
    assert "discount_redemptions" in sql
    assert "admin_create_licence" in sql
    assert "alter table public.licenses" in sql
    assert "drop column" not in sql.lower()
