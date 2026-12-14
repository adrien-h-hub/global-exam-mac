import json
from datetime import datetime, timedelta, timezone

import pytest

from client.orbit import auth
from client.orbit.auth import (
    AuthError,
    MachineMismatchError,
    authenticate_license,
    authenticate_with_refresh,
    parse_expiry,
)


class Result:
    def __init__(self, data):
        self.data = data


class FakeTable:
    def __init__(self, client, name):
        self.client = client
        self.name = name
        self.filters = {}
        self.payload = None

    def select(self, *columns):
        return self

    def eq(self, column, value):
        self.filters[column] = value
        return self

    def update(self, values):
        self.payload = dict(values)
        return self

    def execute(self):
        rows = self.client.blacklist if self.name == "hwid_blacklist" else self.client.licenses
        matched = [row for row in rows if all(row.get(k) == v for k, v in self.filters.items())]
        if self.payload is not None:
            if self.client.fail_updates:
                raise RuntimeError("row level security")
            self.client.updates.append((self.name, dict(self.payload), dict(self.filters)))
            for row in matched:
                row.update(self.payload)
        return Result(matched)


class FakeClient:
    def __init__(self, licenses=None, blacklist=None, fail_updates=False):
        self.licenses = licenses if licenses is not None else []
        self.blacklist = blacklist if blacklist is not None else []
        self.fail_updates = fail_updates
        self.updates = []

    def table(self, name):
        return FakeTable(self, name)


PASSWORD = "secret"
KEY = "KEY-1"
PRIMARY = "mac-0123456789abcdef"
LEGACY = "123456"


def licence(**overrides):
    row = {
        "license_key": KEY,
        "app_username": "student",
        "app_password": PASSWORD,
        "hwid": PRIMARY,
        "expires_at": (datetime.now(timezone.utc) + timedelta(days=10)).isoformat(),
        "ge_email": "student@example.com",
    }
    row.update(overrides)
    return row


def login(client, hwids=(PRIMARY, LEGACY)):
    return authenticate_license(client, "student", PASSWORD, KEY, list(hwids))


def test_valid_licence_returns_the_row():
    client = FakeClient([licence()])
    assert login(client)["ge_email"] == "student@example.com"
    assert client.updates == []


def test_wrong_credentials_are_rejected():
    client = FakeClient([licence()])
    with pytest.raises(AuthError, match="Invalid credentials"):
        authenticate_license(client, "student", "nope", KEY, [PRIMARY])


def test_expired_licence_is_rejected():
    past = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
    with pytest.raises(AuthError, match="expired"):
        login(FakeClient([licence(expires_at=past)]))


def test_missing_expiry_is_rejected():
    with pytest.raises(AuthError, match="expiry"):
        login(FakeClient([licence(expires_at=None)]))


def test_blacklisted_machine_is_rejected():
    client = FakeClient([licence()], blacklist=[{"hwid": LEGACY}])
    with pytest.raises(AuthError, match="BANNED"):
        login(client)


def test_unbound_licence_is_bound_to_the_primary_hwid():
    client = FakeClient([licence(hwid=None)])
    login(client)
    assert client.licenses[0]["hwid"] == PRIMARY
    assert client.updates[0][1] == {"hwid": PRIMARY}


def test_legacy_binding_is_migrated_to_the_platform_uuid():
    client = FakeClient([licence(hwid=LEGACY)])
    login(client)
    assert client.licenses[0]["hwid"] == PRIMARY
    assert client.updates == [("licenses", {"hwid": PRIMARY}, {"license_key": KEY})]


def test_licence_bound_to_another_machine_is_rejected():
    with pytest.raises(MachineMismatchError, match="another computer"):
        login(FakeClient([licence(hwid="mac-ffffffffffffffff")]))


def test_numeric_legacy_hwid_matches_the_text_candidate():
    client = FakeClient([licence(hwid=int(LEGACY))])
    login(client)
    assert client.licenses[0]["hwid"] == PRIMARY
    assert client.updates == [("licenses", {"hwid": PRIMARY}, {"license_key": KEY})]


def test_hwid_comparison_ignores_case_and_surrounding_spaces():
    client = FakeClient([licence(hwid=f"  {PRIMARY.upper()}  ")])
    login(client)
    assert client.updates == []


def test_changed_legacy_binding_moves_to_the_current_machine():
    # The stored MAC node is not one of this run's candidates: private Wi-Fi
    # addressing or a fallback probe changed it. The three credentials are
    # correct, so the weak binding moves instead of locking the customer out.
    client = FakeClient([licence(hwid="111111")])
    login(client, hwids=(PRIMARY, "222222"))
    assert client.licenses[0]["hwid"] == PRIMARY
    assert client.updates == [("licenses", {"hwid": PRIMARY}, {"license_key": KEY})]


def test_mismatch_is_logged_with_short_ids_only(monkeypatch):
    messages = []
    monkeypatch.setattr(auth.config, "emit", messages.append)
    with pytest.raises(MachineMismatchError) as error:
        login(FakeClient([licence(hwid="mac-ffffffffffffffff")]))
    report = "\n".join(messages)
    assert "[AUTH] Machine mismatch" in report
    assert "mac-ffff" in report
    assert PRIMARY not in report
    assert "mac-ffffffffffffffff" not in report
    assert "mac-0123…cdef" in str(error.value)
    assert PRIMARY not in str(error.value)


def test_migration_update_failure_does_not_block_the_matching_login(monkeypatch):
    messages = []
    monkeypatch.setattr(auth.config, "emit", messages.append)
    client = FakeClient([licence(hwid=LEGACY)], fail_updates=True)
    assert login(client)["ge_email"] == "student@example.com"
    assert any("Could not save the machine binding" in line for line in messages)


def test_unbound_licence_is_rejected_when_the_binding_cannot_be_saved(monkeypatch):
    monkeypatch.setattr(auth.config, "emit", lambda line: None)
    client = FakeClient([licence(hwid=None)], fail_updates=True)
    with pytest.raises(AuthError, match="could not be registered"):
        login(client)


def test_changed_legacy_binding_is_rejected_when_it_cannot_be_moved(monkeypatch):
    monkeypatch.setattr(auth.config, "emit", lambda line: None)
    client = FakeClient([licence(hwid="111111")], fail_updates=True)
    with pytest.raises(AuthError, match="could not be registered"):
        login(client, hwids=(PRIMARY, "222222"))


def test_refresh_retries_with_the_deep_probe():
    client = FakeClient([licence(hwid="mac-bbbbbbbbbbbbbbbb")])
    refreshed = [PRIMARY, "mac-bbbbbbbbbbbbbbbb", LEGACY]
    data, used = authenticate_with_refresh(
        client, "student", PASSWORD, KEY, [PRIMARY, LEGACY], lambda: refreshed
    )
    assert data["ge_email"] == "student@example.com"
    assert used == refreshed
    assert client.licenses[0]["hwid"] == PRIMARY


def test_refresh_raises_when_the_deep_probe_adds_nothing_new():
    client = FakeClient([licence(hwid="mac-ffffffffffffffff")])
    with pytest.raises(MachineMismatchError):
        authenticate_with_refresh(
            client,
            "student",
            PASSWORD,
            KEY,
            [PRIMARY, LEGACY],
            lambda: [PRIMARY, LEGACY],
        )


def test_no_hwid_candidates_is_rejected():
    with pytest.raises(AuthError, match="fingerprint"):
        authenticate_license(FakeClient([licence()]), "student", PASSWORD, KEY, [])


@pytest.mark.parametrize(
    "value, expected",
    [
        ("2026-01-01T00:00:00Z", datetime(2026, 1, 1, tzinfo=timezone.utc)),
        ("2026-01-01T00:00:00", datetime(2026, 1, 1, tzinfo=timezone.utc)),
        ("2026-01-01T00:00:00+02:00", datetime(2025, 12, 31, 22, tzinfo=timezone.utc)),
        ("", None),
        (None, None),
        ("not a date", None),
    ],
)
def test_parse_expiry(value, expected):
    assert parse_expiry(value) == expected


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
