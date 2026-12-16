"""The dashboard must build its widgets without a display.

The 3.5.8 build crashed after login because a stray ``self.`` made the code
read ``self.self`` while it built the log toolbar.  The unit suite never built
the dashboard, so the release passed CI.  This test builds every dashboard
widget with small fakes and catches that class of error before a release.
"""

import types

from client import app
from client.orbit import i18n, state


class FakeWidget:
    """A permissive stand-in for a CustomTkinter widget."""

    def __init__(self, *args, **kwargs):
        self.args = args
        self.kwargs = dict(kwargs)
        self.value = 0
        self.bindings = {}
        self.protocols = {}
        self.geometry_value = ""
        self.manager = ""
        self.pending = []
        self.children = []
        parent = args[0] if args else kwargs.get("master")
        if isinstance(parent, FakeWidget):
            parent.children.append(self)

    def _claim_manager(self, manager):
        parent = self.args[0] if self.args else self.kwargs.get("master")
        if isinstance(parent, FakeWidget):
            for child in parent.children:
                if child is self or not child.manager or child.manager == manager:
                    continue
                raise app.tk.TclError(
                    f"cannot use geometry manager {manager} inside a frame "
                    f"which already has slaves managed by {child.manager}"
                )
        self.manager = manager

    def configure(self, **kwargs):
        self.kwargs.update(kwargs)

    config = configure

    def pack(self, *args, **kwargs):
        self._claim_manager("pack")
        return None

    def grid(self, *args, **kwargs):
        self._claim_manager("grid")
        return None

    def pack_forget(self):
        self.manager = ""

    def winfo_manager(self):
        return self.manager

    def winfo_exists(self):
        return True

    def grid_columnconfigure(self, *args, **kwargs):
        return None

    def grid_rowconfigure(self, *args, **kwargs):
        return None

    def grid_remove(self):
        self.manager = ""

    def set_loading(self, *args, **kwargs):
        return None

    def set_metrics(self, *args, **kwargs):
        return None

    def set_appearance(self, *args, **kwargs):
        return None

    def set(self, *args, **kwargs):
        self.value = args[0] if args else kwargs.get("value", 0)

    def get(self):
        return self.value

    def select(self):
        self.value = 1

    def deselect(self):
        self.value = 0

    def insert(self, *args, **kwargs):
        return None

    def delete(self, *args, **kwargs):
        return None

    def title(self, value):
        self.kwargs["title"] = value

    def geometry(self, value):
        self.geometry_value = value

    def resizable(self, *args):
        return None

    def minsize(self, *args):
        return None

    def transient(self, *args):
        return None

    def protocol(self, name, callback):
        self.protocols[name] = callback

    def lift(self):
        return None

    def focus_force(self):
        return None

    def focus_set(self):
        return None

    def destroy(self):
        return None

    def winfo_screenwidth(self):
        return 1440

    def winfo_screenheight(self):
        return 900

    def after(self, delay, callback, *args):
        self.pending.append((delay, callback, args))
        return len(self.pending)

    def after_cancel(self, job):
        return None

    def bind(self, sequence, callback):
        self.bindings[sequence] = callback

    def bind_all(self, sequence, callback):
        self.bindings[sequence] = callback

    def mainloop(self):
        return None

    def pack_propagate(self, value):
        self.propagate = value
        return None


class FakeCtk:
    """Only the widget classes used by the dashboard."""

    CTk = FakeWidget
    CTkToplevel = FakeWidget
    CTkFrame = FakeWidget
    CTkLabel = FakeWidget
    CTkButton = FakeWidget
    CTkEntry = FakeWidget
    CTkOptionMenu = FakeWidget
    CTkSlider = FakeWidget
    CTkSwitch = FakeWidget
    CTkProgressBar = FakeWidget
    CTkTextbox = FakeWidget
    CTkScrollableFrame = FakeWidget

    @staticmethod
    def CTkFont(*args, **kwargs):
        return object()


def _bind(dashboard, name, owner=None):
    setattr(
        dashboard,
        name,
        types.MethodType(getattr(owner or app.GlobalExamDashboard, name), dashboard),
    )


def test_dashboard_builds_all_widgets_without_a_display(monkeypatch):
    monkeypatch.setattr(app, "ctk", FakeCtk)
    monkeypatch.setattr(app, "BrandMark", FakeWidget)
    monkeypatch.setattr(app, "OrbitDial", FakeWidget)
    monkeypatch.setattr(app, "LanguageSwitch", FakeWidget)
    monkeypatch.setattr(app, "StatusBadge", FakeWidget)
    monkeypatch.setattr(app, "detect_installed_browsers", lambda: [])
    monkeypatch.setattr(app, "playwright_chromium_installed", lambda: False)

    dashboard = types.SimpleNamespace(
        appearance="light",
        version="3.5.9",
        platform_name="Windows",
        db_status=True,
        settings=state.normalise_settings({}),
        _full_size=(680, 810),
        _log_box_height=146,
        _static_texts=[],
        _themed_buttons=[],
        _tool_buttons=[],
        bot=types.SimpleNamespace(authorized_email="test@example.com", running=False),
    )
    dashboard.configure = lambda **kwargs: None
    dashboard._tr = lambda key, **kwargs: i18n.t(key, **kwargs)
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
        "_update_locked",
    ):
        _bind(dashboard, name)
    for name in (
        "on_questions_change",
        "toggle_custom_questions",
        "save_custom_questions",
    ):
        setattr(dashboard, name, lambda *args, **kwargs: None)
    _bind(dashboard, "_build_next_step_card")
    _bind(dashboard, "_build_summary_card")
    for name in (
        "on_settings_change",
        "on_preset_change",
        "on_language_toggle",
        "start_bot",
        "stop_bot",
        "open_history",
        "copy_log",
        "check_for_updates",
        "on_update_press",
        "export_support_bundle",
        "open_setup_check",
        "restart_engine",
        "test_validation_click",
        "open_preferences",
        "_next_step_primary",
        "_next_step_repair",
    ):
        setattr(dashboard, name, lambda *args, **kwargs: None)
    dashboard._sync_action_buttons = lambda: None

    app.GlobalExamDashboard._build_ui(dashboard)

    assert dashboard.history_btn is not None
    assert dashboard.start_btn is not None
    assert dashboard.hero_frame is not None
    assert dashboard.next_frame is not None
    assert dashboard.next_slot is not None
    assert (
        dashboard.log_frame.kwargs["fg_color"]
        == app.ui.dashboard_style("light")["log_bg"]
    )
    assert dashboard.plan_frame.kwargs["corner_radius"] == app.ui.CARD_RADIUS
    assert dashboard.log_frame.kwargs["corner_radius"] == app.ui.LOG_RADIUS
    # The toolbar lives in the main top bar; navigation and licence live in
    # the left rail, not a footer or a status column.
    assert dashboard.update_btn.args[0] is dashboard.tools_row
    assert dashboard.language_switch.args[0] is dashboard.tools_row
    assert dashboard.update_btn.kwargs["state"] == "normal"
    assert dashboard.email_lbl.kwargs["text"] == "test@example.com"
    assert dashboard.activities_btn.kwargs["text"] == "☰"
    assert dashboard.settings_btn.kwargs["text"] == "⚙"
    assert dashboard.activities_btn.args[0] is dashboard.rail_frame
    assert dashboard.settings_btn.args[0] is dashboard.rail_frame
    assert dashboard.language_switch is not None
    assert not hasattr(dashboard, "setup_btn")
    assert not hasattr(dashboard, "devices_btn")
    assert not hasattr(dashboard, "prefs_btn")
    assert len(dashboard.question_buttons) == 3
    assert set(dashboard.question_buttons) == {"short", "normal", "all"}
    for button in dashboard.question_buttons.values():
        assert button.kwargs["width"] == dashboard.QUESTION_BUTTON_WIDTH
    assert dashboard.questions_frame.kwargs["corner_radius"] == app.ui.CARD_RADIUS
    assert dashboard.owner_btn is not None
    assert dashboard.owner_btn.winfo_manager() == ""
    assert dashboard.summary_card is not None
    assert dashboard.summary_card.winfo_manager() == ""
    assert dashboard._stop_guard_switch is not None
    assert dashboard.history_filter_buttons.keys() == {"all", "1", "2"}
    # The settings actions stay a two-column grid inside their own packed frame.
    action_parents = {
        button.args[0] for button in dashboard.settings_action_buttons.values()
    }
    assert len(action_parents) == 1
    action_parent = action_parents.pop()
    assert action_parent.manager == "pack"
    assert action_parent.args[0] is not dashboard.rail_frame
    for button in dashboard.settings_action_buttons.values():
        assert button.manager == "grid"

    dashboard.license_data = {"is_owner": True}
    dashboard.open_owner_panel = lambda: None
    app.GlobalExamDashboard._build_ui(dashboard)
    assert dashboard.owner_btn is not None
    assert dashboard.owner_btn.kwargs["text"] == "★"
    assert dashboard.owner_btn.args[0] is dashboard.rail_footer


class FakeSession:
    def load(self):
        return {}


def test_segment_bar_uses_one_continuous_rounded_fill(monkeypatch):
    monkeypatch.setattr(app, "ctk", FakeCtk)
    bar = app.SegmentBar(None, segments=10, height=6)
    assert bar.frame.kwargs["width"] == 1
    assert bar.frame.kwargs["corner_radius"] == 3
    assert bar.fill.kwargs["width"] == 1
    assert bar.fill.kwargs["corner_radius"] == 3
    bar.set(0.5)
    assert bar.get() == 0.5
    bar.set(2.0)
    assert bar.get() == 1.0


def test_loading_window_builds_and_reports_night_orbit_stages(monkeypatch):
    monkeypatch.setattr(app, "ctk", FakeCtk)
    monkeypatch.setattr(app, "BrandMark", FakeWidget)
    monkeypatch.setattr(app, "OrbitDial", FakeWidget)
    loading = types.SimpleNamespace(
        STAGES=app.LoadingWindow.STAGES,
        appearance="light",
        version="3.5.9",
        platform_name="macOS",
        _closed=False,
        _engine_warn=False,
        proceed=False,
        configure=lambda **kwargs: None,
    )
    for name in ("_build_ui", "_paint_stage", "on_close"):
        _bind(loading, name, app.LoadingWindow)
    app.LoadingWindow._build_ui(loading)
    assert loading.load_bar.get() >= 0.0
    assert set(loading._stage_rows) == set(app.LoadingWindow.STAGES)
    style = app.ui.dashboard_style("light")
    loading._paint_stage(2)
    assert loading._stage_rows["engine"]["dot"].kwargs["fg_color"] == style["accent"]
    assert loading._stage_rows["engine"]["label"].kwargs["text_color"] == style["text"]
    loading._paint_stage(len(app.LoadingWindow.STAGES), complete=True)
    assert loading.load_bar.get() == 1.0
    assert loading._stage_rows["signin"]["dot"].kwargs["fg_color"] == style["ok"]
    assert loading._stage_rows["signin"]["label"].kwargs["text_color"] == style["ok"]


def test_loading_active_stage_uses_night_orbit_accents_in_dark(monkeypatch):
    monkeypatch.setattr(app, "ctk", FakeCtk)
    monkeypatch.setattr(app, "BrandMark", FakeWidget)
    monkeypatch.setattr(app, "OrbitDial", FakeWidget)
    loading = types.SimpleNamespace(
        STAGES=app.LoadingWindow.STAGES,
        appearance="dark",
        version="3.5.9",
        platform_name="macOS",
        _closed=False,
        _engine_warn=False,
        proceed=False,
        configure=lambda **kwargs: None,
    )
    for name in ("_build_ui", "_paint_stage", "on_close"):
        _bind(loading, name, app.LoadingWindow)
    app.LoadingWindow._build_ui(loading)
    style = app.ui.dashboard_style("dark")
    first = app.LoadingWindow.STAGES[0]
    assert loading._stage_rows[first]["dot"].kwargs["fg_color"] == style["accent"]
    assert loading._stage_rows[first]["label"].kwargs["text_color"] == style["text"]
    loading._paint_stage(1)
    assert loading._stage_rows[first]["dot"].kwargs["fg_color"] == style["ok"]
    assert loading._stage_rows[first]["label"].kwargs["text_color"] == style["ok"]


class _FooterFake(FakeWidget):
    def __init__(self, req=0, width=0):
        super().__init__()
        self.req = req
        self.width = width
        self.pack_args = None
        self.grid_args = None

    def winfo_reqwidth(self):
        return self.req

    def winfo_width(self):
        return self.width

    def pack(self, *args, **kwargs):
        self.pack_args = (args, kwargs)
        self.manager = "pack"
        return None

    def grid(self, *args, **kwargs):
        self.grid_args = (args, kwargs)
        self.manager = "grid"
        return None


def test_dialog_footer_reflows_instead_of_clipping_close():
    footer = _FooterFake(width=492)
    actions = _FooterFake()
    buttons = [_FooterFake(req=162), _FooterFake(req=126), _FooterFake(req=174)]
    close = _FooterFake(req=76)
    reflow = app.GlobalExamDashboard._fit_dialog_footer(
        types.SimpleNamespace(), footer, actions, buttons, close, gap=6
    )
    reflow(types.SimpleNamespace(width=600))
    assert close.pack_args[1]["side"] == "right"
    reflow(types.SimpleNamespace(width=492))
    assert close.pack_args[1]["side"] == "top"
    assert all(button.manager == "pack" for button in buttons)
    reflow(types.SimpleNamespace(width=300))
    assert all(button.manager == "grid" for button in buttons)
    assert close.pack_args[1]["side"] == "top"


def test_login_window_builds_without_a_display(monkeypatch):
    monkeypatch.setattr(app, "ctk", FakeCtk)
    monkeypatch.setattr(app, "BrandMark", FakeWidget)
    login = types.SimpleNamespace(
        appearance="light",
        version="3.5.9",
        platform_name="macOS",
        session=FakeSession(),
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
    assert login.user_entry is not None
    assert login.pass_entry is not None
    assert login.key_entry is not None
    assert login.login_btn.kwargs["text"] == i18n.t("login.authenticate")
    assert login.login_btn.kwargs["corner_radius"] == app.ui.BUTTON_RADIUS
    assert login.login_btn.kwargs["fg_color"] == app.ui.dashboard_style("light")["accent"]
    assert login.create_account_btn.kwargs["text"] == "Create account"


def test_account_request_window_builds_without_a_display(monkeypatch):
    monkeypatch.setattr(app, "ctk", FakeCtk)
    window = types.SimpleNamespace(
        appearance="light",
        configure=lambda **kwargs: None,
    )
    for name in ("submit_request", "on_close"):
        setattr(window, name, lambda *args, **kwargs: None)
    _bind(window, "_build_ui", app.AccountRequestWindow)
    app.AccountRequestWindow._build_ui(window)
    for name in (
        "user_entry",
        "email_entry",
        "pass_entry",
        "confirm_entry",
        "key_entry",
        "message_entry",
    ):
        assert getattr(window, name) is not None
    assert window.submit_btn.kwargs["text"] == "Send request"
    assert window.cancel_btn.kwargs["text"] == "Cancel"


def _dialog_dashboard(monkeypatch):
    monkeypatch.setattr(app, "ctk", FakeCtk)
    monkeypatch.setattr(app, "BrandMark", FakeWidget)
    monkeypatch.setattr(app, "OrbitDial", FakeWidget)
    monkeypatch.setattr(app, "LanguageSwitch", FakeWidget)
    monkeypatch.setattr(app, "StatusBadge", FakeWidget)
    monkeypatch.setattr(app, "detect_installed_browsers", lambda: [])
    monkeypatch.setattr(app, "playwright_chromium_installed", lambda: False)
    dashboard = types.SimpleNamespace(
        _closed=False,
        append_log=lambda *args: None,
        appearance="light",
        version="3.5.9",
        platform_name="macOS",
        db_status=True,
        _onboarded=True,
        _setup_window=None,
        _prefs_window=None,
        _history_window=None,
        settings=state.normalise_settings({}),
        _full_size=(940, 820),
        _log_box_height=120,
        _static_texts=[],
        _themed_buttons=[],
        _tool_buttons=[],
        bot=types.SimpleNamespace(authorized_email="test@example.com", running=False),
        config=app.config,
        history=app.history,
        health=app.health,
        ui=app.ui,
        i18n=app.i18n,
        ctk=FakeCtk,
    )
    dashboard.configure = lambda **kwargs: None
    dashboard._tr = lambda key, **kwargs: i18n.t(key, **kwargs)
    for name in (
        "_static",
        "_button",
        "_dialog_button",
        "_stable_button_width",
        "_dialog_frame",
        "_open_dialog",
        "_fit_dialog_footer",
        "_take_open_dialog_openers",
    ):
        _bind(dashboard, name)
    for name in (
        "_run_setup_checks",
        "_run_setup_repair",
        "_refresh_history_window",
        "on_update_source_change",
        "on_preferences_toggle",
        "on_appearance_change",
        "on_channel_change",
        "set_language_choice",
        "export_history",
        "clear_history",
        "open_history",
        "open_setup_check",
        "open_devices",
        "restart_engine",
        "test_validation_click",
        "rollback_app",
        "show_about",
        "_refresh_next_step",
    ):
        setattr(dashboard, name, lambda *args, **kwargs: None)
    return dashboard


def test_setup_dialog_builds_with_flight_deck_frame(monkeypatch):
    dashboard = _dialog_dashboard(monkeypatch)
    app.GlobalExamDashboard.open_setup_check(dashboard)
    assert dashboard._setup_window is not None
    assert dashboard._setup_status_lbl is not None
    assert set(dashboard._setup_rows) == set(app.health.CHECK_IDS)
    assert dashboard._setup_rows["browser"]["row"].kwargs["fg_color"] == app.ui.dashboard_style("light")["surface"]
    assert dashboard._setup_rows["browser"]["row"].kwargs["corner_radius"] == 12


def test_setup_repair_button_runs_the_reported_repair_key(monkeypatch):
    dashboard = _dialog_dashboard(monkeypatch)
    repaired = []
    dashboard._run_setup_repair = repaired.append
    app.GlobalExamDashboard.open_setup_check(dashboard)
    report = {
        "status": "fail",
        "repairable": 1,
        "checks": [
            {"id": "browser", "status": "fail", "detail": "none", "repair": "install_chromium"},
            {"id": "data_dir", "status": "ok", "detail": "ok", "repair": ""},
        ],
    }
    app.GlobalExamDashboard._show_setup_report(dashboard, report)
    repair_btn = dashboard._setup_rows["browser"]["repair"]
    assert repair_btn.kwargs["text"] == i18n.t("setup.repair.install_chromium")
    repair_btn.kwargs["command"]()
    assert repaired == ["install_chromium"]


def test_reopening_dialogs_after_theme_change(monkeypatch):
    dashboard = _dialog_dashboard(monkeypatch)
    old_window = FakeWidget()
    old_window.destroy = lambda: setattr(old_window, "destroyed", True)
    dashboard._prefs_window = old_window
    reopened = []
    dashboard.open_preferences = lambda: reopened.append("prefs")
    dashboard.open_history = lambda: reopened.append("history")
    dashboard.open_setup_check = lambda: reopened.append("setup")
    app.GlobalExamDashboard._reopen_dialogs_for_appearance(dashboard)
    assert old_window.destroyed is True
    assert dashboard._prefs_window is None
    assert reopened == ["prefs"]


def test_prepare_ctk_trackers_rearms_loops_for_new_root(monkeypatch):
    import sys

    dead = FakeWidget()
    dead.winfo_exists = lambda: False
    root = FakeWidget()

    class FakeAppearance:
        app_list = [dead]
        update_loop_running = True
        update_loop_interval = 30

        @classmethod
        def update(cls):
            return None

    class FakeScaling:
        window_widgets_dict = {dead: [], root: []}
        window_dpi_scaling_dict = {dead: 1.0, root: 1.0}
        update_loop_running = True

        @classmethod
        def check_dpi_scaling(cls):
            return None

    appearance_mod = types.ModuleType(
        "customtkinter.windows.widgets.appearance_mode.appearance_mode_tracker"
    )
    appearance_mod.AppearanceModeTracker = FakeAppearance
    scaling_mod = types.ModuleType("customtkinter.windows.widgets.scaling.scaling_tracker")
    scaling_mod.ScalingTracker = FakeScaling
    monkeypatch.setitem(sys.modules, appearance_mod.__name__, appearance_mod)
    monkeypatch.setitem(sys.modules, scaling_mod.__name__, scaling_mod)

    app._prepare_ctk_trackers(root)
    assert dead not in FakeAppearance.app_list
    assert root in FakeAppearance.app_list
    assert FakeAppearance.update_loop_running is True
    assert dead not in FakeScaling.window_widgets_dict
    assert FakeScaling.window_widgets_dict[root] == []
    assert FakeScaling.update_loop_running is True
    assert len(root.pending) >= 2


def test_preferences_dialog_builds_with_flight_deck_frame(monkeypatch):
    dashboard = _dialog_dashboard(monkeypatch)
    app.GlobalExamDashboard.open_preferences(dashboard)
    assert dashboard._prefs_window is not None
    assert dashboard._notifications_switch is not None
    assert dashboard._reduce_motion_switch is not None
    assert dashboard._auto_start_switch is not None
    assert dashboard._auto_start_switch.kwargs["text"] == i18n.t("prefs.auto_start")
    assert dashboard._update_source_entry is not None
    assert dashboard._prefs_source_lbl.kwargs["text_color"] == app.ui.dashboard_style("light")["ok"]


def test_history_dialog_builds_with_dark_log_panel(monkeypatch):
    dashboard = _dialog_dashboard(monkeypatch)
    app.GlobalExamDashboard.open_history(dashboard)
    assert dashboard._history_window is not None
    assert dashboard._history_box.kwargs["fg_color"] == app.ui.dashboard_style("light")["log_bg"]
    assert dashboard._history_box.kwargs["corner_radius"] == app.ui.LOG_RADIUS
