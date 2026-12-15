import json

import pytest

from client.orbit import auth
from client.orbit.auth import (
    AuthError,
    MachineMismatchError,
    authenticate_license,
    authenticate_with_refresh,
    report_session_status,
)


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
        if self.name == "login_licence":
            responses = self.client.login_responses
        elif self.name == "update_licence_heartbeat":
            responses = self.client.heartbeat_responses
        else:
            raise AssertionError(f"unexpected RPC: {self.name}")
        if len(responses) > 1:
            return Result(responses.pop(0))
        return Result(responses[0])


class FakeClient:
    def __init__(self, login_responses=None, heartbeat_responses=None):
        self.login_responses = list(login_responses or [])
        self.heartbeat_responses = list(heartbeat_responses or [{"ok": True}])
        self.calls = []

    def rpc(self, name, params):
        return FakeRPC(self, name, params)


PASSWORD = "secret"
KEY = "KEY-1"
USERNAME = "student"
PRIMARY = "mac-0123456789abcdef"
LEGACY = "123456"


def licence(**overrides):
    row = {
        "license_key": KEY,
        "app_username": USERNAME,
        "hwid": PRIMARY,
        "expires_at": "2026-12-31T00:00:00+00:00",
        "ge_email": "student@example.com",
    }
    row.update(overrides)
    return row


def success(**overrides):
    return {"ok": True, "license": licence(**overrides)}


def test_login_calls_the_server_function_with_ordered_candidates():
    client = FakeClient([success()])
    data = authenticate_license(
        client,
        USERNAME,
        PASSWORD,
        KEY,
        [" " + PRIMARY + " ", "", LEGACY, PRIMARY, None],
    )
    assert data["ge_email"] == "student@example.com"
    assert client.calls == [
        (
            "login_licence",
            {
                "p_username": USERNAME,
                "p_password": PASSWORD,
                "p_license_key": KEY,
                "p_hwids": [PRIMARY, LEGACY],
            },
        )
    ]


@pytest.mark.parametrize(
    "response, expected",
    [
        ({"ok": False, "error": "invalid"}, "Invalid credentials"),
        ({"ok": False, "error": "expired"}, "expired"),
        ({"ok": False, "error": "bad_expiry"}, "expiry"),
        ({"ok": False, "error": "banned"}, "BANNED"),
        ({"ok": False, "error": "binding_failed"}, "could not be registered"),
        ({"ok": False, "error": "rate_limited"}, "Too many failed attempts"),
        ({"ok": False, "error": "no_hwid"}, "Hardware fingerprint"),
        ({"ok": False, "error": "something_else"}, "invalid response"),
    ],
)
def test_server_errors_are_mapped_for_the_user(response, expected):
    client = FakeClient([response])
    with pytest.raises(AuthError, match=expected):
        authenticate_license(client, USERNAME, PASSWORD, KEY, [PRIMARY])


def test_machine_mismatch_uses_a_short_code_and_does_not_log_full_values(monkeypatch):
    messages = []
    monkeypatch.setattr(auth.config, "emit", messages.append)
    stored = "mac-ffffffffffffffff"
    client = FakeClient(
        [
            {
                "ok": False,
                "error": "other_machine",
                "stored_code": "mac-ffff...ffff",
            }
        ]
    )
    with pytest.raises(MachineMismatchError) as error:
        authenticate_license(client, USERNAME, PASSWORD, KEY, [PRIMARY, LEGACY])

    report = "\n".join(messages)
    assert "Machine mismatch" in report
    assert "mac-ffff...ffff" in report
    assert "mac-0123…cdef" in str(error.value)
    assert PRIMARY not in str(error.value)
    assert stored not in report
    assert "mac-ffffffffffffffff" not in report


def test_single_item_list_response_is_accepted():
    client = FakeClient([[success()]])
    data = authenticate_license(client, USERNAME, PASSWORD, KEY, [PRIMARY])
    assert data["license_key"] == KEY


def test_malformed_server_response_is_rejected():
    for response in (None, [], "invalid", {"ok": True}, {"ok": True, "license": {}}):
        client = FakeClient([response])
        with pytest.raises(AuthError, match="invalid response"):
            authenticate_license(client, USERNAME, PASSWORD, KEY, [PRIMARY])


def test_binding_warning_is_logged_but_login_continues(monkeypatch):
    messages = []
    monkeypatch.setattr(auth.config, "emit", messages.append)
    client = FakeClient(
        [{"ok": True, "license": licence(), "binding_warning": True}]
    )
    assert authenticate_license(client, USERNAME, PASSWORD, KEY, [PRIMARY])
    assert any("Could not update the machine binding" in line for line in messages)


def test_refresh_retries_with_the_deep_probe():
    client = FakeClient(
        [
            {"ok": False, "error": "other_machine", "stored_code": "mac-ffff...ffff"},
            success(),
        ]
    )
    refreshed = [PRIMARY, "mac-bbbbbbbbbbbbbbbb", LEGACY]
    data, used = authenticate_with_refresh(
        client, USERNAME, PASSWORD, KEY, [PRIMARY, LEGACY], lambda: refreshed
    )
    assert data["ge_email"] == "student@example.com"
    assert used == refreshed
    assert [call[1]["p_hwids"] for call in client.calls] == [
        [PRIMARY, LEGACY],
        refreshed,
    ]


def test_refresh_raises_when_the_deep_probe_adds_nothing_new():
    client = FakeClient(
        [{"ok": False, "error": "other_machine", "stored_code": "mac-ffff...ffff"}]
    )
    with pytest.raises(MachineMismatchError):
        authenticate_with_refresh(
            client,
            USERNAME,
            PASSWORD,
            KEY,
            [PRIMARY, LEGACY],
            lambda: [PRIMARY, LEGACY],
        )
    assert len(client.calls) == 1


def test_no_hwid_candidates_is_rejected_without_a_call():
    client = FakeClient([success()])
    with pytest.raises(AuthError, match="fingerprint"):
        authenticate_license(client, USERNAME, PASSWORD, KEY, [None, "", "  "])
    assert client.calls == []


def test_heartbeat_calls_the_server_function():
    client = FakeClient(heartbeat_responses=[{"ok": True}])
    assert report_session_status(client, USERNAME, KEY, PRIMARY, "FARMING") is True
    assert client.calls == [
        (
            "update_licence_heartbeat",
            {
                "p_username": USERNAME,
                "p_license_key": KEY,
                "p_hwid": PRIMARY,
                "p_status": "FARMING",
            },
        )
    ]


def test_heartbeat_failure_is_reported():
    client = FakeClient(heartbeat_responses=[{"ok": False, "error": "not_authorised"}])
    with pytest.raises(AuthError, match="Network or database error"):
        report_session_status(client, USERNAME, KEY, PRIMARY, "OFFLINE")


def test_load_secrets_reads_the_bundled_file(tmp_path, monkeypatch):
    path = tmp_path / "ge_secrets.json"
    path.write_text(json.dumps({"SUPABASE_URL": "https://x", "SUPABASE_KEY": "k"}))
    monkeypatch.setattr(auth, "resolve_resource_path", lambda *args: str(path))
    data, error = auth.load_secrets()
    assert error is None
    assert data["SUPABASE_KEY"] == "k"


def test_load_secrets_reports_a_missing_file(monkeypatch):
    monkeypatch.setattr(auth, "resolve_resource_path", lambda *args: None)
    data, error = auth.load_secrets()
    assert data is None
    assert "missing" in error


def test_load_secrets_reports_invalid_json(tmp_path, monkeypatch):
    path = tmp_path / "ge_secrets.json"
    path.write_text("{not json")
    monkeypatch.setattr(auth, "resolve_resource_path", lambda *args: str(path))
    data, error = auth.load_secrets()
    assert data is None
    assert "cannot be read" in error


def test_load_secrets_reports_missing_keys(tmp_path, monkeypatch):
    path = tmp_path / "ge_secrets.json"
    path.write_text(json.dumps({"SUPABASE_URL": "https://x"}))
    monkeypatch.setattr(auth, "resolve_resource_path", lambda *args: str(path))
    data, error = auth.load_secrets()
    assert data is None
    assert "SUPABASE_KEY" in error


def _service_role_key():
    import base64

    payload = base64.urlsafe_b64encode(
        json.dumps({"role": "service_role"}).encode()
    ).decode().rstrip("=")
    return "eyJhbGciOiJIUzI1NiJ9." + payload + ".signature"


def test_load_secrets_rejects_server_keys(tmp_path, monkeypatch):
    for key in (_service_role_key(), "sb_secret_example"):
        path = tmp_path / "ge_secrets.json"
        path.write_text(json.dumps({"SUPABASE_URL": "https://x", "SUPABASE_KEY": key}))
        monkeypatch.setattr(auth, "resolve_resource_path", lambda *args: str(path))
        data, error = auth.load_secrets()
        assert data is None
        assert "server key" in error


def test_load_secrets_rejects_plain_http(tmp_path, monkeypatch):
    path = tmp_path / "ge_secrets.json"
    path.write_text(json.dumps({"SUPABASE_URL": "http://x", "SUPABASE_KEY": "k"}))
    monkeypatch.setattr(auth, "resolve_resource_path", lambda *args: str(path))
    data, error = auth.load_secrets()
    assert data is None
    assert "https://" in error


class MissingFunctionRPC:
    def __init__(self, name):
        self.name = name

    def execute(self):
        raise RuntimeError(
            "PGRST202 Could not find the function public."
            + self.name
            + " in the schema cache"
        )


class MissingFunctionClient(FakeClient):
    def rpc(self, name, params):
        return MissingFunctionRPC(name)


def test_login_uses_the_legacy_table_only_when_the_function_is_missing(monkeypatch, tmp_path):
    calls = []

    def legacy(client, username, password, key, candidates):
        calls.append((username, password, key, candidates))
        return licence()

    monkeypatch.setattr(auth, "_legacy_login", legacy)
    data = authenticate_license(
        MissingFunctionClient(), USERNAME, PASSWORD, KEY, [PRIMARY]
    )
    assert data["license_key"] == KEY
    assert calls == [(USERNAME, PASSWORD, KEY, [PRIMARY])]


def test_login_does_not_hide_other_rpc_errors(monkeypatch):
    def legacy(*args, **kwargs):
        raise AssertionError("legacy login must not be used for a different error")

    monkeypatch.setattr(auth, "_legacy_login", legacy)

    class BrokenRPC:
        def execute(self):
            raise RuntimeError("network down")

    class BrokenClient(FakeClient):
        def rpc(self, name, params):
            return BrokenRPC()

    with pytest.raises(RuntimeError, match="network down"):
        authenticate_license(BrokenClient(), USERNAME, PASSWORD, KEY, [PRIMARY])
