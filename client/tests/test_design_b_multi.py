"""Design B layout checks and two-account multi-mode checks."""

import types
from datetime import datetime, timedelta, timezone
from pathlib import Path

from client import app
from client.orbit import design as design_b
from client.orbit import history, i18n, multi as multi_mode, state
from client.tests.test_dashboard_build import (
    FakeCtk,
    FakeWidget,
    _bind,
)


class FakeCanvas(FakeWidget):
    def __init__(self, width=600, height=196):
        super().__init__()
        self.width = width
        self.height = height
        self.items = []

    def delete(self, *args):
        self.items.clear()

    def winfo_width(self):
        return self.width

    def winfo_height(self):
        return self.height

    def create_line(self, *args, **kwargs):
        self.items.append(("line", args, kwargs))
        return len(self.items)

    def create_rectangle(self, *args, **kwargs):
        self.items.append(("rectangle", args, kwargs))
        return len(self.items)

    def create_text(self, *args, **kwargs):
        self.items.append(("text", args, kwargs))
        return len(self.items)


def candidate(name, executable=""):
    return types.SimpleNamespace(
        name=name, executable_path=executable or f"/bin/{name}", kind="path"
    )


EDGE = candidate("Microsoft Edge")
CHROME = candidate("Google Chrome")


def _design_dashboard(monkeypatch, tmp_path, installed, entries=None, owner=False):
    monkeypatch.setattr(app, "ctk", FakeCtk)
    monkeypatch.setattr(app, "BrandMark", FakeWidget)
    monkeypatch.setattr(app, "OrbitDial", FakeWidget)
    monkeypatch.setattr(app, "StatusBadge", FakeWidget)
    monkeypatch.setattr(app, "LanguageSwitch", FakeWidget)
    monkeypatch.setattr(app, "detect_installed_browsers", lambda: list(installed))
    monkeypatch.setattr(app, "playwright_chromium_installed", lambda: False)
    monkeypatch.setattr(app.config, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(app.config, "HISTORY_PATH", str(tmp_path / "history.jsonl"))
    monkeypatch.setattr(app.config, "BATCH_STATE_PATH", str(tmp_path / "batch.json"))
    dashboard = types.SimpleNamespace(
        appearance="light",
        version="3.7.3",
        platform_name="macOS",
        db_status=True,
        _closed=False,
        _onboarded=True,
        _setup_window=None,
        _prefs_window=None,
        _history_window=None,
        settings=state.normalise_settings({}),
        _full_size=(1120, 760),
        _log_box_height=120,
        _update_view={
            "state": "idle",
            "version": app.CURRENT_VERSION,
            "ratio": 0.0,
            "received": 0,
            "total": 0,
            "step": 1,
            "error": "",
            "percent": 0,
        },
        _available_update=None,
        _update_checking=False,
        _update_installing=False,
        _update_restart_pending=False,
        _updating_version="",
        _update_release_url=app.RELEASE_PAGE_URL,
        _update_logged_percent=None,
        _update_step_sha_logged=False,
        _update_step_helper_logged=False,
        _update_events=None,
        _update_poll_job=None,
        _static_texts=[],
        _themed_buttons=[],
        _tool_buttons=[],
        license_data={"is_owner": True} if owner else {},
        bot=types.SimpleNamespace(
            authorized_email="test@example.com",
            running=False,
            browser_ready=False,
            engine_error=None,
            engine_alive=False,
            target_activities=5,
            target_accuracy=85,
            time_per_activity_mins=15,
            completed_activities=0,
            answers_given=0,
            score_correct=0,
            score_total=0,
            score_available=False,
            batch_id="",
            restart_count=0,
            reset_for_restart=lambda: None,
            set_rhythm=lambda value: None,
        ),
        config=app.config,
        history=app.history,
        health=app.health,
        ui=app.ui,
        i18n=app.i18n,
        ctk=FakeCtk,
        append_log=lambda *args: None,
    )
    dashboard.configure = lambda **kwargs: None
    dashboard._tr = lambda key, **kwargs: i18n.t(key, **kwargs)
    dashboard._history_entries = lambda: list(entries or [])
    for name in (
        "_static",
        "_button",
        "_tool_button",
        "_tool_width",
        "_stable_tool_width",
        "_stable_button_width",
        "_update_button_width",
        "_preset_display",
        "_preset_menu_values",
        "_short_licence",
        "_fit_hero_wraps",
        "open_devices",
        "open_renew_url",
        "_sync_rhythm_buttons",
        "_sync_question_buttons",
        "_reset_update_button",
        "_refresh_update_view",
        "_refresh_update_pill",
        "_update_locked",
        "_build_next_step_card",
        "show_page",
        "_sync_nav_icons",
        "open_console",
        "open_activities",
        "open_multi_mode",
        "_refresh_activity_rows",
        "toggle_activity",
        "save_activities",
        "_refresh_history_page",
        "_draw_history_chart",
        "_history_canvas",
        "_refresh_history_window",
        "open_history",
        "open_preferences",
        "_multi_status",
        "_refresh_multi_state",
        "_configure_multi_account_bot",
        "_configure_multi_batch",
        "_launch_multi_browser",
        "activate_multi_mode",
        "disable_multi_mode",
        "open_multi_account",
        "confirm_multi_login",
        "_multi_open_download",
        "_start_multi_account_two",
        "_update_prompt_choice",
        "_update_auto_start_label",
        "_is_owner_account",
        "_owner_refresh_tab_counts",
        "_owner_update_tab_labels",
        "_owner_select_tab",
        "_owner_action_button",
        "open_owner_panel",
        "_owner_render_requests",
        "_owner_render_licences",
        "_owner_render_tickets",
        "_owner_set_status",
        "_owner_clear_cards",
        "_owner_plan_label",
        "_owner_status_label",
    ):
        _bind(dashboard, name)
    for name in (
        "on_questions_change",
        "toggle_custom_questions",
        "save_custom_questions",
        "on_settings_change",
        "on_preset_change",
        "on_language_toggle",
        "start_bot",
        "stop_bot",
        "copy_log",
        "check_for_updates",
        "on_update_press",
        "export_support_bundle",
        "open_setup_check",
        "restart_engine",
        "test_validation_click",
        "_next_step_primary",
        "_next_step_repair",
        "on_preferences_toggle",
        "on_update_source_change",
        "_save_settings_now",
        "_start_background_thread",
        "rollback_app",
        "show_about",
        "_open_data_folder",
        "export_history",
        "clear_history",
        "_refresh_next_step",
    ):
        setattr(dashboard, name, lambda *args, **kwargs: None)
    dashboard._sync_action_buttons = lambda: None
    app.GlobalExamDashboard._build_ui(dashboard)
    return dashboard


def test_design_b_layout_constants_and_colors():
    assert design_b.STRIP_WIDTH == 64
    assert design_b.RAIL_WIDTH == 64
    assert design_b.SIDEBAR_WIDTH == 64
    assert design_b.STRIP_PADDING == 14
    assert design_b.STRIP_GAP == 16
    assert design_b.PAGE_PADDING == 24
    assert design_b.CARD_RADIUS == 14
    assert design_b.LOGIN_CARD_WIDTH == 520
    assert design_b.CONSOLE_LEFT_WIDTH == 600
    assert design_b.CONSOLE_RIGHT_WIDTH == 340
    assert design_b.ACTIVITIES_ROW_WIDTH == 640
    assert design_b.SETTINGS_CARD_WIDTH == 640
    assert design_b.HISTORY_STAT_WIDTH == 200
    assert design_b.HISTORY_CHART_WIDTH == 640
    assert design_b.MULTI_CARD_WIDTH == 600
    assert design_b.OWNER_CARD_WIDTH == 600
    assert design_b.UPDATE_LEFT_WIDTH == 600
    assert design_b.UPDATE_RIGHT_WIDTH == 340
    assert design_b.UPDATE_ROW_GAP == 16
    assert design_b.UPDATE_STEP_ROW_WIDTH == 560
    assert design_b.UPDATE_BAR_HEIGHT == 14
    assert design_b.QUESTION_BUTTON_WIDTH == 170
    assert design_b.RHYTHM_BUTTON_WIDTH == 180
    assert design_b.LANGUAGE_SWITCH_WIDTH == 64
    assert design_b.LANGUAGE_HALF_WIDTH == 32
    assert app.LanguageSwitch.TOTAL_WIDTH == 64
    assert app.LanguageSwitch.HALF_WIDTH == 32
    assert design_b.BG == "#eef1f4"
    assert design_b.STRIP == "#16212b"
    assert design_b.CARD == "#ffffff"
    assert design_b.INK == "#16212b"
    assert design_b.MUTED == "#5b6875"
    assert design_b.SOFT == "#e2e8ee"
    assert design_b.ACCENT == "#1f7a6b"
    assert design_b.STRIP_MUTED == "#8fa0ad"
    assert design_b.STRIP_ORANGE == "#f2a93b"
    style = app.ui.design_b_style()
    assert style["bg"] == "#eef1f4"
    assert style["surface"] == "#ffffff"
    assert style["accent"] == "#1f7a6b"


def test_dashboard_uses_grid_widths_and_rail_icons(monkeypatch, tmp_path):
    dashboard = _design_dashboard(monkeypatch, tmp_path, [EDGE, CHROME])
    assert dashboard.rail_frame.kwargs["width"] == 64
    assert dashboard.rail_frame.kwargs["fg_color"] == "#16212b"
    assert dashboard.rail_logo.kwargs["text"] == "O"
    assert dashboard.rail_logo.kwargs["text_color"] == "#f2a93b"
    assert dashboard.nav_buttons["console"].kwargs["text"] == "▣"
    assert dashboard.nav_buttons["activities"].kwargs["text"] == "☰"
    assert dashboard.nav_buttons["settings"].kwargs["text"] == "⚙"
    assert dashboard.nav_buttons["history"].kwargs["text"] == "◷"
    assert dashboard.nav_buttons["multi"].kwargs["text"] == "⧉"
    assert dashboard.nav_buttons["update"].kwargs["text"] == "↻"
    assert dashboard.owner_btn is not None
    assert dashboard.owner_btn.winfo_manager() == ""
    assert dashboard.questions_frame.kwargs["width"] == 600
    assert dashboard.questions_frame.kwargs["corner_radius"] == 14
    assert dashboard.etat_card.kwargs["width"] == 340
    assert dashboard.licence_card.kwargs["width"] == 340
    assert dashboard.activity_rows_frame.kwargs["width"] == 640
    assert dashboard.plan_frame.kwargs["width"] == 640
    assert dashboard.history_chart_card.kwargs["width"] == 640
    assert all(card.kwargs["width"] == 200 for card in dashboard.history_stat_cards)
    assert dashboard.multi_card.kwargs["width"] == 600
    assert dashboard.owner_card.kwargs["width"] == 600
    assert dashboard.update_left_card.kwargs["width"] == 600
    assert dashboard.update_state_card.kwargs["width"] == 340
    assert dashboard.update_failure_card.kwargs["width"] == 340
    assert all(row.kwargs["width"] == 560 for row in dashboard.update_step_rows)
    assert dashboard.update_bar.height == design_b.UPDATE_BAR_HEIGHT
    assert dashboard.update_bar.frame.kwargs["fg_color"] == design_b.SOFT
    assert dashboard.update_bar.fill.kwargs["fg_color"] == design_b.ACCENT
    assert design_b.LANGUAGE_SWITCH_WIDTH == 64
    for button in dashboard.question_buttons.values():
        assert button.kwargs["width"] == 170
    for button in dashboard.rhythm_buttons.values():
        assert button.kwargs["width"] == 180
    assert dashboard.multi_enable_btn.kwargs["width"] == 260
    # Active icon is white, the other icons are the muted strip colour.
    assert dashboard.nav_buttons["console"].kwargs["text_color"] == "#ffffff"
    assert dashboard.nav_buttons["activities"].kwargs["text_color"] == "#8fa0ad"
    dashboard.show_page("activities")
    assert dashboard.nav_buttons["console"].kwargs["text_color"] == "#8fa0ad"
    assert dashboard.nav_buttons["activities"].kwargs["text_color"] == "#ffffff"

    owner_dashboard = _design_dashboard(
        monkeypatch, tmp_path / "owner", [EDGE, CHROME], owner=True
    )
    assert owner_dashboard.owner_btn is not None
    assert owner_dashboard.owner_btn.kwargs["text"] == "★"
    assert owner_dashboard.owner_btn.args[0] is owner_dashboard.rail_footer
    owner_dashboard.show_page("owner")
    assert owner_dashboard.owner_btn.kwargs["text_color"] == "#ffffff"


def test_login_card_is_centred_520_px(monkeypatch):
    monkeypatch.setattr(app, "ctk", FakeCtk)
    monkeypatch.setattr(app, "BrandMark", FakeWidget)
    monkeypatch.setattr(app, "LanguageSwitch", FakeWidget)
    login = types.SimpleNamespace(
        appearance="light",
        version="3.7.3",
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
        "on_language_toggle",
    ):
        setattr(login, name, lambda *args, **kwargs: None)
    _bind(login, "_build_ui", app.LoginWindow)
    app.LoginWindow._build_ui(login)
    assert login.login_card.kwargs["width"] == 520
    assert login.login_card.kwargs["fg_color"] == "#ffffff"
    assert login.login_btn.kwargs["text"] == i18n.t("login.authenticate")
    assert login.create_account_btn.kwargs["text"] == i18n.t("login.create_account")


def test_history_chart_draws_14_bars_and_score_line(monkeypatch, tmp_path):
    now = datetime.now(timezone.utc)
    entries = [
        {
            "finished_at": (now - timedelta(days=3)).isoformat().replace("+00:00", "Z"),
            "target": 2,
            "completed": 2,
            "minutes": 10,
            "accuracy": 85,
            "status": "completed",
            "answers": 5,
            "score": 70,
            "duration": 1200,
            "account": "1",
        },
        {
            "finished_at": (now - timedelta(days=2)).isoformat().replace("+00:00", "Z"),
            "target": 3,
            "completed": 3,
            "minutes": 12,
            "accuracy": 88,
            "status": "completed",
            "answers": 8,
            "score": 90,
            "duration": 2400,
            "account": "2",
        },
    ]
    dashboard = _design_dashboard(monkeypatch, tmp_path, [EDGE, CHROME], entries=entries)
    canvas = FakeCanvas()
    dashboard._history_chart_canvas = canvas
    dashboard._history_series = history.daily_series(entries, 14)
    dashboard._draw_history_chart()
    rects = [item for item in canvas.items if item[0] == "rectangle"]
    lines = [
        item
        for item in canvas.items
        if item[0] == "line" and item[2].get("tags") == ("history_score_line",)
    ]
    assert len(rects) == 14
    assert len(lines) >= 1
    assert len(dashboard.history_chart_bars) == 14
    assert any(point is not None for point in dashboard.history_chart_score_points)
    # Bars for the two days with time are taller than empty days.
    heights = [abs(args[3] - args[1]) for _, args, _ in rects]
    assert max(heights) > min(heights)
    assert dashboard._history_today_value_lbl.kwargs["text"] == "0"
    assert dashboard._history_answers_value_lbl.kwargs["text"] == "0"
    assert dashboard._history_time_value_lbl.kwargs["text"] == app.ui.format_duration(0)


def test_multi_mode_one_browser_missing_download(monkeypatch, tmp_path):
    monkeypatch.setattr(app.config, "DATA_DIR", str(tmp_path))
    status = multi_mode.account_status(installed=[EDGE], enabled=False)
    assert status["accounts"][1]["browser"] == "Microsoft Edge"
    assert status["accounts"][2]["browser"] == ""
    assert status["missing_browser"] == "Google Chrome"
    assert status["download_url"] == multi_mode.DOWNLOADS["Google Chrome"]
    assert "Google Chrome" in multi_mode.missing_browsers([EDGE])

    dashboard = _design_dashboard(monkeypatch, tmp_path, [EDGE])
    previous = i18n.get_language()
    try:
        i18n.set_language("fr")
        dashboard._refresh_multi_state()
        assert (
            dashboard.multi_account_labels[1].kwargs["text"]
            == "Compte 1 — Microsoft Edge · connecté"
        )
        assert (
            dashboard.multi_account_labels[2].kwargs["text"]
            == "Compte 2 — Google Chrome · non connecté"
        )
        assert "Google Chrome" in dashboard.multi_missing_lbl.kwargs["text"]
        assert dashboard.multi_missing_lbl.winfo_manager() == "pack"
        assert "gratuit" in dashboard.multi_download_btn.kwargs["text"].lower()
        assert dashboard.multi_download_btn.winfo_manager() == "pack"
        assert dashboard.multi_enable_btn.kwargs["state"] == "disabled"
        opened = []
        monkeypatch.setattr(app.webbrowser, "open", lambda url: opened.append(url))
        url = dashboard._multi_open_download()
        assert url == multi_mode.DOWNLOADS["Google Chrome"]
        assert opened == [url]
        calls = []
        monkeypatch.setattr(
            app.multi_mode,
            "launch_login_browser",
            lambda *args, **kwargs: calls.append((args, kwargs)),
        )
        assert dashboard.activate_multi_mode() is False
        assert calls == []
        assert dashboard._multi_enabled is False
    finally:
        i18n.set_language(previous)


def test_multi_mode_both_browsers_and_connected_states(monkeypatch, tmp_path):
    monkeypatch.setattr(app.config, "DATA_DIR", str(tmp_path))
    status = multi_mode.account_status(
        installed=[CHROME, EDGE], enabled=False, connected={1: True, 2: False}
    )
    assert status["accounts"][1]["browser"] == "Microsoft Edge"
    assert status["accounts"][2]["browser"] == "Google Chrome"
    assert status["missing_browsers"] == []
    assert status["missing_browser"] == ""

    dashboard = _design_dashboard(monkeypatch, tmp_path, [EDGE, CHROME])
    fr = lambda key, **kwargs: i18n.translate("fr", key, **kwargs)
    assert (
        multi_mode.status_text(1, "Microsoft Edge", True, fr)
        == "Compte 1 — Microsoft Edge · connecté"
    )
    assert (
        multi_mode.status_text(2, "Google Chrome", False, fr)
        == "Compte 2 — Google Chrome · non connecté"
    )
    dashboard._refresh_multi_state()
    assert dashboard.multi_missing_lbl.winfo_manager() == ""
    assert dashboard.multi_download_btn.winfo_manager() == ""
    assert dashboard.multi_enable_btn.kwargs["state"] == "normal"
    assert dashboard.multi_account_labels[2].kwargs["text"].endswith("not connected")
    dashboard.confirm_multi_login()
    assert dashboard.multi_account_labels[2].kwargs["text"].endswith("connected")
    assert multi_mode.load_state(base=tmp_path)["account_2_connected"] is True


def test_multi_profiles_ports_slots_and_account_two_launch(monkeypatch, tmp_path):
    monkeypatch.setattr(app.config, "DATA_DIR", str(tmp_path))
    installed = [EDGE, CHROME]
    assert multi_mode.profile_dir(1) != multi_mode.profile_dir(2)
    assert multi_mode.profile_dir(1).endswith("profiles/compte-1")
    assert multi_mode.profile_dir(2).endswith("profiles/compte-2")
    assert Path(multi_mode.profile_dir(1)).parent == tmp_path / "profiles"
    assert multi_mode.debug_port(1) != multi_mode.debug_port(2)
    assert multi_mode.debug_port(1) == 9222
    assert multi_mode.debug_port(2) == 9223
    assert multi_mode.device_slot(1) != multi_mode.device_slot(2)
    args1 = multi_mode.browser_args(1)
    args2 = multi_mode.browser_args(2)
    assert "--remote-debugging-port=9222" in args1
    assert "--remote-debugging-port=9223" in args2
    config1 = multi_mode.account_config(1, installed)
    config2 = multi_mode.account_config(2, installed)
    assert config1["browser"] == "Microsoft Edge"
    assert config2["browser"] == "Google Chrome"
    assert config1["profile_dir"] != config2["profile_dir"]
    assert config1["debug_port"] != config2["debug_port"]
    assert config1["device_slot"] != config2["device_slot"]
    assert config1["batch_state_path"] != config2["batch_state_path"]
    command2 = multi_mode.browser_command(2, config2["browser_candidate"])
    assert any("compte-2" in part for part in command2)
    assert "--remote-debugging-port=9223" in command2
    assert any("Google Chrome" in part for part in command2)
    command1 = multi_mode.browser_command(1, config1["browser_candidate"])
    assert any("compte-1" in part for part in command1)
    assert "--remote-debugging-port=9222" in command1

    # Only one browser installed: no account 2 candidate, a clear missing name.
    assert multi_mode.choose_browsers([CHROME])[1].name == "Google Chrome"
    assert multi_mode.choose_browsers([CHROME])[2] is None
    assert multi_mode.missing_browser([CHROME]) == "Microsoft Edge"
    assert multi_mode.choose_browsers([EDGE])[2] is None
    assert multi_mode.missing_browser([EDGE]) == "Google Chrome"

    spawned = []
    launches = []
    monkeypatch.setattr(app.config, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(
        app.multi_mode,
        "launch_login_browser",
        lambda account, browser, **kwargs: launches.append(
            (account, multi_mode.browser_name(browser), kwargs)
        )
        or types.SimpleNamespace(account=account),
    )
    dashboard = _design_dashboard(monkeypatch, tmp_path, installed)
    configs = []
    dashboard._start_multi_account_two = lambda cfg: configs.append(cfg)
    assert dashboard.activate_multi_mode() is True
    assert [item[0] for item in launches] == [1, 2]
    assert launches[0][1] == "Microsoft Edge"
    assert launches[1][1] == "Google Chrome"
    assert dashboard.bot.browser_name == "Microsoft Edge"
    assert dashboard.bot.profile_dir.endswith("profiles/compte-1")
    assert dashboard.bot.profile_dir == str(tmp_path / "profiles" / "compte-1")
    assert dashboard.bot.debug_port == 9222
    assert dashboard.bot.cdp_port == 9222
    assert dashboard.bot.batch_state_path.endswith("batch-compte-1.json")
    assert len(configs) == 1
    assert configs[0]["browser"] == "Google Chrome"
    assert configs[0]["profile_dir"] == str(tmp_path / "profiles" / "compte-2")
    assert configs[0]["debug_port"] == 9223
    assert configs[0]["batch_state_path"].endswith("batch-compte-2.json")
    assert multi_mode.load_state(base=tmp_path)["enabled"] is True
    account_line = dashboard.multi_account_labels[2].kwargs["text"]
    assert "Google Chrome" in account_line
    assert dashboard.multi_action_row.winfo_manager() == "pack"
    assert dashboard.multi_enable_btn.winfo_manager() == ""
    # The separate launch helper opens account 2 in Google Chrome again.
    launches.clear()
    dashboard.open_multi_account(2)
    assert launches and launches[0][0] == 2 and launches[0][1] == "Google Chrome"
    launches.clear()
    dashboard.open_multi_account(1)
    assert launches and launches[0][0] == 1 and launches[0][1] == "Microsoft Edge"
    assert dashboard.disable_multi_mode() is True
    assert dashboard._multi_enabled is False
    assert multi_mode.load_state(base=tmp_path)["enabled"] is False
    assert dashboard.bot.profile_dir is None
    assert dashboard.bot.cdp_port is None
    assert spawned == []


def test_multi_account_two_controller_gets_own_browser_and_port(monkeypatch, tmp_path):
    monkeypatch.setattr(app.config, "DATA_DIR", str(tmp_path))
    created = {}

    class FakeBot:
        def __init__(self, **kwargs):
            created.update(kwargs)
            self.kwargs = kwargs
            self.running = False
            self.shutdown_requested = False
            self.target_activities = 5
            self.target_accuracy = 85
            self.time_per_activity_mins = 15
            self.question_count = 20
            self.auto_chain = True

        def set_rhythm(self, value):
            self.rhythm = value

    monkeypatch.setattr(app, "BotController", FakeBot)
    dashboard = _design_dashboard(monkeypatch, tmp_path, [EDGE, CHROME])
    started = []
    dashboard._start_multi_engine = lambda bot: started.append(bot)
    config2 = multi_mode.account_config(2, [EDGE, CHROME])
    bot = dashboard._start_multi_account_two(config2)
    assert started == [bot]
    assert created["account_number"] == 2
    assert created["browser_name"] == "Google Chrome"
    assert created["profile_dir"] == str(tmp_path / "profiles" / "compte-2")
    assert created["debug_port"] == 9223
    assert created["cdp_port"] == 9223
    assert created["batch_state_path"].endswith("batch-compte-2.json")
    assert bot.rhythm == pacing_default()


def pacing_default():
    from client.orbit import pacing

    return pacing.DEFAULT_RHYTHM


def test_account_history_rows_are_marked_for_both_accounts(monkeypatch, tmp_path):
    monkeypatch.setattr(app.config, "DATA_DIR", str(tmp_path))
    history_path = tmp_path / "history.jsonl"
    history.record_batch(
        str(history_path),
        target=2,
        completed=2,
        minutes=10,
        accuracy=85,
        status="completed",
        answers=4,
        score=80,
        duration=600,
        account="1",
    )
    history.record_batch(
        str(history_path),
        target=1,
        completed=1,
        minutes=5,
        accuracy=75,
        status="completed",
        answers=2,
        score=60,
        duration=300,
        account="2",
    )
    entries = history.load_entries(str(history_path))
    assert {entry["account"] for entry in entries} == {"1", "2"}
    assert "Compte {account}" in i18n.CATALOG["fr"]["history.account_mark"]


def test_owner_tabs_and_request_actions_use_design_widths(monkeypatch, tmp_path):
    dashboard = _design_dashboard(monkeypatch, tmp_path, [EDGE, CHROME], owner=True)
    previous = i18n.get_language()
    try:
        i18n.set_language("fr")
        monkeypatch.setattr(app, "load_secrets", lambda: ({}, None))
        monkeypatch.setattr(
            app.owner,
            "load_owner_credentials",
            lambda app_secrets=None: ("", "", str(tmp_path / "owner.json")),
        )
        dashboard.open_owner_panel()
        assert dashboard.current_page == "owner"
        assert dashboard.owner_tab_buttons["requests"].kwargs["text"] == "Demandes (0)"
        assert (
            dashboard.owner_tab_buttons["licences"].kwargs["text"]
            == "Comptes et licences"
        )
        assert dashboard.owner_tab_buttons["tickets"].kwargs["text"] == "Tickets (0)"
        dashboard._owner_can_admin = True
        dashboard._owner_render_requests(
            [{"status": "pending", "username": "bob", "email": "b@example.com"}]
        )
        assert dashboard.owner_tab_buttons["requests"].kwargs["text"] == "Demandes (1)"
        accept = dashboard._owner_action_button(
            dashboard._owner_requests_box,
            "owner.action.accept",
            lambda: None,
            role="primary",
        )
        refuse = dashboard._owner_action_button(
            dashboard._owner_requests_box,
            "owner.action.refuse",
            lambda: None,
            role="secondary_danger",
        )
        assert accept.kwargs["width"] == 150
        assert refuse.kwargs["width"] == 150
        assert accept.kwargs["text"] == "Accepter"
        assert refuse.kwargs["text"] == "Refuser"
        dashboard._owner_select_tab("licences")
        assert dashboard.bot is not None
        assert dashboard.owner_tab_buttons["licences"].kwargs["fg_color"] == "#1f7a6b"
    finally:
        i18n.set_language(previous)


def test_activity_rows_save_and_update_popup_use_design(monkeypatch, tmp_path):
    dashboard = _design_dashboard(monkeypatch, tmp_path, [EDGE, CHROME])
    assert dashboard.save_activities_btn.kwargs["width"] == 220
    dashboard.toggle_activity("oral")
    assert "oral" not in dashboard._selected_activities
    dashboard.save_activities()
    saved = app.json.loads((tmp_path / "activities.json").read_text(encoding="utf-8"))
    assert saved["modes"] == ["written", "grammar"]
    assert dashboard.activities_status_lbl.kwargs["text"] == i18n.t("activities.saved")

    dashboard._update_prompt_choice("9.9.9", notes="changes")
    assert dashboard._update_prompt_later.kwargs["width"] == 170
    assert dashboard._update_prompt_now.kwargs["width"] == 260
    assert dashboard._update_prompt_later.kwargs["text"] == i18n.t("update.prompt.later")
    assert dashboard._update_prompt_now.kwargs["text"] == i18n.t("update.prompt.now")


def test_design_b_and_multi_strings_exist_in_both_languages():
    keys = [
        "nav.console",
        "nav.activities",
        "nav.settings",
        "nav.history",
        "nav.multi",
        "nav.update",
        "nav.owner",
        "login.authenticate",
        "login.create_account",
        "login.key_label",
        "questions.kicker",
        "questions.heading",
        "questions.short",
        "questions.normal",
        "questions.all",
        "questions.other",
        "questions.custom_label",
        "questions.custom_ok",
        "activities.kicker",
        "activities.heading",
        "activities.item.oral",
        "activities.item.written",
        "activities.item.grammar",
        "activities.save",
        "activities.saved",
        "settings.rhythm",
        "settings.auto_start",
        "settings.auto_start_on",
        "settings.auto_start_off",
        "settings.language",
        "settings.actions",
        "history.today",
        "history.answers",
        "history.time",
        "history.chart_title",
        "history.account_mark",
        "console.status",
        "console.licence",
        "multi.kicker",
        "multi.account",
        "multi.account_line",
        "multi.explain",
        "multi.enable",
        "multi.disable",
        "multi.open_account_1",
        "multi.open_account_2",
        "multi.confirm_login",
        "multi.missing",
        "multi.missing_none",
        "multi.download",
        "multi.connected",
        "multi.not_connected",
        "owner.tabs.requests",
        "owner.tabs.licences",
        "owner.tabs.tickets",
        "owner.action.accept",
        "owner.action.refuse",
        "update.prompt.title",
        "update.prompt.body",
        "update.prompt.later",
        "update.prompt.now",
        "update.pill",
        "update.screen.caption.idle",
        "update.screen.caption.checking",
        "update.screen.caption.available",
        "update.screen.caption.downloading",
        "update.screen.caption.installing",
        "update.screen.caption.restarting",
        "update.screen.caption.up_to_date",
        "update.screen.caption.failed",
        "update.screen.title",
        "update.screen.line",
        "update.screen.detail.download",
        "update.screen.detail.download_unknown",
        "update.screen.detail.verify",
        "update.screen.detail.install",
        "update.screen.detail.restart",
        "update.screen.detail.done",
        "update.screen.detail.ready",
        "update.screen.percent",
        "update.screen.step.verify",
        "update.screen.step.download",
        "update.screen.step.install",
        "update.screen.step.restart",
        "update.screen.state_title",
        "update.screen.state.idle",
        "update.screen.state.checking",
        "update.screen.state.available",
        "update.screen.state.downloading",
        "update.screen.state.installing",
        "update.screen.state.restarting",
        "update.screen.state.up_to_date",
        "update.screen.state.failed",
        "update.screen.dont_close",
        "update.screen.failure_title",
        "update.screen.failure_body",
        "update.screen.ready",
        "update.restart_failed_detail",
    ]
    for key in keys:
        assert key in i18n.CATALOG["en"], key
        assert key in i18n.CATALOG["fr"], key
    assert i18n.translate("fr", "multi.enable") == "Activer le mode multi"
    assert i18n.translate("en", "multi.enable") == "Turn on multi mode"
    assert i18n.translate("fr", "activities.save") == "Enregistrer"
    assert i18n.translate("en", "activities.save") == "Save"
    assert i18n.translate("fr", "update.prompt.later") == "Plus tard"
    assert i18n.translate("en", "update.prompt.later") == "Later"
    assert i18n.translate("fr", "update.prompt.now") == "Mettre à jour maintenant"
    assert i18n.translate("fr", "questions.normal") == "Normal · 20"
    assert i18n.translate("en", "questions.normal") == "Normal · 20"
    assert i18n.translate("fr", "owner.tabs.requests", count=2) == "Demandes (2)"
    assert i18n.translate("en", "owner.tabs.requests", count=2) == "Requests (2)"
    assert i18n.translate("fr", "multi.account_line", account="Compte 1", browser="Microsoft Edge", status="connecté") == "Compte 1 — Microsoft Edge · connecté"
    assert i18n.translate("en", "multi.account_line", account="Account 2", browser="Google Chrome", status="not connected") == "Account 2 — Google Chrome · not connected"
