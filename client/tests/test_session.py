import json
import stat

import pytest

from client.orbit import session as session_module
from client.orbit.session import SessionError, SessionStore, decode_session, encode_session

HWID = "mac-0123456789abcdef"
PAYLOAD = {"username": "student", "license_key": "ABC-123"}


class FakeKeychain:
    """Minimal stand-in for the `security` CLI."""

    def __init__(self, token=None, fail_write=False, fail_read=False):
        self.token = token
        self.fail_write = fail_write
        self.fail_read = fail_read
        self.calls = []

    def __call__(self, argv, **kwargs):
        self.calls.append(list(argv))
        action = argv[1]

        class Result:
            pass

        result = Result()
        result.stdout = ""
        result.stderr = ""
        result.returncode = 0

        if action == "find-generic-password":
            if self.fail_read or not self.token:
                result.returncode = 44
            else:
                result.stdout = self.token + "\n"
        elif action == "add-generic-password":
            if self.fail_write:
                result.returncode = 1
            else:
                self.token = argv[-1]
        elif action == "delete-generic-password":
            if not self.token:
                result.returncode = 44
            self.token = None
        else:  # pragma: no cover - unexpected command
            result.returncode = 2
        return result


def make_store(tmp_path, runner=None, keychain=True, **kwargs):
    return SessionStore(
        hwid=kwargs.pop("hwid", HWID),
        path=str(tmp_path / "session.bin"),
        is_mac=True,
        runner=runner or FakeKeychain(),
        keychain=keychain,
        **kwargs,
    )


def test_encode_decode_roundtrip():
    token = encode_session(PAYLOAD, HWID)
    assert PAYLOAD == decode_session(token, HWID)


def test_payload_is_not_plaintext():
    token = encode_session(PAYLOAD, HWID)
    assert "student" not in token
    assert "ABC-123" not in token


def test_decode_with_another_machine_returns_none():
    token = encode_session(PAYLOAD, HWID)
    assert decode_session(token, "mac-fedcba9876543210") is None


def test_decode_garbage_returns_none():
    assert decode_session("not-a-token", HWID) is None
    assert decode_session("", HWID) is None
    assert decode_session(None, HWID) is None


def test_encode_rejects_non_mappings():
    with pytest.raises(SessionError):
        encode_session(["username"], HWID)


def test_save_then_load_through_the_keychain(tmp_path):
    fake = FakeKeychain()
    store = make_store(tmp_path, runner=fake)
    assert store.save(PAYLOAD) is True
    assert store.backend == "keychain"
    assert any(call[1] == "add-generic-password" for call in fake.calls)

    fresh = make_store(tmp_path, runner=FakeKeychain(token=fake.token))
    assert fresh.load() == PAYLOAD
    assert fresh.backend == "keychain"


def test_keychain_write_failure_falls_back_to_the_file(tmp_path):
    fake = FakeKeychain(fail_write=True)
    store = make_store(tmp_path, runner=fake)
    assert store.save(PAYLOAD) is True
    assert store.backend == "file"
    assert (tmp_path / "session.bin").exists()
    assert store.load() == PAYLOAD
    assert store.backend == "file"


def test_file_is_owner_only_and_encrypted(tmp_path):
    store = make_store(tmp_path, runner=FakeKeychain(fail_write=True))
    store.save(PAYLOAD)
    path = tmp_path / "session.bin"
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    contents = path.read_text()
    assert "student" not in contents
    assert json.loads(contents) if contents.strip().startswith("{") else True


def test_keychain_read_is_ignored_when_the_token_belongs_to_another_machine(tmp_path):
    other = encode_session(PAYLOAD, "mac-fedcba9876543210")
    store = make_store(tmp_path, runner=FakeKeychain(token=other))
    assert store.load() is None


def test_load_falls_back_to_the_file_when_the_keychain_is_empty(tmp_path):
    writer = make_store(tmp_path, runner=FakeKeychain(fail_write=True))
    writer.save(PAYLOAD)
    reader = make_store(tmp_path, runner=FakeKeychain(fail_read=True))
    assert reader.load() == PAYLOAD
    assert reader.backend == "file"


def test_load_returns_none_without_any_stored_session(tmp_path):
    store = make_store(tmp_path, runner=FakeKeychain())
    assert store.load() is None
    assert store.backend is None


def test_clear_removes_both_backends(tmp_path):
    fake = FakeKeychain()
    store = make_store(tmp_path, runner=fake)
    store.save(PAYLOAD)
    assert (tmp_path / "session.bin").exists()
    assert store.clear() is True
    assert fake.token is None
    assert not (tmp_path / "session.bin").exists()
    assert store.load() is None


def test_keychain_is_disabled_when_not_requested(tmp_path):
    fake = FakeKeychain()
    store = make_store(tmp_path, runner=fake, keychain=False)
    assert store.save(PAYLOAD) is True
    assert store.backend == "file"
    assert fake.calls == []


def test_keychain_is_disabled_off_mac(tmp_path):
    store = SessionStore(
        hwid=HWID,
        path=str(tmp_path / "session.bin"),
        is_mac=False,
        runner=FakeKeychain(),
    )
    assert store.save(PAYLOAD) is True
    assert store.backend == "file"


def test_save_reports_failure_when_nothing_is_writable(tmp_path):
    store = SessionStore(
        hwid=HWID,
        path="/proc/definitely/not/writable/session.bin",
        is_mac=False,
        runner=FakeKeychain(),
    )
    assert store.save(PAYLOAD) is False
    assert store.backend is None


def test_save_keeps_the_file_in_sync_with_the_keychain(tmp_path):
    store = make_store(tmp_path, runner=FakeKeychain())
    store.save(PAYLOAD)
    token = (tmp_path / "session.bin").read_text()
    assert decode_session(token, HWID) == PAYLOAD


def test_default_path_is_the_application_support_file(tmp_path):
    store = SessionStore(hwid=HWID, is_mac=False, keychain=False)
    assert store.path == session_module.config.SESSION_PATH


def test_keychain_can_be_disabled_by_the_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("ORBIT_DISABLE_KEYCHAIN", "1")
    fake = FakeKeychain()
    store = make_store(tmp_path, runner=fake)
    assert store.save(PAYLOAD) is True
    assert store.backend == "file"
    assert fake.calls == []
    assert session_module.keychain_enabled_by_default() is False


def test_keychain_probe_reports_availability(completed):
    assert (
        session_module.keychain_probe(runner=lambda *a, **k: completed(), is_mac=True) is True
    )
    assert (
        session_module.keychain_probe(
            runner=lambda *a, **k: completed(returncode=1), is_mac=True
        )
        is False
    )
    assert (
        session_module.keychain_probe(runner=lambda *a, **k: completed(), is_mac=False)
        is False
    )


def test_keychain_probe_survives_a_missing_security_binary():
    def runner(*args, **kwargs):
        raise OSError("security missing")

    assert session_module.keychain_probe(runner=runner, is_mac=True) is False


def test_keychain_probe_honours_the_environment_switch(monkeypatch, completed):
    monkeypatch.setenv("ORBIT_DISABLE_KEYCHAIN", "true")
    calls = []

    def runner(*args, **kwargs):
        calls.append(args)
        return completed()

    assert session_module.keychain_probe(runner=runner, is_mac=True) is False
    assert calls == []
