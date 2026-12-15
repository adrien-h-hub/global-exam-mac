import types
from pathlib import Path

import pytest

from client import app
from client.orbit import auth, i18n
from scripts import licence_admin


@pytest.fixture(autouse=True)
def restore_language():
    previous = i18n.get_language()
    yield
    i18n.set_language(previous)


class Result:
    def __init__(self, data):
        self.data = data


class FakeRpc:
    def __init__(self, client, name, params):
        self.client = client
        self.name = name
        self.params = params

    def execute(self):
        self.client.calls.append((self.name, dict(self.params)))
        return Result(self.client.response)


class FakeClient:
    def __init__(self, response=None):
        self.response = response
        self.calls = []

    def rpc(self, name, params):
        return FakeRpc(self, name, params)

    def table(self, name):
        raise AssertionError(f"unexpected table access: {name}")


class Label:
    def __init__(self):
        self.kwargs = {}

    def configure(self, **kwargs):
        self.kwargs.update(kwargs)


class Entry:
    def __init__(self, value=""):
        self.value = value

    def get(self):
        return self.value


def _account_window(**overrides):
    window = types.SimpleNamespace(
        appearance="light",
        supabase=object(),
        _closed=False,
        _inflight=False,
        error_lbl=Label(),
        status_lbl=Label(),
        submit_btn=Label(),
        on_sent=None,
        user_entry=Entry(""),
        email_entry=Entry(""),
        pass_entry=Entry(""),
        confirm_entry=Entry(""),
        key_entry=Entry(""),
        message_entry=Entry(""),
    )
    for key, value in overrides.items():
        setattr(window, key, value)
    for name in ("_show_error", "_show_status", "_finish_request", "submit_request"):
        setattr(
            window,
            name,
            types.MethodType(getattr(app.AccountRequestWindow, name), window),
        )
    return window


def test_request_account_calls_the_server_function_and_returns_pending():
    client = FakeClient({"ok": True, "status": "pending", "request_id": 7})
    payload = auth.request_account(
        client, "newuser", "new@example.com", "secret", "KEY-9", "please"
    )
    assert payload == {"ok": True, "status": "pending", "request_id": 7}
    assert client.calls == [
        (
            "request_account",
            {
                "p_username": "newuser",
                "p_email": "new@example.com",
                "p_password": "secret",
                "p_license_key": "KEY-9",
                "p_message": "please",
            },
        )
    ]


def test_request_account_defaults_message_and_handles_malformed_response():
    client = FakeClient({"ok": True, "status": "pending"})
    assert auth.request_account(client, "u", "u@example.com", "p", "K")["ok"] is True
    assert client.calls[0][1]["p_message"] == ""
    assert auth.request_account(FakeClient(None), "u", "u@example.com", "p", "K") == {
        "ok": False,
        "error": "server_error",
    }


@pytest.mark.parametrize(
    "code, key",
    [
        ("pending", "auth.pending"),
        ("refused", "auth.refused"),
        ("blocked", "auth.blocked"),
    ],
)
@pytest.mark.parametrize("language", ["en", "fr"])
def test_login_refuses_every_unapproved_account_state_with_clear_copy(
    code, key, language
):
    i18n.set_language(language)
    client = FakeClient({"ok": False, "error": code})
    with pytest.raises(auth.AuthError) as error:
        auth.authenticate_license(client, "u", "p", "K", ["hw-1"])
    text = str(error.value)
    assert text == i18n.t(key)
    assert text != i18n.t("auth.invalid")
    if language == "fr" and code == "pending":
        assert text == "Demande envoyée, en attente de validation."
    if language == "en" and code == "pending":
        assert text == "Request sent, waiting for approval."


def test_saved_licence_check_handles_pending_refused_and_blocked():
    for code in ("pending", "refused", "blocked"):
        client = FakeClient({"ok": False, "error": code})
        status, data = auth.check_saved_licence_details(client, "u", "K", "hw-1")
        assert status == code
        assert data["error"] == code
        assert auth.check_saved_licence(client, "u", "K", "hw-1") == "invalid"


@pytest.mark.parametrize(
    "overrides, expected_key",
    [
        ({"pass_entry": Entry(""), "confirm_entry": Entry("")}, "account.fill_all"),
        ({"email_entry": Entry("bad-email")}, "account.invalid_email"),
        (
            {"pass_entry": Entry("one"), "confirm_entry": Entry("two")},
            "account.password_mismatch",
        ),
    ],
)
def test_account_form_rejects_missing_fields_bad_email_and_password_mismatch(
    overrides, expected_key, monkeypatch
):
    window = _account_window(
        user_entry=Entry("u"),
        email_entry=Entry("u@example.com"),
        pass_entry=Entry("pw"),
        confirm_entry=Entry("pw"),
        key_entry=Entry("KEY-1"),
    )
    for name, value in overrides.items():
        setattr(window, name, value)
    monkeypatch.setattr(
        app.threading,
        "Thread",
        lambda *args, **kwargs: pytest.fail("no request must start"),
    )
    window.submit_request()
    assert window.error_lbl.kwargs["text"] == i18n.t(expected_key)
    assert window.status_lbl.kwargs["text"] == ""


def test_account_form_sends_request_and_shows_pending_state(monkeypatch):
    sent = []
    monkeypatch.setattr(
        app.auth,
        "request_account",
        lambda *args: sent.append(args) or {"ok": True, "status": "pending"},
    )

    class ImmediateThread:
        def __init__(self, target=None, **kwargs):
            self.target = target

        def start(self):
            self.target()

    monkeypatch.setattr(app.threading, "Thread", ImmediateThread)
    monkeypatch.setattr(app, "schedule_ui", lambda _widget, fn, *args: fn(*args))
    window = _account_window(
        user_entry=Entry("newuser"),
        email_entry=Entry("new@example.com"),
        pass_entry=Entry("secret"),
        confirm_entry=Entry("secret"),
        key_entry=Entry("KEY-9"),
        message_entry=Entry("hello"),
    )
    i18n.set_language("fr")
    window.submit_request()
    assert sent == [(window.supabase, "newuser", "new@example.com", "secret", "KEY-9", "hello")]
    assert window.status_lbl.kwargs["text"] == "Demande envoyée, en attente de validation."
    assert window.error_lbl.kwargs["text"] == ""
    assert window.submit_btn.kwargs["state"] == "normal"

    i18n.set_language("en")
    window._finish_request({"ok": True})
    assert window.status_lbl.kwargs["text"] == "Request sent, waiting for approval."


@pytest.mark.parametrize(
    "error, key",
    [
        ("rate_limited", "account.error.rate_limited"),
        ("pending_exists", "account.error.pending_exists"),
        ("duplicate", "account.error.pending_exists"),
        ("invalid_email", "account.error.invalid_email"),
        ("invalid", "account.error.invalid"),
        ("server_error", "account.error.server_error"),
    ],
)
def test_account_form_maps_server_errors(error, key):
    window = _account_window()
    window._finish_request({"ok": False, "error": error})
    assert window.error_lbl.kwargs["text"] == i18n.t(key)
    assert window.status_lbl.kwargs["text"] == ""


def test_login_screen_opens_account_form(monkeypatch):
    opened = []

    def factory(*args, **kwargs):
        opened.append((args, kwargs))
        return types.SimpleNamespace(winfo_exists=lambda: True, lift=lambda: None)

    monkeypatch.setattr(app, "AccountRequestWindow", factory)
    login = types.SimpleNamespace(
        _account_window=None,
        supabase=object(),
        appearance="light",
        user_entry=Entry("student"),
        key_entry=Entry("KEY-1"),
        _show_error=lambda *args: None,
    )
    login.open_account_request = types.MethodType(
        app.LoginWindow.open_account_request, login
    )
    login.open_account_request()
    assert len(opened) == 1
    assert opened[0][1]["initial_username"] == "student"
    assert opened[0][1]["initial_license_key"] == "KEY-1"


def test_account_migration_defines_table_requests_and_owner_decision():
    sql = Path("supabase/migrations/20261215180000_account_requests.sql").read_text(
        encoding="utf-8"
    )
    for column in (
        "username text",
        "email text",
        "password_hash text",
        "license_key text",
        "desired_plan text",
        "message text",
        "status text",
        "created_at timestamptz",
        "decided_at timestamptz",
        "decided_by text",
        "decision_note text",
    ):
        assert column in sql
    assert "\n    password text" not in sql
    assert "extensions.crypt(" in sql
    assert "extensions.gen_salt('bf', 12)" in sql
    assert "status in ('pending', 'approved', 'refused', 'blocked')" in sql
    assert "account_requests_pending_username_idx" in sql
    assert "account_requests_pending_email_idx" in sql
    assert "private.account_request_attempts" in sql
    assert "rate_limited" in sql
    assert "pending_exists" in sql
    assert "create or replace function public.request_account" in sql
    assert "create or replace function public.decide_account" in sql
    assert "grant execute on function public.request_account" in sql
    role = "service_" + "role"
    assert f"to anon, {role};" in sql
    decide_grants = sql.split("grant execute on function public.decide_account", 1)[1]
    decide_grants = decide_grants.split(";", 1)[0]
    assert f"to {role}" in decide_grants
    assert "anon" not in decide_grants
    assert "authenticated" not in decide_grants
    assert "'pending'" in sql and "'refused'" in sql and "'blocked'" in sql
    assert "update public.licenses" in sql
    assert "insert into public.licenses(" in sql
    assert "status = 'active'" in sql


def test_account_migration_keeps_existing_login_and_heartbeat_public():
    sql = Path("supabase/migrations/20261215180000_account_requests.sql").read_text(
        encoding="utf-8"
    )
    assert "create or replace function public.login_licence" in sql
    assert "create or replace function public.update_licence_heartbeat" in sql
    assert "v_request_status = 'pending'" in sql
    assert "v_request_status = 'refused'" in sql
    assert "v_request_status = 'blocked'" in sql
    assert "grant execute on function public.login_licence" in sql


def test_admin_cli_lists_and_decides_account_requests():
    args = licence_admin.parse_args(["list-account-requests"])
    assert licence_admin.build_rpc(args) == ("admin_list_account_requests", {})

    approve = licence_admin.parse_args(
        [
            "approve-account",
            "--request-id",
            "12",
            "--license-key",
            "KEY-12",
            "--plan",
            "week",
            "--start",
            "2026-12-20",
            "--note",
            "welcome",
        ]
    )
    name, params = licence_admin.build_rpc(approve)
    assert name == "decide_account"
    assert params["p_request_id"] == 12
    assert params["p_decision"] == "approved"
    assert params["p_license_key"] == "KEY-12"
    assert params["p_plan"] == "week"
    assert params["p_start_date"] == "2026-12-20"
    assert params["p_note"] == "welcome"

    refuse = licence_admin.parse_args(
        ["refuse-account", "--request-id", "13", "--note", "not paid"]
    )
    assert licence_admin.build_rpc(refuse)[1]["p_decision"] == "refused"
    assert licence_admin.build_rpc(refuse)[1]["p_note"] == "not paid"

    block = licence_admin.parse_args(["block-account", "--request-id", "14"])
    assert licence_admin.build_rpc(block)[1]["p_decision"] == "blocked"

    bad = licence_admin.parse_args(["refuse-account", "--request-id", "0"])
    with pytest.raises(licence_admin.AdminError):
        licence_admin.build_rpc(bad)
