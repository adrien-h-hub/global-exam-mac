import json
import sys
import types
from types import SimpleNamespace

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


def _reset_ui_queue():
    while True:
        try:
            app._UI_QUEUE.get_nowait()
        except Exception:
            break
    app._UI_PUMP_ROOT = None
    app._UI_PUMP_ACTIVE = False


def _flush_ui_queue():
    while True:
        try:
            widget, callback, args = app._UI_QUEUE.get_nowait()
        except Exception:
            break
        if not getattr(widget, "_closed", False):
            callback(*args)


def test_schedule_ui_defers_the_callback_until_the_ui_thread_runs():
    _reset_ui_queue()
    widget = FakeWidget()
    calls = []
    app.schedule_ui(widget, calls.append, "done")
    assert calls == []
    assert widget.pending == []
    assert app._UI_QUEUE.qsize() == 1
    app._UI_PUMP_ROOT = widget
    app._UI_PUMP_ACTIVE = True
    app._drain_ui_queue()
    assert calls == ["done"]
    assert widget.pending[0] is app._drain_ui_queue
    _reset_ui_queue()


def test_schedule_ui_skips_a_closed_window():
    _reset_ui_queue()
    widget = FakeWidget()
    widget._closed = True
    app.schedule_ui(widget, lambda: pytest.fail("should not run"))
    assert app._UI_QUEUE.empty()


def test_schedule_ui_skips_when_closed_before_the_callback_runs():
    _reset_ui_queue()
    widget = FakeWidget()
    calls = []
    app.schedule_ui(widget, calls.append, 1)
    widget._closed = True
    app._UI_PUMP_ROOT = widget
    app._UI_PUMP_ACTIVE = True
    app._drain_ui_queue()
    assert calls == []
    _reset_ui_queue()


def test_schedule_ui_swallows_a_destroyed_root():
    _reset_ui_queue()

    class Broken:
        _closed = False

        def after(self, *args):
            raise tkinter.TclError("main thread is not in main loop")

    app.start_ui_pump(Broken())
    assert app._UI_PUMP_ACTIVE is False


def test_schedule_ui_swallows_a_runtime_error():
    _reset_ui_queue()

    class Broken:
        _closed = False

        def after(self, *args):
            raise RuntimeError("no main loop")

    app.start_ui_pump(Broken())
    assert app._UI_PUMP_ACTIVE is False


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


def test_main_runs_loading_splash_then_login_and_dashboard(monkeypatch):
    events = []
    monkeypatch.setattr(
        app.orbit_state,
        "load_settings",
        lambda _path: dict(app.orbit_state.SETTINGS_DEFAULTS),
    )
    monkeypatch.setattr(
        app,
        "load_secrets",
        lambda: (
            {"SUPABASE_URL": "https://example.test", "SUPABASE_KEY": "test-key"},
            "",
        ),
    )
    monkeypatch.setattr(
        app.ui, "register_bundled_fonts", lambda: events.append(("fonts",))
    )

    class FakeLoading:
        def __init__(self, **kwargs):
            events.append(("loading", kwargs))
            self.kwargs = kwargs

        def run(self):
            events.append(("loading.run",))
            return True

    class FakeLogin:
        authenticated = True
        authorized_email = "student@example.com"
        logged_username = "student"
        licensed_key = "key"
        db_connected = True
        supabase = object()
        license_data = {"is_owner": True, "plan": "owner"}

        def __init__(self, url, key, appearance=None):
            events.append(("login", url, appearance))

        def mainloop(self):
            events.append(("login.mainloop",))

    class FakeDashboard:
        def __init__(self, email, supabase, username, db_connected, license_key="", license_data=None):
            events.append(("dashboard", email, username, license_data))
            self._refresh_called = False

        def _refresh_licence_plan(self):
            events.append(("dashboard.refresh_plan",))

        def mainloop(self):
            events.append(("dashboard.mainloop",))

    monkeypatch.setattr(app, "LoadingWindow", FakeLoading)
    monkeypatch.setattr(app, "LoginWindow", FakeLogin)
    monkeypatch.setattr(app, "GlobalExamDashboard", FakeDashboard)

    assert app.main([]) == 0
    assert events[0] == ("fonts",)
    assert events[1][0] == "loading"
    assert callable(events[1][1]["browser_probe"])
    assert events[2] == ("loading.run",)
    assert events[3][:2] == ("login", "https://example.test")
    assert events[4] == ("login.mainloop",)
    assert events[5] == (
        "dashboard",
        "student@example.com",
        "student",
        {"is_owner": True, "plan": "owner"},
    )
    assert events[6] == ("dashboard.refresh_plan",)
    assert events[7] == ("dashboard.mainloop",)


def test_main_loading_splash_cancel_skips_login(monkeypatch):
    events = []
    monkeypatch.setattr(
        app.orbit_state,
        "load_settings",
        lambda _path: dict(app.orbit_state.SETTINGS_DEFAULTS),
    )
    monkeypatch.setattr(
        app,
        "load_secrets",
        lambda: (
            {"SUPABASE_URL": "https://example.test", "SUPABASE_KEY": "test-key"},
            "",
        ),
    )
    monkeypatch.setattr(app.ui, "register_bundled_fonts", lambda: None)

    class CancelledLoading:
        def __init__(self, **kwargs):
            pass

        def run(self):
            events.append("loading.run")
            return False

    monkeypatch.setattr(app, "LoadingWindow", CancelledLoading)
    monkeypatch.setattr(
        app, "LoginWindow", lambda *args, **kwargs: events.append("login")
    )
    assert app.main([]) == 0
    assert events == ["loading.run"]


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

        def _clear_engine_failure(self):
            pass

        def _refresh_next_step(self):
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

        def _clear_engine_failure(self):
            self._saved_engine_error = None

        def _paint_status(self):
            pass

        def _refresh_next_step(self):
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
    assert "latest version" in output or "dernière version" in output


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


class FakeCardWidget:
    def __init__(self):
        self.options = {}
        self.manager = ""
        self.pack_options = {}

    def configure(self, **kwargs):
        self.options.update(kwargs)

    def pack(self, **kwargs):
        self.manager = "pack"
        self.pack_options.update(kwargs)

    def pack_forget(self):
        self.manager = ""

    def winfo_manager(self):
        return self.manager


class FakeNextDashboard:
    _closed = False
    appearance = "dark"

    def __init__(self, **settings):
        values = dict(app.orbit_state.SETTINGS_DEFAULTS)
        values.update(settings)
        self.settings = app.orbit_state.normalise_settings(values)
        self.bot = SimpleNamespace(
            running=False,
            engine_error=None,
            selector_report={},
            target_activities=self.settings["activities"],
            time_per_activity_mins=self.settings["minutes"],
            current_question=0,
        )
        self._paused_error = None
        self._saved_engine_error = None
        self._start_when_ready = False
        self._next_step_setup_report = None
        self.next_frame = FakeCardWidget()
        self.next_slot = FakeCardWidget()
        self.plan_head_idle = FakeCardWidget()
        self.plan_frame = FakeCardWidget()
        self.next_actions = FakeCardWidget()
        self.next_primary_row = FakeCardWidget()
        self.hero_copy = FakeCardWidget()
        self.hero_copy.manager = "pack"
        self.btn_frame = FakeCardWidget()
        self.bottom_frame = FakeCardWidget()
        self.next_title = FakeCardWidget()
        self.next_body = FakeCardWidget()
        self.next_primary_btn = FakeCardWidget()
        self.next_repair_btn = FakeCardWidget()
        self.next_secondary_row = FakeCardWidget()
        self.next_setup_btn = FakeCardWidget()
        self.next_support_btn = FakeCardWidget()
        self.started = 0
        self.repaired = []

    def _tr(self, key, **kwargs):
        return app.i18n.t(key, **kwargs)

    def _preset_display(self, name):
        known = ("custom",) + app.orbit_state.PRESET_ORDER
        return self._tr("preset." + (name if name in known else "custom"))

    def _stable_button_width(self, keys, minimum=64, padding=28):
        return app.GlobalExamDashboard._stable_button_width(
            self, keys, minimum=minimum, padding=padding
        )

    def start_bot(self):
        self.started += 1

    def _run_setup_repair(self, name):
        self.repaired.append(name)

    def _refresh_next_step(self):
        app.GlobalExamDashboard._refresh_next_step(self)

    def _fit_hero_wraps(self, event=None):
        return None

    def _update_orbit_dial(self, done=None, total=None):
        return None

    def after(self, delay, callback):
        callback()

    def _sync_action_buttons(self):
        pass


def test_next_step_card_shows_saved_batch_resume(tmp_path, monkeypatch):
    batch_path = tmp_path / "batch.json"
    monkeypatch.setattr(app.config, "BATCH_STATE_PATH", str(batch_path))
    assert app.orbit_state.save_batch(
        str(batch_path),
        5,
        2,
        url="https://app.global-exam.com/activity/1/content/2",
        question=4,
    )
    dashboard = FakeNextDashboard(activities=5, minutes=10, accuracy=85, auto_chain=True)
    app.GlobalExamDashboard._refresh_next_step(dashboard)

    assert dashboard.next_frame.manager == "pack"
    assert dashboard.plan_head_idle.manager == ""
    assert dashboard.next_actions.manager == "pack"
    assert dashboard.btn_frame.manager == ""
    assert dashboard.next_title.options["text"] == "Resume saved batch"
    body = dashboard.next_body.options["text"]
    assert "3 of 5 activities left" in body
    assert "slide #4" in body
    assert "34m 45s" in body
    assert dashboard.next_primary_btn.options["text"] == "Resume batch"
    assert dashboard.next_primary_btn.manager == "pack"
    assert dashboard.next_setup_btn.manager == ""
    assert dashboard.next_support_btn.manager == ""

    app.GlobalExamDashboard._next_step_primary(dashboard)
    assert dashboard.started == 1


def test_next_step_hides_duplicate_action_bar_until_running(tmp_path, monkeypatch):
    monkeypatch.setattr(app.config, "BATCH_STATE_PATH", str(tmp_path / "batch.json"))
    dashboard = FakeNextDashboard(activities=5, minutes=10)
    dashboard.btn_frame = FakeCardWidget()
    dashboard.btn_frame.manager = "pack"
    dashboard.bottom_frame = FakeCardWidget()
    dashboard.bottom_frame.manager = "pack"
    app.GlobalExamDashboard._refresh_next_step(dashboard)
    assert dashboard.next_frame.manager == "pack"
    assert dashboard.plan_head_idle.manager == ""
    assert dashboard.btn_frame.manager == ""

    dashboard.bot.running = True
    app.GlobalExamDashboard._refresh_next_step(dashboard)
    assert dashboard.next_frame.manager == ""
    assert dashboard.plan_head_idle.manager == "pack"
    assert dashboard.next_actions.manager == ""
    assert dashboard.btn_frame.manager == "pack"


def test_next_step_card_error_offers_retry_repair_setup_and_support(tmp_path, monkeypatch):
    batch_path = tmp_path / "batch.json"
    monkeypatch.setattr(app.config, "BATCH_STATE_PATH", str(batch_path))
    app.orbit_state.save_batch(str(batch_path), 5, 1, question=3)
    dashboard = FakeNextDashboard(activities=5, minutes=10)
    dashboard._saved_engine_error = {
        "message": "No compatible browser could be launched.",
        "selector_report": {},
    }
    dashboard._next_step_setup_report = {
        "status": "fail",
        "repairable": 1,
        "checks": [{"id": "browser", "status": "fail", "repair": "install_chromium"}],
    }
    app.GlobalExamDashboard._refresh_next_step(dashboard)

    assert dashboard.next_frame.manager == "pack"
    assert dashboard.next_title.options["text"] == "Batch stopped"
    assert "browser did not start" in dashboard.next_body.options["text"]
    assert dashboard.next_title.options["text_color"] == app.ui.dashboard_style("dark")["danger"]
    assert dashboard.next_primary_btn.options["text"] == "Retry from saved slide"
    assert dashboard.next_repair_btn.options["text"] == "Install Chromium"
    assert dashboard.next_repair_btn.manager == "pack"
    assert dashboard.next_secondary_row.manager == "pack"
    assert dashboard.next_secondary_row.pack_options["fill"] == "x"
    assert dashboard.next_setup_btn.options["text"] == "Run setup check"
    assert dashboard.next_setup_btn.manager == "pack"
    assert dashboard.next_setup_btn.pack_options["side"] == "left"
    assert dashboard.next_support_btn.options["text"] == "Support bundle"
    assert dashboard.next_support_btn.manager == "pack"
    assert dashboard.next_support_btn.pack_options["side"] == "left"
    assert dashboard.next_support_btn.pack_options["padx"] == 0

    app.GlobalExamDashboard._next_step_primary(dashboard)
    assert dashboard.started == 1
    app.GlobalExamDashboard._next_step_repair(dashboard)
    assert dashboard.repaired == ["install_chromium"]


def test_next_step_card_idle_french_and_hidden_states(tmp_path, monkeypatch):
    batch_path = tmp_path / "batch.json"
    monkeypatch.setattr(app.config, "BATCH_STATE_PATH", str(batch_path))
    previous = app.i18n.get_language()
    try:
        app.i18n.set_language("fr")
        dashboard = FakeNextDashboard(activities=5, minutes=10, accuracy=85, auto_chain=True)
        app.GlobalExamDashboard._refresh_next_step(dashboard)
        assert dashboard.next_title.options["text"] == "Prochain lot"
        assert dashboard.next_body.options["text"] == "Rapide 5 · 5 activités · environ 57m 55s"
        assert dashboard.next_primary_btn.options["text"] == "Démarrer le lot"
        assert dashboard.next_setup_btn.manager == ""
        app.GlobalExamDashboard._next_step_primary(dashboard)
        assert dashboard.started == 1

        dashboard.bot.running = True
        app.GlobalExamDashboard._refresh_next_step(dashboard)
        assert dashboard.next_frame.manager == ""
        assert dashboard.plan_head_idle.manager == "pack"
        dashboard.bot.running = False
        app.GlobalExamDashboard._refresh_next_step(dashboard)
        assert dashboard.next_frame.manager == "pack"
        assert dashboard.plan_head_idle.manager == ""
    finally:
        app.i18n.set_language(previous)


def test_engine_paused_validation_updates_next_step_card(tmp_path, monkeypatch):
    batch_path = tmp_path / "batch.json"
    monkeypatch.setattr(app.config, "BATCH_STATE_PATH", str(batch_path))
    app.orbit_state.save_batch(str(batch_path), 5, 1, question=5)
    dashboard = FakeNextDashboard(activities=5, minutes=10)
    dashboard.countdown_active = True
    dashboard.bot.running = True
    dashboard.bot.current_question = 5

    app.GlobalExamDashboard.on_engine_event(
        dashboard, "engine_paused", {"reason": "validation"}
    )
    _flush_ui_queue()

    assert dashboard.bot.running is False
    assert dashboard.countdown_active is False
    assert dashboard._paused_error == {"reason": "validation", "slide": 5}
    assert dashboard.next_title.options["text"] == "Batch stopped"
    assert (
        dashboard.next_body.options["text"]
        == "Validation stopped at slide #5. Retry from the saved slide."
    )
    assert dashboard.next_primary_btn.options["text"] == "Retry from saved slide"


def test_setup_report_callback_adds_the_card_repair_action(tmp_path, monkeypatch):
    batch_path = tmp_path / "batch.json"
    monkeypatch.setattr(app.config, "BATCH_STATE_PATH", str(batch_path))
    app.orbit_state.save_batch(str(batch_path), 5, 1, question=2)
    dashboard = FakeNextDashboard(activities=5, minutes=10)
    dashboard._setup_window = None
    dashboard._saved_engine_error = {"message": "No compatible browser could be launched."}

    app.GlobalExamDashboard._show_setup_report(
        dashboard,
        {
            "status": "fail",
            "repairable": 1,
            "checks": [{"id": "browser", "status": "fail", "repair": "install_chromium"}],
        },
    )

    assert dashboard._next_step_setup_report["repairable"] == 1
    assert dashboard.next_repair_btn.options["text"] == "Install Chromium"
    assert dashboard.next_repair_btn.manager == "pack"


def test_next_step_repair_ignores_unknown_repair_names():
    dashboard = FakeNextDashboard()
    dashboard._next_step_result = {"repair": "not_a_real_repair"}
    app.GlobalExamDashboard._next_step_repair(dashboard)
    assert dashboard.repaired == []


def test_start_bot_clears_engine_failure_before_resuming(monkeypatch):
    cleared = []
    monkeypatch.setattr(app, "clear_engine_error", lambda: cleared.append(True) or True)

    class FakeBot:
        running = False
        browser_ready = True
        engine_error = "boom"
        target_activities = 5
        time_per_activity_mins = 10
        target_accuracy = 85
        completed_activities = 0

    class FakeDashboard:
        _closed = False
        _start_when_ready = False
        countdown_active = False
        _batch_paused_recorded = False
        _paused_error = {"reason": "validation", "slide": 2}
        _saved_engine_error = {"message": "boom"}
        _clear_engine_failure = app.GlobalExamDashboard._clear_engine_failure
        _start_batch_now = app.GlobalExamDashboard._start_batch_now

        def _begin_preflight(self):
            self._start_batch_now()

        def __init__(self):
            self.bot = FakeBot()
            self.badges = []
            self.logs = []
            self.statuses = []
            self.refreshed = 0
            self.ticks = 0

        def append_log(self, message):
            self.logs.append(message)

        def update_status(self, message):
            self.statuses.append(message)

        def set_badge(self, *args):
            self.badges.append(args)

        def _sync_action_buttons(self):
            pass

        def _refresh_next_step(self):
            self.refreshed += 1

        def _tick_timer(self):
            self.ticks += 1

        def _tr(self, key, **kwargs):
            return app.i18n.t(key, **kwargs)

    dashboard = FakeDashboard()
    app.GlobalExamDashboard.start_bot(dashboard)

    assert dashboard.bot.running is True
    assert dashboard.bot.engine_error is None
    assert dashboard._saved_engine_error is None
    assert dashboard._paused_error is None
    assert cleared == [True]
    assert dashboard.refreshed >= 1


def test_preflight_failure_keeps_the_batch_stopped():
    class FakeBot:
        running = False
        browser_ready = True

    class FakeDashboard:
        _closed = False
        _preflight_window = None
        _preflight_running = True
        _preflight_generation = 4
        _preflight_report = {}
        license_data = {}

        def __init__(self):
            self.bot = FakeBot()
            self.logs = []
            self.statuses = []
            self.started = 0
            self.after_calls = []
            self.badges = []

        def _tr(self, key, **kwargs):
            return app.i18n.t(key, **kwargs)

        def append_log(self, message):
            self.logs.append(message)

        def update_status(self, message):
            self.statuses.append(message)

        def set_badge(self, *args):
            self.badges.append(args)

        def _refresh_licence_plan(self):
            pass

        def after(self, delay, callback):
            self.after_calls.append(callback)

        def _start_batch_now(self):
            self.started += 1
            self.bot.running = True

    dashboard = FakeDashboard()
    for name in (
        "_preflight_finished",
        "_preflight_ago",
        "_preflight_detail_text",
        "_preflight_hint_text",
        "_preflight_key",
        "_apply_preflight_licence",
        "_show_preflight_report",
        "_complete_preflight_start",
        "_close_preflight_window",
    ):
        setattr(dashboard, name, types.MethodType(getattr(app.GlobalExamDashboard, name), dashboard))

    failed_report = app.preflight.resolve_report(
        [
            {"id": "licence", "status": "fail", "reason": "blocked", "detail": "x"},
            {"id": "browser", "status": "ok", "reason": "ready"},
            {"id": "globalexam", "status": "ok", "reason": "signed_in"},
        ]
    )
    app.GlobalExamDashboard._preflight_finished(dashboard, 4, failed_report)

    assert dashboard.started == 0
    assert dashboard.after_calls == []
    assert dashboard._preflight_running is False
    assert any("Batch blocked" in line for line in dashboard.logs)
    assert dashboard.badges[-1][0] == "LIC"

    ok_report = app.preflight.resolve_report(
        [
            {"id": "licence", "status": "ok", "reason": "valid"},
            {"id": "browser", "status": "ok", "reason": "ready"},
            {"id": "globalexam", "status": "ok", "reason": "signed_in"},
        ]
    )
    app.GlobalExamDashboard._preflight_finished(dashboard, 4, ok_report)
    assert dashboard.started == 0  # waits for the short result display
    assert len(dashboard.after_calls) == 1
    dashboard.after_calls[0]()
    assert dashboard.started == 1
    assert dashboard.bot.running is True


class FakeUpdateButton:
    def __init__(self):
        self.kwargs = {}
        self.packed = None

    def configure(self, **kwargs):
        self.kwargs.update(kwargs)

    def pack(self, *args, **kwargs):
        self.packed = kwargs

    def pack_forget(self):
        self.packed = None


def update_dashboard(bot_running=False, **overrides):
    """A dashboard stand-in for the update methods, without a display."""

    class Dashboard:
        _closed = False
        _update_checking = False
        _update_installing = False
        _update_restart_pending = False
        _update_restart_job = None
        _start_when_ready = False
        _silent_update_check = False
        _updating_version = ""
        _available_update = None
        settings = {"channel": "stable"}

        def __init__(self):
            self.bot = SimpleNamespace(running=bot_running)
            self.update_btn = FakeUpdateButton()
            self.update_download_btn = FakeUpdateButton()
            self._update_release_url = app.RELEASE_PAGE_URL
            self.logs = []
            self.badges = []
            self.progress = []
            self.notifications = []
            self.after_calls = []
            self.after_cancelled = []
            self.closed = False
            self.hidden_progress = 0
            self.saved_update_settings = []

        def _manifest_url(self):
            return "https://example.invalid/manifest.json"

        def _manifest_urls(self):
            return [self._manifest_url()]

        def _stable_tool_width(self, key, **kwargs):
            return 160

        def _update_button_width(self):
            return 160

        def _current_settings(self):
            return dict(self.settings)

        def _save_update_settings(self, settings):
            self.settings = app.orbit_state.normalise_settings(settings)
            self.saved_update_settings.append(dict(self.settings))

        def _tr(self, key, **kwargs):
            return app.i18n.t(key, **kwargs)

        def append_log(self, message):
            self.logs.append(message)

        def set_badge(self, *args):
            self.badges.append(args)

        def _show_update_progress(self, text, ratio):
            self.progress.append((text, ratio))

        def _hide_update_progress(self):
            self.hidden_progress += 1

        def _send_notification(self, *args):
            self.notifications.append(args)

        def after(self, delay, callback):
            self.after_calls.append((delay, callback))
            return len(self.after_calls)

        def after_cancel(self, job):
            self.after_cancelled.append(job)

        def on_close(self):
            self.closed = True

    dashboard = Dashboard()
    for name, value in overrides.items():
        setattr(dashboard, name, value)
    return dashboard


def bind_update_methods(dashboard, *names):
    for name in names:
        setattr(
            dashboard,
            name,
            types.MethodType(getattr(app.GlobalExamDashboard, name), dashboard),
        )


def fake_update_thread(monkeypatch):
    started = []

    class FakeThread:
        def __init__(self, target, daemon=False):
            self.target = target
            self.daemon = daemon

        def start(self):
            started.append(self.target)

    monkeypatch.setattr(app.threading, "Thread", FakeThread)
    return started


MANIFEST = {
    "version": "3.6.0",
    "notes": "Automatic update",
    "macos_url": "https://example.invalid/OrbitAutoPilot-3.6.0.dmg",
    "sha256": "a" * 64,
}


FUTURE_MANIFEST = dict(MANIFEST, version="9.9.9", notes="Automatic update")


def _bind_update_flow(dashboard):
    bind_update_methods(
        dashboard,
        "_tool_width",
        "_reset_update_button",
        "_update_locked",
        "_update_checked",
        "_set_update_button_available",
        "_begin_update_install",
        "_install_update",
        "on_update_press",
    )
    return dashboard


def test_startup_update_shows_popup_and_update_now_installs(monkeypatch):
    started = fake_update_thread(monkeypatch)
    prompts = []
    dashboard = _bind_update_flow(update_dashboard())
    dashboard._update_prompt_choice = lambda version, notes="": prompts.append((version, notes)) or "now"

    app.GlobalExamDashboard._update_checked(dashboard, dict(FUTURE_MANIFEST), silent=True)

    assert prompts == [("9.9.9", "Automatic update")]
    assert dashboard.settings["update_installed_version"] == "9.9.9"
    assert dashboard.saved_update_settings
    assert len(started) == 1
    assert started[0].__self__ is dashboard
    assert started[0].__func__ is app.GlobalExamDashboard._install_update
    assert dashboard._update_installing is True
    assert dashboard.update_btn.kwargs["state"] == "normal"
    assert dashboard.update_btn.kwargs["text"] == "Update 9.9.9"
    assert dashboard.progress[0] == ("Preparing update v9.9.9...", 0.0)
    assert any("[UPDATE] Update target:" in line for line in dashboard.logs)
    assert any("[UPDATE] Running executable:" in line for line in dashboard.logs)
    assert dashboard.closed is False


def test_update_popup_later_closes_it_for_this_launch_only(monkeypatch):
    started = fake_update_thread(monkeypatch)
    prompts = []
    dashboard = _bind_update_flow(update_dashboard())
    dashboard._update_prompt_choice = lambda version, notes="": prompts.append(version) or "later"

    app.GlobalExamDashboard._update_checked(dashboard, dict(FUTURE_MANIFEST), silent=True)

    assert prompts == ["9.9.9"]
    assert started == []
    assert dashboard._update_installing is False
    # "Later" writes no snooze: the next launch offers the same version again.
    assert dashboard.settings.get("update_snooze_version", "") == ""
    assert dashboard.settings.get("update_snooze_until", 0) == 0
    assert not dashboard.saved_update_settings
    assert any("closed for this launch" in line for line in dashboard.logs)

    # Inside the same launch, a second check does not pop the window again.
    app.GlobalExamDashboard._update_checked(dashboard, dict(FUTURE_MANIFEST), silent=True)
    assert prompts == ["9.9.9"]

    # Next launch: same settings, the popup comes back.
    next_launch = _bind_update_flow(update_dashboard())
    next_launch.settings = dict(dashboard.settings)
    next_prompts = []
    next_launch._update_prompt_choice = lambda version, notes="": next_prompts.append(version) or "later"
    app.GlobalExamDashboard._update_checked(next_launch, dict(FUTURE_MANIFEST), silent=True)
    assert next_prompts == ["9.9.9"]


def test_update_popup_shows_until_the_new_version_is_installed(monkeypatch):
    started = fake_update_thread(monkeypatch)
    prompts = []
    dashboard = _bind_update_flow(update_dashboard())
    # Old settings may hold a 24-hour snooze or an accepted version marker.
    dashboard.settings = app.orbit_state.snooze_update_settings(
        app.orbit_state.normalise_settings(None), "9.9.9", now=app.time.time()
    )
    dashboard.settings = app.orbit_state.accept_update_settings(dashboard.settings, "9.9.9")
    dashboard._update_prompt_choice = lambda version, notes="": prompts.append(version) or "later"

    app.GlobalExamDashboard._update_checked(dashboard, dict(FUTURE_MANIFEST), silent=True)
    assert prompts == ["9.9.9"]
    assert started == []

    # Update installed: the manifest version equals the running version.
    current = dict(FUTURE_MANIFEST, version=app.CURRENT_VERSION)
    fresh = _bind_update_flow(update_dashboard())
    fresh_prompts = []
    fresh._update_prompt_choice = lambda version, notes="": fresh_prompts.append(version) or "later"
    app.GlobalExamDashboard._update_checked(fresh, current, silent=True)
    assert fresh_prompts == []


def test_manual_update_check_uses_the_same_popup(monkeypatch):
    started = fake_update_thread(monkeypatch)
    prompts = []
    monkeypatch.setattr(
        app.tk_messagebox,
        "askyesno",
        lambda *args, **kwargs: pytest.fail("the popup replaces askyesno"),
    )
    dashboard = _bind_update_flow(update_dashboard())
    dashboard._update_prompt_choice = lambda version, notes="": prompts.append(version) or "now"

    app.GlobalExamDashboard._update_checked(dashboard, dict(FUTURE_MANIFEST), silent=False)

    assert prompts == ["9.9.9"]
    assert len(started) == 1
    assert started[0].__func__ is app.GlobalExamDashboard._install_update
    assert dashboard.update_btn.kwargs["state"] == "normal"


def test_accepted_update_downloads_during_a_batch_and_restarts_later(monkeypatch):
    started = fake_update_thread(monkeypatch)
    dashboard = _bind_update_flow(update_dashboard(bot_running=True))
    dashboard._update_prompt_choice = lambda version, notes="": "now"

    app.GlobalExamDashboard._update_checked(dashboard, dict(FUTURE_MANIFEST), silent=True)

    # The download may start while a batch runs; only the restart waits.
    assert len(started) == 1
    assert dashboard._update_installing is True
    assert dashboard.update_btn.kwargs["text"] == "Update 9.9.9"
    assert dashboard.update_btn.kwargs["state"] == "normal"
    assert dashboard.progress[0][0] == "Preparing update v9.9.9..."


@pytest.mark.parametrize("busy_attribute", ["running", "queued", "multi"])
def test_update_ready_restarts_after_an_active_batch_finishes(busy_attribute):
    dashboard = update_dashboard()
    if busy_attribute == "running":
        dashboard.bot.running = True
    elif busy_attribute == "multi":
        dashboard._multi_bot = SimpleNamespace(running=True)
    else:
        dashboard._start_when_ready = True
    bind_update_methods(
        dashboard,
        "_update_ready",
        "_wait_for_update_idle",
        "_finish_update_restart",
    )

    app.GlobalExamDashboard._update_ready(dashboard, {"version": "3.6.0"})

    assert dashboard._update_restart_pending is True
    assert dashboard.closed is False
    assert dashboard.notifications == []
    assert dashboard.progress[-1] == (
        "v3.6.0 ready — restarts after the batch.",
        1.0,
    )
    assert any("restart after the batch" in line for line in dashboard.logs)
    assert len(dashboard.after_calls) == 1
    assert dashboard.after_calls[0][0] == 1000

    # Still busy: the poll reschedules itself and does not close.
    dashboard.after_calls[-1][1]()
    assert dashboard._update_restart_pending is True
    assert dashboard.closed is False
    assert len(dashboard.after_calls) == 2
    assert dashboard.after_calls[-1][0] == 1000

    # Work ended: the app shows the ready message, notifies and closes.
    dashboard.bot.running = False
    dashboard._start_when_ready = False
    if busy_attribute == "multi":
        dashboard._multi_bot.running = False
    dashboard.after_calls[-1][1]()
    assert dashboard._update_restart_pending is False
    assert dashboard.progress[-1] == ("v3.6.0 staged — restarting to install...", 1.0)
    assert dashboard.notifications == [
        ("Update ready", "OrbitAutoPilot v3.6.0 will restart now.")
    ]
    assert dashboard.after_calls[-1][0] == 300
    dashboard.after_calls[-1][1]()
    assert dashboard.closed is True


def test_update_check_ignores_a_second_request_while_installing():
    for attribute in ("_update_checking", "_update_installing", "_update_restart_pending"):
        dashboard = update_dashboard(**{attribute: True})
        bind_update_methods(dashboard, "_update_locked")
        dashboard.update_btn.kwargs["state"] = "untouched"
        app.GlobalExamDashboard.check_for_updates(dashboard)
        assert dashboard.update_btn.kwargs["state"] == "untouched"
        assert dashboard.hidden_progress == 0


def test_update_check_cannot_start_twice_in_parallel(monkeypatch):
    started = fake_update_thread(monkeypatch)
    dashboard = update_dashboard()
    bind_update_methods(dashboard, "_tool_width", "_update_button_width", "_update_locked", "check_for_updates")

    app.GlobalExamDashboard.check_for_updates(dashboard)
    app.GlobalExamDashboard.check_for_updates(dashboard)

    assert len(started) == 1
    assert dashboard._update_checking is True
    assert dashboard.update_btn.kwargs["state"] == "normal"
    assert dashboard.logs == ["[UPDATE] Checking the release manifest..."]
    assert dashboard.badges == [("NET", "busy", "CHECK")]


def test_update_failure_clears_all_busy_guards_and_restores_the_button():
    dashboard = update_dashboard(
        _update_checking=True,
        _update_installing=True,
        _update_restart_pending=True,
        _update_restart_job=7,
        _silent_update_check=True,
    )
    bind_update_methods(
        dashboard,
        "_tool_width",
        "_update_button_width",
        "_update_locked",
        "_reset_update_button",
        "_update_failed",
    )

    app.GlobalExamDashboard._update_failed(dashboard, "offline", silent=True)

    assert dashboard._update_checking is False
    assert dashboard._update_installing is False
    assert dashboard._update_restart_pending is False
    assert dashboard._update_restart_job is None
    assert dashboard.after_cancelled == [7]
    assert dashboard.update_btn.kwargs["state"] == "normal"
    assert dashboard.update_btn.kwargs["text"] == f"Version {app.CURRENT_VERSION}"


def test_update_button_is_never_disabled_while_an_update_is_installing():
    dashboard = update_dashboard(_update_installing=True)
    bind_update_methods(dashboard, "_update_locked", "_reset_update_button")
    app.GlobalExamDashboard._reset_update_button(dashboard)
    assert dashboard.update_btn.kwargs.get("state") != "disabled"


def test_failed_update_shows_a_clear_message_in_english_and_french(monkeypatch):
    prompts = []
    monkeypatch.setattr(
        app.tk_messagebox,
        "showwarning",
        lambda title, body: prompts.append((title, body)),
    )
    dashboard = update_dashboard()
    dashboard._update_checking = True
    dashboard._update_installing = True
    bind_update_methods(
        dashboard,
        "_tool_width",
        "_update_button_width",
        "_update_failed",
        "_update_locked",
        "_reset_update_button",
    )

    app.GlobalExamDashboard._update_failed(
        dashboard, "téléchargement impossible: offline", silent=False, kind="download"
    )
    assert prompts[-1][0] == "Updates"
    assert "Could not download the update." in prompts[-1][1]
    assert "still works" in prompts[-1][1]
    assert dashboard._update_checking is False
    assert dashboard._update_installing is False
    assert dashboard.update_btn.kwargs["state"] == "normal"
    assert dashboard.update_download_btn.kwargs["text"] == f"Download {app.CURRENT_VERSION}"
    assert dashboard.closed is False
    assert any("Update download failed" in line for line in dashboard.logs)

    previous = app.i18n.get_language()
    try:
        app.i18n.set_language("fr")
        app.GlobalExamDashboard._update_failed(
            dashboard, "impossible de lancer le programme d'installation",
            silent=False, kind="install",
        )
        assert prompts[-1][0] == "Mises à jour"
        assert "Impossible d'installer la mise à jour." in prompts[-1][1]
        assert "reste utilisable" in prompts[-1][1]
        assert dashboard.update_download_btn.kwargs["text"] == f"Télécharger la {app.CURRENT_VERSION}"
        app.GlobalExamDashboard._update_failed(
            dashboard, "manifest inaccessible", silent=False, kind="check"
        )
        assert "Impossible de vérifier les mises à jour." in prompts[-1][1]
    finally:
        app.i18n.set_language(previous)


def test_update_check_worker_reports_unexpected_errors(monkeypatch):
    class ImmediateThread:
        def __init__(self, target, daemon=False):
            self.target = target

        def start(self):
            self.target()

    def bad_manifest(**kwargs):
        raise ValueError("bad manifest")

    monkeypatch.setattr(app.threading, "Thread", ImmediateThread)
    monkeypatch.setattr(app, "check_for_update", bad_manifest)
    dashboard = update_dashboard()
    dashboard._manifest_url = lambda: "https://example.invalid/manifest.json"
    bind_update_methods(
        dashboard,
        "_tool_width",
        "_update_button_width",
        "_update_locked",
        "check_for_updates",
        "_reset_update_button",
        "_update_failed",
    )

    app.GlobalExamDashboard.check_for_updates(dashboard, silent=True)
    _flush_ui_queue()

    assert dashboard._update_checking is False
    assert dashboard._update_installing is False
    assert dashboard.update_btn.kwargs["state"] == "normal"
    assert dashboard.update_btn.kwargs["text"] == f"Version {app.CURRENT_VERSION}"
    assert "[UPDATE] bad manifest" in dashboard.logs


def test_manual_update_check_shows_checking_then_french_latest_version(monkeypatch):
    started = fake_update_thread(monkeypatch)
    prompts = []
    monkeypatch.setattr(
        app.tk_messagebox,
        "showinfo",
        lambda title, body: prompts.append((title, body)),
    )
    monkeypatch.setattr(app, "check_for_update", lambda **kwargs: None)
    dashboard = update_dashboard()
    bind_update_methods(
        dashboard,
        "_tool_width",
        "_update_button_width",
        "_update_locked",
        "check_for_updates",
        "_reset_update_button",
        "_update_checked",
        "_set_update_button_available",
    )
    previous = app.i18n.get_language()
    try:
        app.i18n.set_language("fr")
        app.GlobalExamDashboard.check_for_updates(dashboard)
        assert dashboard.update_btn.kwargs["state"] == "normal"
        assert dashboard.update_btn.kwargs["text"] == "Vérification…"
        assert dashboard.update_btn.kwargs["width"] == 160
        started[0]()
        _flush_ui_queue()
        assert dashboard.update_btn.kwargs["state"] == "normal"
        assert dashboard.update_btn.kwargs["text"] == f"Version {app.CURRENT_VERSION}"
        assert prompts[-1][1] == f"Vous avez la dernière version ({app.CURRENT_VERSION})"
    finally:
        app.i18n.set_language(previous)


def test_update_progress_ready_and_restart_write_step_logs():
    dashboard = update_dashboard()
    dashboard._updating_version = "9.9.9"
    dashboard._update_logged_percent = None
    bind_update_methods(
        dashboard,
        "_apply_update_progress",
        "_update_ready",
        "_wait_for_update_idle",
        "_finish_update_restart",
    )
    app.GlobalExamDashboard._apply_update_progress(
        dashboard, 5 * 1024 * 1024, 10 * 1024 * 1024
    )
    assert any("Downloading v9.9.9: 50%" in line for line in dashboard.logs)
    app.GlobalExamDashboard._update_ready(
        dashboard,
        {
            "version": "9.9.9",
            "staged": "/tmp/Global Exam Bot.exe",
            "helper": "/tmp/apply-update.ps1",
        },
    )
    assert any("SHA-256 verified for v9.9.9" in line for line in dashboard.logs)
    assert any("Update helper started: /tmp/apply-update.ps1" in line for line in dashboard.logs)
    dashboard._update_restart_pending = True
    app.GlobalExamDashboard._finish_update_restart(dashboard)
    assert any("Restarting to apply v9.9.9" in line for line in dashboard.logs)


def test_update_failure_release_button_opens_release_page(monkeypatch):
    opened = []
    monkeypatch.setattr(app.webbrowser, "open", lambda url: opened.append(url))
    dashboard = update_dashboard()
    dashboard._updating_version = "9.9.9"
    bind_update_methods(
        dashboard,
        "_tool_width",
        "_update_button_width",
        "_update_locked",
        "_reset_update_button",
        "_update_failed",
        "open_update_release_page",
    )
    app.GlobalExamDashboard._update_failed(
        dashboard, "boom", silent=True, kind="install"
    )
    assert dashboard.update_download_btn.kwargs["text"] == "Download 9.9.9"
    assert dashboard.update_download_btn.packed is not None
    app.GlobalExamDashboard.open_update_release_page(dashboard)
    assert opened == [app.RELEASE_PAGE_URL]


def test_install_worker_reports_unexpected_errors(monkeypatch):
    def boom(*args, **kwargs):
        raise OSError("no space left")

    monkeypatch.setattr(app, "run_update", boom)
    dashboard = update_dashboard(
        _update_installing=True,
        _update_restart_pending=False,
        _silent_update_check=True,
    )
    dashboard._manifest_url = lambda: "https://example.invalid/manifest.json"
    bind_update_methods(
        dashboard,
        "_tool_width",
        "_update_button_width",
        "_update_locked",
        "_reset_update_button",
        "_update_failed",
        "_update_progress",
        "_install_update",
    )

    app.GlobalExamDashboard._install_update(dashboard)
    _flush_ui_queue()

    assert dashboard._update_installing is False
    assert dashboard.update_btn.kwargs["state"] == "normal"
    assert dashboard.update_btn.kwargs["text"] == f"Version {app.CURRENT_VERSION}"
    assert "[UPDATE] no space left" in dashboard.logs


def test_restart_result_reports_the_actual_running_version(monkeypatch, tmp_path):
    result_path = tmp_path / "update_result.json"
    monkeypatch.setattr(app.config, "UPDATE_RESULT_PATH", str(result_path))
    from client import launcher as updater

    updater.write_update_result(
        str(result_path), "success", app.CURRENT_VERSION, target="/Applications/OrbitAutoPilot.app"
    )
    dashboard = update_dashboard()
    bind_update_methods(dashboard, "_check_update_result")
    app.GlobalExamDashboard._check_update_result(dashboard)

    assert any(
        f"running v{app.CURRENT_VERSION}" in line for line in dashboard.logs
    )
    assert dashboard.progress[-1] == (
        f"Update applied — running v{app.CURRENT_VERSION}.",
        1.0,
    )
    assert not result_path.exists()


def test_restart_result_warns_with_download_page_when_the_file_did_not_change(
    monkeypatch, tmp_path
):
    from client import launcher as updater

    result_path = tmp_path / "update_result.json"
    monkeypatch.setattr(app.config, "UPDATE_RESULT_PATH", str(result_path))
    updater.write_update_result(
        str(result_path),
        "pending",
        "9.9.9",
        target="/Applications/OrbitAutoPilot.app",
        download_url=app.RELEASE_PAGE_URL,
    )
    prompts = []
    monkeypatch.setattr(
        app.tk_messagebox,
        "showwarning",
        lambda title, body: prompts.append((title, body)),
    )
    dashboard = update_dashboard()
    bind_update_methods(dashboard, "_check_update_result")
    app.GlobalExamDashboard._check_update_result(dashboard)

    assert prompts and prompts[-1][0] == "Update not applied"
    assert f"still running v{app.CURRENT_VERSION}" in prompts[-1][1]
    assert app.RELEASE_PAGE_URL in prompts[-1][1]
    assert any(app.RELEASE_PAGE_URL in line for line in dashboard.logs)
    assert not result_path.exists()
    assert not any("Update applied" in line for line in dashboard.logs)


def test_startup_timer_uses_the_silent_update_check():
    calls = []
    dashboard = SimpleNamespace(
        _closed=False,
        check_for_updates=lambda silent=False: calls.append(silent),
    )

    app.GlobalExamDashboard._run_startup_update_check(dashboard)

    assert calls == [True]


def test_startup_timer_skips_a_closed_dashboard():
    calls = []
    dashboard = SimpleNamespace(
        _closed=True,
        check_for_updates=lambda silent=False: calls.append(silent),
    )

    app.GlobalExamDashboard._run_startup_update_check(dashboard)

    assert calls == []