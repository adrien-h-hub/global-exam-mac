"""Backup panel, keyboard shortcuts and clickable guard focus request tests."""

import types

import pytest

from client import app
from client.orbit import (
    backup,
    cadran,
    config,
    history,
    i18n,
    live_check,
    notify,
    planner,
    state,
)
from client.tests.test_cadran import _bind_methods, _cadran_dashboard, _patch_widgets


@pytest.fixture(autouse=True)
def restore_language():
    previous = i18n.get_language()
    yield
    i18n.set_language(previous)


def test_settings_backup_panel_exports_and_restores(tmp_path, monkeypatch):
    settings_path = str(tmp_path / "settings.json")
    planner_path = str(tmp_path / "planner.json")
    history_path = str(tmp_path / "history.jsonl")
    monkeypatch.setattr(config, "SETTINGS_PATH", settings_path)
    monkeypatch.setattr(config, "PLANNER_STATE_PATH", planner_path)
    monkeypatch.setattr(config, "HISTORY_PATH", history_path)
    i18n.set_language("fr")
    state.save_settings(
        settings_path,
        {"activities": 4, "language": "en", "appearance": "light"},
    )
    planner.save_state(
        planner_path,
        {"enabled": True, "deadline": "2026-12-31", "slots": {"0": [{"start": "09:00", "end": "10:00"}]}},
    )
    history.record_batch(
        history_path,
        target=2,
        completed=2,
        minutes=5,
        accuracy=80,
        status="completed",
        finished_at="2026-12-18T10:00:00Z",
    )
    dashboard = _cadran_dashboard()
    dashboard.settings = state.load_settings(settings_path)
    _bind_methods(
        dashboard,
        "_cadran_backup_error_text",
        "_cadran_backup_show_error",
        "_cadran_backup_export",
        "_cadran_backup_restore",
        "_cadran_apply_restored_backup",
    )
    toasts = []
    rebuilds = []
    dashboard._cadran_toast = lambda text: toasts.append(text)
    dashboard._cadran_rebuild = lambda **kwargs: rebuilds.append(kwargs)
    export_path = str(tmp_path / "orbit-backup.json")
    import tkinter.filedialog as filedialog
    import tkinter.messagebox as messagebox

    monkeypatch.setattr(
        filedialog, "asksaveasfilename", lambda **kwargs: export_path, raising=False
    )
    assert dashboard._cadran_backup_export() is True
    assert backup.load_backup(export_path)["settings"]["activities"] == 4
    assert toasts[-1] == i18n.t("cadran.backup.exported")

    # Change every file after the backup, then restore it through the panel.
    state.save_settings(settings_path, {"activities": 1, "language": "fr"})
    planner.save_state(planner_path, {})
    history.clear_history(history_path)
    monkeypatch.setattr(
        filedialog, "askopenfilename", lambda **kwargs: export_path, raising=False
    )
    monkeypatch.setattr(
        messagebox, "askyesno", lambda *args, **kwargs: True, raising=False
    )
    assert dashboard._cadran_backup_restore() is True
    assert state.load_settings(settings_path)["activities"] == 4
    assert planner.load_state(planner_path)["enabled"] is True
    assert len(history.load_entries(history_path)) == 1
    assert dashboard.settings["activities"] == 4
    assert rebuilds == [{"tab": "settings"}]
    assert toasts[-1] == i18n.t("cadran.backup.restored")


def test_shortcuts_and_arrow_guard_skip_text_fields():
    dashboard = _cadran_dashboard()
    bound = {}
    dashboard.bind = lambda sequence, callback, *args, **kwargs: bound.__setitem__(
        sequence, callback
    )
    calls = []
    dashboard._cadran_bind_shortcuts()
    for index in range(1, len(cadran.TAB_IDS) + 1):
        assert f"<Control-Key-{index}>" in bound
        assert f"<Command-Key-{index}>" in bound
    dashboard._cadran_show_tab = lambda tab, animate=True: calls.append((tab, animate))
    assert bound["<Control-Key-3>"](None) == "break"
    assert calls[-1][0] == cadran.TAB_IDS[2]
    assert bound["<Command-Key-5>"](None) == "break"
    assert calls[-1][0] == cadran.TAB_IDS[4]

    dashboard._cadran_tab = "activity"
    entry_event = types.SimpleNamespace(
        widget=types.SimpleNamespace(winfo_class=lambda: "Entry")
    )
    before = len(calls)
    assert dashboard._cadran_arrow_key(1, entry_event) is None
    assert len(calls) == before
    canvas_event = types.SimpleNamespace(
        widget=types.SimpleNamespace(winfo_class=lambda: "Canvas")
    )
    assert dashboard._cadran_arrow_key(1, canvas_event) == "break"
    assert calls[-1][0] == "planner"


def test_main_focus_guard_writes_request_before_gui(tmp_path, monkeypatch):
    focus_path = str(tmp_path / "guard_focus.request")
    monkeypatch.setattr(config, "GUARD_FOCUS_PATH", focus_path)
    monkeypatch.setattr(app.orbit_state, "load_settings", lambda *args: {})
    monkeypatch.setattr(app.ui, "enable_windows_dpi_awareness", lambda: False)

    class NoLock:
        def __init__(self):
            raise AssertionError("focus request must exit before the instance lock")

    monkeypatch.setattr(app.keepalive, "SingleInstanceLock", NoLock)
    assert app.main(["--focus-guard"]) == 0
    assert notify.consume_focus_request(focus_path) is True
    assert app.main(["orbitautopilot:guard"]) == 0
    assert notify.consume_focus_request(focus_path) is True


def test_focus_guard_card_restores_window_and_opens_guard(tmp_path, monkeypatch):
    focus_path = str(tmp_path / "guard_focus.request")
    monkeypatch.setattr(config, "GUARD_FOCUS_PATH", focus_path)
    events = []
    dashboard = types.SimpleNamespace(
        _show_from_tray=lambda: events.append("tray"),
        _cadran_show_tab=lambda tab, animate=True: events.append(("tab", tab, animate)),
        _cadran_guard_alert={"reason": "stuck"},
        _cadran_guard_update=lambda alert: events.append(("guard", alert)),
        _closed=False,
        after=lambda delay, callback: events.append(("after", delay)),
    )
    _bind_methods(dashboard, "focus_guard_card", "_poll_guard_focus_request")
    dashboard.focus_guard_card()
    assert events == [
        "tray",
        ("tab", "activity", False),
        ("guard", {"reason": "stuck"}),
    ]
    events.clear()
    assert notify.write_focus_request(focus_path) is True
    dashboard._poll_guard_focus_request()
    assert events == [
        "tray",
        ("tab", "activity", False),
        ("guard", {"reason": "stuck"}),
        ("after", 300),
    ]
    events.clear()
    dashboard._poll_guard_focus_request()
    assert events == [("after", 300)]


def test_cadran_live_check_button_runs_saved_check_and_shows_result(
    tmp_path, monkeypatch
):
    _patch_widgets(monkeypatch)
    i18n.set_language("en")
    saved_path = str(tmp_path / "live_check.json")
    monkeypatch.setattr(config, "LIVE_CHECK_RESULT_PATH", saved_path)

    class FakeThread:
        def __init__(self, target, daemon=False):
            self.target = target
            self.daemon = daemon

        def start(self):
            self.target()

    monkeypatch.setattr(app.cadran_ui.threading, "Thread", FakeThread)
    dashboard = _cadran_dashboard()
    dashboard._cadran_mount()
    assert dashboard._cadran_live_test_btn._text == i18n.t(
        "cadran.live_test.button"
    )
    assert dashboard._cadran_live_test_last.kwargs["text"] == i18n.t(
        "cadran.live_test.last", time=i18n.t("cadran.live_test.never")
    )
    toasts = []
    dashboard._cadran_toast = lambda text: toasts.append(text)
    dashboard._cadran_schedule = lambda obj, fn, result: fn(result)
    monkeypatch.setattr(
        app.cadran_ui.live_check,
        "check_saved_account",
        lambda: {
            "ok": False,
            "stage": "login",
            "detail": "bad password",
            "answered": False,
            "log": ["SECRET-LIVE-LOG"],
        },
    )
    assert dashboard._cadran_live_test() is True
    saved = live_check.load_last_result(saved_path)
    assert saved["stage"] == "login"
    assert saved["ok"] is False
    assert "SECRET-LIVE-LOG" not in open(saved_path, encoding="utf-8").read()
    assert "sign-in" in dashboard._cadran_live_test_stage.kwargs["text"]
    assert "bad password" in dashboard._cadran_live_test_result.kwargs["text"]
    last_text = dashboard._cadran_live_test_last.kwargs["text"]
    assert "Last check:" in last_text and "never" not in last_text
    assert "bad password" in toasts[-1]
    assert dashboard._cadran_live_test_btn._text == i18n.t(
        "cadran.live_test.button"
    )

    # A new Settings screen shows the saved stage, result and check time.
    second = _cadran_dashboard()
    second._cadran_mount()
    assert "sign-in" in second._cadran_live_test_stage.kwargs["text"]
    assert "bad password" in second._cadran_live_test_result.kwargs["text"]
    assert "never" not in second._cadran_live_test_last.kwargs["text"]

    # Without a saved account, the old last check time stays as it was.
    second._cadran_toast = lambda text: toasts.append(text)
    second._cadran_schedule = lambda obj, fn, result: fn(result)
    monkeypatch.setattr(
        app.cadran_ui.live_check,
        "check_saved_account",
        lambda: {"ok": False, "stage": "account", "detail": "", "answered": False},
    )
    second._cadran_live_test()
    assert "saved account" in second._cadran_live_test_stage.kwargs["text"]
    assert second._cadran_live_test_result.kwargs["text"] == i18n.t(
        "live_check.no_account"
    )
    assert live_check.load_last_result(saved_path)["stage"] == "login"
