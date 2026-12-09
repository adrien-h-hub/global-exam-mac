import json
from datetime import datetime, timedelta, timezone

import pytest

from client.orbit import auth
from client.orbit.auth import AuthError, authenticate_license, parse_expiry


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
            self.client.updates.append((self.name, dict(self.payload), dict(self.filters)))
            for row in matched:
                row.update(self.payload)
        return Result(matched)


class FakeClient:
    def __init__(self, licenses=None, blacklist=None):
        self.licenses = licenses if licenses is not None else []
        self.blacklist = blacklist if blacklist is not None else []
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
    with pytest.raises(AuthError, match="another computer"):
        login(FakeClient([licence(hwid="mac-ffffffffffffffff")]))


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
