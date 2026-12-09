import json
import sys

import pytest
import tkinter

from client import app


class FakeRoot:
    def __init__(self):
        self.bindings = {}

    def bind_all(self, sequence, handler):
        self.bindings[sequence] = handler


class FakeWidget(FakeRoot):
    def __init__(self):
        super().__init__()
        self.pending = []
        self.events = []

    def after(self, delay, callback):
        self.pending.append(callback)

    def event_generate(self, virtual):
        self.events.append(virtual)

    def focus_get(self):
        return self


def test_bind_shortcuts_registers_every_mac_binding():
    root = FakeRoot()
    bindings = app.bind_shortcuts(root, lambda: None, is_mac=True)
    assert set(root.bindings) == set(bindings)
    assert "<Command-q>" in root.bindings
    assert "<Command-c>" in root.bindings


def test_bind_shortcuts_runs_the_quit_callback():
    root = FakeRoot()
    quit_calls = []
    app.bind_shortcuts(root, lambda: quit_calls.append(True), is_mac=True)
    root.bindings["<Command-q>"]("event")
    assert quit_calls == [True]


def test_bind_shortcuts_routes_virtual_events_to_the_focused_widget():
    root = FakeWidget()
    app.bind_shortcuts(root, lambda: None, is_mac=True)
    root.bindings["<Command-v>"]("event")
    assert root.events == ["<<Paste>>"]


def test_bind_shortcuts_uses_control_keys_off_mac():
    root = FakeRoot()
    app.bind_shortcuts(root, lambda: None, is_mac=False)
    assert "<Control-c>" in root.bindings
    assert "<Command-c>" not in root.bindings


def test_dispatch_virtual_event_without_focus():
    class Root(FakeRoot):
        def focus_get(self):
            return None

    assert app.dispatch_virtual_event(Root(), "<<Copy>>") is False


def test_dispatch_virtual_event_tolerates_a_dead_widget():
    class Broken:
        def event_generate(self, virtual):
            raise tkinter.TclError("widget destroyed")

    class Root(FakeRoot):
        def focus_get(self):
            return Broken()

    assert app.dispatch_virtual_event(Root(), "<<Copy>>") is False


def test_schedule_ui_defers_the_callback_until_the_ui_thread_runs():
    widget = FakeWidget()
    calls = []
    app.schedule_ui(widget, calls.append, "done")
    assert calls == []
    assert len(widget.pending) == 1
    widget.pending[0]()
    assert calls == ["done"]


def test_schedule_ui_skips_a_closed_window():
    widget = FakeWidget()
    widget._closed = True
    app.schedule_ui(widget, lambda: pytest.fail("should not run"))
    assert widget.pending == []


def test_schedule_ui_skips_when_closed_before_the_callback_runs():
    widget = FakeWidget()
    calls = []
    app.schedule_ui(widget, calls.append, 1)
    widget._closed = True
    widget.pending[0]()
    assert calls == []


def test_schedule_ui_swallows_a_destroyed_root():
    class Broken:
        _closed = False

        def after(self, *args):
            raise tkinter.TclError("main thread is not in main loop")

    app.schedule_ui(Broken(), lambda: pytest.fail("should not run"))


def test_schedule_ui_swallows_a_runtime_error():
    class Broken:
        _closed = False

        def after(self, *args):
            raise RuntimeError("no main loop")

    app.schedule_ui(Broken(), lambda: pytest.fail("should not run"))


def test_main_version_returns_zero(capsys):
    assert app.main(["--version"]) == 0
    assert app.APP_NAME in capsys.readouterr().out


def test_self_test_passes_when_everything_is_present(monkeypatch, capsys):
    monkeypatch.setattr(app, "load_secrets", lambda: ({"SUPABASE_URL": "x"}, None))
    monkeypatch.setattr(app, "playwright_driver_command", lambda: [sys.executable])
    monkeypatch.setattr(app.config, "pick_writable_dir", lambda dirs: app.config.DATA_DIR)
    monkeypatch.setattr(app.platform, "system", lambda: "Linux")
    assert app.self_test() == 0
    assert "OK" in capsys.readouterr().out


def test_self_test_fails_without_a_playwright_driver(monkeypatch, capsys):
    monkeypatch.setattr(app, "load_secrets", lambda: ({"SUPABASE_URL": "x"}, None))
    monkeypatch.setattr(app, "playwright_driver_command", lambda: None)
    monkeypatch.setattr(app.config, "pick_writable_dir", lambda dirs: app.config.DATA_DIR)
    monkeypatch.setattr(app.platform, "system", lambda: "Linux")
    assert app.self_test() == 1
    assert "FAIL" in capsys.readouterr().out


def test_self_test_fails_without_secrets(monkeypatch, capsys):
    monkeypatch.setattr(app, "load_secrets", lambda: (None, "ge_secrets.json introuvable"))
    monkeypatch.setattr(app, "playwright_driver_command", lambda: [sys.executable])
    monkeypatch.setattr(app.config, "pick_writable_dir", lambda dirs: app.config.DATA_DIR)
    monkeypatch.setattr(app.platform, "system", lambda: "Linux")
    assert app.self_test() == 1
    assert "introuvable" in capsys.readouterr().out


def test_main_update_reports_the_new_version(monkeypatch, capsys):
    monkeypatch.setattr(app, "run_update", lambda url, **kwargs: {"version": "3.9.0"})
    assert app.main(["--update"]) == 0
    assert "3.9.0" in capsys.readouterr().out


def test_main_update_reports_a_failure(monkeypatch, capsys):
    def boom(url, **kwargs):
        raise app.UpdateError("offline")

    monkeypatch.setattr(app, "run_update", boom)
    assert app.main(["--update"]) == 1
    assert "offline" in capsys.readouterr().out


def test_main_without_secrets_shows_a_fatal_error(monkeypatch):
    shown = []
    monkeypatch.setattr(app, "load_secrets", lambda: (None, "missing secrets"))
    monkeypatch.setattr(app, "show_fatal_error", shown.append)
    assert app.main([]) == 1
    assert shown == ["missing secrets"]


def test_smoke_report_is_written_and_never_raises(tmp_path):
    report = tmp_path / "smoke.txt"
    code = app.smoke_test(str(report))
    text = report.read_text(encoding="utf-8")
    assert "version=OK" in text
    assert "native_menu=OK" in text
    assert "ui_polish=OK" in text
    assert "support_bundle=OK" in text
    assert "setup_health=" in text
    assert "SMOKE RESULT:" in text
    assert code in (0, 1)


def test_main_routes_smoke_test_and_report_path(monkeypatch):
    seen = []
    monkeypatch.setattr(app, "smoke_test", lambda report: seen.append(report) or 7)
    assert app.main(["--smoke-test", "--smoke-report", "/tmp/report.txt"]) == 7
    assert seen == ["/tmp/report.txt"]


def test_entry_point_module_is_importable():
    import importlib

    module = importlib.import_module("main")
    assert module.main is app.main


def test_restart_engine_keeps_the_resume_intent_of_a_running_batch():
    class FakeButton:
        def configure(self, **kwargs):
            self.configured = kwargs

    class FakeBot:
        def __init__(self):
            self.running = True
            self.engine_alive = True
            self.resume_after_reconnect = False
            self.restart_requested = False

        def request_restart(self):
            self.resume_after_reconnect = self.running
            self.running = False
            self.restart_requested = True

    class FakeDashboard:
        _closed = False
        _engine_thread = None

        def __init__(self):
            self.bot = FakeBot()
            self.restart_btn = FakeButton()
            self.logs = []
            self.statuses = []
            self.after_calls = []
            self.badges = []

        def append_log(self, message):
            self.logs.append(message)

        def update_status(self, message):
            self.statuses.append(message)

        def set_badge(self, *args):
            self.badges.append(args)

        def after(self, delay, callback):
            self.after_calls.append((delay, callback))

        def _tr(self, key, **kwargs):
            return app.i18n.t(key, **kwargs)

        def _restart_if_idle(self):
            raise AssertionError("the live engine must handle the restart")

        def _sync_action_buttons(self):
            pass

    dashboard = FakeDashboard()
    app.GlobalExamDashboard.restart_engine(dashboard)

    assert dashboard.bot.restart_requested is True
    assert dashboard.bot.resume_after_reconnect is True
    assert dashboard.restart_btn.configured == {"state": "disabled"}
    assert dashboard.after_calls[0][0] == 250


def test_engine_ready_starts_a_batch_flagged_for_auto_resume():
    class FakeBot:
        running = False
        browser_ready = True

        def __init__(self):
            self.consumed = False

        def consume_resume_intent(self):
            self.consumed = True
            return True

    class FakeDashboard:
        _closed = False
        _start_when_ready = False

        def __init__(self):
            self.bot = FakeBot()
            self.started = False
            self.badges = []

        def _reset_restart_button(self):
            pass

        def _sync_action_buttons(self):
            pass

        def set_badge(self, *args):
            self.badges.append(args)

        def append_log(self, message):
            pass

        def update_status(self, message):
            pass

        def _tr(self, key, **kwargs):
            return app.i18n.t(key, **kwargs)

        def start_bot(self):
            self.started = True

    dashboard = FakeDashboard()
    app.GlobalExamDashboard._on_engine_ready(dashboard)

    assert dashboard.bot.consumed is True
    assert dashboard.started is True


def test_bind_shortcuts_routes_window_and_minimize_actions():
    root = FakeRoot()
    events = []
    app.bind_shortcuts(
        root,
        lambda: events.append("quit"),
        is_mac=True,
        on_close=lambda: events.append("close"),
        on_minimize=lambda: events.append("minimize"),
    )
    root.bindings["<Command-w>"]("event")
    root.bindings["<Command-m>"]("event")
    root.bindings["<Command-q>"]("event")
    assert events == ["close", "minimize", "quit"]


def test_main_diagnostics_prints_json(monkeypatch, capsys):
    monkeypatch.setattr(
        app.support, "gather_diagnostics", lambda: {"app": {"version": "3.4.8"}}
    )
    assert app.main(["--diagnostics"]) == 0
    assert json.loads(capsys.readouterr().out)["app"]["version"] == "3.4.8"


def test_main_exports_a_support_bundle(monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(
        app.support,
        "write_support_bundle",
        lambda directory=None: str(tmp_path / "OrbitAutoPilot-support.zip"),
    )
    assert app.main(["--export-support-bundle", str(tmp_path)]) == 0
    assert "OrbitAutoPilot-support.zip" in capsys.readouterr().out


def test_main_reports_a_support_bundle_failure(monkeypatch, capsys):
    def boom(directory=None):
        raise OSError("no space left")

    monkeypatch.setattr(app.support, "write_support_bundle", boom)
    assert app.main(["--export-support-bundle"]) == 1
    assert "no space left" in capsys.readouterr().out


def test_main_check_update_reports_a_newer_release(monkeypatch, capsys):
    monkeypatch.setattr(app, "check_for_update", lambda **kwargs: {"version": "3.5.0"})
    assert app.main(["--check-update"]) == 0
    assert "3.5.0" in capsys.readouterr().out


def test_main_check_update_reports_up_to_date(monkeypatch, capsys):
    monkeypatch.setattr(app, "check_for_update", lambda **kwargs: None)
    assert app.main(["--check-update"]) == 0
    output = capsys.readouterr().out.lower()
    assert "up to date" in output or "à jour" in output


def test_main_check_update_reports_a_failure(monkeypatch, capsys):
    def boom(**kwargs):
        raise app.UpdateError("offline")

    monkeypatch.setattr(app, "check_for_update", boom)
    assert app.main(["--check-update"]) == 1
    assert "offline" in capsys.readouterr().out


def test_bind_shortcuts_routes_start_and_pause_actions():
    root = FakeRoot()
    actions = []
    app.bind_shortcuts(
        root,
        lambda: None,
        is_mac=True,
        on_start=lambda: actions.append("start"),
        on_pause=lambda: actions.append("pause"),
    )
    root.bindings["<Command-r>"]("event")
    root.bindings["<Command-Shift-p>"]("event")
    assert actions == ["start", "pause"]


def test_main_health_check_prints_the_report(monkeypatch, capsys):
    monkeypatch.setattr(
        app.health,
        "check_report",
        lambda: {"status": "ok", "checks": [{"id": "data_dir", "status": "ok"}]},
    )
    assert app.main(["--health-check"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["status"] == "ok"
    assert report["checks"][0]["id"] == "data_dir"


def test_main_health_check_returns_one_on_failure(monkeypatch, capsys):
    monkeypatch.setattr(
        app.health,
        "check_report",
        lambda: {"status": "fail", "checks": [{"id": "browser", "status": "fail"}]},
    )
    assert app.main(["--health-check"]) == 1
    assert json.loads(capsys.readouterr().out)["status"] == "fail"
