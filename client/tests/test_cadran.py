"""Tests for the Cadran interface: pure helpers and the dashboard mount."""

from datetime import datetime
import types

import pytest

from client import app
from client.orbit import cadran, cadran_widgets as cw, i18n, planner, progress, state
from client.tests.test_dashboard_build import FakeCtk, FakeWidget


class FakeCadranWidget(FakeWidget):
    """Canvas stand-in with the methods the Cadran mixin calls."""

    def __init__(self, parent=None, *args, **kwargs):
        super().__init__(parent, *args, **kwargs)
        self.placed = None
        self.visible = False
        self._height = kwargs.get("height", 0)
        self._text = kwargs.get("text", args[0] if args else "")
        self.value = kwargs.get("value", False)
        self._enabled = True
        self._command = kwargs.get("command")
        self.state = None
        self.data = None
        self._colors = {}
        self._hover = False
        self._pressed = False
        self._hover_t = 0.0
        self._ripple = 0.0
        self.cleared = 0

    def place(self, **kwargs):
        self.placed = kwargs
        self.visible = True

    def place_forget(self):
        self.placed = None
        self.visible = False

    def pack(self, *args, **kwargs):
        self.visible = True
        return None

    def grid(self, *args, **kwargs):
        self.visible = True
        return None

    def winfo_height(self):
        return 760

    def winfo_children(self):
        return list(self.children)

    def set_height(self, height):
        self._height = height

    def set_text(self, text=None, caption=None):
        if text is not None:
            self._text = text

    def set_colors(self, **kwargs):
        self._colors.update(kwargs)

    def clear_state(self):
        self._hover = False
        self._pressed = False
        self._hover_t = 0.0
        self._ripple = 0.0
        self.cleared += 1

    def background(self):
        return cw.button_fill(
            self._colors.get("bg", "#141614"),
            self._colors.get("hover_bg", "#1d201d"),
            self._hover_t,
            self._ripple,
            enabled=self._enabled,
        )

    def set_enabled(self, enabled):
        self._enabled = bool(enabled)

    def pop(self):
        pass

    def set(self, value, animate=True, notify=False):
        self.value = value

    def get(self):
        return self.value

    def set_state(self, ratio, caption, number, activity):
        self.state = (ratio, caption, number, activity)

    def set_data(
        self, ratios, goal_ratio, goal_text, day_labels, animate=True, catchup_flags=None
    ):
        self.data = (ratios, goal_ratio, goal_text, day_labels, animate)
        self.catchup_flags = list(catchup_flags or [])


class FakeEntry(FakeWidget):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._buffer = ""

    def insert(self, index, text="", *args, **kwargs):
        text = str(text or "")
        if index in (0, "0") or index == "end" or index == "1.0":
            self._buffer = text + self._buffer
        else:
            self._buffer += text

    def delete(self, start=0, end=None):
        if start in ("1.0", "0", 0) and end in ("end", "end-1c", None):
            self._buffer = ""
        elif isinstance(start, int) and isinstance(end, int):
            self._buffer = self._buffer[:start] + self._buffer[end:]

    def insert_text(self, text):
        self._buffer = str(text or "")

    def get(self, *args, **kwargs):
        return self._buffer


class FakePlaceWidget(FakeWidget):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.placed = None
        self.visible = False

    def place(self, **kwargs):
        self.placed = kwargs
        self.visible = True

    def place_forget(self):
        self.placed = None
        self.visible = False

    def pack(self, *args, **kwargs):
        self._claim_manager("pack")
        self.visible = True
        return None

    def grid(self, *args, **kwargs):
        self._claim_manager("grid")
        self.visible = True
        return None


class FakeTextbox(FakeEntry):
    pass


class FakeCtkCadran(FakeCtk):
    CTkFrame = FakePlaceWidget
    CTkLabel = FakePlaceWidget
    CTkEntry = FakeEntry
    CTkTextbox = FakeTextbox


def _patch_widgets(monkeypatch):
    monkeypatch.setattr(app, "ctk", FakeCtkCadran)
    for name in ("CadranButton", "CadranBar", "CadranSwitch", "CadranArch", "CadranPlot"):
        monkeypatch.setattr(app.cadran_widgets, name, FakeCadranWidget)
    monkeypatch.setattr(app, "BrandMark", FakeWidget)
    monkeypatch.setattr(app, "OrbitDial", FakeWidget)
    monkeypatch.setattr(app, "LanguageSwitch", FakeWidget)
    monkeypatch.setattr(app, "StatusBadge", FakeWidget)


def _bind_methods(dashboard, *names):
    for name in names:
        setattr(
            dashboard,
            name,
            types.MethodType(getattr(app.GlobalExamDashboard, name), dashboard),
        )


def _cadran_dashboard(light=False, tab="activity"):
    dashboard = types.SimpleNamespace(
        appearance="dark" if not light else "light",
        version="3.7.17",
        platform_name="macOS",
        username="adrien",
        license_key="KEY",
        supabase=None,
        db_status=True,
        _full_size=(1120, 760),
        settings=state.normalise_settings({}),
        _use_cadran=True,
        _cadran_light=light,
        _cadran_remember=True,
        _cadran_minimize_to_tray=True,
        _cadran_auto_update=True,
        _cadran_tab=tab,
        _planner_state=planner.default_state(),
        _planner_selected_hours={day: set() for day in range(7)},
        planner_hour_buttons={},
        planner_enabled_switch=FakeWidget(),
        bot=types.SimpleNamespace(
            authorized_email="adrien@example.com",
            running=False,
            browser_ready=False,
            target_activities=0,
            completed_activities=0,
        ),
        _live_progress_payload={},
        _live_progress_tracker=progress.ProgressTracker(),
        _static_texts=[],
        _themed_buttons=[],
        _tool_buttons=[],
        _support_ticket_rows=[],
        _closed=False,
        question_count=20,
        _globalexam_email="adrien@example.com",
        _globalexam_password="secret",
    )
    dashboard.configure = lambda **kwargs: None
    dashboard.append_log = lambda message: None
    dashboard._save_settings_now = lambda: None
    dashboard._tr = lambda key, **kwargs: i18n.t(key, **kwargs)
    dashboard.after = lambda delay, callback, *args: 1
    dashboard.after_cancel = lambda job: None
    dashboard.bind = lambda *args, **kwargs: None
    dashboard._cadran_ctk = FakeCtkCadran
    dashboard._cadran_widgets = app.cadran_widgets
    dashboard._cadran_make_font = lambda role, size, weight="normal": (role, size, weight)
    dashboard._cadran_schedule = app.schedule_ui
    dashboard._cadran_ui = app.ui
    _bind_methods(
        dashboard,
        "_cadran_motion",
        "_cadran_font",
        "_cadran_canvas_font",
        "_cadran_label",
        "_cadran_caption",
        "_cadran_panel",
        "_cadran_button",
        "_cadran_screen_content",
        "_cadran_mount",
        "_cadran_total_height",
        "_cadran_rebuild",
        "_cadran_after_mount_rail",
        "_cadran_toggle_theme",
        "_cadran_set_language",
        "_cadran_rail_configured",
        "_cadran_rail_layout_after",
        "_cadran_layout_rail",
        "_cadran_place_rail",
        "_cadran_rail_hover",
        "_cadran_update_nav",
        "_cadran_cycle_tab",
        "_cadran_describe",
        "_cadran_text_focus",
        "_cadran_arrow_key",
        "_cadran_bind_shortcuts",
        "_cadran_backup_error_text",
        "_cadran_backup_show_error",
        "_cadran_backup_export",
        "_cadran_backup_restore",
        "_cadran_apply_restored_backup",
        "_cadran_show_tab",
        "_cadran_on_tab_enter",
        "_cadran_tickets_loaded_timeout",
        "_cadran_toast",
        "_cadran_build_activity",
        "_cadran_primary_action",
        "_cadran_guard_action",
        "_cadran_guard_event",
        "_cadran_guard_update",
        "_cadran_guard_resume",
        "_cadran_guard_start_batch",
        "_cadran_guard_wait_resume",
        "_cadran_catchup_state",
        "_cadran_catchup_save",
        "_cadran_catchup_now",
        "_cadran_catchup_move",
        "_cadran_catchup_dismiss",
        "_cadran_snapshot",
        "_cadran_saved_batch",
        "_cadran_update_activity",
        "_cadran_build_planner",
        "_cadran_select_day",
        "_cadran_hour_clicked",
        "_cadran_planner_enabled_changed",
        "_cadran_refresh_planner",
        "_cadran_sync_planner_entries_to_old",
        "_cadran_save_planner",
        "_cadran_build_farm",
        "_cadran_farm_entry_values",
        "_cadran_farm_preview",
        "_cadran_farm_set_status",
        "_normal_activity_target",
        "_restore_normal_activity_target",
        "_clear_farm_batch",
        "_cadran_farm_primary",
        "_cadran_start_farm",
        "_cadran_stop_farm",
        "_cadran_refresh_farm",
        "_cadran_build_history",
        "_cadran_refresh_history",
        "_cadran_build_settings",
        "_cadran_refresh_account_state",
        "_cadran_live_test_render",
        "_cadran_live_test",
        "_cadran_live_test_done",
        "_cadran_toggle_password",
        "_cadran_remember_changed",
        "_cadran_switch_startup",
        "_cadran_switch_tray",
        "_cadran_switch_autoupdate",
        "_cadran_copy_credentials_to_old",
        "_cadran_save_settings",
        "_cadran_check_updates",
        "_cadran_build_support",
        "_cadran_refresh_tickets",
        "_cadran_send_ticket",
        "_cadran_ticket_done",
        "_cadran_tick",
    )
    return dashboard


# -- pure logic -------------------------------------------------------------

def test_palette_has_dark_default_and_single_yellow_accent():
    dark = cadran.palette("dark")
    assert dark["bg"] == "#0e0f0e"
    assert dark["accent"] == "#f2c46a"
    assert cadran.palette("dark") == cadran.palette("nonsense")
    assert cadran.palette("light")["bg"] != dark["bg"]


def test_rail_heights_fill_available_space_and_shrink_on_small_window():
    for total in (480, 760, 1080):
        heights = cadran.rail_heights(total, 4)
        assert len(heights) == 4
        assert all(height >= 0 for height in heights)
        used = (
            cadran.RAIL_LOGO_HEIGHT
            + cadran.RAIL_THEME_HEIGHT
            + (4 + 1) * cadran.RAIL_GAP
            + 2 * cadran.RAIL_PADDING
            + sum(heights)
        )
        assert abs(used - total) <= 1
    assert sum(cadran.rail_heights(900, 4)) > sum(cadran.rail_heights(480, 4))


def test_easing_and_blend_edges():
    assert cadran.clamp01(-1) == 0.0 and cadran.clamp01(2) == 1.0
    assert cadran.clamp01("x") == 0.0
    assert cadran.ease_out_cubic(0) == 0.0 and cadran.ease_out_cubic(1) == 1.0
    assert cadran.ease_in_out_cubic(0.5) == pytest.approx(0.5)
    assert cadran.ease_out_back(1) == pytest.approx(1.0)
    assert cadran.blend_hex("#000000", "#ffffff", 0.0) == "#000000"
    assert cadran.blend_hex("#000000", "#ffffff", 1.0) == "#ffffff"
    assert cadran.blend_hex("nope", "#ffffff", 0.2) == "nope"


def test_transition_offsets_follow_tab_order_and_wrap_direction():
    left = cadran.transition_offsets("activity", "planner")
    right = cadran.transition_offsets("planner", "activity")
    assert left[0] < 0 and left[2] > 0
    assert right[0] > 0 and right[2] < 0
    down = cadran.transition_offsets("planner", "activity", from_down=True)
    assert down[1] > 0
    same = cadran.transition_offsets("activity", "activity")
    assert same == (0, 0, 0, 0)


def test_arch_progress_and_remaining_text():
    assert cadran.arch_progress(0, 20) == 0.0
    assert cadran.arch_progress(10, 20) == 0.5
    assert cadran.arch_progress(99, 20) == 1.0
    assert cadran.arch_progress(5, 0) == 0.0
    assert "cadran.remaining.minutes_seconds" in cadran.remaining_text(75, lambda key, **kw: f"{key}:{kw}")


def test_week_and_weekday_helpers():
    now = datetime(2026, 12, 18, 10, 0)
    assert cadran.week_start(now).weekday() == 0
    assert "décembre" in cadran.week_label(now, "fr").lower()
    assert cadran.weekday_short(0, "fr", upper=True) == "LUN"
    assert cadran.weekday_short(0, "en", upper=True) == "MON"
    assert cadran.weekday_title(0, "fr") == "Lundi"
    assert cadran.hours_label(0) == "0 h" and cadran.hours_label(1) == "1 h"
    assert cadran.format_minutes_short(90) == "1 h 30"


def test_planner_cards_show_goals_and_progress():
    planner_state = planner.default_state()
    planner_state.update(
        {
            "needed_minutes": 600,
            "minutes_done": 300,
            "goal_activities": 4,
            "activities_done": 2,
            "target_score_percent": 80,
            "deadline": "2026-12-31",
        }
    )
    cards = cadran.planner_cards(planner_state)
    assert cards["goal_activities"] == 4
    assert cards["activities_done"] == 2
    assert 0 < cards["activities_ratio"] < 1
    assert cards["target_score"] == 80
    assert 0 <= cards["score_ratio"] <= 1


def test_chart_models_have_seven_days_and_goal_lines():
    now = datetime(2026, 12, 18, 12, 0).astimezone()
    entries = [
        {
            "finished_at": now.isoformat(),
            "target": 2,
            "completed": 2,
            "minutes": 5,
            "score": 80,
            "status": "completed",
        }
    ]
    model = cadran.chart_models(
        entries,
        {"needed_minutes": 420, "goal_activities": 7, "target_score_percent": 75},
        now=now,
        language="fr",
    )
    assert {chart["kind"] for chart in model["charts"]} == {"time", "score", "activity"}
    for chart in model["charts"]:
        assert len(chart["ratios"]) == 7
        assert len(chart["day_labels"]) == 7
        assert 0.0 <= chart["goal_ratio"] <= 1.0
        assert all(0.0 <= value <= 1.0 for value in chart["ratios"])
    assert model["summary"]["activities"] >= 1


def test_chart_models_mark_catchup_sessions():
    now = datetime(2026, 12, 18, 12, 0).astimezone()
    today = now.date().isoformat()
    state = {
        "sessions": [
            {
                "id": "catchup:" + today + "T09:00-10:00",
                "date": today,
                "start": "09:00",
                "end": "10:00",
                "planned_minutes": 60,
                "actual_minutes": 45.0,
                "status": "completed",
                "at": 1.0,
            },
            {
                "id": "catchup:2026-12-01T09:00-10:00",
                "date": "2026-12-01",
                "start": "09:00",
                "end": "10:00",
                "planned_minutes": 60,
                "actual_minutes": 90.0,
                "status": "completed",
                "at": 0.5,
            },
        ]
    }
    model = cadran.chart_models([], state, now=now, language="en")
    assert model["summary"]["catchup_sessions"] == 1
    assert model["summary"]["catchup_minutes"] == 45.0
    assert sum(day["catchup_count"] for day in model["days"]) == 1
    for chart in model["charts"]:
        assert len(chart["catchup_flags"]) == 7
        assert chart["catchup_flags"] == [day["catchup_count"] > 0 for day in model["days"]]
        assert sum(chart["catchup_flags"]) == 1


def test_plot_points_stay_inside_bounds():
    points = cadran.chart_plot_points([0.0, 0.5, 1.0], 200, 100, top=8, bottom=8)
    assert len(points) == 3
    assert all(0 <= x <= 200 for x, _ in points)
    assert all(8 <= y <= 92 for _, y in points)
    assert points[0][1] > points[2][1]


def test_ticket_rows_limit_and_normalise():
    rows = cadran.ticket_rows(
        [
            {
                "ticket_number": 12,
                "status": "OPEN",
                "description": "Help",
                "created_at": "2026-12-18T10:00:00",
            },
            "bad",
            {"ticket_number": 13, "status": "closed", "subject": "Done"},
            {"ticket_number": 14},
            {"ticket_number": 15},
        ],
        limit=3,
    )
    assert len(rows) == 3
    assert rows[0] == {
        "number": 12,
        "status": "open",
        "description": "Help",
        "date": "2026-12-18T10:00",
    }
    assert rows[1]["number"] == 13 and rows[1]["status"] == "closed"


def test_cadran_catalog_keys_exist_in_both_languages():
    keys = {key for key in i18n.CATALOG["en"] if key.startswith("cadran.")}
    assert keys == {key for key in i18n.CATALOG["fr"] if key.startswith("cadran.")}
    assert i18n.missing_keys("fr") == set()
    for key in keys:
        assert i18n.placeholders(i18n.CATALOG["en"][key]) == i18n.placeholders(
            i18n.CATALOG["fr"][key]
        )


# -- dashboard mount and screens -------------------------------------------

def test_real_dashboard_uses_cadran_mixin_and_defaults():
    assert issubclass(app.GlobalExamDashboard, app.cadran_ui.CadranMixin)
    source = open("client/app.py", encoding="utf-8").read()
    assert "self._use_cadran = True" in source
    assert "class GlobalExamDashboard(cadran_ui.CadranMixin, ctk.CTk):" in source


def test_mount_builds_all_full_height_tabs_and_rail(monkeypatch):
    _patch_widgets(monkeypatch)
    dashboard = _cadran_dashboard()
    dashboard._cadran_mount()

    assert set(dashboard._cadran_screens) == {
        "activity",
        "planner",
        "farm",
        "history",
        "settings",
        "support",
    }
    assert "farm" in cadran.TAB_IDS and "farm" in cadran.RAIL_NAV_IDS
    assert dashboard._cadran_tab == "activity"
    assert dashboard._cadran_rail.kwargs["width"] == cadran.RAIL_WIDTH
    assert set(dashboard._cadran_rail_buttons) == set(cadran.TAB_IDS)
    assert dashboard._cadran_rail_buttons["activity"]._text == "GE"
    assert dashboard._cadran_theme_btn._text == "☀"
    assert dashboard._cadran_tooltip.kwargs["fg_color"] == cadran.palette("dark")["tooltip_bg"]


def test_all_tabs_place_inside_host_and_animate(monkeypatch):
    _patch_widgets(monkeypatch)
    dashboard = _cadran_dashboard()
    dashboard._cadran_mount()
    host = dashboard._cadran_host
    for tab in cadran.TAB_IDS:
        dashboard._cadran_show_tab(tab, animate=False)
        frame = dashboard._cadran_screens[tab]
        assert dashboard._cadran_tab == tab
        assert frame.visible is True
        assert frame.placed is not None
        assert frame.placed["relwidth"] == 1 and frame.placed["relheight"] == 1
        assert frame in host.children
    dashboard._cadran_show_tab("activity", animate=False)
    dashboard._cadran_show_tab("planner", animate=True)
    assert dashboard._cadran_busy is True


def test_switching_tabs_clears_previous_rail_item_and_only_active_is_yellow(monkeypatch):
    _patch_widgets(monkeypatch)
    dashboard = _cadran_dashboard()
    dashboard._cadran_mount()
    pal = cadran.palette("dark")
    previous = dashboard._cadran_rail_buttons["activity"]
    previous._hover = True
    previous._hover_t = 0.8
    previous._ripple = 0.7
    previous._pressed = True

    dashboard._cadran_show_tab("planner", animate=False)

    assert previous.cleared >= 1
    for tab_id, button in dashboard._cadran_rail_buttons.items():
        fill = button.background()
        if tab_id == "planner":
            assert button._colors["bg"] == cadran.ACCENT_YELLOW
            assert button._colors["fg"] == cadran.ACCENT_ON_YELLOW
            assert fill == cadran.ACCENT_YELLOW
        else:
            assert button._colors["bg"] == pal["rail"]
            assert button._colors["fg"] != cadran.ACCENT_ON_YELLOW
            assert fill == pal["rail"]
            assert button._hover_t == 0.0
            assert button._ripple == 0.0


def _bare_cadran_button():
    button = object.__new__(cw.CadranButton)
    button._bg = cadran.palette("dark")["rail"]
    button._fg = cadran.palette("dark")["muted"]
    button._hover_bg = cadran.palette("dark")["surface_2"]
    button._enabled = True
    button._motion = True
    button._hover = False
    button._pressed = False
    button._hover_t = 0.0
    button._press_t = 0.0
    button._ripple = 0.0
    button._anim_tokens = {}
    button._ripple_token = 0
    button._on_hover = None
    button._draw = lambda: None
    button._exists = lambda: True
    button.after = lambda _ms, _fn: None
    return button


def test_cadran_button_leave_and_clear_state_remove_stuck_hover_and_ripple():
    button = _bare_cadran_button()
    button._on_enter()
    button._hover_t = 1.0
    button._on_press()
    assert button._ripple == 1.0
    button._on_leave()
    assert button._hover is False
    assert button._pressed is False
    assert button._ripple == 0.0
    assert cw.button_fill(
        button._bg, button._hover_bg, button._hover_t, button._ripple
    ) != cw.button_fill(button._bg, button._hover_bg, 0.0, 1.0)

    button._hover = True
    button._pressed = True
    button._hover_t = 0.9
    button._ripple = 0.6
    button.clear_state()
    assert button._hover is False
    assert button._pressed is False
    assert button._hover_t == 0.0
    assert button._press_t == 0.0
    assert button._ripple == 0.0
    assert cw.button_fill(
        button._bg, button._hover_bg, button._hover_t, button._ripple
    ) == button._bg


def test_rail_hover_shows_label_and_theme_toggle_rebuilds_light(monkeypatch):
    _patch_widgets(monkeypatch)
    dashboard = _cadran_dashboard()
    dashboard._cadran_mount()
    dashboard._cadran_rail_hover("planner", True)
    assert dashboard._cadran_tooltip.kwargs["text"]
    dashboard._cadran_rail_hover("planner", False)
    assert dashboard._cadran_tooltip.placed is None
    dashboard._cadran_toggle_theme()
    assert dashboard._cadran_light is True
    assert dashboard._cadran_theme_btn._text == "☾"
    assert dashboard._cadran_pal["bg"] == cadran.palette("light")["bg"]


def test_planner_day_hour_selection_refreshes_and_saves(monkeypatch):
    _patch_widgets(monkeypatch)
    dashboard = _cadran_dashboard()
    dashboard._cadran_mount()
    dashboard._cadran_refresh_planner(animate=False)
    dashboard._cadran_select_day(2)
    dashboard._cadran_hour_clicked(9)
    assert 9 in dashboard._planner_selected_hours[2]
    assert dashboard._cadran_plan_days[2]._text == "1 h"
    assert dashboard._cadran_hour_buttons[9]._colors["bg"] == cadran.ACCENT_YELLOW
    dashboard._cadran_hour_clicked(9)
    assert 9 not in dashboard._planner_selected_hours[2]

    saved = []
    dashboard._read_planner_form = lambda: ({"slots": dashboard._planner_selected_hours}, None)
    dashboard.save_planner = lambda silent=False: saved.append(silent) or True
    assert dashboard._cadran_save_planner() is True
    assert saved == [True]


def test_planner_switch_calls_hidden_handler(monkeypatch):
    _patch_widgets(monkeypatch)
    dashboard = _cadran_dashboard()
    calls = []
    dashboard.on_planner_enabled_toggle = lambda: calls.append(True)
    dashboard._cadran_mount()
    dashboard._cadran_planner_enabled_changed(True)
    assert calls == [True]


def test_history_tab_draws_three_charts(monkeypatch):
    _patch_widgets(monkeypatch)
    dashboard = _cadran_dashboard()
    now = datetime.now().astimezone()
    dashboard._history_entries = lambda: [
        {
            "finished_at": now.isoformat(),
            "target": 2,
            "completed": 2,
            "minutes": 5,
            "score": 80,
            "status": "completed",
        }
    ]
    dashboard._cadran_mount()
    dashboard._cadran_show_tab("history", animate=False)
    assert set(dashboard._cadran_charts) == {"time", "score", "activity"}
    for slot in dashboard._cadran_charts.values():
        assert slot["plot"].data is not None
        assert len(slot["plot"].data[3]) == 7
        assert slot["value"].kwargs["text"] != "—"
    assert "80" in dashboard._cadran_charts["score"]["value"].kwargs["text"]


def test_history_and_planner_show_catchup_sessions(monkeypatch):
    _patch_widgets(monkeypatch)
    dashboard = _cadran_dashboard()
    now = datetime.now().astimezone()
    today = now.date().isoformat()
    dashboard._planner_state = planner.normalise_state(
        {
            "catchup": {"count": 1, "minutes": 60},
            "catchup_slots": [
                {"id": "catchup:slot", "date": today, "start": "09:00", "end": "10:00"}
            ],
            "sessions": [
                {
                    "id": "catchup:done",
                    "date": today,
                    "start": "08:00",
                    "end": "09:00",
                    "planned_minutes": 60,
                    "actual_minutes": 60.0,
                    "status": "completed",
                    "at": 1.0,
                }
            ],
        }
    )
    dashboard._cadran_mount()
    dashboard._cadran_show_tab("history", animate=False)
    assert "1" in dashboard._cadran_history_catchup_lbl.kwargs["text"]
    for slot in dashboard._cadran_charts.values():
        assert True in slot["plot"].catchup_flags
    dashboard._cadran_show_tab("planner", animate=False)
    assert "1" in dashboard._cadran_plan_catchup_lbl.kwargs["text"]


def test_settings_saves_credentials_and_switches(monkeypatch):
    _patch_widgets(monkeypatch)
    dashboard = _cadran_dashboard()
    cleared = []
    store = types.SimpleNamespace(clear=lambda: cleared.append("clear"))
    dashboard._globalexam_store = store
    dashboard._globalexam_password_saved = False
    dashboard.save_globalexam_account = lambda: (
        setattr(dashboard, "_globalexam_password_saved", True),
        setattr(dashboard, "_globalexam_email", dashboard.globalexam_email_entry.get()),
    )
    dashboard._cadran_mount()
    dashboard.globalexam_email_entry = FakeEntry()
    dashboard.globalexam_password_entry = FakeEntry()
    dashboard._cadran_email_entry.delete(0, "end")
    dashboard._cadran_email_entry.insert(0, "adrien@example.com")
    dashboard._cadran_password_entry.delete(0, "end")
    dashboard._cadran_password_entry.insert(0, "pw")
    assert dashboard._cadran_save_settings() is True
    assert dashboard.globalexam_email_entry.get() == "adrien@example.com"
    assert dashboard.globalexam_password_entry.get() == "pw"

    dashboard._cadran_remember_changed(False)
    assert dashboard._cadran_remember is False
    assert "clear" in cleared
    dashboard._cadran_save_settings()
    assert dashboard._globalexam_password == "pw"

    dashboard._cadran_switch_tray(False)
    assert dashboard._cadran_minimize_to_tray is False
    dashboard._cadran_switch_autoupdate(False)
    assert dashboard._cadran_auto_update is False
    dashboard._cadran_switch_startup(True)
    assert dashboard.settings["auto_start"] is True


def test_support_lists_tickets_and_sends_via_worker(monkeypatch):
    _patch_widgets(monkeypatch)
    dashboard = _cadran_dashboard()
    dashboard._support_ticket_rows = [
        {
            "ticket_number": 7,
            "status": "open",
            "description": "Login issue",
            "created_at": "2026-12-18",
        }
    ]
    dashboard._cadran_mount()
    dashboard._cadran_show_tab("support", animate=False)
    dashboard._cadran_tickets_loading = False
    dashboard._cadran_refresh_tickets()
    assert dashboard._cadran_ticket_list.children

    dashboard._cadran_ticket_subject.insert(0, "Subject")
    dashboard._cadran_ticket_message.insert("1.0", "Message")

    class FakeThread:
        def __init__(self, target, daemon=False):
            self.target = target
            self.daemon = daemon

        def start(self):
            self.target()

    monkeypatch.setattr(app.cadran_ui.threading, "Thread", FakeThread)
    monkeypatch.setattr(
        app.cadran_ui.support,
        "write_support_report",
        lambda **kw: ("archive.zip", "report"),
    )
    monkeypatch.setattr(
        app.cadran_ui.support,
        "build_ticket_report",
        lambda path, text: {"report_text": text},
    )
    monkeypatch.setattr(
        app.cadran_ui.support,
        "create_ticket",
        lambda *a, **kw: {"ok": True, "ticket_number": 42},
    )
    dashboard._cadran_schedule = lambda obj, fn, result: fn(result)
    dashboard._cadran_send_ticket()
    assert dashboard._support_ticket_sending is False
    assert "42" in dashboard._cadran_support_status.kwargs["text"]


def test_activity_tick_updates_arch_and_primary_button(monkeypatch):
    _patch_widgets(monkeypatch)
    dashboard = _cadran_dashboard()
    dashboard._cadran_mount()
    dashboard.bot.running = True
    dashboard.bot.target_activities = 3
    dashboard.bot.completed_activities = 1
    dashboard._cadran_arch_anim = False
    dashboard._cadran_tick(dashboard._cadran_gen)
    assert dashboard._cadran_arch.state is not None
    assert dashboard._cadran_primary_btn._text == i18n.t("pause")
    dashboard.bot.running = False
    dashboard._cadran_tick(dashboard._cadran_gen)
    assert dashboard._cadran_primary_btn._text == i18n.t("start")


def test_toast_places_and_hides(monkeypatch):
    _patch_widgets(monkeypatch)
    dashboard = _cadran_dashboard()
    dashboard._cadran_mount()
    dashboard._cadran_toast("Saved")
    assert dashboard._cadran_toast_label.kwargs["text"] == "Saved"
    assert dashboard._cadran_toast_label.placed is not None
