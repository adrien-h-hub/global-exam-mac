"""Checks for the 3.7.3 update screen and hidden Windows updater."""

import subprocess
import tkinter as tk
import types
from pathlib import Path

from client import app
from client import launcher
from client.orbit import design as design_b
from client.orbit import i18n, proc, state
from client.tests.test_app import (
    FUTURE_MANIFEST,
    bind_update_methods,
    update_dashboard,
)
from client.tests.test_design_b_multi import (
    CHROME,
    EDGE,
    _design_dashboard,
)


def _bind_screen_methods(dashboard, *names):
    for name in names:
        setattr(
            dashboard,
            name,
            types.MethodType(getattr(app.GlobalExamDashboard, name), dashboard),
        )
    return dashboard


def _available_view(dashboard, version="9.9.9"):
    dashboard._available_update = dict(FUTURE_MANIFEST, version=version)
    dashboard._update_view.update(
        {
            "state": "available",
            "version": version,
            "ratio": 0.0,
            "received": 0,
            "total": 0,
            "step": 1,
            "error": "",
            "percent": 0,
        }
    )
    dashboard.show_page("update")
    dashboard._refresh_update_view()
    return dashboard


def test_update_screen_layout_colors_and_rail(monkeypatch, tmp_path):
    dashboard = _design_dashboard(monkeypatch, tmp_path, [EDGE, CHROME])
    assert design_b.RAIL_ICONS["update"] == "↻"
    assert "update" in design_b.RAIL_PAGES
    assert dashboard.nav_buttons["update"].kwargs["text"] == "↻"
    dashboard.show_page("update")
    assert dashboard.current_page == "update"
    assert dashboard.nav_buttons["update"].kwargs["text_color"] == "#ffffff"
    assert dashboard.nav_buttons["console"].kwargs["text_color"] == "#8fa0ad"
    assert dashboard.page_title_lbl.kwargs["text"] == "Update"
    assert dashboard.update_left_card.kwargs["width"] == 600
    assert dashboard.update_left_card.kwargs["fg_color"] == "#ffffff"
    assert dashboard.update_left_card.kwargs["corner_radius"] == 14
    assert dashboard.update_state_card.kwargs["width"] == 340
    assert dashboard.update_failure_card.kwargs["width"] == 340
    assert dashboard.update_bar.height == 14
    assert dashboard.update_bar.frame.kwargs["fg_color"] == "#e2e8ee"
    assert dashboard.update_bar.fill.kwargs["fg_color"] == "#1f7a6b"
    for row in dashboard.update_step_rows:
        assert row.kwargs["width"] == 560
        assert row.kwargs["fg_color"] == "#f1f4f7"
        assert row.kwargs["corner_radius"] == 10
    assert design_b.LANGUAGE_SWITCH_WIDTH == 64
    assert dashboard.language_switch is not None
    # The rail is still 64 px and the update page has no embedded log console.
    assert dashboard.rail_frame.kwargs["width"] == 64
    assert dashboard.rail_frame.kwargs["fg_color"] == "#16212b"
    source = Path("client/app.py").read_text(encoding="utf-8")
    section = source.split("# 6b -- MISE À JOUR", 1)[1].split(
        "# 7 -- ESPACE PROPRIÉTAIRE", 1
    )[0]
    assert "CTkTextbox" not in section
    assert "log_box" not in section
    assert "Console" not in section


def test_update_screen_english_states_and_texts(monkeypatch, tmp_path):
    previous = i18n.get_language()
    i18n.set_language("en")
    try:
        dashboard = _design_dashboard(monkeypatch, tmp_path, [EDGE, CHROME])
        _available_view(dashboard)
        assert dashboard.update_pill.winfo_manager() == "pack"
        assert dashboard.update_pill_lbl.kwargs["text"] == "9.9.9 available"
        assert dashboard.update_caption_lbl.kwargs["text"] == "UPDATE AVAILABLE"
        assert dashboard.update_version_lbl.kwargs["text"] == "Version 9.9.9"
        assert (
            dashboard.update_line_lbl.kwargs["text"]
            == "Step 1 of 4 · Ready to download"
        )
        assert dashboard.update_percent_lbl.kwargs["text"] == "0%"
        assert dashboard.update_state_lbl.kwargs["text"] == "Update available"
        assert dashboard.update_failure_lbl.kwargs["text"] == (
            "Try again, or download 9.9.9 manually."
        )
        assert dashboard.update_screen_download_btn.kwargs["text"] == "Download 9.9.9"
        assert dashboard.update_now_btn.winfo_manager() == "pack"
        assert dashboard.update_now_btn.kwargs["text"] == "Update now"
        texts = [label.kwargs["text"] for label in dashboard.update_step_labels]
        assert texts[0] == "✓ Version check"
        assert texts[1] == "○ Downloading the update"
        assert texts[2] == "○ Installation"
        assert texts[3] == "○ Automatic restart"
        assert dashboard.update_step_labels[0].kwargs["text_color"] == "#1f7a6b"
        assert dashboard.update_step_labels[1].kwargs["text_color"] == "#5b6875"
        assert any(
            entry[2] == "update.screen.dont_close"
            and entry[0].kwargs.get("text") == "Do not close the app."
            for entry in dashboard._static_texts
        )

        dashboard._update_view.update(
            {
                "state": "downloading",
                "version": "9.9.9",
                "received": 45 * 1024 * 1024,
                "total": 65 * 1024 * 1024,
                "ratio": 45 / 65,
                "step": 2,
                "percent": 69,
                "error": "",
            }
        )
        dashboard._refresh_update_view()
        assert dashboard.update_caption_lbl.kwargs["text"] == "DOWNLOAD IN PROGRESS"
        assert (
            dashboard.update_line_lbl.kwargs["text"]
            == "Step 2 of 4 · 45 MB of 65 MB"
        )
        assert dashboard.update_percent_lbl.kwargs["text"] == "69%"
        assert abs(dashboard.update_bar._value - 45 / 65) < 1e-6
        assert dashboard.update_state_lbl.kwargs["text"] == "Downloading"
        assert dashboard.update_now_btn.winfo_manager() == ""
        texts = [label.kwargs["text"] for label in dashboard.update_step_labels]
        assert texts[0] == "✓ Version check"
        assert texts[1] == "… Downloading the update"
        assert texts[2] == "○ Installation"
        assert texts[3] == "○ Automatic restart"
        assert dashboard.update_step_labels[0].kwargs["text_color"] == "#1f7a6b"
        assert dashboard.update_step_labels[1].kwargs["text_color"] == "#16212b"
        assert dashboard.update_step_labels[2].kwargs["text_color"] == "#5b6875"

        dashboard._update_view.update({"state": "installing", "step": 3, "ratio": 1.0, "percent": 100})
        dashboard._refresh_update_view()
        assert dashboard.update_caption_lbl.kwargs["text"] == "INSTALLING"
        assert (
            dashboard.update_line_lbl.kwargs["text"]
            == "Step 3 of 4 · Installing the update"
        )
        assert dashboard.update_step_labels[2].kwargs["text_color"] == "#16212b"
        assert dashboard.update_step_labels[2].kwargs["text"].startswith("…")

        dashboard._update_view.update({"state": "restarting", "step": 4})
        dashboard._refresh_update_view()
        assert dashboard.update_caption_lbl.kwargs["text"] == "RESTARTING"
        assert dashboard.update_state_lbl.kwargs["text"] == "Restarting automatically"
        assert dashboard.update_step_labels[3].kwargs["text"].startswith("…")
        assert dashboard.update_step_labels[3].kwargs["text_color"] == "#16212b"

        dashboard._available_update = None
        dashboard._update_view.update(
            {
                "state": "up_to_date",
                "version": app.CURRENT_VERSION,
                "ratio": 0.0,
                "step": 1,
                "percent": 0,
            }
        )
        dashboard._refresh_update_view()
        assert dashboard.update_caption_lbl.kwargs["text"] == "UP TO DATE"
        assert (
            dashboard.update_state_lbl.kwargs["text"]
            == f"You have the latest version ({app.CURRENT_VERSION})"
        )
        assert dashboard.update_pill.winfo_manager() == ""

        dashboard._update_view.update(
            {
                "state": "failed",
                "version": "3.7.3",
                "error": "Network error",
            }
        )
        dashboard._refresh_update_view()
        assert dashboard.update_caption_lbl.kwargs["text"] == "UPDATE FAILED"
        assert dashboard.update_state_lbl.kwargs["text"] == "Update failed"
        assert dashboard.update_error_lbl.kwargs["text"] == "Network error"
        assert dashboard.update_error_lbl.winfo_manager() == "pack"
        assert dashboard.update_screen_download_btn.kwargs["text"] == "Download 3.7.3"
    finally:
        i18n.set_language(previous)


def test_update_screen_french_texts_match_approved_copy(monkeypatch, tmp_path):
    previous = i18n.get_language()
    i18n.set_language("fr")
    try:
        dashboard = _design_dashboard(monkeypatch, tmp_path, [EDGE, CHROME])
        _available_view(dashboard)
        assert dashboard.page_title_lbl.kwargs["text"] == "Mise à jour"
        assert dashboard.update_pill_lbl.kwargs["text"] == "9.9.9 disponible"
        assert dashboard.update_caption_lbl.kwargs["text"] == "MISE À JOUR DISPONIBLE"
        assert dashboard.update_now_btn.kwargs["text"] == "Mettre à jour maintenant"
        assert dashboard.update_state_lbl.kwargs["text"] == "Mise à jour disponible"
        assert dashboard.update_failure_lbl.kwargs["text"] == (
            "Réessaie, ou télécharge la 9.9.9 à la main."
        )
        assert (
            dashboard.update_screen_download_btn.kwargs["text"]
            == "Télécharger la 9.9.9"
        )
        assert i18n.translate("fr", "update.pill", version="3.7.3") == "3.7.3 disponible"
        assert (
            i18n.translate("fr", "update.screen.failure_body", version="3.7.3")
            == "Réessaie, ou télécharge la 3.7.3 à la main."
        )
        assert (
            i18n.translate("fr", "update.download_release", version="3.7.3")
            == "Télécharger la 3.7.3"
        )
        assert any(
            entry[2] == "update.screen.dont_close"
            and entry[0].kwargs.get("text") == "Ne ferme pas l'application."
            for entry in dashboard._static_texts
        )
        dashboard._update_view.update(
            {
                "state": "downloading",
                "version": "9.9.9",
                "received": 45 * 1024 * 1024,
                "total": 65 * 1024 * 1024,
                "ratio": 45 / 65,
                "step": 2,
                "percent": 69,
            }
        )
        dashboard._refresh_update_view()
        assert dashboard.update_caption_lbl.kwargs["text"] == "TÉLÉCHARGEMENT EN COURS"
        assert (
            dashboard.update_line_lbl.kwargs["text"]
            == "Étape 2 sur 4 · 45 Mo sur 65 Mo"
        )
        assert dashboard.update_percent_lbl.kwargs["text"] == "69 %"
        assert dashboard.update_state_lbl.kwargs["text"] == "Téléchargement en cours"
        labels = [label.kwargs["text"] for label in dashboard.update_step_labels]
        assert labels[0] == "✓ Vérification de la version"
        assert labels[1] == "… Téléchargement de la mise à jour"
        assert labels[2] == "○ Installation"
        assert labels[3] == "○ Redémarrage automatique"
        dashboard._available_update = None
        dashboard._update_view.update(
            {
                "state": "up_to_date",
                "version": app.CURRENT_VERSION,
                "ratio": 0.0,
                "step": 1,
            }
        )
        dashboard._refresh_update_view()
        assert (
            dashboard.update_state_lbl.kwargs["text"]
            == f"Tu as la dernière version ({app.CURRENT_VERSION})"
        )
        dashboard._update_view.update({"state": "failed", "error": "Erreur réseau"})
        dashboard._refresh_update_view()
        assert dashboard.update_state_lbl.kwargs["text"] == "Échec de la mise à jour"
        assert dashboard.update_error_lbl.kwargs["text"] == "Erreur réseau"
    finally:
        i18n.set_language(previous)


def test_update_screen_buttons_start_update_and_open_release(monkeypatch, tmp_path):
    dashboard = _design_dashboard(monkeypatch, tmp_path, [EDGE, CHROME])
    _bind_screen_methods(
        dashboard,
        "start_update_from_screen",
        "open_update_release_page",
        "on_update_press",
    )
    dashboard._update_locked = lambda: False
    dashboard._save_update_settings = lambda settings: None
    dashboard._save_settings_now = lambda: None
    dashboard.settings = state.normalise_settings({})
    started = []
    dashboard._begin_update_install = lambda manifest: started.append(manifest)
    _available_view(dashboard)
    dashboard.start_update_from_screen()
    assert [manifest["version"] for manifest in started] == ["9.9.9"]

    opened = []
    monkeypatch.setattr(app.webbrowser, "open", lambda url: opened.append(url))
    dashboard.open_update_release_page()
    assert opened and opened[0].startswith("https://github.com/adrien-h-hub/global-exam-mac")

    checks = []
    dashboard._available_update = None
    dashboard.check_for_updates = lambda: checks.append("checked")
    dashboard.on_update_press()
    assert dashboard.current_page == "update"
    assert checks == ["checked"]


def test_update_flow_uses_queue_poll_and_finishes_error_and_restart(monkeypatch):
    started = []

    class FakeThread:
        def __init__(self, target, daemon=False):
            self.target = target
            self.daemon = daemon

        def start(self):
            started.append(self.target)

    monkeypatch.setattr(app.threading, "Thread", FakeThread)
    dashboard = update_dashboard()
    bind_update_methods(
        dashboard,
        "_reset_update_button",
        "_update_locked",
        "_begin_update_install",
        "_install_update",
        "_poll_update_events",
        "_apply_update_progress",
        "_update_step",
        "_update_ready",
        "_update_failed",
        "_finish_update_restart",
        "_wait_for_update_idle",
        "_show_update_progress",
        "_hide_update_progress",
        "on_close",
    )
    dashboard._update_view = {
        "state": "idle",
        "version": app.CURRENT_VERSION,
        "ratio": 0.0,
        "received": 0,
        "total": 0,
        "step": 1,
        "error": "",
        "percent": 0,
    }
    app.GlobalExamDashboard._begin_update_install(
        dashboard, {"version": "9.9.9"}
    )
    assert started and started[0].__func__ is app.GlobalExamDashboard._install_update
    assert dashboard.after_calls[-1][0] == 100
    assert dashboard.after_calls[-1][1].__func__ is app.GlobalExamDashboard._poll_update_events
    events = dashboard._update_events
    events.put(("progress", (45 * 1024 * 1024, 65 * 1024 * 1024)))
    events.put(("step", ("verified", {"version": "9.9.9", "name": "x.zip"})))
    events.put(("step", ("helper_started", {"version": "9.9.9", "helper": "x.ps1"})))
    events.put(
        (
            "ready",
            (
                {
                    "version": "9.9.9",
                    "staged": "/tmp/Global Exam Bot.exe",
                    "helper": "/tmp/apply-update.ps1",
                },
            ),
        )
    )
    app.GlobalExamDashboard._poll_update_events(dashboard)
    assert dashboard._update_events is None
    assert dashboard._update_view["state"] == "restarting"
    assert dashboard._update_view["step"] == 4
    assert any("45" in line and "65" in line for line in dashboard.logs)
    assert any("SHA-256 verified" in line for line in dashboard.logs)
    assert any("Update helper started" in line for line in dashboard.logs)
    assert any("Restarting to apply v9.9.9" in line for line in dashboard.logs)
    assert any(
        call[0] == 300 and getattr(call[1], "__func__", None)
        is app.GlobalExamDashboard.on_close
        for call in dashboard.after_calls
    )

    # An error event is handled on the Tk thread with the exact detail.
    dashboard2 = update_dashboard()
    bind_update_methods(
        dashboard2,
        "_reset_update_button",
        "_update_locked",
        "_begin_update_install",
        "_install_update",
        "_poll_update_events",
        "_apply_update_progress",
        "_update_step",
        "_update_ready",
        "_update_failed",
        "_show_update_progress",
        "_hide_update_progress",
    )
    app.GlobalExamDashboard._begin_update_install(
        dashboard2, {"version": "9.9.9"}
    )
    dashboard2._update_events.put(("error", ("network unreachable", "download")))
    app.GlobalExamDashboard._poll_update_events(dashboard2)
    assert dashboard2._update_installing is False
    assert dashboard2._update_events is None
    assert any("network unreachable" in line for line in dashboard2.logs)


def test_check_update_result_shows_helper_detail_and_download_button(monkeypatch, tmp_path):
    dashboard = _design_dashboard(monkeypatch, tmp_path, [EDGE, CHROME])
    _bind_screen_methods(
        dashboard,
        "_check_update_result",
        "_show_update_progress",
        "_hide_update_progress",
        "_reset_update_button",
    )
    dashboard._available_update = None
    warnings = []
    monkeypatch.setattr(
        app,
        "read_update_result",
        lambda path: {
            "status": "failed",
            "version": "9.9.9",
            "target": "C:/Global Exam Bot.exe",
            "detail": "the app did not close",
            "download_url": "https://example.invalid/download",
        },
    )
    monkeypatch.setattr(app, "clear_update_result", lambda path: True)
    monkeypatch.setattr(
        app.tk_messagebox,
        "showwarning",
        lambda title, body, **kwargs: warnings.append((title, body)),
    )
    app.GlobalExamDashboard._check_update_result(dashboard)
    assert warnings
    assert "the app did not close" in warnings[0][1]
    assert "Reason:" in warnings[0][1]
    assert dashboard.current_page == "update"
    assert dashboard._update_view["state"] == "failed"
    assert "the app did not close" in dashboard._update_view["error"]
    assert dashboard.update_state_lbl.kwargs["text"] == "Update failed"
    assert dashboard.update_screen_download_btn.kwargs["text"] == "Download 9.9.9"
    assert dashboard.update_error_lbl.winfo_manager() == "pack"


def test_update_exit_watchdog_forces_process_exit(monkeypatch):
    created = []

    class FakeThread:
        def __init__(self, target, daemon=False):
            self.target = target
            self.daemon = daemon
            created.append(self)

        def start(self):
            pass

    exits = []
    monkeypatch.setattr(app.threading, "Thread", FakeThread)
    monkeypatch.setattr(app.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(app.os, "_exit", lambda code: exits.append(code))
    monkeypatch.setattr(app.config, "emit", lambda message: None)

    class FakeTk(tk.Tk):
        def __init__(self):
            # An uninitialised Tk raises RecursionError from __getattr__ when
            # an attribute is missing; a real root always has its Tcl object.
            self.tk = types.SimpleNamespace()

    dashboard = FakeTk()
    app.GlobalExamDashboard._start_update_exit_watchdog(dashboard)
    assert len(created) == 1
    assert created[0].daemon is True
    created[0].target()
    assert exits == [0]

    # A fake test dashboard is never killed by the watchdog.
    created.clear()
    plain = types.SimpleNamespace(_update_exit_started=False)
    app.GlobalExamDashboard._start_update_exit_watchdog(plain)
    assert created == []


def test_windows_helper_spawn_is_fully_hidden(monkeypatch, tmp_path):
    captured = {}

    def fake_spawn(argv, **kwargs):
        captured["argv"] = argv
        captured["kwargs"] = kwargs
        return types.SimpleNamespace(pid=42)

    launcher.apply_update(
        str(tmp_path / "staged.exe"),
        str(tmp_path / "Global Exam Bot.exe"),
        parent_pid=123,
        workdir=str(tmp_path),
        spawn=fake_spawn,
        is_windows=True,
        expected_version="3.7.3",
        result_path=str(tmp_path / "result.json"),
    )
    argv = captured["argv"]
    kwargs = captured["kwargs"]
    assert argv[0] == "powershell"
    assert argv[:2] == ["powershell", "-NoProfile"]
    assert "-NonInteractive" in argv
    assert "-WindowStyle" in argv and argv[argv.index("-WindowStyle") + 1] == "Hidden"
    assert "-ExecutionPolicy" in argv and "Bypass" in argv
    assert argv[-2] == "-File" and argv[-1].endswith("apply-update.ps1")
    assert kwargs["stdin"] == subprocess.DEVNULL
    assert kwargs["stdout"] == subprocess.DEVNULL
    assert kwargs["stderr"] == subprocess.DEVNULL
    assert kwargs["close_fds"] is True
    assert kwargs["creationflags"] & proc.CREATE_NO_WINDOW
    assert kwargs["creationflags"] & proc.CREATE_NEW_PROCESS_GROUP
    assert kwargs["startupinfo"].wShowWindow == proc.SW_HIDE
    assert kwargs["startupinfo"].dwFlags & proc.STARTF_USESHOWWINDOW


def test_windows_helper_script_waits_restarts_and_reports_failures(tmp_path):
    source = str(tmp_path / "staged" / "Global Exam Bot.exe")
    target = str(tmp_path / "install" / "Global Exam Bot.exe")
    result = str(tmp_path / "result.json")
    helper_dir = str(tmp_path / "helper")
    script = launcher.build_windows_helper_script(
        source,
        target,
        4321,
        relaunch=True,
        backup=True,
        workdir=helper_dir,
        expected_version="3.7.3",
        result_path=result,
    )
    assert "[Console]" not in script
    assert "AddSeconds(180)" in script
    assert "Get-Process -Id 4321" in script
    assert "Write-OrbitUpdateResult 'failed' 'the app did not close'" in script
    assert (
        "Write-OrbitUpdateResult 'failed' ('could not replace the installed file: ' + $copyError)"
        in script
    )
    assert "Write-OrbitUpdateResult 'failed' ('could not start the new version: ' + $_.Exception.Message)" in script
    assert "Start-Process -FilePath" in script
    assert "-WorkingDirectory" in script
    assert "-PassThru" in script
    assert "Write-OrbitUpdateResult 'success'" in script
    assert script.index("Write-OrbitUpdateResult 'success'") < script.index(
        "-PassThru"
    )
    assert "Copy-Item -LiteralPath" in script
    assert target.replace("'", "''") in script
    assert "Set-Content -LiteralPath" in script
    assert ".version" in script


def test_update_tab_i18n_has_no_missing_keys():
    assert i18n.missing_keys("fr") == set()
    for language in ("en", "fr"):
        catalog = i18n.CATALOG[language]
        for key in (
            "nav.update",
            "update.pill",
            "update.screen.state.up_to_date",
            "update.screen.failure_body",
            "update.screen.line",
        ):
            assert key in catalog, (language, key)
        assert "{" not in i18n.translate(
            language, "update.screen.failure_body", version="3.7.3"
        )
    assert i18n.placeholders(
        i18n.CATALOG["fr"]["update.screen.state.up_to_date"]
    ) == i18n.placeholders(i18n.CATALOG["en"]["update.screen.state.up_to_date"])
    assert i18n.placeholders(
        i18n.CATALOG["fr"]["update.screen.line"]
    ) == i18n.placeholders(i18n.CATALOG["en"]["update.screen.line"])
