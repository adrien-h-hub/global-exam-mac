"""Real Tk/CustomTkinter layout checks for Cadran in EN/FR and light/dark.

These tests open a real window under a display (CI uses Xvfb).  They check that
every visible widget stays inside its screen, that key controls are visible and
do not overlap, and they save a screenshot when the display allows it.
"""

import os
import platform
import time
import types
from datetime import datetime, timedelta

import pytest

from client import app
from client.orbit import cadran, config, i18n, planner, progress, state

pytest.importorskip("tkinter")
ctk = pytest.importorskip("customtkinter")

pytestmark = pytest.mark.skipif(
    not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")),
    reason="Real UI tests need a display (CI uses xvfb-run).",
)


class _RealCadran(app.cadran_ui.CadranMixin, ctk.CTk):
    pass


def _sample_planner_state():
    today = datetime.now().date()
    return planner.normalise_state(
        {
            "enabled": True,
            "deadline": (today + timedelta(days=10)).isoformat(),
            "needed_minutes": 600,
            "goal_activities": 20,
            "activities_done": 4,
            "target_score_percent": 80,
            "score_correct": 30,
            "score_total": 40,
            "slots": {str(today.weekday()): [{"start": "09:00", "end": "10:00"}]},
            "catchup": {"count": 1, "minutes": 60},
            "catchup_slots": [
                {
                    "id": "catchup:ui",
                    "date": today.isoformat(),
                    "start": "18:00",
                    "end": "19:00",
                }
            ],
            "sessions": [
                {
                    "id": "catchup:ui-done",
                    "date": today.isoformat(),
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


def _make_dashboard(light, language):
    i18n.set_language(language)
    ctk.set_appearance_mode("light" if light else "dark")
    root = _RealCadran()
    root.withdraw()
    root.geometry("1120x760+0+0")
    root.title("Cadran real UI check")
    root.appearance = "light" if light else "dark"
    root.version = config.CURRENT_VERSION
    root.platform_name = platform.system() or "Linux"
    root.username = "adrien"
    root.license_key = "KEY"
    root.supabase = None
    root.db_status = True
    root._full_size = (1120, 760)
    root.settings = state.normalise_settings({})
    root._use_cadran = True
    root._cadran_light = bool(light)
    root._cadran_remember = True
    root._cadran_minimize_to_tray = True
    root._cadran_auto_update = True
    root._cadran_tab = "activity"
    root._planner_state = _sample_planner_state()
    root._planner_selected_hours = {day: set() for day in range(7)}
    root.planner_hour_buttons = {}
    root.planner_enabled_switch = None
    root.bot = types.SimpleNamespace(
        authorized_email="adrien@example.com",
        running=False,
        browser_ready=False,
        engine_alive=False,
        target_activities=0,
        completed_activities=0,
        engine_error=None,
        guard_dismiss_popup=False,
    )
    root._live_progress_payload = {}
    root._live_progress_tracker = progress.ProgressTracker()
    root._support_ticket_rows = []
    root._closed = False
    root.question_count = 20
    root._globalexam_email = "adrien@example.com"
    root._globalexam_password = "secret"
    root._globalexam_password_saved = True
    root.append_log = lambda message: None
    root._save_settings_now = lambda: None
    root._tr = lambda key, **kwargs: i18n.t(key, **kwargs)
    root._cadran_ctk = ctk
    root._cadran_widgets = app.cadran_widgets
    root._cadran_make_font = app._font
    root._cadran_schedule = app.schedule_ui
    root._cadran_ui = None
    now = datetime.now().astimezone()
    root._history_entries = lambda: [
        {
            "finished_at": now.isoformat(),
            "target": 2,
            "completed": 2,
            "minutes": 5,
            "score": 80,
            "status": "completed",
        }
    ]
    root.deiconify()
    root._cadran_mount()
    root.update_idletasks()
    root.update()
    time.sleep(0.05)
    root.update()
    return root


def _descendants(widget):
    for child in widget.winfo_children():
        yield child
        yield from _descendants(child)


def _inside(child, parent, tolerance=2):
    cx = child.winfo_rootx()
    cy = child.winfo_rooty()
    cw = child.winfo_width()
    ch = child.winfo_height()
    px = parent.winfo_rootx()
    py = parent.winfo_rooty()
    pw = parent.winfo_width()
    ph = parent.winfo_height()
    return (
        cx >= px - tolerance
        and cy >= py - tolerance
        and cx + cw <= px + pw + tolerance
        and cy + ch <= py + ph + tolerance
    )


def _overlaps(first, second):
    ax = first.winfo_rootx()
    ay = first.winfo_rooty()
    bx = second.winfo_rootx()
    by = second.winfo_rooty()
    aw, ah = first.winfo_width(), first.winfo_height()
    bw, bh = second.winfo_width(), second.winfo_height()
    return not (ax + aw <= bx or bx + bw <= ax or ay + ah <= by or by + bh <= ay)


def _grab(root, path):
    try:
        from PIL import ImageGrab

        if platform.system() == "Linux":
            image = ImageGrab.grab(xdisplay=os.environ.get("DISPLAY"))
        else:
            image = ImageGrab.grab()
        box = (
            root.winfo_rootx(),
            root.winfo_rooty(),
            root.winfo_rootx() + root.winfo_width(),
            root.winfo_rooty() + root.winfo_height(),
        )
        shot = image.crop(box)
        shot.save(path)
        extrema = shot.convert("RGB").getextrema()
        return max(high - low for low, high in extrema) > 20
    except Exception:
        return None


@pytest.mark.parametrize("language", ["en", "fr"])
@pytest.mark.parametrize("light", [False, True])
def test_cadran_real_window_layout_all_tabs(light, language, tmp_path):
    previous_language = i18n.get_language()
    root = _make_dashboard(light, language)
    try:
        assert root.winfo_width() >= 1100
        assert root.winfo_height() >= 740
        for tab in cadran.TAB_IDS:
            root._cadran_show_tab(tab, animate=False)
            root.update_idletasks()
            root.update()
            frame = root._cadran_screens[tab]
            assert frame.winfo_ismapped(), f"{tab} is not visible"
            assert frame.winfo_width() >= 900
            assert frame.winfo_height() >= 600
            for child in _descendants(frame):
                if not child.winfo_ismapped():
                    continue
                if child.winfo_width() <= 1 or child.winfo_height() <= 1:
                    continue
                scroll_cls = getattr(ctk, "CTkScrollableFrame", None)
                if scroll_cls is not None and isinstance(child, scroll_cls):
                    # The scroll body may be taller than its clipped viewport;
                    # it must still stay inside the screen horizontally.
                    assert child.winfo_rootx() >= frame.winfo_rootx() - 1
                    assert (
                        child.winfo_rootx() + child.winfo_width()
                        <= frame.winfo_rootx() + frame.winfo_width() + 1
                    )
                    continue
                assert _inside(child, frame), (
                    f"{language}/{'light' if light else 'dark'} {tab}: "
                    f"{child} is outside the screen at "
                    f"{child.winfo_rootx()},{child.winfo_rooty()} "
                    f"{child.winfo_width()}x{child.winfo_height()}"
                )
            if tab == "activity":
                assert root._cadran_primary_btn.winfo_ismapped()
                assert not _overlaps(root._cadran_primary_btn, root._cadran_live_btn)
            elif tab == "planner":
                assert root._cadran_plan_save_btn.winfo_ismapped()
                assert root._cadran_catchup_card.winfo_ismapped()
                buttons = [
                    root._cadran_catchup_now_btn,
                    root._cadran_catchup_move_btn,
                    root._cadran_catchup_dismiss_btn,
                ]
                for button in buttons:
                    assert button.winfo_ismapped()
                    assert button.winfo_width() >= 40
                for index, first in enumerate(buttons):
                    for second in buttons[index + 1 :]:
                        assert not _overlaps(first, second)
            elif tab == "history":
                cards = [slot["card"] for slot in root._cadran_charts.values()]
                assert len(cards) == 3
                for card in cards:
                    assert card.winfo_ismapped()
                    assert card.winfo_height() >= 60
                for index, first in enumerate(cards):
                    for second in cards[index + 1 :]:
                        assert not _overlaps(first, second)
                assert "1" in root._cadran_history_catchup_lbl.cget("text")
            elif tab == "settings":
                assert root._cadran_live_test_btn.winfo_ismapped()
                assert root._cadran_live_test_stage.winfo_ismapped()
                assert root._cadran_live_test_last.winfo_ismapped()
                assert root._cadran_live_test_result.winfo_ismapped()
                assert not _overlaps(
                    root._cadran_live_test_btn,
                    root._cadran_live_test_result,
                )
                assert root._cadran_backup_export_btn.winfo_ismapped()
                assert root._cadran_backup_restore_btn.winfo_ismapped()
                assert not _overlaps(
                    root._cadran_backup_export_btn,
                    root._cadran_backup_restore_btn,
                )
            elif tab == "farm":
                assert root._cadran_farm_btn.winfo_ismapped()
                assert root._cadran_farm_target_lbl.winfo_ismapped()
            elif tab == "support":
                assert root._cadran_ticket_send_btn.winfo_ismapped()
            for child in _descendants(frame):
                if isinstance(
                    child,
                    (app.cadran_widgets.CadranButton, app.cadran_widgets.CadranSwitch),
                ):
                    assert bool(child.cget("takefocus")) is True
                    assert str(getattr(child, "_a11y_name", "")).strip()
            show = _grab(
                root,
                tmp_path / f"cadran-{language}-{'light' if light else 'dark'}-{tab}.png",
            )
            if show is not None:
                assert show, f"blank screenshot for {tab}"
    finally:
        root._closed = True
        try:
            root.destroy()
        except Exception:
            pass
        ctk.set_appearance_mode("dark")
        i18n.set_language(previous_language)


@pytest.mark.parametrize("light", [False, True])
def test_cadran_palette_contrast_meets_wcag_aa(light):
    palette = cadran.palette("light" if light else "dark")
    pairs = (
        ("text", "bg"),
        ("text", "surface"),
        ("muted", "bg"),
        ("muted", "surface"),
        ("muted", "field"),
        ("accent", "bg"),
        ("accent", "surface"),
        ("accent_text", "accent"),
    )
    for foreground, background in pairs:
        ratio = cadran.contrast_ratio(palette[foreground], palette[background])
        assert ratio >= 4.5, f"{foreground}/{background} contrast is {ratio:.2f}"


def _scroll_frame(frame):
    for child in _descendants(frame):
        if child.__class__.__name__ == "CTkScrollableFrame":
            return child
    return None


def _within(widget, ancestor):
    current = widget
    while current is not None:
        if current is ancestor:
            return True
        current = getattr(current, "master", None)
    return False


def test_cadran_real_min_window_fits_and_scrolls_to_actions():
    root = _make_dashboard(False, "en")
    try:
        root.geometry("1080x620+0+0")
        for _ in range(4):
            root.update_idletasks()
            root.update()
        for tab in cadran.TAB_IDS:
            root._cadran_show_tab(tab, animate=False)
            for _ in range(3):
                root.update_idletasks()
                root.update()
            frame = root._cadran_screens[tab]
            assert frame.winfo_width() >= 900
            assert frame.winfo_height() >= 600
            scroll = _scroll_frame(frame)
            assert scroll is not None
            canvas = scroll._parent_canvas
            assert scroll.winfo_width() <= frame.winfo_width() + 1
            tolerance = 2
            for child in _descendants(frame):
                if not child.winfo_ismapped():
                    continue
                if child.winfo_width() <= 1 or child.winfo_height() <= 1:
                    continue
                assert child.winfo_rootx() >= frame.winfo_rootx() - tolerance
                assert (
                    child.winfo_rootx() + child.winfo_width()
                    <= frame.winfo_rootx() + frame.winfo_width() + tolerance
                ), f"min size: {tab} {child} overflows horizontally"
                if not _within(child, scroll):
                    assert child.winfo_rooty() >= frame.winfo_rooty() - tolerance
                    assert (
                        child.winfo_rooty() + child.winfo_height()
                        <= frame.winfo_rooty() + frame.winfo_height() + tolerance
                    ), f"min size: {tab} {child} overflows vertically"
            if tab == "farm":
                assert _inside(root._cadran_farm_btn, frame)
            actions = []
            if tab == "planner":
                actions = [
                    root._cadran_plan_save_btn,
                    root._cadran_catchup_card,
                ]
            elif tab == "settings":
                actions = [
                    root._cadran_live_test_btn,
                    root._cadran_backup_export_btn,
                    root._cadran_backup_restore_btn,
                ]
            if actions:
                canvas.yview_moveto(1.0)
                for _ in range(2):
                    root.update_idletasks()
                    root.update()
                for action in actions:
                    assert action.winfo_ismapped()
                    assert _inside(action, frame), f"min size: {tab} {action} unreachable"
    finally:
        root._closed = True
        try:
            root.destroy()
        except Exception:
            pass


@pytest.mark.parametrize("scale", [1.25, 1.5, 2.0])
def test_cadran_real_high_dpi_scaling_scales_widgets(scale):
    from customtkinter.windows.widgets.scaling.scaling_tracker import ScalingTracker

    previous_widget = ScalingTracker.widget_scaling
    previous_window = ScalingTracker.window_scaling
    try:
        ScalingTracker.set_widget_scaling(scale)
        ScalingTracker.set_window_scaling(scale)
        root = _make_dashboard(False, "en")
        try:
            root.update_idletasks()
            root.update()
            assert root._get_window_scaling() == pytest.approx(scale)
            root._cadran_show_tab("farm", animate=False)
            for _ in range(2):
                root.update_idletasks()
                root.update()
            button = root._cadran_farm_btn
            assert button._scale == pytest.approx(scale)
            assert button.winfo_width() >= int(round(180 * scale)) - 4
            assert button.winfo_height() >= int(round(42 * scale)) - 4
            bar = root._cadran_farm_bar
            assert bar._scale == pytest.approx(scale)
            assert bar.winfo_height() >= int(round(8 * scale)) - 4
            rail = root._cadran_rail_buttons["farm"]
            assert rail._scale == pytest.approx(scale)
            assert rail.winfo_width() >= int(round(cadran.RAIL_BUTTON_WIDTH * scale)) - 4
            for tab in cadran.TAB_IDS:
                root._cadran_show_tab(tab, animate=False)
                root.update_idletasks()
                root.update()
                frame = root._cadran_screens[tab]
                assert frame.winfo_width() >= int(900 * scale)
                scroll = _scroll_frame(frame)
                tolerance = 2 * scale
                for child in _descendants(frame):
                    if not child.winfo_ismapped():
                        continue
                    if child.winfo_width() <= 1 or child.winfo_height() <= 1:
                        continue
                    assert child.winfo_rootx() >= frame.winfo_rootx() - tolerance
                    assert (
                        child.winfo_rootx() + child.winfo_width()
                        <= frame.winfo_rootx() + frame.winfo_width() + tolerance
                    ), f"scale {scale}: {tab} {child} overflows horizontally"
                    if scroll is not None and not _within(child, scroll):
                        assert child.winfo_rooty() >= frame.winfo_rooty() - tolerance
                        assert (
                            child.winfo_rooty() + child.winfo_height()
                            <= frame.winfo_rooty() + frame.winfo_height() + tolerance
                        ), f"scale {scale}: {tab} {child} overflows vertically"
        finally:
            root._closed = True
            try:
                root.destroy()
            except Exception:
                pass
            ctk.set_appearance_mode("dark")
            i18n.set_language("en")
    finally:
        ScalingTracker.set_widget_scaling(previous_widget)
        ScalingTracker.set_window_scaling(previous_window)


def test_cadran_real_200_percent_on_1080p_window_stays_usable():
    from customtkinter.windows.widgets.scaling.scaling_tracker import ScalingTracker

    previous_widget = ScalingTracker.widget_scaling
    previous_window = ScalingTracker.window_scaling
    try:
        ScalingTracker.set_widget_scaling(2.0)
        ScalingTracker.set_window_scaling(2.0)
        root = _make_dashboard(False, "en")
        try:
            root.geometry("920x481+0+0")
            for _ in range(4):
                root.update_idletasks()
                root.update()
            assert root.winfo_height() <= int(481 * 2) + 4
            for tab in cadran.TAB_IDS:
                root._cadran_show_tab(tab, animate=False)
                for _ in range(2):
                    root.update_idletasks()
                    root.update()
                frame = root._cadran_screens[tab]
                assert frame.winfo_height() >= 900
                scroll = _scroll_frame(frame)
                assert scroll is not None
                canvas = scroll._parent_canvas
                tolerance = 4
                for child in _descendants(frame):
                    if not child.winfo_ismapped():
                        continue
                    if child.winfo_width() <= 1 or child.winfo_height() <= 1:
                        continue
                    assert child.winfo_rootx() >= frame.winfo_rootx() - tolerance
                    assert (
                        child.winfo_rootx() + child.winfo_width()
                        <= frame.winfo_rootx() + frame.winfo_width() + tolerance
                    ), f"200%: {tab} {child} overflows horizontally"
                if tab == "planner":
                    canvas.yview_moveto(1.0)
                    for _ in range(2):
                        root.update_idletasks()
                        root.update()
                    assert _inside(root._cadran_plan_save_btn, frame)
        finally:
            root._closed = True
            try:
                root.destroy()
            except Exception:
                pass
            ctk.set_appearance_mode("dark")
            i18n.set_language("en")
    finally:
        ScalingTracker.set_widget_scaling(previous_widget)
        ScalingTracker.set_window_scaling(previous_window)


def _rail_button_fill(button):
    for item in button.find_all():
        if button.type(item) == "polygon":
            return button.itemcget(item, "fill")
    return ""


def test_cadran_real_tab_switch_leaves_only_active_rail_item_yellow():
    root = _make_dashboard(False, "en")
    try:
        root._cadran_show_tab("planner", animate=False)
        root.update_idletasks()
        root.update()
        rail = root._cadran_rail_buttons
        pal = cadran.palette("dark")
        planner = rail["planner"]
        planner._hover = True
        planner._hover_t = 1.0
        planner._ripple = 0.8
        planner._pressed = True

        root._cadran_show_tab("settings", animate=False)
        root.update_idletasks()
        root.update()

        assert _rail_button_fill(rail["settings"]) == cadran.ACCENT_YELLOW
        assert rail["settings"]._hover_t == 0.0
        assert rail["settings"]._ripple == 0.0
        for tab_id, button in rail.items():
            if tab_id == "settings":
                continue
            assert _rail_button_fill(button) == pal["rail"]
            assert button._hover_t == 0.0
            assert button._ripple == 0.0
        assert planner._pressed is False
    finally:
        root._closed = True
        try:
            root.destroy()
        except Exception:
            pass
        ctk.set_appearance_mode("dark")
        i18n.set_language("en")


def test_cadran_real_keyboard_focus_activation_and_tab_shortcuts():
    previous_language = i18n.get_language()
    root = _make_dashboard(False, "en")
    try:
        clicks = []
        button = app.cadran_widgets.CadranButton(
            root, text="Probe button", command=lambda: clicks.append("click")
        )
        button.pack(side="bottom")
        root.update_idletasks()
        root.update()
        assert bool(button.cget("takefocus")) is True
        assert button._a11y_name == "Probe button"
        button.focus_force()
        root.update()
        button.event_generate("<Return>")
        root.update()
        button.event_generate("<space>")
        root.update()
        assert clicks == ["click", "click"]
        assert button._focused is True

        switch = app.cadran_widgets.CadranSwitch(
            root, value=False, command=lambda value: clicks.append(value), motion=False
        )
        switch.pack(side="bottom")
        root.update_idletasks()
        root.update()
        assert bool(switch.cget("takefocus")) is True
        assert str(getattr(switch, "_a11y_name", "")).strip()
        switch.focus_force()
        root.update()
        switch.event_generate("<Return>")
        root.update()
        assert switch.get() is True
        assert clicks[-1] is True

        root.focus_force()
        root._cadran_show_tab("activity", animate=False)
        root.update()
        root.event_generate("<Control-Key-2>")
        root.update()
        assert root._cadran_tab == "planner"
        entry_event = types.SimpleNamespace(
            widget=types.SimpleNamespace(winfo_class=lambda: "Entry")
        )
        root._cadran_tab = "activity"
        assert root._cadran_arrow_key(1, entry_event) is None
        assert root._cadran_tab == "activity"
    finally:
        root._closed = True
        try:
            root.destroy()
        except Exception:
            pass
        ctk.set_appearance_mode("dark")
        i18n.set_language(previous_language)
