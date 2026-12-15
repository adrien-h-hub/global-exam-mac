"""Checks for the approved 3.7.2 interface changes."""

import importlib.util
import subprocess
import sys
import types
from pathlib import Path

from client import app
from client.orbit import auth, i18n, pacing, plans, proc, state
from client.tests.test_app import (
    FUTURE_MANIFEST,
    bind_update_methods,
    update_dashboard,
)
from client.tests.test_dashboard_build import (
    FakeCtk,
    FakeWidget,
    _bind,
    _dialog_dashboard,
)


def test_discount_ui_strings_and_client_calls_are_gone(monkeypatch):
    monkeypatch.setattr(app, "ctk", FakeCtk)
    monkeypatch.setattr(app, "BrandMark", FakeWidget)
    for catalog in i18n.CATALOG.values():
        assert not any("discount" in key for key in catalog)
        values = " ".join(str(value) for value in catalog.values()).lower()
        for phrase in (
            "apply code",
            "applique le code",
            "code de réduction",
            "discount code",
            "discount.",
        ):
            assert phrase not in values
    source = Path("client/app.py").read_text(encoding="utf-8")
    assert "discount" not in source.lower()
    assert "redeem_discount_code" not in source
    assert not hasattr(auth, "redeem_discount_code")
    assert not hasattr(plans, "discount_validity")
    assert not hasattr(app.LoginWindow, "apply_discount_code")
    login = types.SimpleNamespace(
        appearance="light",
        version="3.7.0",
        platform_name="macOS",
        session=types.SimpleNamespace(load=lambda: {}),
        configure=lambda **kwargs: None,
    )
    for name in (
        "toggle_password_visibility",
        "verify_license",
        "open_account_request",
        "activate_device",
        "open_renew_url",
    ):
        setattr(login, name, lambda *args, **kwargs: None)
    _bind(login, "_build_ui", app.LoginWindow)
    app.LoginWindow._build_ui(login)
    assert not hasattr(login, "discount_entry")
    assert not hasattr(login, "discount_btn")


def test_one_update_control_lives_in_the_header_only():
    source = Path("client/app.py").read_text(encoding="utf-8")
    assert source.count("command=self.on_update_press") == 1
    assert "tools.updates" not in source
    assert not hasattr(app.GlobalExamDashboard, "_install_menu")

    dashboard = update_dashboard()
    bind_update_methods(
        dashboard,
        "_update_button_width",
        "_reset_update_button",
        "_update_checked",
        "_update_locked",
        "_set_update_button_available",
    )
    app.GlobalExamDashboard._reset_update_button(dashboard)
    assert dashboard.update_btn.kwargs["state"] == "normal"
    assert dashboard.update_btn.kwargs["text"] == f"Version {app.CURRENT_VERSION}"
    version_width = dashboard.update_btn.kwargs["width"]

    prompts = []
    dashboard._update_prompt_choice = lambda version, notes="": prompts.append(version) or "later"
    app.GlobalExamDashboard._update_checked(dashboard, dict(FUTURE_MANIFEST), silent=True)
    assert prompts == ["9.9.9"]
    assert dashboard.update_btn.kwargs["state"] == "normal"
    assert dashboard.update_btn.kwargs["text"] == "Update 9.9.9"
    assert dashboard.update_btn.kwargs["width"] == version_width
    assert dashboard.update_btn.kwargs["text_color"] == app.ui.design_b_style()["accent"]
    assert dashboard._available_update["version"] == "9.9.9"


def test_pressing_the_update_button_reopens_the_popup_even_after_snooze():
    dashboard = update_dashboard()
    bind_update_methods(
        dashboard,
        "_update_button_width",
        "_update_locked",
        "on_update_press",
    )
    dashboard._available_update = dict(FUTURE_MANIFEST)
    dashboard.settings = state.normalise_settings(
        {"update_snooze_version": "9.9.9", "update_snooze_until": 9999999999}
    )
    prompts = []
    answers = iter(["later", "now"])
    dashboard._update_prompt_choice = (
        lambda version, notes="": prompts.append(version) or next(answers)
    )
    began = []
    dashboard._begin_update_install = lambda manifest: began.append(manifest)
    app.GlobalExamDashboard.on_update_press(dashboard)
    app.GlobalExamDashboard.on_update_press(dashboard)
    assert prompts == ["9.9.9", "9.9.9"]
    assert len(began) == 1
    assert began[0]["version"] == "9.9.9"


def test_no_menu_bar_or_menu_keys_remain():
    assert not hasattr(app.GlobalExamDashboard, "_install_menu")
    assert not hasattr(app.ui, "menu_spec")
    assert not hasattr(app.ui, "build_menu")
    for catalog in i18n.CATALOG.values():
        assert not any(key.startswith("menu.") for key in catalog)
    source = Path("client/app.py").read_text(encoding="utf-8")
    assert "ui.build_menu(" not in source
    assert "ui.menu_spec(" not in source
    assert "self.configure(menu=" not in source


def test_left_column_holds_every_action_and_owner_panel(monkeypatch):
    dashboard = _dialog_dashboard(monkeypatch)
    recorded = []
    dashboard._dialog_button = (
        lambda parent, key, command, **kwargs: recorded.append(key) or FakeWidget()
    )
    app.GlobalExamDashboard.open_preferences(dashboard)
    assert {
        "prefs.history",
        "prefs.setup",
        "prefs.devices",
        "prefs.restart",
        "prefs.click_test",
        "prefs.rollback",
        "prefs.about",
        "prefs.support_report",
        "prefs.open_data",
    } <= set(recorded)
    for key in ("nav.activities", "nav.settings", "nav.owner"):
        assert key in i18n.CATALOG["en"]
        assert key in i18n.CATALOG["fr"]
    assert not hasattr(app.GlobalExamDashboard, "_install_menu")
    assert Path("client/app.py").read_text(encoding="utf-8").find("self.owner_btn") != -1


def test_language_switch_and_controls_have_fixed_widths_across_languages(monkeypatch):
    assert app.LanguageSwitch.HALF_WIDTH == 32
    assert app.LanguageSwitch.TOTAL_WIDTH == 64
    source = Path("client/app.py").read_text(encoding="utf-8")
    switch_source = source.split("class LanguageSwitch", 1)[1].split(
        "class StatusBadge", 1
    )[0]
    assert "width=self.TOTAL_WIDTH" in switch_source
    assert "pack_propagate(False)" in switch_source
    assert "width=self.HALF_WIDTH" in switch_source
    assert "width=25" not in switch_source

    dummy = types.SimpleNamespace(
        _tool_width=lambda text: app.GlobalExamDashboard._tool_width(None, text),
        _tool_buttons=[],
    )
    for name in ("_stable_tool_width", "_stable_button_width", "_update_button_width", "_fit_tool_widths"):
        setattr(dummy, name, types.MethodType(getattr(app.GlobalExamDashboard, name), dummy))
    width_tool = dummy._stable_tool_width("nav.activities")
    width_update = dummy._update_button_width()
    width_rollback = dummy._stable_button_width("prefs.rollback", minimum=124, padding=24)
    button = FakeWidget()
    dummy._tool_buttons = [(button, "nav.activities")]
    dummy._fit_tool_widths()
    before = button.kwargs["width"]
    previous = i18n.get_language()
    try:
        i18n.set_language("en")
        dummy._fit_tool_widths()
        en_width = button.kwargs["width"]
        i18n.set_language("fr")
        dummy._fit_tool_widths()
        fr_width = button.kwargs["width"]
    finally:
        i18n.set_language(previous)
    assert en_width == fr_width == before == width_tool
    assert width_update > 0
    assert width_rollback > 0


def _question_dashboard():
    class Slider:
        def __init__(self, value):
            self.value = value

        def get(self):
            return self.value

    dashboard = types.SimpleNamespace(
        appearance="light",
        settings=state.normalise_settings({}),
        question_count=20,
        rhythm_name="normal",
        question_buttons={code: FakeWidget() for code in ("short", "normal", "all")},
        question_custom_btn=FakeWidget(),
        question_custom_row=FakeWidget(),
        question_custom_entry=FakeWidget(),
        question_custom_msg=FakeWidget(),
        _themed_buttons=[],
        _initialising_settings=False,
        act_slider=Slider(5),
        time_slider=Slider(15),
        acc_slider=Slider(85),
        auto_chain_switch=types.SimpleNamespace(get=lambda: 1),
        bot=types.SimpleNamespace(
            current_total_questions=30,
            time_per_activity_mins=15,
            running=False,
        ),
        saved=0,
    )
    dashboard._tr = lambda key, **kwargs: i18n.t(key, **kwargs)
    dashboard._refresh_estimate = lambda: None
    dashboard._refresh_next_step = lambda: None
    dashboard._schedule_settings_save = lambda: setattr(
        dashboard, "saved", dashboard.saved + 1
    )
    for name in (
        "_sync_question_buttons",
        "_store_question_choice",
        "on_questions_change",
        "toggle_custom_questions",
        "save_custom_questions",
        "_current_settings",
        "_estimated_remaining",
    ):
        setattr(
            dashboard,
            name,
            types.MethodType(getattr(app.GlobalExamDashboard, name), dashboard),
        )
    return dashboard


def test_question_buttons_default_normal_and_fixed_widths():
    assert state.SETTINGS_DEFAULTS["questions"] == 20
    assert state.QUESTION_CHOICES == {"short": 10, "normal": 20, "all": 0}
    expected = {
        "en": ("Short · 10", "Normal · 20", "Full exam"),
        "fr": ("Court · 10", "Normal · 20", "Tout l'examen"),
    }
    for language, labels in expected.items():
        for code, label in zip(("short", "normal", "all"), labels):
            assert i18n.translate(language, "questions." + code) == label
    dashboard = _question_dashboard()
    dashboard._sync_question_buttons()
    assert dashboard.question_count == 20
    normal = dashboard.question_buttons["normal"].kwargs
    assert normal["fg_color"] == app.ui.button_style("primary", "light")["fg_color"]
    assert app.GlobalExamDashboard._build_ui is not None


def test_question_choice_custom_field_and_estimate_update():
    dashboard = _question_dashboard()
    app.GlobalExamDashboard.on_questions_change(dashboard, 10)
    assert dashboard.question_count == 10
    assert dashboard.settings["questions"] == 10
    assert dashboard.saved >= 1
    app.GlobalExamDashboard.on_questions_change(dashboard, 0)
    assert dashboard.question_count == 0
    assert dashboard.settings["questions"] == 0

    app.GlobalExamDashboard.toggle_custom_questions(dashboard)
    assert dashboard.question_custom_row.manager == "pack"
    dashboard.question_custom_entry.set("15")
    app.GlobalExamDashboard.save_custom_questions(dashboard)
    assert dashboard.question_count == 15
    assert dashboard.settings["questions"] == 15
    assert dashboard.question_custom_row.manager == ""

    before = dashboard.question_count
    dashboard.question_custom_entry.set("0")
    app.GlobalExamDashboard.toggle_custom_questions(dashboard)
    dashboard.question_custom_entry.set("0")
    app.GlobalExamDashboard.save_custom_questions(dashboard)
    assert dashboard.question_count == before
    assert dashboard.question_custom_msg.kwargs["text"] == i18n.t("questions.invalid")

    pause = pacing.average_pause("normal")
    dashboard.question_count = 10
    eta_short = app.GlobalExamDashboard._estimated_remaining(dashboard, 1, 0)
    dashboard.question_count = 20
    eta_normal = app.GlobalExamDashboard._estimated_remaining(dashboard, 1, 0)
    dashboard.question_count = 0
    eta_all = app.GlobalExamDashboard._estimated_remaining(dashboard, 1, 0)
    assert eta_short == int(round(15 * 60 + pause * 10))
    assert eta_normal == int(round(15 * 60 + pause * 20))
    assert eta_all == int(round(15 * 60 + pause * 30))
    assert eta_short < eta_normal < eta_all


def test_hidden_subprocess_helper_hides_windows_children():
    windows = proc.hidden_kwargs(is_windows=True)
    assert windows["creationflags"] & proc.CREATE_NO_WINDOW
    assert windows["startupinfo"].wShowWindow == proc.SW_HIDE
    assert windows["startupinfo"].dwFlags & proc.STARTF_USESHOWWINDOW
    detached = proc.detached_kwargs(is_windows=True)
    assert detached["creationflags"] & proc.CREATE_NO_WINDOW
    assert detached["creationflags"] & proc.CREATE_NEW_PROCESS_GROUP
    assert detached["startupinfo"].wShowWindow == proc.SW_HIDE
    assert proc.hidden_kwargs(is_windows=False) == {}


def test_launcher_and_helpers_never_request_a_visible_console(monkeypatch, tmp_path):
    from client import launcher as updater

    assert "DETACHED_PROCESS" not in Path("client/launcher.py").read_text(encoding="utf-8")
    assert "DETACHED_PROCESS" not in Path("launcher.py").read_text(encoding="utf-8")
    assert "DETACHED_PROCESS" not in Path("scripts/gist_installer.py").read_text(
        encoding="utf-8"
    )

    captured = {}

    def fake_spawn(argv, **kwargs):
        captured["argv"] = argv
        captured["kwargs"] = kwargs
        return types.SimpleNamespace(pid=1)

    updater.apply_update(
        "/tmp/staged.app",
        "/tmp/target.app",
        parent_pid=123,
        workdir=str(tmp_path),
        spawn=fake_spawn,
        is_windows=True,
    )
    assert captured["kwargs"]["creationflags"] & proc.CREATE_NO_WINDOW
    assert captured["kwargs"]["startupinfo"].wShowWindow == proc.SW_HIDE

    captured.clear()
    updater.apply_update(
        "/tmp/staged.app",
        "/tmp/target.app",
        parent_pid=123,
        workdir=str(tmp_path),
        spawn=fake_spawn,
        is_windows=False,
    )
    assert captured["kwargs"]["start_new_session"] is True
    assert captured["kwargs"]["stdout"] == subprocess.DEVNULL
    assert captured["kwargs"]["stderr"] == subprocess.DEVNULL

    spec = importlib.util.spec_from_file_location("root_launcher_372", "launcher.py")
    root = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(root)
    monkeypatch.setattr(root.platform, "system", lambda: "Windows")
    root_kwargs = root._hidden_kwargs(detached=True)
    assert root_kwargs["creationflags"] & proc.CREATE_NO_WINDOW
    assert root_kwargs["startupinfo"].wShowWindow == proc.SW_HIDE
    spawned = []

    def fake_popen(argv, **kwargs):
        spawned.append((argv, kwargs))
        return types.SimpleNamespace(pid=1)

    monkeypatch.setattr(root.subprocess, "Popen", fake_popen)
    root.start_app("C:/Global Exam Bot.exe")
    assert spawned
    assert spawned[0][1]["creationflags"] & proc.CREATE_NO_WINDOW

    for path in (
        ".github/workflows/build-releases.yml",
        ".github/workflows/build-launcher.yml",
        "scripts/build_windows.py",
    ):
        assert "--windowed" in Path(path).read_text(encoding="utf-8")


def test_engine_chromium_download_is_hidden_on_windows(monkeypatch):
    from client.orbit import engine

    captured = {}

    def runner(argv, **kwargs):
        captured.update(kwargs)
        return types.SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(engine, "playwright_driver_command", lambda: ["node", "cli.js"])
    monkeypatch.setattr(sys, "platform", "win32")
    assert engine.install_playwright_chromium(lambda message: None, runner=runner) is True
    assert captured["creationflags"] & proc.CREATE_NO_WINDOW
    assert captured["startupinfo"].wShowWindow == proc.SW_HIDE
