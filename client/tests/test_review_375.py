"""Regression checks for the v3.7.5 code review fixes."""

import re
import time
from datetime import datetime, timezone
import types
from pathlib import Path
from types import SimpleNamespace

from client import app, launcher
from client.orbit import history, i18n, preflight, state
from client.tests.test_app import FakeNextDashboard, _flush_ui_queue, _reset_ui_queue
from client.tests.test_dashboard_build import FakeCtk, _bind


def test_01_windows_helper_and_update_busy_check_cover_multi_mode():
    script = launcher.build_windows_helper_script(
        r"C:\tmp\new.exe", r"C:\app\old.exe", 1234, result_path=r"C:\tmp\result.json"
    )
    assert "AddSeconds(180)" not in script
    assert "the app did not close" not in script
    assert "Get-Process -Id 1234" in script
    source = Path("client/app.py").read_text(encoding="utf-8")
    assert '_multi_bot", None), "running", False' in source


def test_02_windows_ci_has_no_literal_version_gate():
    source = Path("scripts/verify_windows_real_update.py").read_text(encoding="utf-8")
    assert not re.search(r'new_version\s*!=\s*["\']\d', source)
    assert not re.search(r'OLD_VERSION\s*=\s*["\']\d', source)
    assert "client/VERSION" in source


def test_03_owner_button_appears_after_real_licence_handoff():
    class Button:
        def __init__(self):
            self.manager = ""

        def winfo_manager(self):
            return self.manager

        def pack(self, **kwargs):
            self.manager = "pack"

        def pack_forget(self):
            self.manager = ""

    dashboard = SimpleNamespace(
        owner_btn=Button(),
        license_data={},
        _closed=False,
    )
    dashboard._sync_owner_button = types.MethodType(
        app.GlobalExamDashboard._sync_owner_button, dashboard
    )
    dashboard._refresh_licence_plan = types.MethodType(
        app.GlobalExamDashboard._refresh_licence_plan, dashboard
    )
    dashboard._refresh_licence_plan()
    assert dashboard.owner_btn.manager == ""
    dashboard.license_data = {"is_owner": True, "plan": "owner"}
    dashboard._refresh_licence_plan()
    assert dashboard.owner_btn.manager == "pack"
    source = Path("client/app.py").read_text(encoding="utf-8")
    assert source.count("license_data=resumed_license_data") == 1
    assert source.count("license_data=dict(getattr(login, \"license_data\", {}) or {})") == 1


def test_04_multi_mode_requests_restart_on_a_live_engine_only():
    calls = []

    class Bot:
        engine_alive = True

        def request_restart(self):
            calls.append("restart")

        def reset_for_restart(self):
            calls.append("reset")

    class Thread:
        alive = True

        def is_alive(self):
            return self.alive

    dashboard = SimpleNamespace(
        bot=Bot(),
        _engine_thread=Thread(),
        _multi_status=lambda: {},
        _launch_multi_browser=lambda *args: object(),
        _configure_multi_account_bot=lambda *args: None,
        _configure_multi_batch=lambda *args: None,
        _start_multi_account_two=lambda *args: None,
        _start_background_thread=lambda: calls.append("start"),
        _refresh_multi_state=lambda *args: None,
        append_log=lambda *args: None,
        _tr=lambda key, **kwargs: i18n.t(key, **kwargs),
    )
    dashboard.activate_multi_mode = types.MethodType(
        app.GlobalExamDashboard.activate_multi_mode, dashboard
    )
    dashboard._multi_enabled = False
    dashboard._multi_missing_browser = ""
    dashboard._multi_missing_browsers = []
    dashboard._multi_launch_results = {}
    # Minimal module hooks used by activate_multi_mode.
    old_installed = app.detect_installed_browsers
    old_config = app.multi_mode.account_config
    old_set = app.multi_mode.set_enabled
    app.detect_installed_browsers = lambda: []
    app.multi_mode.account_config = lambda number, installed: {
        "profile_dir": f"p{number}",
        "browser": "chrome",
        "debug_port": 9000 + number,
        "browser_candidate": object(),
        "batch_state_path": f"b{number}.json",
        "login_url": "https://example.test",
    }
    app.multi_mode.set_enabled = lambda value: None
    try:
        dashboard.activate_multi_mode()
    finally:
        app.detect_installed_browsers = old_installed
        app.multi_mode.account_config = old_config
        app.multi_mode.set_enabled = old_set
    assert "restart" in calls
    assert "reset" not in calls

    calls.clear()
    dashboard._engine_thread.alive = False
    dashboard.bot.engine_alive = False
    try:
        dashboard.activate_multi_mode()
    finally:
        pass
    assert "reset" in calls and "start" in calls


def test_09_start_pause_buttons_sync_on_batch_and_multi_events(monkeypatch):
    monkeypatch.setattr(
        app, "schedule_ui", lambda widget, callback, *args: callback(*args)
    )
    monkeypatch.setattr(app, "clear_engine_error", lambda: True)
    monkeypatch.setattr(app, "read_engine_error", lambda: None)

    class Dashboard:
        _closed = False
        settings = {"auto_start": False}
        countdown_active = True
        _paused_error = None
        _saved_engine_error = None
        _multi_enabled = False
        _multi_bot = None

        def __init__(self):
            self.bot = SimpleNamespace(running=True, current_question=2)
            self.synced = 0
            self.summary = []
            self.logs = []

        def _record_batch_history(self, *args, **kwargs):
            pass

        def _refresh_history_window(self):
            pass

        def _refresh_next_step(self):
            pass

        def _sync_action_buttons(self):
            self.synced += 1

        def _show_batch_summary(self, status, payload=None):
            self.summary.append((status, payload))

        def _send_notification(self, *args):
            pass

        def _start_next_step_setup_check(self):
            pass

        def append_log(self, message):
            self.logs.append(message)

        def _tr(self, key, **kwargs):
            return i18n.t(key, **kwargs)

    dashboard = Dashboard()
    app.GlobalExamDashboard.on_engine_event(
        dashboard, "batch_complete", {"completed": 2, "target": 2}
    )
    before = dashboard.synced
    assert before > 0
    assert dashboard.summary and dashboard.summary[-1][0] == "completed"

    app.GlobalExamDashboard.on_engine_event(dashboard, "engine_stopped", {})
    assert dashboard.bot.running is False
    assert dashboard.synced > before
    assert dashboard.summary[-1][0] == "stopped"

    before = dashboard.synced
    dashboard._record_multi_history = lambda *args, **kwargs: None
    app.GlobalExamDashboard._multi_handle_event(
        dashboard, 2, "batch_complete", {"completed": 1, "target": 1}
    )
    assert dashboard.synced > before


def test_10_schedule_ui_uses_one_queue_and_never_calls_after_from_a_worker():
    _reset_ui_queue()

    class WorkerRoot:
        _closed = False

        def after(self, *args):
            raise AssertionError("schedule_ui must not call widget.after from a worker")

    target = WorkerRoot()
    calls = []
    app.schedule_ui(target, calls.append, "ok")
    assert calls == []
    assert app._UI_QUEUE.qsize() == 1

    class PumpRoot:
        _closed = False

        def __init__(self):
            self.delays = []

        def after(self, delay, callback):
            self.delays.append((delay, callback))
            return len(self.delays)

    root = PumpRoot()
    app.start_ui_pump(root)
    assert root.delays and root.delays[0][0] == 50
    root.delays[0][1]()
    assert calls == ["ok"]
    assert root.delays[-1][0] == 50
    _reset_ui_queue()


def test_11_dashboard_geometry_uses_design_constants_and_clamps_remembered():
    full, minimum, normal = app.dashboard_geometry(1920, 1080, "920x900+50+50")
    assert full == (app.design_b.WINDOW_WIDTH, app.design_b.WINDOW_HEIGHT)
    assert minimum == (
        app.design_b.WINDOW_MIN_WIDTH,
        app.design_b.WINDOW_MIN_HEIGHT,
    )
    assert normal == "1080x900+50+50"
    full, minimum, normal = app.dashboard_geometry(1366, 768, "2000x1200+9999+9999")
    assert full[0] <= 1366 and full[1] <= 768
    assert int(normal.split("x")[0]) <= 1366
    assert int(normal.split("x")[1].split("+")[0]) <= 768


def test_12_history_keeps_the_completed_row_after_stop_resume_complete(tmp_path):
    path = tmp_path / "history.jsonl"
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    history.record_batch(
        str(path), 5, 1, 15, 85, status="stopped", batch_id="same", finished_at=f"{today}T10:00:00Z"
    )
    history.record_batch(
        str(path), 5, 2, 15, 85, status="stopped", batch_id="same", finished_at=f"{today}T10:10:00Z"
    )
    history.record_batch(
        str(path), 5, 5, 15, 85, status="completed", batch_id="same", finished_at=f"{today}T10:20:00Z"
    )
    entries = history.load_entries(str(path))
    assert len(entries) == 1
    assert entries[0]["status"] == "completed"
    assert entries[0]["completed"] == 5


def test_13_non_finite_settings_and_batch_values_are_rejected(tmp_path):
    settings_path = tmp_path / "settings.json"
    settings_path.write_text(
        '{"activities": Infinity, "minutes": NaN, "update_snooze_until": Infinity}',
        encoding="utf-8",
    )
    values = state.load_settings(str(settings_path))
    assert values["activities"] == state.SETTINGS_DEFAULTS["activities"]
    assert values["minutes"] == state.SETTINGS_DEFAULTS["minutes"]
    assert values["update_snooze_until"] == 0
    batch_path = tmp_path / "batch.json"
    batch_path.write_text(
        '{"target": Infinity, "completed": NaN, "question": Infinity}', encoding="utf-8"
    )
    assert state.load_batch(str(batch_path)) is None


def test_14_account_request_form_uses_light_theme_surface_and_muted(monkeypatch):
    monkeypatch.setattr(app, "ctk", FakeCtk)
    window = SimpleNamespace(
        appearance="light", _closed=False, configure=lambda **kwargs: None
    )
    window.submit_request = lambda: None
    window.on_close = lambda: None
    window._show_status = lambda *args, **kwargs: None
    window._set_busy = lambda *args, **kwargs: None
    _bind(window, "_build_ui", app.AccountRequestWindow)
    app.AccountRequestWindow._build_ui(window, "", "")
    style = app.ui.dashboard_style("light")
    assert window.user_entry.kwargs["fg_color"] == style["surface"]
    assert window.user_entry.kwargs["placeholder_text_color"] == style["muted"]


def test_15_answer_guard_setting_and_retry_message(tmp_path, monkeypatch):
    assert state.SETTINGS_DEFAULTS["stop_on_missing_answer"] is True
    assert state.normalise_settings({})["stop_on_missing_answer"] is True
    bot = app.BotController(
        log_callback=lambda *args: None,
        status_callback=lambda *args: None,
        progress_callback=lambda *args: None,
        telemetry_callback=lambda *args: None,
    )
    assert bot.stop_on_missing_answer is True
    assert "stop_on_missing_answer" in state.BOOL_SETTINGS
    for language in ("en", "fr"):
        assert "prefs.stop_guard" in i18n.CATALOG[language]
        assert "next.error.answer" in i18n.CATALOG[language]
        assert i18n.CATALOG[language]["summary.history"]
        assert i18n.CATALOG[language]["summary.again"]

    # The Réglages switch is wired into the settings dict and both bots.
    switches = SimpleNamespace(get=lambda: 1)
    fake = SimpleNamespace(
        settings={},
        _notifications_switch=switches,
        _reduce_motion_switch=switches,
        _auto_start_switch=switches,
        _stop_guard_switch=switches,
        bot=SimpleNamespace(stop_on_missing_answer=False),
        _multi_bot=SimpleNamespace(stop_on_missing_answer=False),
        saved=[],
    )
    fake._save_settings_now = lambda: fake.saved.append(dict(fake.settings))
    fake._update_auto_start_label = lambda: None
    fake._apply_auto_start = lambda *args: None
    fake._sync_answer_guard = types.MethodType(
        app.GlobalExamDashboard._sync_answer_guard, fake
    )
    app.GlobalExamDashboard.on_preferences_toggle(fake)
    assert fake.settings["stop_on_missing_answer"] is True
    assert fake.bot.stop_on_missing_answer is True
    assert fake._multi_bot.stop_on_missing_answer is True

    batch_path = tmp_path / "batch.json"
    monkeypatch.setattr(app.config, "BATCH_STATE_PATH", str(batch_path))
    state.save_batch(str(batch_path), 5, 1, question=3)
    dashboard = FakeNextDashboard(activities=5, minutes=10)
    dashboard.countdown_active = True
    dashboard.bot.running = True
    dashboard.bot.current_question = 3
    _reset_ui_queue()
    app.GlobalExamDashboard.on_engine_event(
        dashboard, "engine_paused", {"reason": "answer", "slide": 3}
    )
    _flush_ui_queue()
    assert dashboard._paused_error == {"reason": "answer", "slide": 3}
    assert dashboard.next_body.options["text"] == (
        "No answer is confirmed at slide #3. Select an answer, then click Retry."
    )
    assert dashboard.next_primary_btn.options["text"] == "Retry from saved slide"


def test_16_post_batch_summary_card_shows_stats_and_actions():
    class Widget:
        def __init__(self, manager=""):
            self.manager = manager
            self.options = {}

        def configure(self, **kwargs):
            self.options.update(kwargs)

        def pack(self, **kwargs):
            self.manager = "pack"

        def winfo_manager(self):
            return self.manager

    dashboard = SimpleNamespace(
        summary_card=Widget(),
        summary_title_lbl=Widget(),
        summary_stats_lbl=Widget(),
        bot=SimpleNamespace(
            completed_activities=0,
            target_activities=0,
            answers_given=0,
            score_correct=0,
            score_total=0,
            score_available=False,
        ),
    )
    dashboard._tr = lambda key, **kwargs: i18n.t(key, **kwargs)
    dashboard._show_batch_summary = types.MethodType(
        app.GlobalExamDashboard._show_batch_summary, dashboard
    )
    dashboard._show_batch_summary(
        "completed",
        {
            "completed": 2,
            "target": 5,
            "answers": 10,
            "score": 80,
            "duration": 125,
            "reason": "completed",
        },
    )
    assert dashboard.summary_card.manager == "pack"
    assert dashboard.summary_title_lbl.options["text"] == "Batch complete"
    text = dashboard.summary_stats_lbl.options["text"]
    assert "2/5 activities" in text
    assert "10 answers" in text
    assert "Score: 80%" in text
    assert "Duration: 2m 5s" in text
    assert "Stop reason: completed" in text
    assert "summary.history" in i18n.CATALOG["fr"]
    assert i18n.CATALOG["fr"]["summary.history"] == "Voir l'historique"
    assert i18n.CATALOG["fr"]["summary.again"] == "Lancer un autre lot"


def test_17_history_account_filter_and_per_account_totals(tmp_path):
    path = tmp_path / "history.jsonl"
    history.record_batch(
        str(path), 2, 2, 15, 85, status="completed", batch_id="b1", account="1",
        answers=4, duration=60,
    )
    history.record_batch(
        str(path), 2, 1, 15, 80, status="stopped", batch_id="b2", account="2",
        answers=2, duration=30,
    )
    entries = history.load_entries(str(path))

    class Label:
        def __init__(self):
            self.text = ""

        def configure(self, **kwargs):
            self.text = kwargs.get("text", self.text)

    class Button:
        def __init__(self):
            self.state = "normal"

        def configure(self, **kwargs):
            self.state = kwargs.get("state", self.state)

    dashboard = SimpleNamespace(
        history_page=object(),
        _history_account_filter="all",
        _history_entries=lambda: entries,
        _history_today_value_lbl=Label(),
        _history_answers_value_lbl=Label(),
        _history_time_value_lbl=Label(),
        history_account_totals_lbl=Label(),
        history_filter_buttons={key: Button() for key in ("all", "1", "2")},
        _draw_history_chart=lambda: None,
        _closed=False,
    )
    dashboard._tr = lambda key, **kwargs: i18n.t(key, **kwargs)
    dashboard._set_history_filter = types.MethodType(
        app.GlobalExamDashboard._set_history_filter, dashboard
    )
    dashboard._refresh_history_page = types.MethodType(
        app.GlobalExamDashboard._refresh_history_page, dashboard
    )

    dashboard._refresh_history_page()
    totals_text = dashboard.history_account_totals_lbl.text
    assert "All: 2 batches, 6 answers" in totals_text
    assert "Account 1: 1 batches, 4 answers" in totals_text
    assert "Account 2: 1 batches, 2 answers" in totals_text
    assert dashboard._history_today_value_lbl.text == "2"

    dashboard._set_history_filter("2")
    assert dashboard._history_account_filter == "2"
    assert dashboard._history_today_value_lbl.text == "1"
    assert dashboard._history_answers_value_lbl.text == "2"
    assert dashboard.history_filter_buttons["2"].state == "disabled"
    assert dashboard.history_filter_buttons["all"].state == "normal"


def test_05_preflight_rejects_future_cache_and_licence_key_mismatch(tmp_path):
    grace = preflight.offline_grace(time.time() + 3600)
    assert grace["allowed"] is False
    path = tmp_path / "licence_cache.json"
    licence = {
        "licence_key": "abc",
        "plan": "premium",
        "status": "active",
        "is_owner": False,
        "expires_at": "2099-01-01T00:00:00Z",
        "blocked": False,
    }
    saved = preflight.save_licence_cache(licence, checked_at=time.time(), path=str(path), licence_key="abc")
    if saved:
        assert preflight.load_licence_cache(str(path), licence_key="wrong") is None
        assert preflight.load_licence_cache(str(path), licence_key="abc") is not None
