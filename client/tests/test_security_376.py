"""Regression tests for v3.7.6 security and support review items 5-11, 25."""

import ssl
import stat

import pytest

from client.orbit import health, i18n, logging_setup, multi, net, owner, renewal, support


def test_05_redacts_quoted_click_click_text_and_validate_labels():
    lines = [
        "[CLICK] 'Option A'",
        "[CLICK] Refused skip control 'Passer la question' for next.",
        "[CLICK TEXT] 'My answer text'",
        '[CLICK TEXT] "Double quoted answer"',
        "[VALIDATE] 'Valider' accepted the click with the mouse method.",
        '[VALIDATE] "Suivant" did not open the next step.',
    ]
    redacted = support.redact_log_lines(lines)
    joined = "\n".join(redacted)
    for secret in ("Option A", "Passer la question", "My answer text", "Double quoted answer", "Valider", "Suivant"):
        assert secret not in joined
    assert "[CLICK] '***'" in redacted[0]
    assert "[CLICK TEXT] '***'" in redacted[2]
    assert "[VALIDATE] '***' accepted" in redacted[4]
    assert redacted[5] == '[VALIDATE] "***" did not open the next step.'


def test_06_log_directory_is_0700_and_file_is_0600(tmp_path):
    directory = tmp_path / "private-logs"
    path = logging_setup.configure(directory=str(directory))
    try:
        assert stat.S_IMODE(directory.stat().st_mode) == 0o700
        assert stat.S_IMODE(__import__("pathlib").Path(path).stat().st_mode) == 0o600
    finally:
        logging_setup.shutdown()


def test_07_clear_locks_repairs_single_and_both_multi_profiles(tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr("client.orbit.config.DATA_DIR", str(tmp_path))
    monkeypatch.setattr("client.orbit.config.PROFILE_DIR", str(tmp_path / "single"))
    from client.orbit import engine

    monkeypatch.setattr(
        engine,
        "clear_singleton_locks",
        lambda path: seen.append(path) or ["SingletonLock"],
    )
    ok, detail = health.run_repair("clear_locks")
    assert ok is True
    assert detail == "removed=SingletonLock"
    assert len(seen) == 3
    assert any("single" in path for path in seen)
    assert any(path.endswith("compte-1") for path in seen)
    assert any(path.endswith("compte-2") for path in seen)


def test_08_multi_state_accepts_real_booleans_only(tmp_path):
    path = tmp_path / "multi.json"
    path.write_text('{"enabled": "false", "account_2_connected": "true"}', encoding="utf-8")
    loaded = multi.load_state(base=str(tmp_path))
    assert loaded == {"enabled": False, "account_2_connected": False}
    path.write_text('{"enabled": true, "account_2_connected": true}', encoding="utf-8")
    assert multi.load_state(base=str(tmp_path)) == {
        "enabled": True,
        "account_2_connected": True,
    }
    path.write_text('{"enabled": 1, "account_2_connected": 0}', encoding="utf-8")
    assert multi.load_state(base=str(tmp_path)) == {
        "enabled": False,
        "account_2_connected": False,
    }


def test_09_renewal_url_requires_https_in_client():
    assert renewal.clean_url("http://example.com/renew") == ""
    assert renewal.clean_url("https://example.com/renew") == "https://example.com/renew"
    info = renewal.banner({"days_left": 1, "renew_url": "http://example.com/renew"})
    assert info["url"] == ""
    assert info["action"] == "none"

    class Client:
        def __init__(self):
            self.calls = []

        def rpc(self, name, params):
            self.calls.append((name, params))
            return self

        def execute(self):
            return type("Result", (), {"data": {"ok": True}})()

    client = Client()
    result = owner.set_renewal(client, "KEY", "http://example.com/renew", "hi")
    assert result == {"ok": False, "error": "invalid_url"}
    assert client.calls == []


def test_10_certificate_errors_are_not_transient_and_messages_use_i18n():
    cert = ssl.SSLCertVerificationError("certificate verify failed")
    assert net.is_certificate_error(cert) is True
    assert net.is_transient(cert) is False
    assert net.is_transient(ssl.SSLError("CERTIFICATE_VERIFY_FAILED")) is False
    assert net.is_transient(__import__("urllib.error").error.URLError(cert)) is False
    assert net.is_transient(ssl.SSLError("bad handshake")) is True
    calls = []

    def call():
        calls.append(True)
        raise cert

    with pytest.raises(ssl.SSLCertVerificationError):
        net.retry_call(call, attempts=4, sleep=lambda _: None)
    assert len(calls) == 1

    previous = i18n.get_language()
    try:
        i18n.set_language("fr")
        assert "hors ligne" in net.describe_error(__import__("urllib.error").error.URLError("x"))
        i18n.set_language("en")
        assert "offline" in net.describe_error(__import__("urllib.error").error.URLError("x"))
        assert "net.error.http" in i18n.CATALOG["en"]
        assert "net.error.http" in i18n.CATALOG["fr"]
    finally:
        i18n.set_language(previous)


def test_11_owner_key_env_wins_only_privileged_keys_are_accepted(tmp_path):
    (tmp_path / "owner_key.json").write_text(
        '{"SUPABASE_URL": "https://file.supabase.co", "SUPABASE_SERVICE_ROLE_KEY": "sb_secret_file"}',
        encoding="utf-8",
    )
    url, key, _path = owner.load_owner_credentials(
        env={
            "SUPABASE_URL": "https://env.supabase.co",
            "SUPABASE_SERVICE_ROLE_KEY": "sb_secret_env",
        },
        data_dir=tmp_path,
    )
    assert (url, key) == ("https://env.supabase.co", "sb_secret_env")

    env_key, file_key = "sb_secret_env", "sb_secret_file"
    url, key, _ = owner.load_owner_credentials(
        env={"SUPABASE_URL": "https://env.supabase.co", "SUPABASE_SERVICE_ROLE_KEY": env_key},
        data_dir=tmp_path,
    )
    assert (url, key) == ("https://env.supabase.co", env_key)
    assert file_key != key

    url, key, _ = owner.load_owner_credentials(
        env={"SUPABASE_KEY": "sb_secret_should_not_be_used"},
        data_dir=tmp_path / "empty",
        app_secrets={"SUPABASE_URL": "https://bundled.supabase.co", "SUPABASE_KEY": "anon"},
    )
    assert url == "https://bundled.supabase.co"
    assert key == ""
    assert owner.owner_credentials_ready(url, key) is False

    assert owner.owner_credentials_ready("https://x.supabase.co", "anon-key") is False
    assert owner.owner_credentials_ready("https://x.supabase.co", "sb_secret_ok") is True


def test_25_list_my_tickets_calls_anon_rpc_and_keeps_safe_fields():
    class Result:
        data = {
            "ok": True,
            "rows": [
                {
                    "ticket_number": 12,
                    "status": "open",
                    "owner_reply": "We are on it.",
                    "created_at": "2026-01-01T10:00:00Z",
                    "updated_at": "2026-01-02T10:00:00Z",
                    "closed_at": None,
                    "license_key": "SECRET-KEY",
                    "hwid": "SECRET-HWID",
                    "report": {"secret": True},
                }
            ],
        }

    class Client:
        def __init__(self):
            self.calls = []

        def rpc(self, name, params):
            self.calls.append((name, dict(params)))
            return self

        def execute(self):
            return Result()

    client = Client()
    result = support.list_my_tickets(
        client, username=" alice ", license_key=" KEY-A ", hwid=" HWID-A "
    )
    assert result["ok"] is True
    assert client.calls == [
        (
            "list_my_support_tickets",
            {"p_username": "alice", "p_license_key": "KEY-A", "p_hwid": "HWID-A"},
        )
    ]
    row = result["rows"][0]
    assert row["ticket_number"] == 12
    assert row["status"] == "open"
    assert row["owner_reply"] == "We are on it."
    assert row["created_at"] and row["updated_at"]
    assert "license_key" not in row
    assert "hwid" not in row
    assert "report" not in row

    assert support.list_my_tickets(None, username="a", license_key="k", hwid="h")["ok"] is False
