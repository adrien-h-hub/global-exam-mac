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

    def configure(self, **kwargs):
        self.kwargs.update(kwargs)

    config = configure

    def pack(self, *args, **kwargs):
        return None

    def grid(self, *args, **kwargs):
        return None

    def grid_columnconfigure(self, *args, **kwargs):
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


class FakeCtk:
    """Only the widget classes used by the dashboard."""

    CTkFrame = FakeWidget
    CTkLabel = FakeWidget
    CTkButton = FakeWidget
    CTkOptionMenu = FakeWidget
    CTkSlider = FakeWidget
    CTkSwitch = FakeWidget
    CTkProgressBar = FakeWidget
    CTkTextbox = FakeWidget

    @staticmethod
    def CTkFont(*args, **kwargs):
        return object()


def _bind(dashboard, name):
    setattr(
        dashboard,
        name,
        types.MethodType(getattr(app.GlobalExamDashboard, name), dashboard),
    )


def test_dashboard_builds_all_widgets_without_a_display(monkeypatch):
    monkeypatch.setattr(app, "ctk", FakeCtk)
    monkeypatch.setattr(app, "BrandMark", FakeWidget)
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
        "_preset_display",
        "_preset_menu_values",
        "_short_licence",
    ):
        _bind(dashboard, name)
    if hasattr(app.GlobalExamDashboard, "_build_next_step_card"):
        _bind(dashboard, "_build_next_step_card")
    for name in (
        "on_settings_change",
        "on_preset_change",
        "on_language_toggle",
        "start_bot",
        "stop_bot",
        "toggle_stealth",
        "open_history",
        "copy_log",
        "check_for_updates",
        "export_support_bundle",
        "open_setup_check",
        "restart_engine",
        "open_preferences",
        "_next_step_primary",
        "_next_step_repair",
    ):
        setattr(dashboard, name, lambda *args, **kwargs: None)
    dashboard._sync_action_buttons = lambda: None

    app.GlobalExamDashboard._build_ui(dashboard)

    assert dashboard.history_btn is not None
    assert dashboard.start_btn is not None
    if hasattr(app.GlobalExamDashboard, "_build_next_step_card"):
        assert dashboard.next_frame is not None
