"""Tests for the safe live GlobalExam check."""

import asyncio
import os
import stat
from datetime import datetime, timezone

import pytest

from client import app
from client.orbit import i18n, live_check


class _Store:
    def __init__(self, payload=None, error=False):
        self.payload = payload
        self.error = error

    def load(self):
        if self.error:
            raise RuntimeError("broken store")
        return self.payload


@pytest.fixture(autouse=True)
def restore_language():
    previous = i18n.get_language()
    yield
    i18n.set_language(previous)


def test_load_saved_account_returns_credentials_or_none():
    account = live_check.load_saved_account(
        store=_Store({"email": " user@example.com ", "password": "secret"})
    )
    assert account == {"email": "user@example.com", "password": "secret"}
    assert live_check.load_saved_account(store=_Store(None)) is None
    assert live_check.load_saved_account(store=_Store({"email": "a"})) is None
    assert live_check.load_saved_account(store=_Store(error=True)) is None
    assert live_check.load_saved_account(store=_Store(["bad"])) is None


def test_check_page_stops_when_login_or_activity_fails(monkeypatch):
    class Page:
        url = "https://auth.global-exam.com/login"

    async def fail_login(*args, **kwargs):
        return False

    monkeypatch.setattr(live_check.globalexam, "login", fail_login)
    result = asyncio.run(
        live_check.check_page(Page(), email="a@example.com", password="pw")
    )
    assert result["ok"] is False
    assert result["stage"] == "login"
    assert result["answered"] is False

    async def ok_login(page, *args, **kwargs):
        page.url = "https://general.global-exam.com/levels/content"
        return True

    async def fail_activity(*args, **kwargs):
        return False

    monkeypatch.setattr(live_check.globalexam, "login", ok_login)
    monkeypatch.setattr(live_check.globalexam, "open_activity", fail_activity)
    result = asyncio.run(
        live_check.check_page(Page(), email="a@example.com", password="pw")
    )
    assert result["ok"] is False
    assert result["stage"] == "activity"

    missing = asyncio.run(live_check.check_page(Page(), email="", password=""))
    assert missing["ok"] is False
    assert missing["stage"] == "login"
    assert missing["detail"] == "missing account"

    async def broken_login(*args, **kwargs):
        raise RuntimeError("login page changed")

    monkeypatch.setattr(live_check.globalexam, "login", broken_login)
    result = asyncio.run(
        live_check.check_page(Page(), email="a@example.com", password="pw")
    )
    assert result["stage"] == "login"
    assert "login page changed" in result["detail"]

    async def broken_activity(*args, **kwargs):
        raise RuntimeError("activity button moved")

    monkeypatch.setattr(live_check.globalexam, "login", ok_login)
    monkeypatch.setattr(live_check.globalexam, "open_activity", broken_activity)
    result = asyncio.run(
        live_check.check_page(Page(), email="a@example.com", password="pw")
    )
    assert result["stage"] == "activity"
    assert "activity button moved" in result["detail"]


def test_format_result_localises_stages(monkeypatch):
    i18n.set_language("en")
    assert i18n.t("live_check.ok") == live_check.format_result({"ok": True})
    failed = live_check.format_result(
        {"ok": False, "stage": "activity", "detail": "no activity"}
    )
    assert "activity opening" in failed
    assert "no activity" in failed
    i18n.set_language("fr")
    assert "ouverture de l'activité" in live_check.format_result(
        {"ok": False, "stage": "activity", "detail": "erreur"}
    )


def test_run_cli_reports_missing_saved_account(monkeypatch):
    monkeypatch.setattr(live_check, "load_saved_account", lambda: None)
    messages = []
    assert live_check.run_cli(log=messages.append) == 2
    assert messages == [i18n.t("live_check.no_account")]


def test_run_cli_runs_check_and_never_prints_password(monkeypatch):
    monkeypatch.setattr(
        live_check,
        "load_saved_account",
        lambda: {"email": "owner@example.com", "password": "TOP-SECRET-PASSWORD"},
    )
    seen = []

    async def fake_check(email, password, log=None):
        seen.append((email, password))
        if log:
            log("[GLOBALEXAM] Signing in...")
            log("[GLOBALEXAM] Activity page opened.")
        return {"ok": True, "stage": "done", "detail": "", "answered": False}

    monkeypatch.setattr(live_check, "run_live_check", fake_check)
    messages = []
    assert live_check.run_cli(log=messages.append) == 0
    assert seen == [("owner@example.com", "TOP-SECRET-PASSWORD")]
    joined = "\n".join(messages)
    assert "TOP-SECRET-PASSWORD" not in joined
    assert i18n.t("live_check.ok") in joined
    assert "[GLOBALEXAM] Activity page opened." in joined

    async def fake_fail(email, password, log=None):
        return {"ok": False, "stage": "login", "detail": "sign-in failed"}

    monkeypatch.setattr(live_check, "run_live_check", fake_fail)
    messages = []
    assert live_check.run_cli(log=messages.append) == 1
    assert "sign-in failed" in messages[-1]


def test_main_routes_live_check_flag(monkeypatch):
    calls = []
    monkeypatch.setattr(live_check, "run_cli", lambda: calls.append(True) or 0)
    assert app.main(["--live-check"]) == 0
    assert calls == [True]


def test_check_saved_account_uses_saved_credentials_or_reports_missing(monkeypatch):
    monkeypatch.setattr(live_check, "load_saved_account", lambda **kwargs: None)
    missing = live_check.check_saved_account()
    assert missing["ok"] is False
    assert missing["stage"] == "account"
    assert missing["answered"] is False

    monkeypatch.setattr(
        live_check,
        "load_saved_account",
        lambda **kwargs: {"email": "owner@example.com", "password": "TOP-SECRET"},
    )
    seen = []

    async def fake_check(email, password, log=None, **kwargs):
        seen.append((email, password))
        return {"ok": True, "stage": "done", "detail": "", "answered": False}

    monkeypatch.setattr(live_check, "run_live_check", fake_check)
    result = live_check.check_saved_account()
    assert seen == [("owner@example.com", "TOP-SECRET")]
    assert result["ok"] is True
    assert result["stage"] == "done"
    assert "password" not in result


def test_last_result_round_trip_has_time_and_no_secrets(tmp_path):
    path = str(tmp_path / "live_check.json")
    assert live_check.load_last_result(path) is None
    record = live_check.save_last_result(
        {
            "ok": False,
            "stage": "login",
            "detail": "bad password\nsecond line",
            "password": "TOP-SECRET",
            "log": ["SECRET-LOG"],
        },
        path=path,
        now=datetime(2026, 12, 18, 14, 5, tzinfo=timezone.utc),
    )
    assert record["checked_at"] == "2026-12-18T14:05:00Z"
    assert record["stage"] == "login"
    assert record["detail"] == "bad password"
    raw = open(path, encoding="utf-8").read()
    assert "TOP-SECRET" not in raw
    assert "SECRET-LOG" not in raw
    if os.name == "posix":
        assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    loaded = live_check.load_last_result(path)
    assert loaded == record

    for text in ("{bad", "[]", '{"stage": "login"}', '{"checked_at": "x"}'):
        bad = tmp_path / "bad.json"
        bad.write_text(text, encoding="utf-8")
        assert live_check.load_last_result(str(bad)) is None


def test_launch_attempts_are_hidden_then_offscreen_on_desktop(monkeypatch):
    monkeypatch.setattr(live_check.platform, "system", lambda: "Windows")
    attempts = live_check._launch_attempts()
    assert attempts[0]["headless"] is True
    assert attempts[1]["headless"] is False
    for arg in live_check.HIDDEN_WINDOW_ARGS:
        assert arg in attempts[1]["args"]

    monkeypatch.setattr(live_check.platform, "system", lambda: "Linux")
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    assert len(live_check._launch_attempts()) == 1
