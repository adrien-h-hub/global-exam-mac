"""Tests for the 24-7 switch, single-instance lock and crash supervisor."""

import os
import plistlib
import types

import pytest

from client import app
from client.orbit import auth, config, i18n, keepalive, state


class _FakeSwitch:
    def __init__(self, value=0):
        self.value = value

    def get(self):
        return self.value


def _bound(dashboard, name):
    setattr(
        dashboard,
        name,
        types.MethodType(getattr(app.GlobalExamDashboard, name), dashboard),
    )


# -- settings and the Preferences switch -----------------------------------


def test_auto_start_defaults_to_off_and_roundtrips(tmp_path):
    assert state.SETTINGS_DEFAULTS["auto_start"] is False
    path = tmp_path / "settings.json"
    values = dict(state.SETTINGS_DEFAULTS, auto_start=True)
    assert state.save_settings(str(path), values) is True
    assert state.load_settings(str(path))["auto_start"] is True
    # A settings file from an older version gets the safe default.
    old = tmp_path / "old.json"
    old.write_text('{"settings": {"activities": 7}}', encoding="utf-8")
    assert state.load_settings(str(old))["auto_start"] is False
    # A non-boolean value keeps the default.
    assert state.normalise_settings({"auto_start": "yes"})["auto_start"] is False


def test_auto_start_switch_has_english_and_french_text():
    assert i18n.translate("en", "prefs.auto_start") == "Start automatically / 24-7 mode"
    assert i18n.translate("fr", "prefs.auto_start") == "Démarrer automatiquement / mode 24-7"


def test_preferences_toggle_saves_auto_start_and_applies_login_hook(tmp_path, monkeypatch):
    settings_path = tmp_path / "settings.json"
    monkeypatch.setattr(config, "SETTINGS_PATH", str(settings_path))
    calls = []
    monkeypatch.setattr(
        keepalive,
        "apply_start_at_login",
        lambda enabled: calls.append(enabled) or (True, "ok"),
    )
    dashboard = types.SimpleNamespace(
        settings=state.normalise_settings({}),
        logs=[],
        act_slider=_FakeSwitch(5),
        time_slider=_FakeSwitch(15),
        acc_slider=_FakeSwitch(85),
        auto_chain_switch=_FakeSwitch(1),
        _notifications_switch=_FakeSwitch(1),
        _reduce_motion_switch=_FakeSwitch(0),
        _auto_start_switch=_FakeSwitch(1),
    )
    dashboard.append_log = dashboard.logs.append
    dashboard._tr = lambda key, **kwargs: i18n.t(key, **kwargs)
    for name in ("_current_settings", "_save_settings_now", "_apply_auto_start", "on_preferences_toggle"):
        _bound(dashboard, name)

    dashboard.on_preferences_toggle()
    assert state.load_settings(str(settings_path))["auto_start"] is True
    assert calls == [True]
    assert "start at login is on" in dashboard.logs[-1].lower()

    dashboard._auto_start_switch.value = 0
    dashboard.on_preferences_toggle()
    assert state.load_settings(str(settings_path))["auto_start"] is False
    assert calls == [True, False]
    assert "start at login is off" in dashboard.logs[-1].lower()


# -- single-instance lock --------------------------------------------------


def test_single_instance_lock_blocks_a_second_copy_until_released(tmp_path):
    path = str(tmp_path / "instance.lock")
    first = keepalive.SingleInstanceLock(path)
    second = keepalive.SingleInstanceLock(path)
    try:
        assert first.acquire() is True
        assert first.acquire() is True
        assert second.acquire() is False
    finally:
        first.release()
    try:
        assert second.acquire() is True
    finally:
        second.release()


def test_main_exits_when_another_copy_holds_the_lock(monkeypatch, capsys):
    class BusyLock:
        def acquire(self):
            return False

        def release(self):
            pytest.fail("a lock that was not taken must not be released")

    shown = []
    monkeypatch.setattr(app.keepalive, "SingleInstanceLock", lambda: BusyLock())
    monkeypatch.setattr(
        app, "show_info", lambda message, title=None: shown.append((title, message))
    )
    assert app.main([]) == 0
    output = capsys.readouterr().out
    assert "already running" in output.lower()
    assert "Global Exam Bot" in output
    # The second copy shows the reason in the app, not only in the log.
    assert shown and len(shown) == 1
    title, message = shown[0]
    assert "already open" in title.lower()
    assert "Two copies cannot run at the same time" in message


# -- login hooks -----------------------------------------------------------


def test_macos_launch_agent_plist_is_a_login_item(tmp_path):
    command = ["/Applications/OrbitAutoPilot.app/Contents/MacOS/OrbitAutoPilot", "--supervise"]
    payload = plistlib.loads(keepalive.build_launch_agent_plist(command))
    assert payload["Label"] == keepalive.LABEL
    assert payload["ProgramArguments"] == command
    assert payload["RunAtLoad"] is True

    calls = []
    runner = lambda argv, **kwargs: calls.append(argv)
    ok, path = keepalive.apply_start_at_login(
        True,
        is_mac=True,
        is_windows=False,
        command=command,
        home=str(tmp_path),
        runner=runner,
    )
    assert ok is True
    assert path.endswith(os.path.join("Library", "LaunchAgents", keepalive.LAUNCH_AGENT_NAME))
    with open(path, "rb") as handle:
        assert plistlib.load(handle)["ProgramArguments"] == command
    assert calls and calls[0][:3] == ["launchctl", "load", "-w"]

    ok, _ = keepalive.apply_start_at_login(
        False,
        is_mac=True,
        is_windows=False,
        command=command,
        home=str(tmp_path),
        runner=runner,
    )
    assert ok is True
    assert not os.path.exists(path)
    assert calls[-1][:3] == ["launchctl", "unload", path]


class _KeyContext:
    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        return False


class _FakeWinreg:
    HKEY_CURRENT_USER = "HKCU"
    KEY_SET_VALUE = 1
    REG_SZ = 1

    def __init__(self):
        self.values = {}
        self.deleted = []

    def CreateKeyEx(self, root, path, reserved, access):
        return _KeyContext()

    def OpenKey(self, root, path, reserved, access):
        return _KeyContext()

    def SetValueEx(self, key, name, reserved, kind, value):
        self.values[name] = value

    def DeleteValue(self, key, name):
        self.deleted.append(name)


def test_windows_run_key_uses_the_per_user_hive_without_admin_rights():
    fake = _FakeWinreg()
    command = [r"C:\Program Files\OrbitAutoPilot\OrbitAutoPilot.exe", "--supervise"]
    ok, value = keepalive.apply_start_at_login(
        True,
        is_mac=False,
        is_windows=True,
        command=command,
        winreg_module=fake,
    )
    assert ok is True
    stored = fake.values[keepalive.WINDOWS_RUN_VALUE]
    assert stored == value
    assert "--supervise" in stored
    assert "OrbitAutoPilot.exe" in stored

    ok, _ = keepalive.apply_start_at_login(
        False,
        is_mac=False,
        is_windows=True,
        command=command,
        winreg_module=fake,
    )
    assert ok is True
    assert fake.deleted == [keepalive.WINDOWS_RUN_VALUE]


def test_start_at_login_reports_unsupported_platforms():
    ok, detail = keepalive.apply_start_at_login(True, is_mac=False, is_windows=False)
    assert ok is False
    assert "macOS and Windows" in detail


# -- restart policy --------------------------------------------------------


def test_restart_policy_stops_when_the_batch_is_finished():
    decision = keepalive.restart_decision(exit_code=keepalive.EXIT_CRASH, batch_saved=False)
    assert decision["restart"] is False
    assert decision["reason"] == "batch_done"
    decision = keepalive.restart_decision(exit_code=keepalive.EXIT_BATCH_DONE, batch_saved=True)
    assert decision["restart"] is False
    assert decision["reason"] == "batch_done"


def test_restart_policy_stops_when_the_licence_is_invalid():
    decision = keepalive.restart_decision(
        exit_code=keepalive.EXIT_LICENCE_INVALID, batch_saved=True
    )
    assert decision["restart"] is False
    assert decision["reason"] == "licence_invalid"


def test_restart_policy_waits_with_backoff_after_a_transient_crash():
    first = keepalive.restart_decision(exit_code=keepalive.EXIT_CRASH, batch_saved=True, attempt=1)
    second = keepalive.restart_decision(exit_code=keepalive.EXIT_CRASH, batch_saved=True, attempt=2)
    assert first["restart"] is True
    assert first["reason"] == "transient_crash"
    assert first["delay"] == keepalive.RESTART_BASE_DELAY
    assert second["delay"] > first["delay"]
    assert keepalive.restart_delay(50) == keepalive.RESTART_MAX_DELAY

    clean = keepalive.restart_decision(exit_code=keepalive.EXIT_OK, batch_saved=True)
    assert clean["restart"] is False
    assert clean["reason"] == "clean_exit"

    too_many = keepalive.restart_decision(
        exit_code=keepalive.EXIT_CRASH, batch_saved=True, attempt=9, max_attempts=8
    )
    assert too_many["restart"] is False
    assert too_many["reason"] == "too_many_attempts"


def test_supervisor_logs_one_line_per_restart_and_waits(tmp_path):
    codes = iter([keepalive.EXIT_CRASH, keepalive.EXIT_CRASH, keepalive.EXIT_BATCH_DONE])
    logs = []
    sleeps = []
    ticks = [0.0]

    def clock():
        ticks[0] += 1.0
        return ticks[0]

    lock = keepalive.SingleInstanceLock(str(tmp_path / "supervisor.lock"))
    code = keepalive.run_supervisor(
        lambda: next(codes),
        lock=lock,
        log=logs.append,
        sleep=sleeps.append,
        batch_saved=lambda: True,
        max_attempts=5,
        clock=clock,
    )
    assert code == keepalive.EXIT_BATCH_DONE
    restarts = [line for line in logs if "automatic restart" in line.lower()]
    assert len(restarts) == 2
    assert sleeps == [keepalive.RESTART_BASE_DELAY, keepalive.RESTART_BASE_DELAY * 2]
    assert "batch is finished" in logs[-1].lower()


def test_supervisor_does_not_retry_when_the_batch_is_done(tmp_path):
    calls = []
    logs = []
    sleeps = []
    code = keepalive.run_supervisor(
        lambda: calls.append(1) or keepalive.EXIT_CRASH,
        lock=keepalive.SingleInstanceLock(str(tmp_path / "supervisor.lock")),
        log=logs.append,
        sleep=sleeps.append,
        batch_saved=lambda: False,
    )
    assert code == keepalive.EXIT_CRASH
    assert len(calls) == 1
    assert sleeps == []
    assert "batch is finished" in logs[0].lower()


def test_supervisor_does_not_retry_when_the_licence_is_invalid(tmp_path):
    codes = iter([keepalive.EXIT_CRASH, keepalive.EXIT_LICENCE_INVALID])
    logs = []
    sleeps = []
    ticks = [0.0]

    def clock():
        ticks[0] += 1.0
        return ticks[0]

    code = keepalive.run_supervisor(
        lambda: next(codes),
        lock=keepalive.SingleInstanceLock(str(tmp_path / "supervisor.lock")),
        log=logs.append,
        sleep=sleeps.append,
        batch_saved=lambda: True,
        max_attempts=5,
        clock=clock,
    )
    assert code == keepalive.EXIT_LICENCE_INVALID
    assert sleeps == [keepalive.RESTART_BASE_DELAY]
    assert "licence is not valid" in logs[-1].lower()


def test_supervisor_stops_after_too_many_crashes(tmp_path):
    calls = []
    logs = []
    sleeps = []
    ticks = [0.0]

    def clock():
        ticks[0] += 1.0
        return ticks[0]

    code = keepalive.run_supervisor(
        lambda: calls.append(1) or keepalive.EXIT_CRASH,
        lock=keepalive.SingleInstanceLock(str(tmp_path / "supervisor.lock")),
        log=logs.append,
        sleep=sleeps.append,
        batch_saved=lambda: True,
        max_attempts=2,
        clock=clock,
    )
    assert code == keepalive.EXIT_CRASH
    assert len(calls) == 3
    assert len(sleeps) == 2
    assert "keeps crashing" in logs[-1].lower()


# -- saved session check and auto-resume -----------------------------------


class _Response:
    def __init__(self, data):
        self.data = data


class _Rpc:
    def __init__(self, data=None, error=None):
        self.data = data
        self.error = error

    def execute(self):
        if self.error:
            raise self.error
        return _Response(self.data)


class _Client:
    def __init__(self, data=None, error=None):
        self.data = data
        self.error = error

    def rpc(self, name, params):
        assert name == "update_licence_heartbeat"
        return _Rpc(self.data, self.error)


def test_saved_licence_check_distinguishes_invalid_and_network():
    assert auth.check_saved_licence(_Client({"ok": True}), "u", "k", "h") == "valid"
    assert auth.check_saved_licence(_Client({"ok": False, "error": "not_authorised"}), "u", "k", "h") == "invalid"
    assert auth.check_saved_licence(_Client({"ok": False, "error": "invalid"}), "u", "k", "h") == "invalid"
    assert auth.check_saved_licence(_Client({"ok": False, "error": "server_error"}), "u", "k", "h") == "unavailable"
    assert auth.check_saved_licence(_Client(error=OSError("offline")), "u", "k", "h") == "unavailable"


def test_dashboard_auto_resumes_the_saved_batch_when_ready(tmp_path, monkeypatch):
    batch_path = tmp_path / "batch.json"
    monkeypatch.setattr(config, "BATCH_STATE_PATH", str(batch_path))
    assert state.save_batch(str(batch_path), 5, 1, question=4)
    started = []

    class FakeBot:
        running = False
        browser_ready = True

        def consume_resume_intent(self):
            return False

    dashboard = types.SimpleNamespace(
        _closed=False,
        _start_when_ready=False,
        _auto_resume_pending=True,
        bot=FakeBot(),
        logs=[],
    )
    dashboard.append_log = dashboard.logs.append
    dashboard._tr = lambda key, **kwargs: i18n.t(key, **kwargs)
    for name in (
        "_reset_restart_button",
        "_sync_action_buttons",
        "_clear_engine_failure",
        "set_badge",
        "_paint_status",
        "_refresh_next_step",
    ):
        setattr(dashboard, name, lambda *args, **kwargs: None)
    dashboard.start_bot = lambda: started.append(True)

    app.GlobalExamDashboard._on_engine_ready(dashboard)
    assert started == [True]
    assert dashboard._auto_resume_pending is False
    assert "slide #4" in dashboard.logs[-1]


def test_dashboard_logs_and_closes_with_batch_done_code_in_24_7_mode(monkeypatch):
    monkeypatch.setattr(app.history, "record_batch", lambda *args, **kwargs: None)
    monkeypatch.setattr(app, "clear_engine_error", lambda: True)
    closed = []

    dashboard = types.SimpleNamespace(
        _closed=False,
        settings=state.normalise_settings({"auto_start": True}),
        logs=[],
        exit_code=keepalive.EXIT_OK,
        bot=types.SimpleNamespace(time_per_activity_mins=15, target_accuracy=85),
        _paused_error=None,
        _saved_engine_error=None,
    )
    dashboard.append_log = dashboard.logs.append
    dashboard._tr = lambda key, **kwargs: i18n.t(key, **kwargs)
    dashboard._refresh_history_window = lambda: None
    dashboard._refresh_next_step = lambda: None
    dashboard._sync_action_buttons = lambda: None
    dashboard._send_notification = lambda *args: None
    dashboard.after = lambda delay, callback: callback()
    dashboard.on_close = lambda: closed.append(True)

    app.GlobalExamDashboard.on_engine_event(
        dashboard, "batch_complete", {"target": 5, "completed": 5}
    )
    from client.tests.test_app import _flush_ui_queue

    _flush_ui_queue()
    assert dashboard.exit_code == keepalive.EXIT_BATCH_DONE
    assert closed == [True]
    assert "batch is finished" in dashboard.logs[-1].lower()


def test_main_resumes_without_login_when_session_and_batch_are_valid(monkeypatch, tmp_path):
    batch_path = tmp_path / "batch.json"
    monkeypatch.setattr(config, "BATCH_STATE_PATH", str(batch_path))
    state.save_batch(str(batch_path), 5, 2, question=3)
    settings = dict(state.SETTINGS_DEFAULTS, auto_start=True)
    monkeypatch.setattr(app.orbit_state, "load_settings", lambda _path: settings)
    monkeypatch.setattr(app, "load_secrets", lambda: ({"SUPABASE_URL": "https://x", "SUPABASE_KEY": "k"}, ""))
    monkeypatch.setattr(app.ui, "register_bundled_fonts", lambda: None)
    monkeypatch.setattr(app, "resume_saved_session", lambda _secrets: ("valid", {
        "email": "",
        "supabase": object(),
        "username": "student",
        "db_connected": True,
        "license_key": "key",
        "license_data": {"is_owner": True},
    }))

    class DummyLock:
        def acquire(self):
            return True

        def release(self):
            return None

    monkeypatch.setattr(app.keepalive, "SingleInstanceLock", lambda: DummyLock())
    events = []

    class FakeLoading:
        def __init__(self, **kwargs):
            pass

        def run(self):
            return True

    class ForbiddenLogin:
        def __init__(self, *args, **kwargs):
            pytest.fail("auto-resume must not show the login window")

    class FakeDashboard:
        exit_code = keepalive.EXIT_BATCH_DONE

        def __init__(self, email, supabase, username, db_connected, license_key="", license_data=None):
            events.append((username, license_key, license_data))

        def mainloop(self):
            events.append("mainloop")

    monkeypatch.setattr(app, "LoadingWindow", FakeLoading)
    monkeypatch.setattr(app, "LoginWindow", ForbiddenLogin)
    monkeypatch.setattr(app, "GlobalExamDashboard", FakeDashboard)

    assert app.main([]) == keepalive.EXIT_BATCH_DONE
    assert events == [("student", "key", {"is_owner": True}), "mainloop"]


def test_main_stops_with_licence_exit_code_when_saved_licence_is_invalid(monkeypatch, tmp_path, capsys):
    batch_path = tmp_path / "batch.json"
    monkeypatch.setattr(config, "BATCH_STATE_PATH", str(batch_path))
    state.save_batch(str(batch_path), 5, 2, question=3)
    settings = dict(state.SETTINGS_DEFAULTS, auto_start=True)
    monkeypatch.setattr(app.orbit_state, "load_settings", lambda _path: settings)
    monkeypatch.setattr(app, "load_secrets", lambda: ({"SUPABASE_URL": "https://x", "SUPABASE_KEY": "k"}, ""))
    monkeypatch.setattr(app.ui, "register_bundled_fonts", lambda: None)
    monkeypatch.setattr(app, "resume_saved_session", lambda _secrets: ("invalid", None))

    class DummyLock:
        def acquire(self):
            return True

        def release(self):
            return None

    monkeypatch.setattr(app.keepalive, "SingleInstanceLock", lambda: DummyLock())

    class FakeLoading:
        def __init__(self, **kwargs):
            pass

        def run(self):
            return True

    monkeypatch.setattr(app, "LoadingWindow", FakeLoading)
    monkeypatch.setattr(app, "LoginWindow", lambda *a, **k: pytest.fail("must not open login"))
    monkeypatch.setattr(app, "GlobalExamDashboard", lambda *a, **k: pytest.fail("must not open dashboard"))

    assert app.main([]) == keepalive.EXIT_LICENCE_INVALID
    output = capsys.readouterr().out.lower()
    assert "licence is not valid" in output
