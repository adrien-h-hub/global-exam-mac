"""CustomTkinter UI and application entry point."""

import asyncio
import json
import logging
import math
import os
import queue
import platform
import plistlib
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import threading
import time
import tkinter as tk
import traceback
import types
import webbrowser
import zipfile
from datetime import datetime, timedelta
from tkinter import filedialog
from tkinter import messagebox as tk_messagebox

import customtkinter as ctk

from .launcher import (
    RELEASE_PAGE_URL,
    UpdateError,
    candidate_manifest_urls,
    check_for_update,
    cleanup_macos_installs,
    clear_update_result,
    default_manifest_url,
    evaluate_update_result,
    has_rollback,
    read_update_result,
    relocate_macos_install,
    relocate_windows_install,
    rollback as rollback_update,
    run as run_update,
    running_app_path,
    uninstall_windows,
    update_target_info,
)
from .orbit import config
from .orbit import (
    analyzer,
    auth,
    cadran_ui,
    cadran_widgets,
    health,
    history,
    i18n,
    keepalive,
    logging_setup,
    design as design_b,
    liveview,
    macos as macos_module,
    multi as multi_mode,
    multi_check,
    notify,
    owner,
    pacing,
    planner,
    plans,
    preflight,
    progress,
    renewal,
    state as orbit_state,
    support,
    tray as tray_module,
    ui,
)
from .orbit.auth import (
    AuthError,
    DeviceNotRegisteredError,
    ExpiredLicenceError,
    authenticate_with_refresh,
    check_saved_licence_details,
    list_devices,
    load_secrets,
    register_device,
    remove_device,
    report_session_status,
)
from .orbit.config import (
    APP_NAME,
    CURRENT_VERSION,
    IS_MAC,
    IS_WINDOWS,
)
from .orbit.engine import (
    BotController,
    clear_engine_error,
    detect_installed_browsers,
    playwright_chromium_installed,
    playwright_driver_command,
    read_engine_error,
)
from .orbit.hwid import candidate_hwids
from .orbit.macos import apply_scaling, fit_window_size, shortcut_bindings
from .orbit.session import SessionStore

# Design B layout constants, shared by every screen and by the tests.
BG = design_b.BG
INK = design_b.INK
MUTED = design_b.MUTED
SOFT = design_b.SOFT
ACCENT = design_b.ACCENT
STRIP_WIDTH = design_b.STRIP_WIDTH
RAIL_WIDTH = design_b.RAIL_WIDTH
SIDEBAR_WIDTH = design_b.SIDEBAR_WIDTH
STRIP_PADDING = design_b.STRIP_PADDING
STRIP_GAP = design_b.STRIP_GAP
PAGE_PADDING = design_b.PAGE_PADDING
PAGE_GAP = design_b.PAGE_GAP
CARD_RADIUS = design_b.CARD_RADIUS
CARD_PADDING = design_b.CARD_PADDING
CARD_GAP = design_b.CARD_GAP
LOGIN_CARD_WIDTH = design_b.LOGIN_CARD_WIDTH
LOGIN_CARD_RADIUS = design_b.LOGIN_CARD_RADIUS
CONSOLE_LEFT_WIDTH = design_b.CONSOLE_LEFT_WIDTH
CONSOLE_RIGHT_WIDTH = design_b.CONSOLE_RIGHT_WIDTH
CONSOLE_GAP = design_b.CONSOLE_GAP
ACTIVITIES_ROW_WIDTH = design_b.ACTIVITIES_ROW_WIDTH
SETTINGS_CARD_WIDTH = design_b.SETTINGS_CARD_WIDTH
HISTORY_STAT_WIDTH = design_b.HISTORY_STAT_WIDTH
HISTORY_CHART_WIDTH = design_b.HISTORY_CHART_WIDTH
MULTI_CARD_WIDTH = design_b.MULTI_CARD_WIDTH
MULTI_ROW_WIDTH = design_b.MULTI_ROW_WIDTH
OWNER_CARD_WIDTH = design_b.OWNER_CARD_WIDTH
OWNER_ROW_WIDTH = design_b.OWNER_ROW_WIDTH
LANGUAGE_SWITCH_WIDTH = design_b.LANGUAGE_SWITCH_WIDTH
LANGUAGE_HALF_WIDTH = design_b.LANGUAGE_HALF_WIDTH
QUESTION_BUTTON_WIDTH = design_b.QUESTION_BUTTON_WIDTH
RHYTHM_BUTTON_WIDTH = design_b.RHYTHM_BUTTON_WIDTH
START_BUTTON_WIDTH = design_b.START_BUTTON_WIDTH
UPDATE_CARD_WIDTH = design_b.UPDATE_CARD_WIDTH
UPDATE_LATER_WIDTH = design_b.UPDATE_LATER_WIDTH
UPDATE_NOW_WIDTH = design_b.UPDATE_NOW_WIDTH
RAIL_ICONS = design_b.RAIL_ICONS
HISTORY_CHART_BARS = design_b.HISTORY_CHART_BARS
HISTORY_CHART_DAYS = design_b.HISTORY_CHART_DAYS
WINDOW_WIDTH = design_b.WINDOW_WIDTH
WINDOW_HEIGHT = design_b.WINDOW_HEIGHT

# Follow the macOS appearance: CustomTkinter restyles its chrome live and the
# badge/text palettes are re-synced by the dashboard's low-frequency watcher.
ctk.set_appearance_mode("system")
ctk.set_default_color_theme("blue")

# Cadran animated canvas widgets (exposed for tests that swap the toolkit).
CadranButton = cadran_widgets.CadranButton
CadranBar = cadran_widgets.CadranBar
CadranSwitch = cadran_widgets.CadranSwitch
CadranArch = cadran_widgets.CadranArch
CadranPlot = cadran_widgets.CadranPlot


def _font(role, size, weight="normal"):
    """Night Orbit type: Bricolage, Atkinson Hyperlegible or JetBrains Mono."""
    return ctk.CTkFont(family=ui.font_family(role), size=size, weight=weight)


def _canvas_font(role, size, weight="normal"):
    """Font tuple for tk.Canvas text drawn by the orbit dials."""
    return (ui.font_family(role), int(size), weight)


def _scaled_canvas_font(role, size, weight, scale):
    return cadran_widgets._scaled_font(_canvas_font(role, size, weight), scale)


def _format_last_seen(value):
    """Show a server timestamp as a short local date and time."""
    text = str(value or "").strip()
    if not text:
        return i18n.t("devices.never")
    try:
        stamp = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return text[:16]
    if stamp.tzinfo is not None:
        stamp = stamp.astimezone()
    return stamp.strftime("%Y-%m-%d %H:%M")


def _dot(parent, color, size=6):
    """A round status marker used by the sidebar, hero and loading steps."""
    return ctk.CTkFrame(
        parent,
        width=size,
        height=size,
        corner_radius=size // 2,
        fg_color=color,
    )


def _rounded_points(x0, y0, x1, y1, radius, steps=5):
    """Polygon points for a rounded rectangle on a Tk canvas."""
    import math

    r = max(0.0, min(float(radius), (x1 - x0) / 2, (y1 - y0) / 2))
    points = []
    corners = (
        (x1 - r, y0 + r, -90),
        (x1 - r, y1 - r, 0),
        (x0 + r, y1 - r, 90),
        (x0 + r, y0 + r, 180),
    )
    for cx, cy, start in corners:
        for step in range(steps + 1):
            angle = math.radians(start + 90 * step / steps)
            points.extend((cx + r * math.cos(angle), cy + r * math.sin(angle)))
    return points


def _orbit_points(cx, cy, rx, ry, angle_deg, steps=40):
    """Polygon points for a tilted orbit ellipse on a Tk canvas."""
    import math

    angle = math.radians(angle_deg)
    points = []
    for step in range(steps):
        theta = 2 * math.pi * step / steps
        x = rx * math.cos(theta)
        y = ry * math.sin(theta)
        points.extend(
            (
                cx + x * math.cos(angle) - y * math.sin(angle),
                cy + x * math.sin(angle) + y * math.cos(angle),
            )
        )
    return points


def _fit_button_width(text, minimum, padding=28):
    """Width estimate for a translated button label."""
    return max(minimum, len(str(text)) * 6 + padding)


def _stable_width_for(keys, minimum=64, padding=28, **kwargs):
    """Widest label width across both languages so a switch never moves a button."""
    if isinstance(keys, str):
        keys = [keys]
    widths = [minimum]
    for key in keys:
        for language in ("en", "fr"):
            try:
                text = i18n.translate(language, key, **kwargs)
            except Exception:
                continue
            widths.append(_fit_button_width(text, minimum, padding=padding))
    return max(widths)


def _eyebrow_row(parent, text, style, font_size=8):
    """Sky overline label used above Night Orbit headings."""
    row = ctk.CTkFrame(parent, fg_color="transparent")
    ctk.CTkLabel(
        row,
        text=str(text).upper(),
        text_color=style.get("sky", style["muted"]),
        font=_font("mono", font_size, "bold"),
        height=14,
    ).pack(side="left")
    return row


def _wordmark(parent, colors, stacked=False, size=14):
    """Two-tone Orbit / AutoPilot wordmark shared by every window."""
    frame = ctk.CTkFrame(parent, fg_color="transparent")
    text = i18n.t("app.wordmark")
    first, _, rest = text.partition(" ")
    primary = ctk.CTkLabel(
        frame,
        text=first,
        text_color=colors["text"],
        font=_font("display", size, "bold"),
        anchor="w",
    )
    accent = ctk.CTkLabel(
        frame,
        text=rest,
        text_color=colors["accent"],
        font=_font("display", size, "bold"),
        anchor="w",
    )
    if stacked:
        primary.pack(anchor="w")
        accent.pack(anchor="w")
    else:
        primary.pack(side="left")
        accent.pack(side="left", padx=(4, 0))
    frame.primary_label = primary
    frame.accent_label = accent
    return frame


def _window_header(parent, style, version, platform_name, padx):
    """Night Orbit brand header shared by the loading splash and login sheet."""
    header = ctk.CTkFrame(parent, fg_color=style["bg"], corner_radius=0)
    header.pack(fill="x", padx=padx, pady=(20, 0))
    brand = ctk.CTkFrame(header, fg_color="transparent")
    brand.pack(side="left")
    BrandMark(brand, 36, style["bg"]).pack(side="left", padx=(0, 11))
    _wordmark(brand, style, stacked=False, size=14).pack(side="left")
    ctk.CTkLabel(
        header,
        text=i18n.t("app.meta", version=version, platform=platform_name).upper(),
        text_color=style["faint"],
        font=_font("mono", 8),
        anchor="e",
    ).pack(side="right", pady=(4, 0))
    return header


def _refresh_font_family(widget=None):
    """Pick the bundled families once Tk can list them; fall back silently."""
    try:
        import tkinter.font as tkfont

        available = tkfont.families(widget) if widget is not None else tkfont.families()
    except Exception:
        available = ()
    return ui.configure_font_families(available)


def _prepare_ctk_trackers(root):
    """Re-arm CustomTkinter's global loops after replacing a Tk root.

    The splash, login and dashboard are separate CTk roots. CustomTkinter
    keeps class-level update loops, so a destroyed splash root can leave the
    appearance and DPI loops marked as running with no live ``after`` job.
    """
    try:
        from customtkinter.windows.widgets.appearance_mode.appearance_mode_tracker import (
            AppearanceModeTracker,
        )
    except Exception:
        AppearanceModeTracker = None
    if AppearanceModeTracker is not None:
        alive = []
        for app in list(AppearanceModeTracker.app_list):
            try:
                if app.winfo_exists():
                    alive.append(app)
            except Exception:
                continue
        AppearanceModeTracker.app_list = alive
        if root not in alive:
            AppearanceModeTracker.app_list.append(root)
        AppearanceModeTracker.update_loop_running = False
        try:
            root.after(
                AppearanceModeTracker.update_loop_interval, AppearanceModeTracker.update
            )
            AppearanceModeTracker.update_loop_running = True
        except Exception:
            pass
    try:
        from customtkinter.windows.widgets.scaling.scaling_tracker import ScalingTracker
    except Exception:
        ScalingTracker = None
    if ScalingTracker is not None:
        for window in list(ScalingTracker.window_widgets_dict.keys()):
            try:
                alive_window = bool(window.winfo_exists())
            except Exception:
                alive_window = False
            if not alive_window:
                ScalingTracker.window_widgets_dict.pop(window, None)
                ScalingTracker.window_dpi_scaling_dict.pop(window, None)
        ScalingTracker.update_loop_running = False
        if root in ScalingTracker.window_widgets_dict:
            try:
                root.after(100, ScalingTracker.check_dpi_scaling)
                ScalingTracker.update_loop_running = True
            except Exception:
                pass


_UI_QUEUE = queue.Queue()
_UI_PUMP_ROOT = None
_UI_PUMP_ACTIVE = False


def _drain_ui_queue():
    """Run queued UI callbacks on the one Tk thread loop."""
    global _UI_PUMP_ACTIVE
    root = _UI_PUMP_ROOT
    if root is None or getattr(root, "_closed", False):
        _UI_PUMP_ACTIVE = False
        return
    while True:
        try:
            widget, callback, args = _UI_QUEUE.get_nowait()
        except queue.Empty:
            break
        if getattr(widget, "_closed", False):
            continue
        try:
            callback(*args)
        except Exception:
            continue
    if root is not _UI_PUMP_ROOT or getattr(root, "_closed", False):
        _UI_PUMP_ACTIVE = False
        return
    try:
        root.after(50, _drain_ui_queue)
    except (tk.TclError, RuntimeError):
        _UI_PUMP_ACTIVE = False


def start_ui_pump(root):
    """Start the single main-thread queue drain for a Tk window."""
    global _UI_PUMP_ROOT, _UI_PUMP_ACTIVE
    if root is None or getattr(root, "_closed", False):
        return
    if _UI_PUMP_ACTIVE and _UI_PUMP_ROOT is root:
        return
    _UI_PUMP_ROOT = root
    _UI_PUMP_ACTIVE = True
    try:
        root.after(50, _drain_ui_queue)
    except (tk.TclError, RuntimeError):
        _UI_PUMP_ACTIVE = False


def schedule_ui(widget, callback, *args):
    """Queue a callback for the single main-thread Tk pump.

    Worker threads never call widget.after() themselves. The queue is drained
    every 50 ms by one main-thread loop, and closed windows are skipped.
    """
    if getattr(widget, "_closed", False):
        return
    _UI_QUEUE.put((widget, callback, args))


def stop_ui_pump(root):
    """Stop the queue drain when a window hands over to the next Tk root."""
    global _UI_PUMP_ROOT, _UI_PUMP_ACTIVE
    if _UI_PUMP_ROOT is root:
        _UI_PUMP_ROOT = None
        _UI_PUMP_ACTIVE = False


_MAC_RETAINED_ROOTS = []


def _cancel_tk_after_jobs(root):
    """Cancel timers on a root that is about to stay hidden."""
    try:
        jobs = root.tk.call("after", "info")
    except Exception:
        return
    if isinstance(jobs, str):
        jobs = (jobs,)
    for job in list(jobs or ()):
        try:
            root.after_cancel(job)
        except Exception:
            pass


def handover_tk_root_on_macos(root):
    """Hide and keep a CTk root alive on macOS instead of destroying it.

    Destroying the last Tk window on macOS Tk Aqua can end the process, and
    Tk keeps the first interpreter and its menu after the root is destroyed
    (CPython issue #123204). Withdrawing the window, stopping its timers and
    retaining the object lets the next root open safely. Windows keeps
    destroying its roots as before.
    """
    stop_ui_pump(root)
    try:
        root.withdraw()
    except Exception:
        pass
    _cancel_tk_after_jobs(root)
    try:
        root.quit()
    except Exception:
        pass
    if root not in _MAC_RETAINED_ROOTS:
        _MAC_RETAINED_ROOTS.append(root)


def dashboard_geometry(screen_width, screen_height, saved=None, scale=1.0):
    """Logical window size and clamped geometry for the current DPI scale.

    ``saved`` is stored in logical units.  The returned normal geometry has
    logical width/height (CustomTkinter scales them) and a physical x/y origin
    (CustomTkinter leaves origins untouched).
    """
    try:
        factor = max(0.5, min(4.0, float(scale or 1.0)))
    except (TypeError, ValueError):
        factor = 1.0
    logical_w = max(1, int(round(int(screen_width) / factor)))
    logical_h = max(1, int(round(int(screen_height) / factor)))
    top_margin = max(1, int(round(28 / factor)))
    bottom_margin = max(1, int(round(90 / factor)))
    full_size = fit_window_size(
        design_b.WINDOW_WIDTH,
        design_b.WINDOW_HEIGHT,
        logical_w,
        logical_h,
        top_margin=top_margin,
        bottom_margin=bottom_margin,
    )
    minimum = ui.window_minimums(
        *full_size,
        min_width=design_b.WINDOW_MIN_WIDTH,
        min_height=design_b.WINDOW_MIN_HEIGHT,
    )
    remembered = ui.clamp_geometry(
        saved,
        logical_w,
        logical_h,
        *minimum,
        side_margin=40,
        top_margin=top_margin,
        bottom_margin=bottom_margin,
    )
    normal_logical = remembered or ui.center_geometry(
        *full_size, logical_w, logical_h
    )
    normal = ui.scale_geometry_origin(normal_logical, factor) or normal_logical
    return full_size, minimum, normal


def _logical_window_geometry(window):
    """Save physical window origin as logical x/y for the next launch."""
    geometry = window.geometry()
    try:
        logical = ui.unscale_geometry_origin(geometry, ui.window_scale(window))
    except Exception:
        logical = None
    return logical or geometry


def dispatch_virtual_event(root, virtual, focus_getter=None):
    """Re-target a menu virtual event (<</Copy>>, ...) at the focused widget."""
    try:
        widget = (focus_getter or root.focus_get)()
    except tk.TclError:
        widget = None
    if widget is None:
        return False
    try:
        widget.event_generate(virtual)
    except tk.TclError:
        return False
    return True


def bind_shortcuts(
    root, on_quit, is_mac=None, on_close=None, on_minimize=None, on_start=None, on_pause=None
):
    """Bind Cmd-C/V/X/A/W/M/Q, Cmd-R and Shift-Cmd-P on macOS."""
    bindings = shortcut_bindings(is_mac=is_mac)
    close = on_close or on_quit
    minimize = on_minimize or (lambda: None)
    start = on_start or (lambda: None)
    pause = on_pause or (lambda: None)
    for sequence, virtual in bindings.items():
        if virtual is None:
            root.bind_all(sequence, lambda _event: on_quit())
        elif virtual == macos_module.CLOSE_WINDOW:
            root.bind_all(sequence, lambda _event: close())
        elif virtual == macos_module.MINIMIZE_WINDOW:
            root.bind_all(sequence, lambda _event: minimize())
        elif virtual == macos_module.START_WINDOW:
            root.bind_all(sequence, lambda _event: start())
        elif virtual == macos_module.PAUSE_WINDOW:
            root.bind_all(sequence, lambda _event: pause())
        else:
            root.bind_all(
                sequence,
                lambda _event, name=virtual: dispatch_virtual_event(root, name),
            )
    return bindings


class SegmentBar:
    """A rounded Night Orbit progress track with one continuous fill."""

    def __init__(self, parent, segments=10, height=8, appearance="light", gap=0):
        style = ui.dashboard_style(appearance)
        self._track = style["track"]
        self._fill = style["accent"]
        self._value = 0.0
        self.height = max(2, int(height))
        self.frame = ctk.CTkFrame(
            parent,
            fg_color=self._track,
            corner_radius=self.height // 2,
            height=self.height,
            width=1,
        )
        self.frame.grid_rowconfigure(0, weight=1)
        self.frame.grid_columnconfigure(0, weight=0)
        self.frame.grid_columnconfigure(1, weight=1)
        self.fill = ctk.CTkFrame(
            self.frame,
            fg_color=self._fill,
            corner_radius=self.height // 2,
            height=self.height,
            width=1,
        )
        self.fill.grid(row=0, column=0, sticky="nsew")
        self.fill.grid_remove()
        try:
            self.frame.pack_propagate(False)
        except AttributeError:
            pass

    def pack(self, *args, **kwargs):
        return self.frame.pack(*args, **kwargs)

    def grid(self, *args, **kwargs):
        return self.frame.grid(*args, **kwargs)

    def pack_forget(self):
        try:
            self.frame.pack_forget()
        except (tk.TclError, AttributeError):
            pass

    def winfo_manager(self):
        try:
            return self.frame.winfo_manager()
        except (tk.TclError, AttributeError):
            return ""

    def set(self, value):
        try:
            value = float(value)
        except (TypeError, ValueError):
            value = 0.0
        self._value = max(0.0, min(1.0, value))
        try:
            if self._value <= 0:
                self.fill.grid_remove()
                self.frame.grid_columnconfigure(0, weight=0)
                self.frame.grid_columnconfigure(1, weight=1)
            else:
                self.fill.configure(fg_color=self._fill)
                self.fill.grid()
                first = max(1, int(round(self._value * 1000)))
                self.frame.grid_columnconfigure(0, weight=first)
                self.frame.grid_columnconfigure(1, weight=1000 - first)
            self.frame.configure(fg_color=self._track)
        except (tk.TclError, AttributeError):
            pass
        return self._value

    def get(self):
        return self._value

    def configure(self, fg_color=None, progress_color=None, **kwargs):
        if fg_color is not None:
            self._track = fg_color
        if progress_color is not None:
            self._fill = progress_color
        self.set(self._value)

    config = configure


class BrandMark(cadran_widgets._ScaledCanvas):
    """The Night Orbit orbit tile shown at the top left of each window."""

    def __init__(self, parent, size=30, background="#08111A"):
        super().__init__(parent, width=size, height=size, bg=background)
        self.size = int(size)
        self.draw()

    def _draw(self):
        self.draw()

    def set_background(self, color):
        try:
            self.configure(bg=color)
        except tk.TclError:
            pass

    def draw(self):
        self.delete("all")
        s = max(0.4, getattr(self, "_scale", 1.0))
        size = float(self.size) * s
        self.create_polygon(
            _rounded_points(s, s, size - s, size - s, size * 0.28),
            fill="#0A1119",
            outline="#3B7C96",
            width=max(1.0, size * 0.045),
        )
        cx = cy = size / 2
        self.create_polygon(
            _orbit_points(cx, cy, size * 0.32, size * 0.16, -20),
            fill="",
            outline="#66C7EF",
            width=max(1.2, size * 0.05),
        )
        r = size * 0.11
        self.create_oval(cx - r, cy - r, cx + r, cy + r, fill="#5AD6A1", outline="")
        dot_x, dot_y, dot_r = size * 0.76, size * 0.35, size * 0.065
        self.create_oval(
            dot_x - dot_r,
            dot_y - dot_r,
            dot_x + dot_r,
            dot_y + dot_r,
            fill="#F7B955",
            outline="",
        )


class OrbitDial(cadran_widgets._ScaledCanvas):
    """Orbit rings and progress arc for loading and the dashboard hero."""

    def __init__(
        self,
        parent,
        size=280,
        appearance="dark",
        variant="loading",
        background=None,
    ):
        self.appearance = ui.normalise_appearance(appearance)
        self.variant = variant if variant in ("loading", "dashboard") else "loading"
        self.size = int(size)
        colors = ui.dashboard_style(self.appearance)
        self.background = background or colors["bg"]
        super().__init__(
            parent,
            width=self.size,
            height=self.size,
            bg=self.background,
        )
        self._ratio = 0.0
        self._done = 0
        self._total = 0
        self._pct = 0
        self._caption = ""
        self.redraw()

    def _draw(self):
        self.redraw()

    def set_appearance(self, appearance, background=None):
        self.appearance = ui.normalise_appearance(appearance)
        colors = ui.dashboard_style(self.appearance)
        self.background = background or colors["bg"]
        try:
            self.configure(bg=self.background)
        except tk.TclError:
            pass
        self.redraw()

    def set_loading(self, ratio, pct, caption=""):
        try:
            self._ratio = max(0.0, min(1.0, float(ratio)))
        except (TypeError, ValueError):
            self._ratio = 0.0
        try:
            self._pct = max(0, min(100, int(round(float(pct)))))
        except (TypeError, ValueError):
            self._pct = 0
        self._caption = str(caption or "")
        self._draw_dynamic()

    def set_metrics(self, done, total, caption=""):
        try:
            done = max(0, int(done))
        except (TypeError, ValueError):
            done = 0
        try:
            total = max(0, int(total))
        except (TypeError, ValueError):
            total = 0
        if total and done > total:
            done = total
        self._done = done
        self._total = total
        self._ratio = (done / total) if total else 0.0
        self._caption = str(caption or "")
        self._draw_dynamic()

    def redraw(self):
        self.delete("all")
        colors = ui.dashboard_style(self.appearance)
        s = max(0.4, getattr(self, "_scale", 1.0))
        size = float(self.size) * s
        cx = cy = size / 2
        outer = size * 0.47
        self.create_oval(
            cx - outer,
            cy - outer,
            cx + outer,
            cy + outer,
            fill=colors["surface_2"] if self.variant == "loading" else "",
            outline=colors["line"],
            width=max(1, int(round(s))),
            dash=(max(1, int(round(2 * s))), max(1, int(round(8 * s)))),
        )
        self.create_polygon(
            _orbit_points(cx, cy, outer * 0.92, outer * 0.40, -24),
            fill="",
            outline=colors["sky"],
            width=max(1, int(round(1.4 * s))),
        )
        self.create_polygon(
            _orbit_points(cx, cy, outer * 0.68, outer * 0.28, 32),
            fill="",
            outline=colors["accent"],
            width=max(1, int(round(1.1 * s))),
        )
        if self.variant == "loading":
            planet_r = outer * 0.29
            self.create_oval(
                cx - planet_r,
                cy - planet_r,
                cx + planet_r,
                cy + planet_r,
                fill=colors["ok"],
                outline="",
            )
        sat_x, sat_y = cx + outer * 0.74, cy - outer * 0.38
        sat_r = size * 0.032
        self.create_oval(
            sat_x - sat_r,
            sat_y - sat_r,
            sat_x + sat_r,
            sat_y + sat_r,
            fill=colors["accent"],
            outline="",
        )
        self._draw_dynamic()

    def _draw_dynamic(self):
        colors = ui.dashboard_style(self.appearance)
        self.delete("dynamic")
        s = max(0.4, getattr(self, "_scale", 1.0))
        logical = float(self.size)
        size = logical * s
        cx = cy = size / 2
        outer = size * 0.47
        ring = outer * 0.64 if self.variant == "loading" else outer * 0.72
        width = max(3, int(round(size * 0.026)))
        self.create_oval(
            cx - ring,
            cy - ring,
            cx + ring,
            cy + ring,
            outline=colors["track"],
            width=width,
            tags="dynamic",
        )
        if self._ratio > 0:
            extent = -359.9 * self._ratio
            self.create_arc(
                cx - ring,
                cy - ring,
                cx + ring,
                cy + ring,
                start=90,
                extent=extent,
                style="arc",
                outline=colors["accent"],
                width=width,
                tags="dynamic",
            )
        if self.variant == "loading":
            on_planet = colors["accent_text"] if self.appearance == "dark" else "#FFFFFF"
            self.create_text(
                cx,
                cy - size * 0.015,
                text=f"{self._pct}%",
                fill=on_planet,
                font=_scaled_canvas_font("display", max(12, int(logical * 0.13)), "bold", s),
                tags="dynamic",
            )
            if self._caption:
                self.create_text(
                    cx,
                    cy + size * 0.095,
                    text=self._caption.upper(),
                    fill=on_planet,
                    font=_scaled_canvas_font("mono", max(5, int(logical * 0.028)), "bold", s),
                    tags="dynamic",
                )
        else:
            self.create_text(
                cx - size * 0.035,
                cy - size * 0.025,
                text=str(self._done),
                anchor="e",
                fill=colors["text"],
                font=_scaled_canvas_font("display", max(12, int(logical * 0.17)), "bold", s),
                tags="dynamic",
            )
            self.create_text(
                cx - size * 0.02,
                cy - size * 0.005,
                text=f"/{self._total}",
                anchor="w",
                fill=colors["muted"],
                font=_scaled_canvas_font("display", max(7, int(logical * 0.075)), "bold", s),
                tags="dynamic",
            )
            if self._caption:
                self.create_text(
                    cx,
                    cy + size * 0.095,
                    text=self._caption.upper(),
                    fill=colors["faint"],
                    font=_scaled_canvas_font("mono", max(5, int(logical * 0.036)), "bold", s),
                    tags="dynamic",
                )


class LanguageSwitch(ctk.CTkFrame):
    """Design B language switch: 64 px total, two fixed 32 px halves."""

    HALF_WIDTH = design_b.LANGUAGE_HALF_WIDTH
    TOTAL_WIDTH = design_b.LANGUAGE_SWITCH_WIDTH

    def __init__(self, parent, command=None, appearance="light"):
        self.appearance = "light"
        self.command = command
        self.value = "EN"
        colors = ui.design_b_style()
        super().__init__(
            parent,
            corner_radius=8,
            border_width=0,
            fg_color=colors["soft"],
            width=self.TOTAL_WIDTH,
            height=30,
        )
        self.pack_propagate(False)
        self.buttons = {}
        for code in ("EN", "FR"):
            button = ctk.CTkButton(
                self,
                text=code,
                width=self.HALF_WIDTH,
                height=30,
                corner_radius=8,
                border_width=0,
                font=_font("body", 8, "bold"),
                command=lambda value=code: self.select(value),
            )
            button.pack(side="left")
            try:
                button._canvas.configure(takefocus=True)
                button._canvas.bind("<Return>", lambda _e, value=code: self.select(value) or "break")
                button._canvas.bind("<space>", lambda _e, value=code: self.select(value) or "break")
            except Exception:
                pass
            ui.describe_widget(button, code, i18n.t("a11y.language"))
            self.buttons[code] = button
        self.set("EN")

    def select(self, value):
        self.set(value)
        if self.command:
            self.command(value)

    def set(self, value):
        self.value = "FR" if str(value).upper() == "FR" else "EN"
        colors = ui.design_b_style()
        for code, button in self.buttons.items():
            if code == self.value:
                button.configure(
                    fg_color=colors["accent"],
                    hover_color=colors["accent"],
                    text_color="#ffffff",
                )
            else:
                button.configure(
                    fg_color=colors["soft"],
                    hover_color=colors["line_soft"],
                    text_color=colors["muted"],
                )
            ui.describe_widget(button, code, i18n.t("a11y.language"))

    def set_appearance(self, appearance):
        self.appearance = "light"
        colors = ui.design_b_style()
        self.configure(fg_color=colors["soft"])
        self.set(self.value)


class StatusBadge:
    """One compact system status row in the Night Orbit sidebar."""

    def __init__(self, parent, name, appearance="light", label=None):
        self.name = name
        self.appearance = ui.normalise_appearance(appearance)
        self.state = "idle"
        self.detail = None
        colors = ui.dashboard_style(self.appearance)
        palette = ui.badge_palette("idle", self.appearance)
        self.frame = ctk.CTkFrame(
            parent, fg_color="transparent", corner_radius=0, width=1, height=18
        )
        self.dot = _dot(self.frame, palette["dot"], 5)
        self.dot.pack(side="left", padx=(0, 7))
        self.name_lbl = ctk.CTkLabel(
            self.frame,
            text=label or name,
            text_color=colors["muted"],
            font=_font("body", 9),
            anchor="w",
            height=16,
        )
        self.name_lbl.pack(side="left")
        self.value_lbl = ctk.CTkLabel(
            self.frame,
            text="-",
            text_color=colors["faint"],
            font=_font("mono", 7),
            anchor="e",
            height=16,
        )
        self.value_lbl.pack(side="right")
        ui.describe_widget(self.frame, f"{label or name} status", f"Live telemetry for {label or name}")

    def pack(self, **kwargs):
        self.frame.pack(**kwargs)

    def set(self, state, detail=None):
        self.state = ui.normalise_state(state)
        self.detail = detail
        palette = ui.badge_palette(self.state, self.appearance)
        colors = ui.dashboard_style(self.appearance)
        label = detail or self.state.upper()
        try:
            self.dot.configure(fg_color=palette["dot"])
            self.value_lbl.configure(
                text=label,
                text_color=colors["danger"] if self.state == "error" else colors["faint"],
            )
        except tk.TclError:
            pass

    def set_appearance(self, appearance):
        """Re-colour the sensor after a live light/dark switch."""
        self.appearance = ui.normalise_appearance(appearance)
        colors = ui.dashboard_style(self.appearance)
        try:
            self.name_lbl.configure(text_color=colors["muted"])
            self.value_lbl.configure(text_color=colors["faint"])
        except tk.TclError:
            pass
        self.set(self.state, self.detail)


# =====================================================================
# STARTUP LOADING (NIGHT ORBIT)
# =====================================================================
class LoadingWindow(ctk.CTk):
    """Night Orbit startup splash shown before the sign-in sheet."""

    STAGES = ("files", "session", "engine", "signin")

    def __init__(
        self,
        version=CURRENT_VERSION,
        appearance="light",
        platform_name=None,
        browser_probe=None,
    ):
        super().__init__()
        _prepare_ctk_trackers(self)
        self.version = version
        self.appearance = ui.resolve_appearance(appearance, is_mac=IS_MAC)
        self.platform_name = platform_name or {
            "Darwin": "macOS",
            "Windows": "Windows",
        }.get(platform.system(), platform.system())
        self._browser_probe = browser_probe
        self.proceed = False
        self._closed = False
        self._engine_probe_done = False
        self._engine_warn = False
        self._probe_fallback = None
        _refresh_font_family(self)
        self.title(i18n.t("loading.window_title"))
        screen_width, screen_height = self.winfo_screenwidth(), self.winfo_screenheight()
        scale = ui.window_scale(self)
        logical_w = max(1, int(round(screen_width / scale)))
        logical_h = max(1, int(round(screen_height / scale)))
        width, height = fit_window_size(
            860,
            620,
            logical_w,
            logical_h,
            top_margin=max(1, int(round(28 / scale))),
            bottom_margin=max(1, int(round(90 / scale))),
        )
        geometry = ui.center_geometry(width, height, logical_w, logical_h)
        self.geometry(ui.scale_geometry_origin(geometry, scale) or geometry)
        self.resizable(False, False)
        self.minsize(min(width, 720), min(height, 520))
        self.protocol("WM_DELETE_WINDOW", self.on_close)
        self._build_ui()
        start_ui_pump(self)
        apply_scaling(tk, self)

    def _build_ui(self):
        style = ui.dashboard_style(self.appearance)
        try:
            self.configure(fg_color=style["bg"])
        except tk.TclError:
            pass
        outer = ctk.CTkFrame(self, fg_color=style["bg"], corner_radius=0)
        outer.pack(fill="both", expand=True)

        _window_header(outer, style, self.version, self.platform_name, 34)

        main = ctk.CTkFrame(outer, fg_color="transparent")
        main.pack(fill="both", expand=True, padx=34, pady=(6, 0))
        copy = ctk.CTkFrame(main, fg_color="transparent")
        copy.pack(side="left", fill="both", expand=True, padx=(0, 10))
        body = ctk.CTkFrame(copy, fg_color="transparent")
        body.pack(anchor="w", expand=True)
        _eyebrow_row(body, i18n.t("loading.eyebrow"), style, font_size=8).pack(
            anchor="w", pady=(0, 14)
        )
        ctk.CTkLabel(
            body,
            text=i18n.t("loading.headline"),
            text_color=style["text"],
            font=_font("display", 40, "bold"),
            justify="left",
            anchor="w",
        ).pack(anchor="w")
        ctk.CTkLabel(
            body,
            text=i18n.t("loading.lede"),
            text_color=style["muted"],
            font=_font("body", 11),
            wraplength=320,
            justify="left",
            anchor="w",
        ).pack(anchor="w", pady=(16, 0))

        self.orbit_dial = OrbitDial(
            main,
            size=260,
            appearance=self.appearance,
            variant="loading",
            background=style["bg"],
        )
        self.orbit_dial.pack(side="right", padx=(4, 0))

        footer = ctk.CTkFrame(outer, fg_color="transparent")
        footer.pack(side="bottom", fill="x", padx=34, pady=(12, 20))
        ctk.CTkFrame(
            footer, height=1, corner_radius=0, fg_color=style["line"]
        ).pack(fill="x", pady=(0, 14))
        footer_meta = ctk.CTkFrame(footer, fg_color="transparent")
        footer_meta.pack(fill="x")
        self._load_dot = _dot(footer_meta, style["accent"], 6)
        self._load_dot.pack(side="left", padx=(0, 8))
        self._load_note = ctk.CTkLabel(
            footer_meta,
            text="",
            text_color=style["text"],
            font=_font("body", 10),
            anchor="w",
        )
        self._load_note.pack(side="left")
        self._load_pct = ctk.CTkLabel(
            footer_meta,
            text="0%",
            text_color=style["accent"],
            font=_font("mono", 9, "bold"),
        )
        self._load_pct.pack(side="right")
        self.load_bar = SegmentBar(
            footer, segments=10, height=5, appearance=self.appearance, gap=0
        )
        self.load_bar.pack(fill="x", pady=(9, 0))

        steps = ctk.CTkFrame(footer, fg_color="transparent")
        steps.pack(fill="x", pady=(14, 0))
        for column in range(len(self.STAGES)):
            steps.grid_columnconfigure(column, weight=1, uniform="loading-step")
        self._stage_rows = {}
        for index, stage in enumerate(self.STAGES):
            row = ctk.CTkFrame(steps, fg_color="transparent")
            row.grid(row=0, column=index, sticky="w")
            dot = _dot(row, style["faint"], 5)
            dot.pack(side="left", padx=(0, 7))
            item = ctk.CTkLabel(
                row,
                text=i18n.t("loading.step." + stage),
                text_color=style["faint"],
                font=_font("body", 9),
                anchor="w",
                height=16,
            )
            item.pack(side="left")
            self._stage_rows[stage] = {"dot": dot, "label": item}
        self._paint_stage(0)

    def _paint_stage(self, active, complete=False, engine_warn=False):
        style = ui.dashboard_style(self.appearance)
        total = len(self.STAGES)
        if engine_warn:
            self._engine_warn = True
        for index, stage in enumerate(self.STAGES):
            widgets = self._stage_rows.get(stage)
            if not widgets:
                continue
            is_done = index < active or (index == active and complete) or active >= total
            is_active = index == active and not complete and active < total
            if is_active:
                color = style["text"]
                dot_color = style["accent"]
            elif is_done and stage == "engine" and self._engine_warn:
                color = style["warn"]
                dot_color = style["warn"]
            elif is_done:
                color = style["ok"]
                dot_color = style["ok"]
            else:
                color = style["faint"]
                dot_color = style["faint"]
            widgets["dot"].configure(fg_color=dot_color)
            widgets["label"].configure(text_color=color)
        if active >= total or (complete and active >= total - 1):
            ratio = 1.0
        elif complete:
            ratio = (active + 1) / total
        else:
            ratio = (min(active, total - 1) + 0.5) / total
        try:
            pct = int(round(ratio * 100))
            self.load_bar.set(ratio)
            self._load_pct.configure(text=f"{pct}%")
            stage_index = min(active, total - 1)
            if active >= total:
                note = i18n.t("loading.finishing")
                caption = i18n.t("loading.state.ok")
            elif stage_index == 2:
                note = i18n.t("loading.starting_engine")
                caption = i18n.t("loading.state.loading")
            else:
                note = i18n.t("loading.check." + self.STAGES[stage_index])
                caption = i18n.t("loading.state.loading")
            self._load_note.configure(text=note)
            self._load_dot.configure(
                fg_color=style["ok"] if active >= total else style["accent"]
            )
            self.orbit_dial.set_loading(ratio, pct, caption)
        except (tk.TclError, AttributeError):
            pass

    def _begin(self):
        self._paint_stage(0)
        try:
            self.after(180, self._stage_ready, 0)
        except tk.TclError:
            pass

    def _stage_ready(self, index):
        if self._closed:
            return
        if index == 0:
            self._paint_stage(1)
            self.after(180, self._stage_ready, 1)
        elif index == 1:
            self._start_engine_probe()

    def _start_engine_probe(self):
        self._paint_stage(2)
        self._engine_probe_done = False

        def worker():
            ok = True
            if self._browser_probe is not None:
                try:
                    ok = bool(self._browser_probe())
                except Exception:
                    ok = False
            schedule_ui(self, self._engine_ready, ok)

        threading.Thread(target=worker, daemon=True).start()
        try:
            self._probe_fallback = self.after(1400, lambda: self._engine_ready(False))
        except tk.TclError:
            self._probe_fallback = None

    def _engine_ready(self, ok):
        if self._closed or self._engine_probe_done:
            return
        self._engine_probe_done = True
        if self._probe_fallback is not None:
            try:
                self.after_cancel(self._probe_fallback)
            except (tk.TclError, ValueError):
                pass
            self._probe_fallback = None
        self._paint_stage(2, complete=True, engine_warn=not ok)
        try:
            self.after(120, self._signin_stage)
        except tk.TclError:
            pass

    def _signin_stage(self):
        if self._closed:
            return
        self._paint_stage(3)
        try:
            self.after(220, self._finish_loading)
        except tk.TclError:
            pass

    def _finish_loading(self):
        if self._closed:
            return
        self._paint_stage(len(self.STAGES), complete=True)
        try:
            self.after(160, self._finish)
        except tk.TclError:
            pass

    def _finish(self):
        if self._closed:
            return
        self.proceed = True
        self._closed = True
        if IS_MAC:
            handover_tk_root_on_macos(self)
        else:
            self.destroy()

    def on_close(self):
        if self._closed:
            return
        self.proceed = False
        self._closed = True
        if IS_MAC:
            handover_tk_root_on_macos(self)
        else:
            self.destroy()

    def run(self):
        """Show the splash until its sequence ends; return True to continue."""
        self._begin()
        self.mainloop()
        return self.proceed


# =====================================================================
# SUPABASE LOGIN GATEWAY
# =====================================================================
class LoginWindow(ctk.CTk):
    def __init__(self, supabase_url, supabase_key, hwids=None, session=None, version=CURRENT_VERSION, appearance=None):
        super().__init__()
        _prepare_ctk_trackers(self)
        self.appearance = ui.resolve_appearance(appearance, is_mac=IS_MAC)
        _refresh_font_family(self)
        self.platform_name = {"Darwin": "macOS", "Windows": "Windows"}.get(
            platform.system(), platform.system()
        )
        self.version = version
        self.title(i18n.t("login.window_title", version=version))
        screen_width, screen_height = self.winfo_screenwidth(), self.winfo_screenheight()
        scale = ui.window_scale(self)
        logical_w = max(1, int(round(screen_width / scale)))
        logical_h = max(1, int(round(screen_height / scale)))
        width, height = fit_window_size(
            860,
            650,
            logical_w,
            logical_h,
            top_margin=max(1, int(round(28 / scale))),
            bottom_margin=max(1, int(round(90 / scale))),
        )
        geometry = ui.center_geometry(width, height, logical_w, logical_h)
        self.geometry(ui.scale_geometry_origin(geometry, scale) or geometry)
        self.resizable(True, True)
        self.minsize(min(width, 760), min(height, 540))

        self.authenticated = False
        self.authorized_email = ""
        self.logged_username = ""
        self.licensed_key = ""
        self.license_data = {}
        self.show_pass = False
        self._closed = False
        start_ui_pump(self)
        self._verify_inflight = False
        self._approval_inflight = False
        self._renew_url = ""

        self.hwids = hwids or candidate_hwids()
        self.session = session or SessionStore(
            hwid=self.hwids[0], alternate_hwids=self.hwids[1:]
        )

        try:
            from supabase import create_client

            self.supabase = create_client(supabase_url, supabase_key)
            self.db_connected = True
        except Exception:
            # A missing/invalid endpoint must not prevent the login UI from opening.
            self.supabase = None
            self.db_connected = False

        self._build_ui()
        apply_scaling(tk, self)
        # Return submits and Escape closes: both are expected in a native login sheet.
        self.bind("<Return>", lambda _event: self.verify_license())
        self.bind("<Escape>", lambda _event: self.on_close())
        bind_shortcuts(self, self.on_close, on_close=self.on_close, on_minimize=self.iconify)
        self.after(50, self.user_entry.focus_set)
        self.protocol("WM_DELETE_WINDOW", self.on_close)

    def _build_ui(self):
        style = ui.design_b_style()
        try:
            self.configure(fg_color=style["bg"])
        except (tk.TclError, AttributeError):
            pass
        outer = ctk.CTkFrame(self, fg_color=style["bg"], corner_radius=0)
        outer.pack(fill="both", expand=True)

        header = ctk.CTkFrame(outer, fg_color="transparent")
        header.pack(fill="x", padx=design_b.PAGE_PADDING, pady=(18, 0))
        brand = ctk.CTkLabel(
            header,
            text="Orbit AutoPilot",
            text_color=style["text"],
            font=_font("display", 16, "bold"),
            anchor="w",
        )
        brand.pack(side="left")
        self._login_static = [(brand, "text", None, {})]
        try:
            self.language_switch = LanguageSwitch(
                header, command=self.on_language_toggle, appearance="light"
            )
            self.language_switch.pack(side="right")
            self.language_switch.set("FR" if i18n.get_language() == "fr" else "EN")
        except Exception:
            self.language_switch = None

        body = ctk.CTkFrame(outer, fg_color="transparent")
        body.pack(fill="both", expand=True)
        body.grid_rowconfigure(0, weight=1)
        body.grid_rowconfigure(2, weight=1)
        body.grid_columnconfigure(0, weight=1)

        card = ctk.CTkFrame(
            body,
            fg_color=style["surface"],
            corner_radius=design_b.LOGIN_CARD_RADIUS,
            border_width=0,
            width=design_b.LOGIN_CARD_WIDTH,
        )
        card.grid(row=1, column=0, padx=24, pady=24, sticky="n")
        self.card = card
        self.login_card = card
        form = ctk.CTkFrame(card, fg_color="transparent")
        form.pack(fill="both", expand=True, padx=design_b.LOGIN_CARD_PADDING, pady=24)

        def label(key, role="muted", size=9, bold=False, **kwargs):
            widget = ctk.CTkLabel(
                form,
                text=i18n.t(key, **kwargs),
                text_color=style[role],
                font=_font("body", size, "bold" if bold else "normal"),
                anchor="w",
                justify="left",
            )
            self._login_static.append((widget, "text", key, kwargs))
            return widget

        title = label("login.title", role="text", size=22, bold=True)
        title.configure(font=_font("display", 22, "bold"))
        title.pack(anchor="w", pady=(0, 14))

        def field_label(parent, key):
            widget = ctk.CTkLabel(
                parent,
                text=i18n.t(key),
                text_color=style["muted"],
                font=_font("body", 9),
                anchor="w",
            )
            widget.pack(anchor="w", pady=(0, 6))
            self._login_static.append((widget, "text", key, {}))
            return widget

        def field_entry(parent, **extra):
            options = {
                "height": 42,
                "corner_radius": design_b.INPUT_RADIUS,
                "border_width": 0,
                "fg_color": design_b.FIELD,
                "text_color": style["text"],
                "placeholder_text_color": style["muted"],
                "font": _font("body", 11),
            }
            options.update(extra)
            return ctk.CTkEntry(parent, **options)

        saved = self.session.load() or {}
        saved_user = str(saved.get("username") or "")
        saved_key = str(saved.get("license_key") or "")

        field_label(form, "login.key_label")
        self.key_entry = field_entry(form)
        self.key_entry.pack(fill="x", pady=(0, 12))
        ui.describe_widget(
            self.key_entry, i18n.t("login.license_key"), i18n.t("login.a11y_key")
        )
        if saved_key:
            self.key_entry.insert(0, saved_key)

        account_row = ctk.CTkFrame(form, fg_color="transparent")
        account_row.pack(fill="x", pady=(0, 10))
        account_row.grid_columnconfigure(0, weight=1)
        account_row.grid_columnconfigure(1, weight=1)
        user_box = ctk.CTkFrame(account_row, fg_color="transparent")
        user_box.grid(row=0, column=0, sticky="ew", padx=(0, 6))
        pass_box = ctk.CTkFrame(account_row, fg_color="transparent")
        pass_box.grid(row=0, column=1, sticky="ew", padx=(6, 0))

        user_label = ctk.CTkLabel(
            user_box,
            text=i18n.t("login.username"),
            text_color=style["muted"],
            font=_font("body", 9),
            anchor="w",
        )
        user_label.pack(anchor="w", pady=(0, 6))
        self._login_static.append((user_label, "text", "login.username", {}))
        pass_label = ctk.CTkLabel(
            pass_box,
            text=i18n.t("login.password"),
            text_color=style["muted"],
            font=_font("body", 9),
            anchor="w",
        )
        pass_label.pack(anchor="w", pady=(0, 6))
        self._login_static.append((pass_label, "text", "login.password", {}))

        self.user_entry = field_entry(
            user_box, height=38, placeholder_text=i18n.t("login.username")
        )
        self.user_entry.pack(fill="x")
        ui.describe_widget(
            self.user_entry, i18n.t("login.username"), i18n.t("login.a11y_username")
        )
        if saved_user:
            self.user_entry.insert(0, saved_user)

        pass_row = ctk.CTkFrame(pass_box, fg_color="transparent")
        pass_row.pack(fill="x")
        self.pass_entry = field_entry(
            pass_row,
            height=38,
            show="*",
            placeholder_text=i18n.t("login.password"),
        )
        self.pass_entry.pack(side="left", fill="x", expand=True, padx=(0, 6))
        ui.describe_widget(
            self.pass_entry, i18n.t("login.password"), i18n.t("login.a11y_password")
        )
        self.eye_btn = ctk.CTkButton(
            pass_row,
            text=i18n.t("login.show_short"),
            width=48,
            height=38,
            corner_radius=design_b.INPUT_RADIUS,
            font=_font("body", 8, "bold"),
            command=self.toggle_password_visibility,
            **ui.button_style("secondary", "light"),
        )
        self.eye_btn.pack(side="right")
        ui.describe_widget(
            self.eye_btn, i18n.t("login.show_password"), i18n.t("login.a11y_password")
        )

        self.login_btn = ctk.CTkButton(
            form,
            text=i18n.t("login.authenticate"),
            width=200,
            height=44,
            corner_radius=design_b.BUTTON_RADIUS,
            font=_font("body", 11, "bold"),
            command=self.verify_license,
            **ui.button_style("primary", "light"),
        )
        self.login_btn.pack(anchor="w", pady=(8, 8))
        self._login_static.append((self.login_btn, "text", "login.authenticate", {}))
        ui.describe_widget(
            self.login_btn, i18n.t("login.authenticate"), i18n.t("login.a11y_submit")
        )

        self.create_account_btn = ctk.CTkButton(
            form,
            text=i18n.t("login.create_account"),
            width=200,
            height=36,
            corner_radius=design_b.BUTTON_RADIUS,
            font=_font("body", 10),
            command=getattr(self, "open_account_request", lambda: None),
            **ui.button_style("ghost", "light"),
        )
        self.create_account_btn.pack(anchor="w")
        self._login_static.append((self.create_account_btn, "text", "login.create_account", {}))
        ui.describe_widget(
            self.create_account_btn,
            i18n.t("login.create_account"),
            i18n.t("login.create_account"),
        )

        self.error_lbl = ctk.CTkLabel(
            form,
            text="",
            text_color=style["danger"],
            font=_font("body", 9),
            wraplength=460,
            justify="left",
            anchor="w",
        )
        self.error_lbl.pack(fill="x", pady=(8, 0))

        # Shown only when the server says this computer has no device slot yet.
        self.approval_frame = ctk.CTkFrame(form, fg_color="transparent")
        self.machine_code_entry = ctk.CTkEntry(
            self.approval_frame,
            height=32,
            corner_radius=design_b.INPUT_RADIUS,
            border_width=0,
            fg_color=design_b.FIELD,
            text_color=style["text"],
            font=_font("mono", 9),
        )
        self.machine_code_entry.pack(fill="x", pady=(0, 6))
        self.machine_code_entry.configure(state="readonly")
        ctk.CTkLabel(
            self.approval_frame,
            text=i18n.t("login.approval_hint"),
            text_color=style["muted"],
            font=_font("body", 8),
            wraplength=460,
            justify="left",
            anchor="w",
        ).pack(fill="x", pady=(0, 6))
        code_row = ctk.CTkFrame(self.approval_frame, fg_color="transparent")
        code_row.pack(fill="x")
        self.approval_entry = field_entry(
            code_row,
            width=190,
            height=34,
            placeholder_text=i18n.t("login.approval_placeholder"),
        )
        self.approval_entry.pack(side="left", fill="x", expand=True, padx=(0, 6))
        ui.describe_widget(
            self.approval_entry,
            i18n.t("login.field.approval"),
            i18n.t("login.approval_hint"),
        )
        self.approval_btn = ctk.CTkButton(
            code_row,
            text=i18n.t("login.approval_activate"),
            width=124,
            height=34,
            corner_radius=design_b.BUTTON_RADIUS,
            font=_font("body", 8, "bold"),
            command=self.activate_device,
            **ui.button_style("primary", "light"),
        )
        self.approval_btn.pack(side="right")
        ui.describe_widget(
            self.approval_btn,
            i18n.t("login.approval_activate"),
            i18n.t("login.approval_hint"),
        )

        # Shown when the licence is expired: renew button or the owner's message.
        self.renew_frame = ctk.CTkFrame(form, fg_color="transparent")
        self.renew_msg_lbl = ctk.CTkLabel(
            self.renew_frame,
            text="",
            text_color=style["muted"],
            font=_font("body", 8),
            wraplength=460,
            justify="left",
            anchor="w",
        )
        self.renew_btn = ctk.CTkButton(
            self.renew_frame,
            text=i18n.t("renew.button"),
            width=280,
            height=36,
            corner_radius=design_b.BUTTON_RADIUS,
            font=_font("body", 9, "bold"),
            command=lambda: self.open_renew_url(),
            **ui.button_style("primary", "light"),
        )
        ui.describe_widget(
            self.renew_btn, i18n.t("renew.button"), i18n.t("renew.a11y")
        )

    def on_language_toggle(self, value):
        choice = "fr" if str(value).upper() == "FR" else "en"
        i18n.set_language(choice)
        for widget, option, key, kwargs in getattr(self, "_login_static", []):
            try:
                if key is None:
                    continue
                widget.configure(**{option: i18n.t(key, **kwargs)})
            except (tk.TclError, AttributeError):
                continue
        for attr, key in (
            ("login_btn", "login.authenticate"),
            ("create_account_btn", "login.create_account"),
        ):
            widget = getattr(self, attr, None)
            if widget is not None:
                try:
                    widget.configure(text=i18n.t(key))
                except (tk.TclError, AttributeError):
                    pass
        try:
            self.key_entry.configure(placeholder_text=i18n.t("login.license_key"))
            self.user_entry.configure(placeholder_text=i18n.t("login.username"))
            self.pass_entry.configure(placeholder_text=i18n.t("login.password"))
        except (tk.TclError, AttributeError):
            pass
        try:
            settings = orbit_state.load_settings(config.SETTINGS_PATH)
            settings["language"] = choice
            orbit_state.save_settings(config.SETTINGS_PATH, settings)
        except Exception:
            pass

    def _show_error(self, text, role="danger"):
        self.error_lbl.configure(
            text=text, text_color=ui.text_color(role, self.appearance)
        )

    def open_account_request(self):
        existing = getattr(self, "_account_window", None)
        if existing is not None:
            try:
                if existing.winfo_exists():
                    existing.lift()
                    existing.focus_force()
                    return
            except Exception:
                pass
        try:
            self._account_window = AccountRequestWindow(
                self,
                self.supabase,
                self.appearance,
                initial_username=self.user_entry.get().strip(),
                initial_license_key=self.key_entry.get().strip(),
                on_sent=lambda text: self._show_error(text, "success"),
            )
        except Exception as exc:
            config.emit(f"[!] Could not open account request form: {exc}")
            self._show_error(i18n.t("login.server_error"))

    def toggle_password_visibility(self):
        self.show_pass = not self.show_pass
        if self.show_pass:
            self.pass_entry.configure(show="")
            self.eye_btn.configure(text=i18n.t("login.hide_short"))
            ui.describe_widget(
                self.eye_btn, i18n.t("login.hide_password"), i18n.t("login.a11y_password")
            )
        else:
            self.pass_entry.configure(show="*")
            self.eye_btn.configure(text=i18n.t("login.show_short"))
            ui.describe_widget(
                self.eye_btn, i18n.t("login.show_password"), i18n.t("login.a11y_password")
            )

    def verify_license(self):
        if self._closed or self._verify_inflight:
            return
        if not self.supabase:
            self._show_error(i18n.t("login.server_error"))
            return

        username = self.user_entry.get().strip()
        # Passwords can contain spaces; do not trim them behind the user's back.
        password = self.pass_entry.get()
        license_key = self.key_entry.get().strip()

        if not username or not password or not license_key:
            self._show_error(i18n.t("login.fill_all"))
            return

        self._verify_inflight = True
        self.error_lbl.configure(text="")
        self.login_btn.configure(state="disabled", text=i18n.t("login.verifying"))

        def worker():
            # Network calls run off the Tk thread; on macOS a blocking call here
            # freezes the window into the spinning-beachball state.
            try:
                # Probe again for this attempt: a busy Mac can miss the strongest
                # source once, and the list captured when the window opened would
                # then look like a different machine. A mismatch gets one deeper
                # probe with every source and both UUID letter cases.
                hwids = candidate_hwids()
                license_data, used_hwids = authenticate_with_refresh(
                    self.supabase,
                    username,
                    password,
                    license_key,
                    hwids,
                    lambda: candidate_hwids(deep=True),
                )
            except DeviceNotRegisteredError as exc:
                schedule_ui(self, self._show_approval, exc.machine_code)
            except ExpiredLicenceError as exc:
                schedule_ui(self, self._show_expired, exc.data)
            except AuthError as exc:
                schedule_ui(self, self._finish_error, str(exc))
            except Exception as exc:
                config.emit(f"[!] Licence check failed: {exc}")
                schedule_ui(self, self._finish_error, i18n.t("login.network_error"))
            else:
                # Apply the matched fingerprint on the Tk thread with the rest
                # of the login state.
                schedule_ui(
                    self,
                    self._finish_success,
                    license_data,
                    username,
                    license_key,
                    used_hwids,
                )

        threading.Thread(target=worker, daemon=True).start()

    def _finish_error(self, message):
        self._verify_inflight = False
        self._show_error(message)
        self.login_btn.configure(state="normal", text=i18n.t("login.authenticate"))

    def _show_approval(self, machine_code):
        """Ask for the one-time code that registers this new computer."""
        self._verify_inflight = False
        self.login_btn.configure(state="normal", text=i18n.t("login.authenticate"))
        try:
            self.machine_code_entry.configure(state="normal")
            self.machine_code_entry.delete(0, "end")
            self.machine_code_entry.insert(0, machine_code or "?")
            self.machine_code_entry.configure(state="readonly")
            self.approval_frame.pack(fill="x", pady=(8, 0))
            self.approval_entry.focus_set()
        except tk.TclError:
            pass
        self._show_error(
            i18n.t("auth.device_not_registered", code=machine_code or "?"), "warn"
        )

    def activate_device(self):
        """Send the approval code; the server registers this computer."""
        if self._closed or self._approval_inflight:
            return
        if not self.supabase:
            self._show_error(i18n.t("login.server_error"))
            return
        username = self.user_entry.get().strip()
        password = self.pass_entry.get()
        license_key = self.key_entry.get().strip()
        code = self.approval_entry.get().strip()
        if not username or not password or not license_key:
            self._show_error(i18n.t("login.fill_all"))
            return
        if not code:
            self._show_error(i18n.t("auth.code_required"), "warn")
            return

        self._approval_inflight = True
        self.error_lbl.configure(text="")
        self.approval_btn.configure(
            state="disabled", text=i18n.t("login.approval_working")
        )

        def worker():
            try:
                hwids = candidate_hwids()
                license_data = register_device(
                    self.supabase,
                    username,
                    password,
                    license_key,
                    hwids,
                    code,
                    device_name=platform.node() or "",
                    platform=platform.system(),
                )
            except ExpiredLicenceError as exc:
                schedule_ui(self, self._finish_approval_error, str(exc), exc.data)
            except AuthError as exc:
                schedule_ui(self, self._finish_approval_error, str(exc))
            except Exception as exc:
                config.emit(f"[!] Device approval failed: {exc}")
                schedule_ui(
                    self, self._finish_approval_error, i18n.t("login.network_error")
                )
            else:
                schedule_ui(
                    self, self._finish_success, license_data, username, license_key, hwids
                )

        threading.Thread(target=worker, daemon=True).start()

    def _finish_approval_error(self, message, data=None):
        self._approval_inflight = False
        try:
            self.approval_btn.configure(
                state="normal", text=i18n.t("login.approval_activate")
            )
        except tk.TclError:
            pass
        if isinstance(data, dict):
            self._show_expired(data)
            return
        self._show_error(message)

    def _show_expired(self, data):
        """Show the expired explanation and the renew button or message."""
        self._verify_inflight = False
        self._approval_inflight = False
        try:
            self.login_btn.configure(state="normal", text=i18n.t("login.authenticate"))
        except tk.TclError:
            pass
        info = renewal.banner(data if isinstance(data, dict) else {})
        self._renew_url = info["url"]
        self._show_error(i18n.t("renew.expired_login"), "warn")
        try:
            self.renew_frame.pack(fill="x", pady=(8, 0))
            if info["action"] == "url":
                self.renew_msg_lbl.pack_forget()
                self.renew_btn.pack(fill="x")
            else:
                self.renew_btn.pack_forget()
                self.renew_msg_lbl.configure(
                    text=info["message"]
                    if info["action"] == "message"
                    else i18n.t("renew.contact_owner")
                )
                self.renew_msg_lbl.pack(fill="x")
        except (tk.TclError, AttributeError):
            pass

    def open_renew_url(self):
        """Open the owner's renewal link in the default browser."""
        url = getattr(self, "_renew_url", "")
        if not url:
            return
        if not renewal.open_renew_url(url):
            self._show_error(i18n.t("renew.contact_owner"), "warn")

    def _finish_success(self, license_data, username, license_key, used_hwids=None):
        self.authenticated = True
        self.authorized_email = license_data.get("ge_email") or ""
        self.license_data = dict(license_data or {})
        self.logged_username = username
        self.licensed_key = license_key
        if used_hwids:
            # Encrypt the saved session with the fingerprint that matched, not
            # the one from when the login window opened.
            self.hwids = list(used_hwids)
            self.session.hwid = self.hwids[0]
        if self.session.save({"username": username, "license_key": license_key}):
            if IS_MAC:
                self._closed = True
                handover_tk_root_on_macos(self)
            else:
                self.destroy()
            return
        self._verify_inflight = False
        self._show_error(i18n.t("login.session_warning"), "warn")
        self.login_btn.configure(state="normal", text=i18n.t("login.authenticate"))
        self.after(1500, self._close_after_session_warning)

    def _close_after_session_warning(self):
        if self._closed:
            return
        self._closed = True
        if IS_MAC:
            handover_tk_root_on_macos(self)
        else:
            self.destroy()

    def on_close(self):
        if getattr(self, "_closed", False):
            return
        self._closed = True
        if IS_MAC:
            handover_tk_root_on_macos(self)
        else:
            self.destroy()

    def restore_after_dashboard_failure(self, message=""):
        """Bring the sign-in window back after a macOS dashboard error."""
        self._closed = False
        self.authenticated = False
        self._verify_inflight = False
        self._approval_inflight = False
        try:
            self.deiconify()
            self.lift()
        except Exception:
            pass
        start_ui_pump(self)
        button = getattr(self, "login_btn", None)
        if button is not None:
            try:
                button.configure(
                    state="normal", text=i18n.t("login.authenticate")
                )
            except Exception:
                pass
        show = getattr(self, "_show_error", None)
        if callable(show) and message:
            try:
                show(message, "danger")
            except Exception:
                pass
        try:
            self.after(50, self.user_entry.focus_set)
        except Exception:
            pass


# =====================================================================
# MAIN DASHBOARD UI
# =====================================================================
class AccountRequestWindow(ctk.CTkToplevel):
    def __init__(
        self,
        parent,
        supabase,
        appearance,
        initial_username="",
        initial_license_key="",
        on_sent=None,
    ):
        super().__init__(parent)
        self.parent = parent
        self.supabase = supabase
        self.appearance = appearance
        self.on_sent = on_sent
        self._closed = False
        start_ui_pump(self)
        self._inflight = False
        self.title(i18n.t("account.window_title"))
        screen_width, screen_height = self.winfo_screenwidth(), self.winfo_screenheight()
        width, height = fit_window_size(460, 650, screen_width, screen_height)
        self.geometry(ui.center_geometry(width, height, screen_width, screen_height))
        self.resizable(True, True)
        self.minsize(min(width, 400), min(height, 560))
        self._build_ui(initial_username, initial_license_key)
        apply_scaling(tk, self)
        self.bind("<Return>", lambda _event: self.submit_request())
        self.bind("<Escape>", lambda _event: self.on_close())
        self.protocol("WM_DELETE_WINDOW", self.on_close)
        self.transient(parent)
        self.after(30, self.user_entry.focus_set)

    def _build_ui(self, initial_username="", initial_license_key=""):
        style = ui.dashboard_style(self.appearance)
        try:
            self.configure(fg_color=style["bg"])
        except tk.TclError:
            pass
        outer = ctk.CTkFrame(self, fg_color=style["bg"], corner_radius=0)
        outer.pack(fill="both", expand=True)
        head = ctk.CTkFrame(outer, fg_color="transparent")
        head.pack(fill="x", padx=24, pady=(20, 10))
        ctk.CTkLabel(
            head,
            text=i18n.t("account.heading"),
            text_color=style["text"],
            font=_font("display", 20, "bold"),
            anchor="w",
            justify="left",
        ).pack(anchor="w")
        ctk.CTkLabel(
            head,
            text=i18n.t("account.lede"),
            text_color=style["muted"],
            font=_font("body", 10),
            wraplength=390,
            anchor="w",
            justify="left",
        ).pack(anchor="w", pady=(6, 0))

        form = ctk.CTkFrame(outer, fg_color="transparent")
        form.pack(fill="both", expand=True, padx=24, pady=(0, 20))

        def field_label(parent, key):
            ctk.CTkLabel(
                parent,
                text=i18n.t(key).upper(),
                text_color=style["muted"],
                font=_font("mono", 7, "bold"),
                anchor="w",
            ).pack(anchor="w", pady=(0, 4))

        def field_style():
            return {
                "width": 400,
                "height": 34,
                "corner_radius": ui.INPUT_RADIUS,
                "border_width": 1,
                "border_color": style["line"],
                "fg_color": style["surface"],
                "text_color": style["text"],
                "placeholder_text_color": style["muted"],
                "font": _font("body", 11),
            }

        field_label(form, "account.field.username")
        self.user_entry = ctk.CTkEntry(
            form, placeholder_text=i18n.t("login.username"), **field_style()
        )
        self.user_entry.pack(fill="x", pady=(0, 8))
        ui.describe_widget(
            self.user_entry, i18n.t("account.field.username"), i18n.t("login.a11y_username")
        )
        if initial_username:
            self.user_entry.insert(0, initial_username)

        field_label(form, "account.field.email")
        self.email_entry = ctk.CTkEntry(
            form, placeholder_text=i18n.t("account.field.email"), **field_style()
        )
        self.email_entry.pack(fill="x", pady=(0, 8))
        ui.describe_widget(
            self.email_entry, i18n.t("account.field.email"), i18n.t("account.a11y_email")
        )

        field_label(form, "account.field.password")
        self.pass_entry = ctk.CTkEntry(
            form,
            placeholder_text=i18n.t("login.password"),
            show="*",
            **field_style(),
        )
        self.pass_entry.pack(fill="x", pady=(0, 8))
        ui.describe_widget(
            self.pass_entry, i18n.t("account.field.password"), i18n.t("account.a11y_password")
        )

        field_label(form, "account.field.password_confirm")
        self.confirm_entry = ctk.CTkEntry(
            form,
            placeholder_text=i18n.t("account.field.password_confirm"),
            show="*",
            **field_style(),
        )
        self.confirm_entry.pack(fill="x", pady=(0, 8))
        ui.describe_widget(
            self.confirm_entry,
            i18n.t("account.field.password_confirm"),
            i18n.t("account.a11y_password_confirm"),
        )

        field_label(form, "account.field.key")
        self.key_entry = ctk.CTkEntry(
            form, placeholder_text=i18n.t("login.license_key"), **field_style()
        )
        self.key_entry.pack(fill="x", pady=(0, 8))
        ui.describe_widget(
            self.key_entry, i18n.t("account.field.key"), i18n.t("login.a11y_key")
        )
        if initial_license_key:
            self.key_entry.insert(0, initial_license_key)

        field_label(form, "account.field.message")
        self.message_entry = ctk.CTkEntry(
            form, placeholder_text=i18n.t("account.field.message"), **field_style()
        )
        self.message_entry.pack(fill="x", pady=(0, 12))
        ui.describe_widget(
            self.message_entry,
            i18n.t("account.field.message"),
            i18n.t("account.a11y_message"),
        )

        buttons = ctk.CTkFrame(form, fg_color="transparent")
        buttons.pack(fill="x", pady=(0, 8))
        self.submit_btn = ctk.CTkButton(
            buttons,
            text=i18n.t("account.send"),
            height=38,
            corner_radius=ui.BUTTON_RADIUS,
            font=_font("body", 9, "bold"),
            command=self.submit_request,
            **ui.button_style("primary", self.appearance),
        )
        self.submit_btn.pack(side="left", fill="x", expand=True, padx=(0, 6))
        self.cancel_btn = ctk.CTkButton(
            buttons,
            text=i18n.t("common.cancel"),
            width=96,
            height=38,
            corner_radius=ui.BUTTON_RADIUS,
            font=_font("body", 9),
            command=self.on_close,
            **ui.button_style("outline", self.appearance),
        )
        self.cancel_btn.pack(side="right")

        self.error_lbl = ctk.CTkLabel(
            form,
            text="",
            text_color=ui.text_color("danger", self.appearance),
            font=_font("body", 9),
            wraplength=390,
            justify="left",
            anchor="w",
        )
        self.error_lbl.pack(fill="x")
        self.status_lbl = ctk.CTkLabel(
            form,
            text="",
            text_color=ui.text_color("success", self.appearance),
            font=_font("body", 9, "bold"),
            wraplength=390,
            justify="left",
            anchor="w",
        )
        self.status_lbl.pack(fill="x", pady=(4, 0))

    def _show_error(self, text, role="danger"):
        try:
            self.error_lbl.configure(
                text=text, text_color=ui.text_color(role, self.appearance)
            )
        except tk.TclError:
            pass

    def _show_status(self, text, role="success"):
        try:
            self.status_lbl.configure(
                text=text, text_color=ui.text_color(role, self.appearance)
            )
        except tk.TclError:
            pass

    def submit_request(self):
        if getattr(self, "_closed", False) or getattr(self, "_inflight", False):
            return
        if not getattr(self, "supabase", None):
            self._show_error(i18n.t("account.error.server_error"))
            return

        username = self.user_entry.get().strip()
        email = self.email_entry.get().strip()
        password = self.pass_entry.get()
        confirm = self.confirm_entry.get()
        license_key = self.key_entry.get().strip()
        message = self.message_entry.get().strip()

        if not username or not email or not password or not confirm or not license_key:
            self._show_status("")
            self._show_error(i18n.t("account.fill_all"))
            return
        if password != confirm:
            self._show_status("")
            self._show_error(i18n.t("account.password_mismatch"))
            return
        local, _, domain = email.partition("@")
        if not local or not domain or "." not in domain:
            self._show_status("")
            self._show_error(i18n.t("account.invalid_email"))
            return

        self._inflight = True
        self._show_error("")
        self._show_status("")
        self.submit_btn.configure(state="disabled", text=i18n.t("account.sending"))

        def worker():
            try:
                result = auth.request_account(
                    self.supabase, username, email, password, license_key, message
                )
            except Exception:
                result = {"ok": False, "error": "server_error"}
            schedule_ui(self, self._finish_request, result)

        threading.Thread(target=worker, daemon=True).start()

    def _finish_request(self, result):
        self._inflight = False
        try:
            self.submit_btn.configure(state="normal", text=i18n.t("account.send"))
        except tk.TclError:
            pass
        if isinstance(result, dict) and result.get("ok"):
            self._show_error("")
            self._show_status(i18n.t("account.request_sent"), "success")
            if callable(self.on_sent):
                self.on_sent(i18n.t("account.request_sent"))
            return
        error = str((result or {}).get("error") or "invalid").lower()
        mapping = {
            "rate_limited": "account.error.rate_limited",
            "pending_full": "account.error.pending_full",
            "pending_exists": "account.error.pending_exists",
            "duplicate": "account.error.pending_exists",
            "invalid_email": "account.error.invalid_email",
            "invalid": "account.error.invalid",
            "invalid_plan": "account.error.invalid",
            "server_error": "account.error.server_error",
        }
        self._show_status("")
        self._show_error(i18n.t(mapping.get(error, "account.error.invalid")))

    def on_close(self):
        if getattr(self, "_closed", False):
            return
        self._closed = True
        try:
            self.destroy()
        except tk.TclError:
            pass


class GlobalExamDashboard(cadran_ui.CadranMixin, ctk.CTk):
    def __init__(self, authorized_email, supabase_client, username, db_connected=False, version=CURRENT_VERSION, license_key="", license_data=None):
        super().__init__()
        _prepare_ctk_trackers(self)
        self.supabase = supabase_client
        self.username = username
        self.license_key = license_key
        self.license_data = dict(license_data or {})
        self.version = version
        self.platform_name = {"Darwin": "macOS", "Windows": "Windows"}.get(
            platform.system(), platform.system()
        )
        self._status_error = False
        self._status_tone = "accent"

        self.db_status = db_connected

        self.countdown_active = False
        self.remaining_seconds = 0
        self._engine_thread = None
        self._start_when_ready = False
        self.settings = orbit_state.load_settings(config.SETTINGS_PATH)
        self.rhythm_name = pacing.normalise_rhythm(
            self.settings.get("rhythm", pacing.DEFAULT_RHYTHM)
        )
        self.question_count = int(
            self.settings.get("questions", orbit_state.DEFAULT_QUESTIONS)
        )
        i18n.set_language(i18n.resolve_language(self.settings["language"]))
        if IS_WINDOWS and self.settings.get("auto_start"):
            try:
                keepalive.refresh_windows_login_command()
            except Exception:
                pass
        self.exit_code = keepalive.EXIT_OK
        self._auto_resume_pending = False
        if self.settings.get("auto_start"):
            try:
                self._auto_resume_pending = bool(
                    orbit_state.load_batch(config.BATCH_STATE_PATH)
                )
            except Exception:
                self._auto_resume_pending = False
        self.title(self._tr("app.window_title", version=version))
        self._initialising_settings = True
        self._settings_job = None
        self._planner_state = planner.load_state(config.PLANNER_STATE_PATH)
        try:
            recovered, recovered_changed = planner.recover_after_restart(
                self._planner_state
            )
            if recovered_changed:
                self._planner_state = recovered
                planner.save_state(config.PLANNER_STATE_PATH, recovered)
        except Exception:
            pass
        self._planner_batch_completed = False
        self._planner_waiting_ready = False
        self._planner_tick_job = None
        self._updating_version = ""
        self._update_checking = False
        self._update_installing = False
        self._update_restart_pending = False
        self._update_restart_job = None
        self._update_poll_job = None
        self._update_events = None
        self._update_exit_started = False
        self._update_prompt_window = None
        self._available_update = None
        self._update_release_url = RELEASE_PAGE_URL
        self._update_logged_percent = None
        self._update_step_sha_logged = False
        self._update_step_helper_logged = False
        self._update_view = {
            "state": "idle",
            "version": CURRENT_VERSION,
            "ratio": 0.0,
            "received": 0,
            "total": 0,
            "step": 1,
            "error": "",
            "percent": 0,
        }
        self._static_texts = []
        self._updating_controls = False
        self._batch_paused_recorded = False
        self._licence_invalid = False
        self._licence_offline = False
        self._preflight_window = None
        self._preflight_rows = {}
        self._preflight_running = False
        self._preflight_generation = 0
        self._preflight_report = {}
        self._history_window = None
        self._setup_window = None
        self._prefs_window = None
        self._owner_window = None
        self._owner_refresh_job = None
        self._owner_admin_client = None
        self._owner_can_admin = False
        self._owner_refreshing = False
        self._owner_prompt_window = None
        self._owner_confirm_window = None
        self._owner_request_cards = []
        self._owner_licence_cards = []
        self._renew_url = ""
        self._owner_ticket_cards = []
        self._support_report_window = None
        self._support_ticket_sending = False
        self._live_window = None
        self._live_job = None
        self._live_photo = None
        self._live_frame_data = None
        self._tray = None
        self._tray_ready = False
        self._hidden_to_tray = False
        self._force_quit = False
        self._globalexam_email = ""
        self._globalexam_password = ""
        self._globalexam_show_password = False
        self._globalexam_password_saved = False
        self._globalexam_store = None
        self._load_globalexam_credentials()
        self._support_ticket_pending = None
        self._support_ticket_rows = []
        self._owner_licence_filter = "all"
        self._owner_licence_filter_cards = []
        self._multi_startup_reset = False
        self._multi_restart_pending = False
        self._multi_check_rows = []
        self._multi_last_report = ""
        self._analysis_window = None
        self._analysis_report_text = ""
        self._analysis_result = {}
        self._last_status = ""
        self._onboarded = bool(self.settings["onboarded"])
        self._next_step_setup_report = None
        self._next_step_setup_pending = False
        self._paused_error = None
        self._next_step_result = {"kind": "hidden"}
        try:
            self._saved_engine_error = read_engine_error()
        except Exception:
            self._saved_engine_error = None

        self.bot = BotController(
            log_callback=self.append_log,
            status_callback=self.update_status,
            progress_callback=self.update_progress,
            telemetry_callback=self.update_telemetry,
            ready_callback=self.on_engine_ready,
            event_callback=self.on_engine_event,
        )
        self.bot.authorized_email = authorized_email
        if self._globalexam_email and self._globalexam_password:
            self.bot.set_globalexam_credentials(
                self._globalexam_email, self._globalexam_password
            )
        self.bot.set_rhythm(self.rhythm_name)
        self.bot.stop_on_missing_answer = bool(
            self.settings.get("stop_on_missing_answer", True)
        )
        if self.license_data:
            try:
                preflight.save_licence_cache(
                    self.license_data, licence_key=self.license_key
                )
            except Exception:
                pass

        self._closed = False
        start_ui_pump(self)
        self.appearance = ui.resolve_appearance(
            self.settings.get("appearance", "system"), is_mac=IS_MAC
        )
        _refresh_font_family(self)
        screen_width, screen_height = self.winfo_screenwidth(), self.winfo_screenheight()
        saved_geometry = ui.load_window_geometry(config.WINDOW_STATE_PATH)
        self._full_size, self._minimum_size, self._normal_geometry = dashboard_geometry(
            screen_width,
            screen_height,
            saved_geometry,
            scale=ui.window_scale(self),
        )
        minimum = self._minimum_size
        self.resizable(True, True)
        self.minsize(*minimum)
        self.geometry(self._normal_geometry)
        # Keep the log readable without pushing the plan card off a 13" screen.
        self._log_box_height = min(150, max(44, self._full_size[1] - 760))
        self._progress_animation = 0
        self._live_progress_payload = {}
        self._live_progress_tracker = progress.ProgressTracker()
        self._live_progress_throttle = progress.Throttle(1.0)
        self._live_progress_pending = None
        self._live_progress_job = None
        self._live_progress_state = progress.STATE_IDLE
        self._scale_dpi = None
        self._scale_job = None
        if not hasattr(self, "_use_cadran"):
            self._use_cadran = True
        if not hasattr(self, "_cadran_light"):
            self._cadran_light = str(self.settings.get("appearance", "system")).lower() == "light"
        if not hasattr(self, "_cadran_plan_day"):
            self._cadran_plan_day = datetime.now().weekday()
        if not hasattr(self, "_cadran_remember"):
            self._cadran_remember = True
        if not hasattr(self, "_cadran_minimize_to_tray"):
            self._cadran_minimize_to_tray = True
        if not hasattr(self, "_cadran_auto_update"):
            self._cadran_auto_update = True
        if not hasattr(self, "_cadran_tab"):
            self._cadran_tab = "activity"

        apply_scaling(tk, self)
        self._build_ui()
        if getattr(self, "_use_cadran", False):
            self._cadran_ctk = ctk
            self._cadran_widgets = cadran_widgets
            self._cadran_make_font = _font
            self._cadran_schedule = schedule_ui
            self._cadran_ui = ui
            self._cadran_mount()
        if getattr(self, "_multi_startup_reset", False):
            self.append_log(self._tr("multi.reset_on_start_log"))
            self._multi_startup_reset = False
            refresh_multi = getattr(self, "_refresh_multi_state", None)
            if callable(refresh_multi):
                refresh_multi()
        try:
            self.after(1000, self._tick_live_progress)
        except tk.TclError:
            pass
        self._initialising_settings = False
        self._paint_status()
        self.on_settings_change()
        self._refresh_planner_ui()
        if self._saved_engine_error:
            self._start_next_step_setup_check()
        bind_shortcuts(
            self,
            lambda: getattr(self, "quit_app", self.on_close)(),
            on_close=self.on_close,
            on_minimize=self.iconify,
            on_start=self.start_bot,
            on_pause=self.stop_bot,
        )
        self._setup_tray()
        self._start_background_thread()
        self._start_heartbeat()
        self._watch_scaling()
        try:
            self._planner_tick_job = self.after(1200, self._planner_tick)
        except tk.TclError:
            self._planner_tick_job = None
        self.protocol("WM_DELETE_WINDOW", self.on_close)
        # Report the result of a self-update once the window exists, then
        # check for a newer release without blocking startup.
        self.after(300, self._check_update_result)
        self.after(3000, self._run_startup_update_check)
        try:
            self.after(250, self._poll_guard_focus_request)
        except tk.TclError:
            pass
        if not self._onboarded:
            # Guided first run: a setup check instead of a cryptic engine error.
            self.after(900, self.open_setup_check)

    # -- localisation helpers --------------------------------------------
    def _tr(self, key, **kwargs):
        return i18n.t(key, **kwargs)

    def _static(self, widget, key, option="text", **kwargs):
        """Set a widget's copy now and remember it for a live language switch."""
        widget.configure(**{option: self._tr(key, **kwargs)})
        self._static_texts.append((widget, option, key, kwargs))
        return widget

    def _button(self, parent, role="secondary", **kwargs):
        """Create a rounded Night Orbit button and remember its colour role."""
        kwargs.setdefault("corner_radius", ui.BUTTON_RADIUS)
        button = ctk.CTkButton(
            parent, **ui.button_style(role, self.appearance), **kwargs
        )
        self._themed_buttons.append((button, role))
        return button

    def _dialog_button(
        self, parent, key, command, role="outline", width=140, height=32, font=None
    ):
        """Build a translated dialog footer button in one place."""
        return self._static(
            self._button(
                parent,
                role=role,
                text="",
                width=width,
                height=height,
                corner_radius=ui.BUTTON_RADIUS,
                font=font or _font("body", 9, "bold"),
                command=command,
            ),
            key,
        )

    def _short_licence(self):
        """Keep the licence email readable in the narrow status column."""
        text = str(getattr(self.bot, "authorized_email", "") or "")
        return text if len(text) <= 34 else text[:33] + "…"

    def _sync_owner_button(self):
        """Show the owner star only when the signed-in licence is an owner."""
        button = getattr(self, "owner_btn", None)
        if button is None:
            return
        try:
            if plans.is_owner(getattr(self, "license_data", {}) or {}):
                if not button.winfo_manager():
                    button.pack(pady=(0, design_b.STRIP_GAP))
            elif button.winfo_manager():
                button.pack_forget()
        except (tk.TclError, AttributeError):
            pass

    def _refresh_licence_plan(self):
        """Show the plan name and days left in the licence column."""
        sync_owner = getattr(self, "_sync_owner_button", None)
        if callable(sync_owner):
            sync_owner()
        label = getattr(self, "licence_plan_lbl", None)
        if label is None:
            refresh = getattr(self, "_refresh_renew_banner", None)
            if callable(refresh):
                refresh()
            return
        info = plans.evaluate_licence(getattr(self, "license_data", {}))
        plan_name = self._tr(
            "plan." + info["plan"]
            if info["plan"] in plans.PLAN_ORDER
            else "plan.unknown"
        )
        if info["status"] == "blocked":
            text = self._tr("licence.blocked")
        elif info["status"] == "expired":
            text = self._tr("licence.expired")
        elif info["days_left"] is None:
            text = self._tr("licence.plan_only", plan=plan_name)
        elif info["days_left"] == 0:
            text = self._tr("licence.plan_last_day", plan=plan_name)
        else:
            text = self._tr(
                "licence.plan_summary", plan=plan_name, days=info["days_left"]
            )
        try:
            label.configure(text=text)
        except (tk.TclError, AttributeError):
            pass
        refresh = getattr(self, "_refresh_renew_banner", None)
        if callable(refresh):
            refresh()

    def _refresh_renew_banner(self):
        """Show the renewal banner when 5 days or less remain, or when expired."""
        frame = getattr(self, "renew_frame", None)
        label = getattr(self, "renew_lbl", None)
        button = getattr(self, "renew_btn", None)
        if frame is None or label is None or button is None:
            return
        info = renewal.banner(getattr(self, "license_data", {}) or {})
        self._renew_url = info["url"]
        if not info["show"]:
            try:
                frame.pack_forget()
            except (tk.TclError, AttributeError):
                pass
            return
        if info["expired"]:
            text = self._tr("renew.expired_login")
        else:
            text = self._tr("renew.banner", days=info["days_left"])
        try:
            if info["action"] == "url":
                label.configure(text=text)
                button.pack(side="right", padx=(12, 0))
            else:
                if info["action"] == "message":
                    text = f"{text} {info['message']}"
                else:
                    text = f"{text} {self._tr('renew.contact_owner')}"
                label.configure(text=text)
                button.pack_forget()
            frame.pack(
                fill="x", padx=28, pady=(8, 0), before=getattr(self, "hero_frame", None)
            )
        except (tk.TclError, AttributeError, ValueError):
            pass

    def open_renew_url(self):
        """Open the owner's renewal link in the default browser."""
        url = getattr(self, "_renew_url", "")
        if not url:
            return
        renewal.open_renew_url(url)

    def _tool_width(self, text):
        """A width that fits the current label, without measuring the font."""
        return max(36, len(str(text)) * 7 + 18)

    def _stable_tool_width(self, key, **kwargs):
        """Fixed rail/header width from the wider EN and FR label."""
        widths = [36]
        for language in ("en", "fr"):
            try:
                widths.append(self._tool_width(i18n.translate(language, key, **kwargs)))
            except Exception:
                continue
        return max(widths)

    def _stable_button_width(self, keys, minimum=64, padding=28):
        """Fixed dialog button width from the wider EN and FR label."""
        return _stable_width_for(keys, minimum=minimum, padding=padding)

    def _update_button_width(self):
        """Fixed width for every state of the one header update control."""
        return max(
            self._stable_tool_width("tools.update_available", version="0.0.0"),
            self._stable_tool_width("tools.current_version", version=CURRENT_VERSION),
            self._stable_tool_width("tools.checking"),
        )

    def _tool_button(
        self,
        parent,
        key,
        command,
        role="ghost",
        height=28,
        corner_radius=None,
        font_role="body",
        font_size=9,
        anchor="center",
    ):
        """A quiet Night Orbit button for the rail, top bar and log header."""
        button = self._button(
            parent,
            role=role,
            text="",
            width=self._stable_tool_width(key),
            height=height,
            corner_radius=ui.NAV_RADIUS if corner_radius is None else corner_radius,
            font=_font(font_role, font_size),
            anchor=anchor,
            command=command,
        )
        self._static(button, key)
        self._tool_buttons.append((button, key))
        return button

    def _fit_tool_widths(self):
        """Keep widths fixed: they already cover both languages."""
        for button, key in self._tool_buttons:
            try:
                button.configure(width=self._stable_tool_width(key))
            except tk.TclError:
                continue

    def _fit_dialog_footer(self, footer, actions, action_buttons, close_button, gap=8):
        """Keep dialog actions and Close visible when the footer is narrow."""
        mode = {"value": "row"}

        def forget(widget):
            for method in ("pack_forget", "grid_forget"):
                try:
                    getattr(widget, method)()
                except (tk.TclError, AttributeError):
                    pass

        def place_buttons(grid_mode):
            for button in action_buttons:
                forget(button)
            if grid_mode:
                columns = 2 if len(action_buttons) > 1 else 1
                for column in range(columns):
                    try:
                        actions.grid_columnconfigure(column, weight=1, uniform="footer")
                    except (tk.TclError, AttributeError):
                        pass
                for index, button in enumerate(action_buttons):
                    row, column = divmod(index, columns)
                    padx = gap if columns > 1 and column == 0 else 0
                    pady = gap if index + columns < len(action_buttons) else 0
                    try:
                        button.grid(row=row, column=column, sticky="ew", padx=padx, pady=pady)
                    except (tk.TclError, AttributeError):
                        button.pack(side="left")
            else:
                for index, button in enumerate(action_buttons):
                    padx = (0, gap) if index < len(action_buttons) - 1 else 0
                    button.pack(side="left", padx=padx)

        def apply(next_mode):
            if mode["value"] == next_mode:
                return
            mode["value"] = next_mode
            for widget in (actions, close_button):
                forget(widget)
            if next_mode == "row":
                close_button.pack(side="right")
                actions.pack(side="left", fill="x", expand=True)
                place_buttons(False)
            elif next_mode == "stacked":
                actions.pack(side="top", fill="x")
                place_buttons(False)
                close_button.pack(side="top", anchor="e", pady=(gap, 0))
            else:
                actions.pack(side="top", fill="x")
                place_buttons(True)
                close_button.pack(side="top", anchor="e", pady=(gap, 0))

        def reflow(event=None):
            try:
                width = int(getattr(event, "width", 0) or footer.winfo_width() or 0)
                if width <= 1:
                    return
                action_req = sum(
                    int(button.winfo_reqwidth()) for button in action_buttons
                ) + gap * max(0, len(action_buttons) - 1)
                close_req = int(close_button.winfo_reqwidth())
                if action_req + gap + close_req <= width:
                    apply("row")
                elif action_req <= width:
                    apply("stacked")
                else:
                    apply("wrapped")
            except (tk.TclError, AttributeError, TypeError, ValueError):
                pass

        close_button.pack(side="right")
        actions.pack(side="left", fill="x", expand=True)
        place_buttons(False)
        try:
            footer.bind("<Configure>", reflow)
            footer.after(0, reflow)
        except (tk.TclError, AttributeError):
            pass
        return reflow

    def _fit_hero_wraps(self, event=None):
        """Wrap the hero and plan copy to the space beside the orbit dial."""
        frame = getattr(self, "hero_frame", None)
        if frame is None:
            return
        try:
            total = int(getattr(event, "width", 0) or frame.winfo_width() or 0)
            if total <= 4:
                total = max(300, self._full_size[0] - 204 - 70)
            dial_w = 168 if getattr(self, "hero_dial", None) is not None else 0
            copy_w = max(190, total - dial_w - 16)
            status_wrap = max(170, copy_w)
            # Hero and plan share the same width; the plan header reserves 44px
            # for padding and 150px for the preset menu.
            body_wrap = max(200, int(total) - 194)
            if getattr(self, "_hero_wrap_size", None) == (
                status_wrap,
                copy_w,
                body_wrap,
            ):
                return
            self._hero_wrap_size = (status_wrap, copy_w, body_wrap)
            self.status_lbl.configure(wraplength=status_wrap)
            self.headline_lbl.configure(wraplength=max(180, copy_w))
            self.hero_lede_lbl.configure(wraplength=copy_w)
            for attr in ("next_body", "plan_idle_body", "next_title"):
                label = getattr(self, attr, None)
                if label is not None:
                    label.configure(wraplength=body_wrap)
        except (tk.TclError, AttributeError):
            pass

    def _update_orbit_dial(self, done=None, total=None):
        """Paint the hero orbit with completed and target activities."""
        dial = getattr(self, "hero_dial", None)
        if dial is None:
            return
        try:
            if total is None:
                total = int(
                    getattr(self.bot, "target_activities", 0)
                    or self.settings.get("activities", 5)
                )
            if done is None:
                done = int(getattr(self.bot, "completed_activities", 0) or 0)
                if not getattr(self.bot, "running", False):
                    try:
                        saved = orbit_state.load_batch(config.BATCH_STATE_PATH)
                    except Exception:
                        saved = None
                    try:
                        if saved and int(saved.get("target", 0)) == int(total):
                            done = int(saved.get("completed", 0) or 0)
                    except (TypeError, ValueError):
                        pass
            dial.set_metrics(int(done), int(total), self._tr("hero.dial.caption"))
        except (tk.TclError, AttributeError, TypeError, ValueError):
            pass

    def _build_next_step_card(self, colors):
        """Build the plan header states and the two action rows."""
        self.next_frame = ctk.CTkFrame(self.next_slot, fg_color="transparent")
        inner = ctk.CTkFrame(self.next_frame, fg_color="transparent")
        inner.pack(fill="x")
        kicker_row = ctk.CTkFrame(inner, fg_color="transparent")
        kicker_row.pack(fill="x", pady=(0, 3))
        kicker_dot = _dot(kicker_row, colors["sky"], 5)
        kicker_dot.pack(side="left", padx=(0, 6))
        self._appearance_frames.append((kicker_dot, "sky", None))
        kicker = self._static(
            ctk.CTkLabel(
                kicker_row,
                text="",
                text_color=colors["sky"],
                font=_font("mono", 8, "bold"),
                height=14,
            ),
            "next.kicker",
        )
        kicker.pack(side="left")
        self._appearance_labels.append((kicker, "sky"))
        self.next_title = ctk.CTkLabel(
            inner,
            text="",
            text_color=colors["text"],
            font=_font("display", 19, "bold"),
            anchor="w",
            justify="left",
            wraplength=300,
        )
        self.next_title.pack(fill="x")
        self.next_body = ctk.CTkLabel(
            inner,
            text="",
            text_color=colors["muted"],
            font=_font("body", 10),
            anchor="w",
            justify="left",
            height=38,
            wraplength=300,
        )
        self.next_body.pack(fill="x", pady=(3, 0))

        self.plan_head_idle = ctk.CTkFrame(self.next_slot, fg_color="transparent")
        idle_inner = ctk.CTkFrame(self.plan_head_idle, fg_color="transparent")
        idle_inner.pack(fill="x")
        idle_kicker_row = ctk.CTkFrame(idle_inner, fg_color="transparent")
        idle_kicker_row.pack(fill="x", pady=(0, 3))
        idle_dot = _dot(idle_kicker_row, colors["sky"], 5)
        idle_dot.pack(side="left", padx=(0, 6))
        self._appearance_frames.append((idle_dot, "sky", None))
        idle_kicker = self._static(
            ctk.CTkLabel(
                idle_kicker_row,
                text="",
                text_color=colors["sky"],
                font=_font("mono", 8, "bold"),
                height=14,
            ),
            "plan.kicker",
        )
        idle_kicker.pack(side="left")
        self._appearance_labels.append((idle_kicker, "sky"))
        self.plan_idle_title = self._static(
            ctk.CTkLabel(
                idle_inner,
                text="",
                text_color=colors["text"],
                font=_font("display", 19, "bold"),
                anchor="w",
                justify="left",
            ),
            "plan.idle_title",
        )
        self.plan_idle_title.pack(fill="x")
        self._appearance_labels.append((self.plan_idle_title, "text"))
        self.plan_idle_body = self._static(
            ctk.CTkLabel(
                idle_inner,
                text="",
                text_color=colors["muted"],
                font=_font("body", 10),
                anchor="w",
                justify="left",
                height=20,
                wraplength=300,
            ),
            "plan.idle_body",
        )
        self.plan_idle_body.pack(fill="x", pady=(3, 0))
        self._appearance_labels.append((self.plan_idle_body, "muted"))

        self.next_actions = ctk.CTkFrame(self.action_area, fg_color="transparent")
        self.next_primary_row = ctk.CTkFrame(
            self.next_actions, fg_color="transparent"
        )
        self.next_primary_row.pack(fill="x")
        self.next_primary_btn = self._button(
            self.next_primary_row,
            role="accent",
            text="",
            width=140,
            height=38,
            corner_radius=ui.BUTTON_RADIUS,
            font=_font("display", 10, "bold"),
            command=self._next_step_primary,
        )
        self.next_repair_btn = self._button(
            self.next_primary_row,
            role="outline",
            text="",
            width=120,
            height=34,
            corner_radius=ui.BUTTON_RADIUS,
            font=_font("body", 9, "bold"),
            command=self._next_step_repair,
        )
        self.next_secondary_row = ctk.CTkFrame(
            self.next_actions, fg_color="transparent"
        )
        self.next_setup_btn = self._button(
            self.next_secondary_row,
            role="ghost",
            text="",
            width=120,
            height=30,
            corner_radius=ui.NAV_RADIUS,
            font=_font("body", 9),
            command=self.open_setup_check,
        )
        self.next_support_btn = self._button(
            self.next_secondary_row,
            role="ghost",
            text="",
            width=110,
            height=30,
            corner_radius=ui.NAV_RADIUS,
            font=_font("body", 9),
            command=getattr(
                self, "create_support_report", self.export_support_bundle
            ),
        )

        self.btn_frame = ctk.CTkFrame(self.action_area, fg_color="transparent")
        if getattr(self, "start_btn", None) is None:
            self.btn_frame.grid_columnconfigure(0, weight=3)
            self.btn_frame.grid_columnconfigure(1, weight=2)
            self.start_btn = self._static(
                self._button(
                    self.btn_frame,
                    role="neutral",
                    text="",
                    width=design_b.START_BUTTON_WIDTH,
                    height=42,
                    corner_radius=design_b.BUTTON_RADIUS,
                    font=_font("body", 10, "bold"),
                    command=lambda: self.start_bot(),
                ),
                "start",
            )
            self.start_btn.grid(row=0, column=0, sticky="ew", padx=(0, 8))
            self.stop_btn = self._static(
                self._button(
                    self.btn_frame,
                    role="outline",
                    text="",
                    height=42,
                    corner_radius=design_b.BUTTON_RADIUS,
                    font=_font("body", 10, "bold"),
                    command=lambda: self.stop_bot(),
                ),
                "pause",
            )
            self.stop_btn.grid(row=0, column=1, sticky="ew")
            self.btn_frame.pack(fill="x")
            ui.describe_widget(self.start_btn, self._tr("a11y.start"), self._tr("a11y.start"))
            ui.describe_widget(self.stop_btn, self._tr("a11y.pause"), self._tr("a11y.pause"))

    def _build_ui(self):
        self._themed_buttons = []
        self._tool_buttons = []
        self._appearance_frames = []
        self._appearance_labels = []
        self._appearance_lines = []
        self._strong_lines = []
        self._appearance_sliders = []
        self._appearance_menus = []
        self._appearance_switches = []
        self._appearance_bars = []
        self._appearance_textboxes = []
        self.QUESTION_BUTTON_WIDTH = design_b.QUESTION_BUTTON_WIDTH
        self.CUSTOM_LINK_WIDTH = 124
        self.appearance = "light"
        colors = ui.design_b_style()
        self._design_colors = colors
        self.configure(fg_color=colors["bg"])
        self._full_size = (design_b.WINDOW_WIDTH, design_b.WINDOW_HEIGHT)
        self.pages = {}
        self.current_page = "console"
        multi_state = multi_mode.load_state()
        # A stored multi session has no live account 2 engine after a restart.
        # Reset it to disabled instead of showing a connected account 2.
        self._multi_startup_reset = bool(multi_state.get("enabled"))
        self._multi_enabled = False
        self._multi_account2_connected = False
        if self._multi_startup_reset:
            try:
                multi_mode.set_enabled(False)
            except Exception:
                pass
        self._multi_bot = None
        self._multi_thread = None
        self._multi_launch_result = None
        self._multi_missing_browser = ""
        history_loader = getattr(self, "_history_entries", None)
        history_rows = (
            history_loader()
            if callable(history_loader)
            else history.load_entries(config.HISTORY_PATH)
        )
        self._history_series = history.daily_series(
            history_rows, design_b.HISTORY_CHART_DAYS
        )
        self.history_chart_bars = []
        self.history_chart_score_points = []
        self.history_chart_score_line = None
        self.history_bars = []
        self.history_score_line = None

        def kicker(parent, key, **kwargs):
            label = self._static(
                ctk.CTkLabel(
                    parent,
                    text="",
                    text_color=colors["muted"],
                    font=_font("mono", 8, "bold"),
                    anchor="w",
                    height=14,
                ),
                key,
                **kwargs,
            )
            self._appearance_labels.append((label, "muted"))
            return label

        def card_frame(parent, width=None, radius=design_b.CARD_RADIUS):
            options = {
                "fg_color": colors["surface"],
                "corner_radius": radius,
                "border_width": 0,
            }
            if width is not None:
                options["width"] = width
            frame = ctk.CTkFrame(parent, **options)
            self._appearance_frames.append((frame, "surface", None))
            return frame

        def page_inner(name):
            page = ctk.CTkFrame(self.page_scroll, fg_color=colors["bg"], corner_radius=0)
            self.pages[name] = page
            inner = ctk.CTkFrame(page, fg_color="transparent")
            inner.pack(fill="x", padx=design_b.PAGE_PADDING, pady=(14, 24))
            return page, inner

        # -- 64 px icon strip ------------------------------------------------
        self.rail_frame = ctk.CTkFrame(
            self,
            fg_color=colors["rail"],
            corner_radius=0,
            width=design_b.STRIP_WIDTH,
        )
        self.rail_frame.pack(side="left", fill="y")
        self.rail_frame.pack_propagate(False)
        self._appearance_frames.append((self.rail_frame, "rail", None))
        self.rail_logo = ctk.CTkLabel(
            self.rail_frame,
            text=design_b.RAIL_ICONS["logo"],
            text_color=design_b.STRIP_ORANGE,
            font=_font("display", 22, "bold"),
            width=36,
            height=36,
        )
        self.rail_logo.pack(pady=(design_b.STRIP_PADDING, design_b.STRIP_GAP))
        self.rail_icons = dict(design_b.RAIL_ICONS)
        self.nav_buttons = {}
        def go(page):
            handler = getattr(self, "show_page", None)
            if callable(handler):
                handler(page)

        for page_name in design_b.RAIL_PAGES:
            label_key = design_b.RAIL_LABEL_KEYS[page_name]
            button = ctk.CTkButton(
                self.rail_frame,
                text=self.rail_icons[page_name],
                width=36,
                height=36,
                corner_radius=10,
                fg_color="transparent",
                hover_color="#1d2c38",
                text_color=design_b.STRIP_MUTED,
                border_width=0,
                font=_font("body", 17, "bold"),
                command=lambda value=page_name: go(value),
            )
            button.pack(pady=(0, design_b.STRIP_GAP))
            ui.describe_widget(button, self._tr(label_key), self._tr(label_key))
            self.nav_buttons[page_name] = button
            self._appearance_labels.append((button, "nav"))
        self.console_btn = self.nav_buttons["console"]
        self.planning_btn = self.nav_buttons["planning"]
        self.activities_btn = self.nav_buttons["activities"]
        self.settings_btn = self.nav_buttons["settings"]
        self.history_btn = self.nav_buttons["history"]
        self.multi_btn = self.nav_buttons["multi"]

        self.rail_footer = ctk.CTkFrame(self.rail_frame, fg_color="transparent")
        self.rail_footer.pack(side="bottom", fill="x", pady=(0, design_b.STRIP_PADDING))
        self.owner_btn = ctk.CTkButton(
            self.rail_footer,
            text=design_b.RAIL_ICONS["owner"],
            width=36,
            height=36,
            corner_radius=10,
            fg_color="transparent",
            hover_color="#1d2c38",
            text_color=design_b.STRIP_ORANGE,
            border_width=0,
            font=_font("body", 17, "bold"),
            command=lambda: getattr(self, "open_owner_panel")(),
        )
        ui.describe_widget(
            self.owner_btn,
            self._tr("nav.owner"),
            self._tr("nav.owner"),
        )
        sync_owner = getattr(self, "_sync_owner_button", None)
        if callable(sync_owner):
            sync_owner()

        # -- main column and shared header ----------------------------------
        self.main_frame = ctk.CTkFrame(self, fg_color=colors["bg"], corner_radius=0)
        self.main_frame.pack(side="left", fill="both", expand=True)
        self._appearance_frames.append((self.main_frame, "bg", None))
        self.header_frame = ctk.CTkFrame(self.main_frame, fg_color=colors["bg"], corner_radius=0)
        self.header_frame.pack(fill="x", padx=design_b.PAGE_PADDING, pady=(20, 0))
        self._appearance_frames.append((self.header_frame, "bg", None))
        self.page_title_lbl = ctk.CTkLabel(
            self.header_frame,
            text="",
            text_color=colors["text"],
            font=_font("display", 22, "bold"),
            anchor="w",
            height=34,
        )
        self.page_title_lbl.pack(side="left")
        self._appearance_labels.append((self.page_title_lbl, "text"))
        self.breadcrumb_lbl = self.page_title_lbl
        self.tools_row = ctk.CTkFrame(self.header_frame, fg_color="transparent")
        self.tools_row.pack(side="right")
        self.update_btn = self._button(
            self.tools_row,
            role="outline",
            text="",
            width=self._update_button_width(),
            height=34,
            corner_radius=8,
            font=_font("body", 9),
            command=self.on_update_press,
        )
        self.update_btn.pack(side="right", padx=(8, 0))
        self.language_switch = LanguageSwitch(
            self.tools_row, command=self.on_language_toggle, appearance="light"
        )
        self.language_switch.pack(side="right")
        self.language_switch.set("FR" if i18n.get_language() == "fr" else "EN")
        self.quit_btn = self._static(
            self._button(
                self.tools_row,
                role="outline",
                text="",
                width=68,
                height=34,
                corner_radius=8,
                font=_font("body", 9),
                command=lambda: getattr(self, "quit_app", lambda: None)(),
            ),
            "common.quit",
        )
        self.quit_btn.pack(side="right", padx=(8, 0))
        self.support_btn = self._static(
            self._button(
                self.tools_row,
                role="outline",
                text="",
                width=self._stable_button_width(
                    "support.button", minimum=82, padding=24
                ),
                height=34,
                corner_radius=8,
                font=_font("body", 9),
                command=lambda: getattr(self, "open_support_form", lambda: None)(),
            ),
            "support.button",
        )
        self.support_btn.pack(side="right", padx=(8, 0))
        self.update_pill = ctk.CTkFrame(
            self.tools_row,
            fg_color=colors["surface"],
            corner_radius=12,
            border_width=0,
            height=28,
        )
        self._appearance_frames.append((self.update_pill, "surface", None))
        self.update_pill_lbl = ctk.CTkLabel(
            self.update_pill,
            text="",
            text_color=colors["muted"],
            font=_font("mono", 8, "bold"),
            height=24,
            padx=8,
        )
        self.update_pill_lbl.pack(padx=8, pady=2)

        self.page_scroll = ctk.CTkScrollableFrame(
            self.main_frame,
            fg_color=colors["bg"],
            corner_radius=0,
            scrollbar_button_color=colors["line"],
            scrollbar_button_hover_color=colors["border_strong"],
        )
        self.page_scroll.pack(fill="both", expand=True)

        # ==================================================================
        # 2 -- CONSOLE
        # ==================================================================
        self.console_page, console_inner = page_inner("console")
        self.console_inner = console_inner
        self.renew_frame = card_frame(console_inner, width=design_b.CONSOLE_LEFT_WIDTH)
        renew_row = ctk.CTkFrame(self.renew_frame, fg_color="transparent")
        renew_row.pack(fill="x", padx=18, pady=12)
        self.renew_lbl = ctk.CTkLabel(
            renew_row,
            text="",
            text_color=colors["text"],
            font=_font("body", 10, "bold"),
            anchor="w",
            justify="left",
            wraplength=380,
        )
        self.renew_lbl.pack(side="left", fill="x", expand=True)
        self.renew_btn = self._static(
            self._button(
                renew_row,
                role="primary",
                text="",
                width=120,
                height=32,
                corner_radius=design_b.BUTTON_RADIUS,
                font=_font("body", 9, "bold"),
                command=self.open_renew_url,
            ),
            "renew.button",
        )
        ui.describe_widget(
            self.renew_btn, self._tr("renew.button"), self._tr("renew.a11y")
        )
        self.update_panel = ctk.CTkFrame(console_inner, fg_color="transparent", corner_radius=0)
        self.update_note = ctk.CTkLabel(
            self.update_panel,
            text="",
            text_color=colors["accent"],
            font=_font("body", 9),
            anchor="w",
            justify="left",
        )
        self.update_note.pack(fill="x")
        self.update_bar = SegmentBar(
            self.update_panel, segments=10, height=4, appearance="light", gap=0
        )
        self.update_bar.set(0.0)
        self.update_bar.pack(fill="x", pady=(4, 0))
        self._appearance_bars.append(self.update_bar)
        self.update_download_btn = self._button(
            self.update_panel,
            role="primary",
            text="",
            width=_stable_width_for(
                ["update.download_release"], minimum=150, padding=28, version="0.0.0"
            ),
            height=32,
            corner_radius=8,
            font=_font("body", 9, "bold"),
            command=lambda: getattr(self, "open_update_release_page")(),
        )

        self.hero_frame = ctk.CTkFrame(console_inner, fg_color="transparent")
        self.hero_frame.pack(fill="x")
        self.console_content = self.hero_frame

        console_row = ctk.CTkFrame(self.hero_frame, fg_color="transparent")
        console_row.pack(fill="x", anchor="w")
        console_row.grid_columnconfigure(0, minsize=design_b.CONSOLE_LEFT_WIDTH)
        console_row.grid_columnconfigure(1, minsize=design_b.CONSOLE_RIGHT_WIDTH)

        self.questions_frame = card_frame(
            console_row, width=design_b.CONSOLE_LEFT_WIDTH
        )
        self.questions_frame.grid(row=0, column=0, sticky="nw")
        q_inner = ctk.CTkFrame(self.questions_frame, fg_color="transparent")
        q_inner.pack(fill="both", expand=True, padx=20, pady=20)
        kicker(q_inner, "questions.kicker").pack(anchor="w")
        q_title = self._static(
            ctk.CTkLabel(
                q_inner,
                text="",
                text_color=colors["text"],
                font=_font("display", 21, "bold"),
                anchor="w",
                height=28,
            ),
            "questions.heading",
        )
        q_title.pack(anchor="w", pady=(4, 14))
        self._appearance_labels.append((q_title, "text"))
        q_track = ctk.CTkFrame(
            q_inner, fg_color=colors["soft"], corner_radius=10
        )
        q_track.pack(anchor="w", pady=(0, 10))
        q_row = ctk.CTkFrame(q_track, fg_color="transparent")
        q_row.pack(padx=4, pady=4)
        self.question_buttons = {}
        for index, code in enumerate(("short", "normal", "all")):
            button = self._button(
                q_row,
                role="outline",
                text="",
                width=design_b.QUESTION_BUTTON_WIDTH,
                height=38,
                corner_radius=8,
                font=_font("body", 9, "bold"),
                command=lambda value=orbit_state.QUESTION_CHOICES[code]: self.on_questions_change(value),
            )
            self._static(button, "questions." + code)
            button.pack(side="left", padx=(0, 6 if index < 2 else 0))
            self.question_buttons[code] = button
            self._appearance_labels.append((button, "button"))
        self.question_custom_btn = self._tool_button(
            q_inner,
            "questions.other",
            self.toggle_custom_questions,
            role="ghost",
            height=30,
            corner_radius=8,
            font_role="body",
            font_size=9,
        )
        self.question_custom_btn.configure(width=self.CUSTOM_LINK_WIDTH)
        self.question_custom_btn.pack(anchor="w")
        self.question_custom_row = ctk.CTkFrame(q_inner, fg_color="transparent")
        self.question_custom_lbl = self._static(
            ctk.CTkLabel(
                self.question_custom_row,
                text="",
                text_color=colors["muted"],
                font=_font("body", 9),
                anchor="w",
                height=16,
            ),
            "questions.custom_label",
        )
        self.question_custom_lbl.pack(side="left", padx=(0, 8))
        self.question_custom_entry = ctk.CTkEntry(
            self.question_custom_row,
            width=88,
            height=30,
            corner_radius=10,
            border_width=0,
            fg_color=design_b.FIELD,
            text_color=colors["text"],
            font=_font("mono", 9),
        )
        self.question_custom_entry.pack(side="left")
        self.question_custom_ok = self._static(
            self._button(
                self.question_custom_row,
                role="primary",
                text="",
                width=56,
                height=30,
                corner_radius=10,
                font=_font("body", 9, "bold"),
                command=lambda: self.save_custom_questions(),
            ),
            "questions.custom_ok",
        )
        self.question_custom_ok.pack(side="left", padx=(8, 0))
        self.question_custom_msg = ctk.CTkLabel(
            self.question_custom_row,
            text="",
            text_color=colors["muted"],
            font=_font("body", 8),
            anchor="w",
            height=14,
        )
        self.question_custom_msg.pack(side="left", padx=(8, 0))

        eta = ctk.CTkFrame(q_inner, fg_color="transparent")
        eta.pack(anchor="w", pady=(10, 0))
        eta_label = self._static(
            ctk.CTkLabel(
                eta,
                text="",
                text_color=colors["muted"],
                font=_font("body", 9),
                height=16,
            ),
            "eta.short",
        )
        eta_label.pack(side="left", padx=(0, 6))
        self.est_val_lbl = ctk.CTkLabel(
            eta,
            text="",
            text_color=colors["text"],
            font=_font("mono", 9, "bold"),
            height=16,
        )
        self.est_val_lbl.pack(side="left")

        start_row = ctk.CTkFrame(q_inner, fg_color="transparent")
        start_row.pack(fill="x", pady=(14, 0))
        self.start_btn = self._static(
            self._button(
                start_row,
                role="neutral",
                text="",
                width=design_b.START_BUTTON_WIDTH,
                height=44,
                corner_radius=design_b.BUTTON_RADIUS,
                font=_font("body", 11, "bold"),
                command=lambda: self.start_bot(),
            ),
            "start",
        )
        self.start_btn.pack(side="left")
        self.stop_btn = self._static(
            self._button(
                start_row,
                role="outline",
                text="",
                width=design_b.STOP_BUTTON_WIDTH,
                height=44,
                corner_radius=design_b.BUTTON_RADIUS,
                font=_font("body", 10, "bold"),
                command=lambda: self.stop_bot(),
            ),
            "pause",
        )
        self.stop_btn.pack(side="left", padx=(10, 0))
        ui.describe_widget(self.start_btn, self._tr("a11y.start"), self._tr("a11y.start"))
        ui.describe_widget(self.stop_btn, self._tr("a11y.pause"), self._tr("a11y.pause"))
        self.live_screen_btn = self._static(
            self._button(
                start_row,
                role="outline",
                text="",
                width=150,
                height=44,
                corner_radius=design_b.BUTTON_RADIUS,
                font=_font("body", 9, "bold"),
                command=lambda: getattr(self, "open_live_screen", lambda: None)(),
            ),
            "live.screen.button",
        )
        self.live_screen_btn.pack(side="left", padx=(10, 0))
        self.next_slot = ctk.CTkFrame(q_inner, fg_color="transparent")
        self.next_slot.pack(fill="x", pady=(12, 0))
        self.action_area = ctk.CTkFrame(q_inner, fg_color="transparent")
        self.action_area.pack(fill="x", pady=(6, 0))
        self._build_next_step_card(colors)
        self.summary_slot = ctk.CTkFrame(q_inner, fg_color="transparent")
        self.summary_slot.pack(fill="x", pady=(10, 0))
        summary_builder = getattr(self, "_build_summary_card", None)
        if callable(summary_builder):
            summary_builder(colors, self.summary_slot)

        # Right column: État and Licence cards, 340 px wide.
        console_side = ctk.CTkFrame(
            console_row, fg_color="transparent", width=design_b.CONSOLE_RIGHT_WIDTH
        )
        console_side.grid(row=0, column=1, sticky="nw", padx=(design_b.CONSOLE_GAP, 0))
        self.etat_card = card_frame(console_side, width=design_b.CONSOLE_RIGHT_WIDTH)
        self.etat_card.pack(fill="x")
        etat_inner = ctk.CTkFrame(self.etat_card, fg_color="transparent")
        etat_inner.pack(fill="both", expand=True, padx=18, pady=18)
        kicker(etat_inner, "console.status").pack(anchor="w")
        state_row = ctk.CTkFrame(etat_inner, fg_color="transparent")
        state_row.pack(fill="x", pady=(8, 0))
        self.status_dot = _dot(state_row, colors["accent"], 6)
        self.status_dot.pack(side="left", padx=(0, 8))
        self.status_lbl = ctk.CTkLabel(
            state_row,
            text=self._tr("console.waiting"),
            text_color=colors["text"],
            font=_font("body", 11),
            wraplength=260,
            justify="left",
            anchor="w",
        )
        self.status_lbl.pack(side="left", fill="x", expand=True)
        self.console_state_lbl = self.status_lbl
        self.headline_lbl = ctk.CTkLabel(
            etat_inner,
            text="",
            text_color=colors["muted"],
            font=_font("body", 9),
            anchor="w",
            justify="left",
            wraplength=280,
        )
        self.badge_frame = ctk.CTkFrame(etat_inner, fg_color="transparent")
        self.badges = {}
        self._sensor_keys = {
            "DB": "sensor.db",
            "LIC": "sensor.lic",
            "NET": "sensor.net",
            "ENG": "sensor.eng",
        }
        for name, key in self._sensor_keys.items():
            badge = StatusBadge(
                self.badge_frame, name, appearance="light", label=self._tr(key)
            )
            badge.pack(side="top", fill="x", pady=2)
            self.badges[name] = badge
        self.badges["DB"].set(
            "ok" if self.db_status else "error", "OK" if self.db_status else "DOWN"
        )
        self.badges["LIC"].set("ok", "OK")
        self.badges["NET"].set("idle", "-")
        self.badges["ENG"].set("idle", "IDLE")

        self.licence_card = card_frame(console_side, width=design_b.CONSOLE_RIGHT_WIDTH)
        self.licence_card.pack(fill="x", pady=(14, 0))
        licence_inner = ctk.CTkFrame(self.licence_card, fg_color="transparent")
        licence_inner.pack(fill="both", expand=True, padx=18, pady=18)
        kicker(licence_inner, "console.licence").pack(anchor="w")
        self.licence_plan_lbl = ctk.CTkLabel(
            licence_inner,
            text="",
            text_color=colors["text"],
            font=_font("body", 11),
            anchor="w",
            justify="left",
            wraplength=280,
        )
        self.licence_plan_lbl.pack(fill="x", pady=(8, 0))
        self.licence_value_lbl = self.licence_plan_lbl
        self.email_lbl = ctk.CTkLabel(
            licence_inner,
            text=self._short_licence(),
            text_color=colors["muted"],
            font=_font("body", 9),
            anchor="w",
            justify="left",
            wraplength=280,
        )
        self.licence_meta_lbl = ctk.CTkLabel(
            licence_inner,
            text=self._tr(
                "licence.meta", version=self.version, platform=self.platform_name
            ).upper(),
            text_color=colors["muted"],
            font=_font("mono", 7),
            anchor="w",
        )

        # Progress/live card and activity log, same 600 px width.
        self.progress_card = card_frame(
            self.hero_frame, width=design_b.CONSOLE_LEFT_WIDTH
        )
        self.progress_card.pack(anchor="w", pady=(16, 0))
        prog_inner = ctk.CTkFrame(self.progress_card, fg_color="transparent")
        prog_inner.pack(fill="both", expand=True, padx=18, pady=16)
        self.prog_frame = ctk.CTkFrame(prog_inner, fg_color="transparent")
        self.prog_frame.pack(fill="x")
        batch_top = ctk.CTkFrame(self.prog_frame, fg_color="transparent")
        batch_top.pack(fill="x")
        self.prog_lbl = ctk.CTkLabel(
            batch_top,
            text="",
            text_color=colors["muted"],
            font=_font("body", 9),
            anchor="w",
        )
        self.prog_lbl.pack(side="left", fill="x", expand=True)
        self.prog_pct_lbl = ctk.CTkLabel(
            batch_top,
            text="0 %",
            text_color=colors["text"],
            font=_font("mono", 8, "bold"),
            anchor="e",
        )
        self.prog_pct_lbl.pack(side="right")
        self.prog_bar = SegmentBar(
            self.prog_frame, segments=10, height=6, appearance="light", gap=0
        )
        self.prog_bar.set(0.0)
        self.prog_bar.pack(fill="x", pady=(7, 0))
        self._appearance_bars.append(self.prog_bar)
        self.live_frame = ctk.CTkFrame(
            prog_inner,
            fg_color=design_b.FIELD,
            corner_radius=10,
            border_width=0,
        )
        self.live_frame.pack(fill="x", pady=(10, 0))
        live_top = ctk.CTkFrame(self.live_frame, fg_color="transparent")
        live_top.pack(fill="x", padx=12, pady=(8, 0))
        self.live_state_lbl = ctk.CTkLabel(
            live_top,
            text="",
            text_color=colors["accent"],
            font=_font("mono", 8, "bold"),
            anchor="w",
            height=14,
        )
        self.live_state_lbl.pack(side="left")
        self.live_activity_lbl = ctk.CTkLabel(
            live_top,
            text="",
            text_color=colors["text"],
            font=_font("body", 10, "bold"),
            anchor="w",
            height=16,
        )
        self.live_activity_lbl.pack(side="left", padx=(10, 0), fill="x", expand=True)
        self.live_step_lbl = ctk.CTkLabel(
            live_top,
            text="",
            text_color=colors["muted"],
            font=_font("mono", 8),
            anchor="e",
            height=14,
        )
        self.live_step_lbl.pack(side="right")
        live_caption = self._static(
            ctk.CTkLabel(
                self.live_frame,
                text="",
                text_color=colors["muted"],
                font=_font("mono", 7),
                anchor="w",
                height=12,
            ),
            "live.activity_progress",
        )
        live_caption.pack(fill="x", padx=12, pady=(4, 0))
        self.live_activity_bar = SegmentBar(
            self.live_frame, segments=10, height=4, appearance="light", gap=0
        )
        self.live_activity_bar.set(0.0)
        self.live_activity_bar.pack(fill="x", padx=12, pady=(4, 0))
        self._appearance_bars.append(self.live_activity_bar)
        live_bottom = ctk.CTkFrame(self.live_frame, fg_color="transparent")
        live_bottom.pack(fill="x", padx=12, pady=(6, 8))
        self.live_elapsed_lbl = ctk.CTkLabel(
            live_bottom, text="", text_color=colors["muted"], font=_font("mono", 8), anchor="w", height=14
        )
        self.live_elapsed_lbl.pack(side="left")
        self.live_eta_lbl = ctk.CTkLabel(
            live_bottom, text="", text_color=colors["text"], font=_font("mono", 8, "bold"), anchor="w", height=14
        )
        self.live_eta_lbl.pack(side="left", padx=(12, 0))
        self.live_score_lbl = ctk.CTkLabel(
            live_bottom, text="", text_color=colors["muted"], font=_font("mono", 8), anchor="e", height=14
        )
        self.live_score_lbl.pack(side="right")
        self.live_answers_lbl = ctk.CTkLabel(
            live_bottom, text="", text_color=colors["muted"], font=_font("mono", 8), anchor="e", height=14
        )
        self.live_answers_lbl.pack(side="right", padx=(0, 12))
        self.bottom_frame = ctk.CTkFrame(
            self.hero_frame, fg_color="transparent", width=design_b.CONSOLE_LEFT_WIDTH
        )
        self.bottom_frame.pack(anchor="w", pady=(16, 0))
        self.log_frame = ctk.CTkFrame(
            self.bottom_frame,
            corner_radius=ui.LOG_RADIUS,
            border_width=0,
            fg_color=colors["log_bg"],
            width=design_b.CONSOLE_LEFT_WIDTH,
        )
        self.log_frame.pack(fill="x")
        self._appearance_frames.append((self.log_frame, "log_bg", None))
        log_toolbar = ctk.CTkFrame(self.log_frame, fg_color="transparent")
        log_toolbar.pack(fill="x", padx=18, pady=(12, 0))
        kicker(log_toolbar, "console.log").pack(side="left")
        self.copy_log_btn = self._tool_button(
            log_toolbar,
            "log.copy",
            self.copy_log,
            role="ghost",
            height=26,
            corner_radius=8,
            font_role="body",
            font_size=8,
        )
        self.copy_log_btn.pack(side="right")
        ui.describe_widget(
            self.copy_log_btn, self._tr("a11y.log"), self._tr("log.copy")
        )
        self.log_box = ctk.CTkTextbox(
            self.log_frame,
            height=max(44, getattr(self, "_log_box_height", 120)),
            corner_radius=8,
            border_width=0,
            fg_color=colors["log_bg"],
            text_color=colors["log_text"],
            font=_font("mono", 9),
            scrollbar_button_color=colors["line"],
            scrollbar_button_hover_color=colors["border_strong"],
        )
        self.log_box.pack(fill="both", expand=True, padx=12, pady=(8, 12))
        self.log_box.configure(state="disabled")
        self._appearance_textboxes.append((self.log_box, "log_text"))
        ui.describe_widget(self.log_box, self._tr("a11y.log"), self._tr("a11y.log"))

        # ==================================================================
        # 3 -- ACTIVITÉS (640 px rows + Enregistrer)
        # ==================================================================
        self.activities_page, activities_inner = page_inner("activities")
        self.activity_rows_frame = ctk.CTkFrame(
            activities_inner,
            fg_color="transparent",
            width=design_b.ACTIVITIES_ROW_WIDTH,
        )
        self.activity_rows_frame.pack(anchor="w")
        self.activity_buttons = {}
        self._activity_order = ("oral", "written", "grammar")
        saved_activity_modes = ""
        try:
            with open(
                os.path.join(config.DATA_DIR, "activities.json"), "r", encoding="utf-8"
            ) as handle:
                saved_activity_modes = str(json.load(handle).get("modes") or "")
        except (OSError, ValueError, TypeError, AttributeError):
            saved_activity_modes = ""
        self._selected_activities = [
            code
            for code in self._activity_order
            if code in saved_activity_modes.split(",")
        ] or list(self._activity_order)
        for code in self._activity_order:
            button = ctk.CTkButton(
                self.activity_rows_frame,
                text="",
                width=design_b.ACTIVITIES_ROW_WIDTH,
                height=52,
                corner_radius=12,
                border_width=0,
                fg_color=colors["surface"],
                hover_color=colors["soft"],
                text_color=colors["text"],
                anchor="w",
                font=_font("body", 11),
                command=lambda value=code: getattr(self, "toggle_activity")(value),
            )
            button.pack(anchor="w", pady=(0, 10))
            self.activity_buttons[code] = button
        self.save_activities_btn = self._static(
            self._button(
                activities_inner,
                role="primary",
                text="",
                width=design_b.SAVE_BUTTON_WIDTH,
                height=42,
                corner_radius=10,
                font=_font("body", 11, "bold"),
                command=lambda: getattr(self, "save_activities")(),
            ),
            "activities.save",
        )
        self.save_activities_btn.pack(anchor="w", pady=(4, 0))
        self.activities_status_lbl = ctk.CTkLabel(
            activities_inner,
            text="",
            text_color=colors["muted"],
            font=_font("body", 9),
            anchor="w",
        )
        self.activities_status_lbl.pack(anchor="w", pady=(8, 0))

        # ==================================================================
        # 3b -- PLANNING (semester planner)
        # ==================================================================
        self.planning_page, planning_inner = page_inner("planning")
        planner_state = getattr(self, "_planner_state", None)
        if not isinstance(planner_state, dict):
            planner_state = planner.default_state()

        def plabel(parent, key, role="muted", size=9, bold=False, wrap=0):
            font_role = "display" if size >= 18 else "body"
            label = self._static(
                ctk.CTkLabel(
                    parent,
                    text="",
                    text_color=colors[role],
                    font=_font(font_role, size, "bold" if bold else "normal"),
                    anchor="w",
                    justify="left",
                    wraplength=wrap or 0,
                ),
                key,
            )
            if role in ("text", "muted", "accent", "warn", "danger", "sky"):
                self._appearance_labels.append((label, role))
            return label

        self.planner_setup_card = card_frame(
            planning_inner, width=design_b.SETTINGS_CARD_WIDTH
        )
        self.planner_setup_card.pack(anchor="w", pady=(0, 14))
        planner_body = ctk.CTkFrame(self.planner_setup_card, fg_color="transparent")
        planner_body.pack(fill="both", expand=True, padx=18, pady=18)
        kicker(planner_body, "planner.kicker").pack(anchor="w")
        plabel(planner_body, "planner.heading", "text", 21, True).pack(
            anchor="w", pady=(4, 2)
        )
        plabel(planner_body, "planner.subtitle", "muted", 9, wrap=580).pack(
            anchor="w", pady=(0, 12)
        )

        planner_deadline_row = ctk.CTkFrame(planner_body, fg_color="transparent")
        planner_deadline_row.pack(fill="x", pady=(0, 8))
        plabel(planner_deadline_row, "planner.deadline.label", "text", 9, True).pack(
            side="left", padx=(0, 8)
        )
        self.planner_deadline_entry = ctk.CTkEntry(
            planner_deadline_row,
            width=130,
            height=34,
            corner_radius=10,
            border_width=0,
            fg_color=colors["soft"],
            text_color=colors["text"],
            font=_font("mono", 10),
            placeholder_text=self._tr("planner.deadline.hint"),
        )
        self.planner_deadline_entry.pack(side="left")
        if planner_state.get("deadline"):
            self.planner_deadline_entry.insert(0, planner_state["deadline"])
        plabel(planner_deadline_row, "planner.deadline.hint", "muted", 8).pack(
            side="left", padx=(8, 0)
        )

        planner_needed_row = ctk.CTkFrame(planner_body, fg_color="transparent")
        planner_needed_row.pack(fill="x", pady=(0, 12))
        plabel(planner_needed_row, "planner.needed.label", "text", 9, True).pack(
            side="left", padx=(0, 8)
        )
        self.planner_needed_entry = ctk.CTkEntry(
            planner_needed_row,
            width=100,
            height=34,
            corner_radius=10,
            border_width=0,
            fg_color=colors["soft"],
            text_color=colors["text"],
            font=_font("mono", 10),
        )
        self.planner_needed_entry.pack(side="left")
        if planner_state.get("needed_minutes"):
            hours_value = "%g" % (float(planner_state["needed_minutes"]) / 60.0)
            self.planner_needed_entry.insert(0, hours_value)
        plabel(planner_needed_row, "planner.needed.hint", "muted", 8).pack(
            side="left", padx=(8, 0)
        )

        planner_goal_row = ctk.CTkFrame(planner_body, fg_color="transparent")
        planner_goal_row.pack(fill="x", pady=(0, 12))
        plabel(planner_goal_row, "planner.goal.activities.label", "text", 9, True).pack(
            side="left", padx=(0, 6)
        )
        self.planner_activities_entry = ctk.CTkEntry(
            planner_goal_row,
            width=72,
            height=34,
            corner_radius=10,
            border_width=0,
            fg_color=colors["soft"],
            text_color=colors["text"],
            font=_font("mono", 10),
            placeholder_text=self._tr("planner.goal.activities_hint"),
        )
        self.planner_activities_entry.pack(side="left")
        if planner_state.get("goal_activities"):
            self.planner_activities_entry.insert(
                0, str(planner_state["goal_activities"])
            )
        plabel(planner_goal_row, "planner.goal.score.label", "text", 9, True).pack(
            side="left", padx=(18, 6)
        )
        self.planner_score_entry = ctk.CTkEntry(
            planner_goal_row,
            width=72,
            height=34,
            corner_radius=10,
            border_width=0,
            fg_color=colors["soft"],
            text_color=colors["text"],
            font=_font("mono", 10),
            placeholder_text=self._tr("planner.goal.score_hint"),
        )
        self.planner_score_entry.pack(side="left")
        if planner_state.get("target_score_percent"):
            self.planner_score_entry.insert(
                0, "%g" % float(planner_state["target_score_percent"])
            )
        ctk.CTkLabel(
            planner_goal_row,
            text="%",
            text_color=colors["muted"],
            font=_font("body", 9),
        ).pack(side="left", padx=(4, 0))

        plabel(planner_body, "planner.free.heading", "text", 11, True).pack(
            anchor="w", pady=(2, 2)
        )
        plabel(planner_body, "planner.free.hint", "muted", 8, wrap=580).pack(
            anchor="w", pady=(0, 4)
        )
        plabel(planner_body, "planner.calendar.hint", "muted", 8, wrap=580).pack(
            anchor="w", pady=(0, 6)
        )
        self.planner_hour_buttons = {}
        self._planner_selected_hours = {}
        for index, weekday in enumerate(planner.WEEKDAYS):
            day_row = ctk.CTkFrame(planner_body, fg_color="transparent")
            day_row.pack(fill="x", pady=(0, 4))
            day_label = ctk.CTkLabel(
                day_row,
                text="",
                text_color=colors["text"],
                font=_font("body", 9, "bold"),
                width=38,
                anchor="w",
            )
            self._static(day_label, "planner.day." + weekday)
            day_label.pack(side="left")
            selected_hours = set()
            existing = (planner_state.get("slots") or {}).get(str(index)) or []
            for slot in existing:
                start_min = planner.parse_time(slot.get("start"))
                end_min = planner.parse_end_time(slot.get("end"))
                if start_min is None or end_min is None or end_min <= start_min:
                    continue
                first_hour = max(0, start_min // 60)
                last_hour = min(23, (end_min - 1) // 60)
                selected_hours.update(range(first_hour, last_hour + 1))
            self._planner_selected_hours[index] = selected_hours
            hour_buttons = {}
            for hour in range(24):
                active = hour in selected_hours
                button = ctk.CTkButton(
                    day_row,
                    text=f"{hour:02d}",
                    width=20,
                    height=24,
                    corner_radius=5,
                    border_width=0,
                    fg_color=colors["accent"] if active else colors["soft"],
                    hover_color=colors["accent_press"] if active else colors["line"],
                    text_color=colors["accent_text"] if active else colors["muted"],
                    font=_font("mono", 7, "bold" if active else "normal"),
                    command=lambda i=index, h=hour: getattr(
                        self, "toggle_planner_hour", lambda *_: None
                    )(i, h),
                )
                button.pack(side="left", padx=(0, 2))
                aria = (
                    f"{self._tr('planner.day.' + weekday)} "
                    f"{hour:02d}:00-{(hour + 1) % 24:02d}:00"
                )
                ui.describe_widget(button, aria, aria)
                hour_buttons[hour] = button
            self.planner_hour_buttons[index] = hour_buttons

        planner_switch_row = ctk.CTkFrame(planner_body, fg_color="transparent")
        planner_switch_row.pack(fill="x", pady=(10, 4))
        self.planner_enabled_switch = ctk.CTkSwitch(
            planner_switch_row,
            text="",
            width=280,
            height=28,
            corner_radius=10,
            fg_color=colors["track"],
            progress_color=colors["accent"],
            button_color=colors["surface"],
            button_hover_color=colors["surface"],
            text_color=colors["text"],
            font=_font("body", 9, "bold"),
            command=lambda: getattr(
                self, "on_planner_enabled_toggle", lambda: None
            )(),
        )
        self._static(self.planner_enabled_switch, "planner.enabled", "text")
        self.planner_enabled_switch.pack(anchor="w")
        self._appearance_switches.append(self.planner_enabled_switch)
        if planner_state.get("enabled"):
            self.planner_enabled_switch.select()
        else:
            self.planner_enabled_switch.deselect()
        self.planner_login_switch = ctk.CTkSwitch(
            planner_switch_row,
            text="",
            width=280,
            height=28,
            corner_radius=10,
            fg_color=colors["track"],
            progress_color=colors["accent"],
            button_color=colors["surface"],
            button_hover_color=colors["surface"],
            text_color=colors["muted"],
            font=_font("body", 9),
            command=lambda: getattr(self, "on_planner_login_toggle", lambda: None)(),
        )
        self._static(self.planner_login_switch, "planner.start_with_computer", "text")
        self.planner_login_switch.pack(anchor="w", pady=(4, 0))
        self._appearance_switches.append(self.planner_login_switch)
        if getattr(self, "settings", {}).get("auto_start"):
            self.planner_login_switch.select()
        else:
            self.planner_login_switch.deselect()

        planner_save_row = ctk.CTkFrame(planner_body, fg_color="transparent")
        planner_save_row.pack(fill="x", pady=(10, 0))
        self.planner_save_btn = self._static(
            self._button(
                planner_save_row,
                role="primary",
                text="",
                width=200,
                height=40,
                corner_radius=design_b.BUTTON_RADIUS,
                font=_font("body", 10, "bold"),
                command=lambda: getattr(self, "save_planner", lambda: None)(),
            ),
            "planner.save",
        )
        self.planner_save_btn.pack(side="left")
        self.planner_form_status_lbl = ctk.CTkLabel(
            planner_save_row,
            text="",
            text_color=colors["muted"],
            font=_font("body", 9),
            anchor="w",
            justify="left",
            wraplength=330,
        )
        self.planner_form_status_lbl.pack(side="left", padx=(12, 0))
        self._appearance_labels.append((self.planner_form_status_lbl, "muted"))

        self.planner_progress_card = card_frame(
            planning_inner, width=design_b.SETTINGS_CARD_WIDTH
        )
        self.planner_progress_card.pack(anchor="w", pady=(0, 14))
        progress_body = ctk.CTkFrame(self.planner_progress_card, fg_color="transparent")
        progress_body.pack(fill="both", expand=True, padx=18, pady=18)
        kicker(progress_body, "planner.progress.kicker").pack(anchor="w")
        plabel(progress_body, "planner.progress.title", "text", 21, True).pack(
            anchor="w", pady=(4, 8)
        )
        self.planner_progress_lbl = ctk.CTkLabel(
            progress_body,
            text="",
            text_color=colors["text"],
            font=_font("mono", 10, "bold"),
            anchor="w",
        )
        self.planner_progress_lbl.pack(anchor="w")
        self._appearance_labels.append((self.planner_progress_lbl, "text"))
        self.planner_goals_lbl = ctk.CTkLabel(
            progress_body,
            text="",
            text_color=colors["text"],
            font=_font("body", 9),
            anchor="w",
            justify="left",
            wraplength=580,
        )
        self.planner_goals_lbl.pack(anchor="w", pady=(4, 0))
        self._appearance_labels.append((self.planner_goals_lbl, "text"))
        self.planner_progress_bar = SegmentBar(
            progress_body, height=10, appearance="light"
        )
        self.planner_progress_bar.set(0.0)
        self.planner_progress_bar.pack(fill="x", pady=(6, 10))
        self._appearance_bars.append(self.planner_progress_bar)
        self.planner_summary_lbl = ctk.CTkLabel(
            progress_body,
            text="",
            text_color=colors["text"],
            font=_font("body", 9),
            anchor="w",
            justify="left",
            wraplength=580,
        )
        self.planner_summary_lbl.pack(anchor="w", pady=(0, 4))
        self._appearance_labels.append((self.planner_summary_lbl, "text"))
        self.planner_next_lbl = ctk.CTkLabel(
            progress_body,
            text="",
            text_color=colors["muted"],
            font=_font("body", 9),
            anchor="w",
            justify="left",
            wraplength=580,
        )
        self.planner_next_lbl.pack(anchor="w", pady=(0, 4))
        self._appearance_labels.append((self.planner_next_lbl, "muted"))
        self.planner_status_lbl = ctk.CTkLabel(
            progress_body,
            text="",
            text_color=colors["accent"],
            font=_font("body", 9, "bold"),
            anchor="w",
            justify="left",
            wraplength=580,
        )
        self.planner_status_lbl.pack(anchor="w", pady=(0, 4))
        self._appearance_labels.append((self.planner_status_lbl, "accent"))
        self.planner_warning_lbl = ctk.CTkLabel(
            progress_body,
            text="",
            text_color=colors["warn"],
            font=_font("body", 9, "bold"),
            anchor="w",
            justify="left",
            wraplength=580,
        )
        self.planner_warning_lbl.pack(anchor="w", pady=(0, 8))
        self._appearance_labels.append((self.planner_warning_lbl, "warn"))
        plabel(progress_body, "planner.plan.title", "text", 11, True).pack(
            anchor="w", pady=(2, 4)
        )
        self.planner_plan_rows = ctk.CTkFrame(progress_body, fg_color="transparent")
        self.planner_plan_rows.pack(fill="x")
        self.planner_last_lbl = ctk.CTkLabel(
            progress_body,
            text="",
            text_color=colors["muted"],
            font=_font("body", 8),
            anchor="w",
            justify="left",
            wraplength=580,
        )
        self.planner_last_lbl.pack(anchor="w", pady=(8, 0))
        self._appearance_labels.append((self.planner_last_lbl, "muted"))
        plabel(progress_body, "planner.note.behavior", "muted", 8, wrap=580).pack(
            anchor="w", pady=(10, 0)
        )

        # ==================================================================
        # 4 -- RÉGLAGES (640 px cards)
        # ==================================================================
        self.settings_page, settings_inner = page_inner("settings")

        def settings_card(key):
            card = card_frame(settings_inner, width=design_b.SETTINGS_CARD_WIDTH)
            card.pack(anchor="w", pady=(0, 14))
            body = ctk.CTkFrame(card, fg_color="transparent")
            body.pack(fill="both", expand=True, padx=18, pady=18)
            kicker(body, key).pack(anchor="w", pady=(0, 10))
            return body

        # Rhythm: three fixed 180 px buttons.
        rhythm_body = settings_card("settings.rhythm")
        rhythm_track = ctk.CTkFrame(rhythm_body, fg_color=colors["soft"], corner_radius=10)
        rhythm_track.pack(anchor="w")
        rhythm_row = ctk.CTkFrame(rhythm_track, fg_color="transparent")
        rhythm_row.pack(padx=4, pady=4)
        self.rhythm_buttons = {}
        for index, code in enumerate(pacing.RHYTHM_ORDER):
            button = self._button(
                rhythm_row,
                role="outline",
                text="",
                width=design_b.RHYTHM_BUTTON_WIDTH,
                height=38,
                corner_radius=8,
                font=_font("body", 9, "bold"),
                command=lambda value=code: self.set_rhythm(value),
            )
            self._static(button, "rhythm." + code)
            button.pack(side="left", padx=(0, 6 if index < len(pacing.RHYTHM_ORDER) - 1 else 0))
            self.rhythm_buttons[code] = button
        self._sync_rhythm_buttons()

        # 24/7.
        auto_body = settings_card("settings.auto_start")
        auto_row = ctk.CTkFrame(auto_body, fg_color="transparent")
        auto_row.pack(fill="x")
        self._stop_guard_switch = ctk.CTkSwitch(
            auto_body,
            text=self._tr("prefs.stop_guard"),
            font=_font("body", 9),
            text_color=colors["muted"],
            fg_color=colors["track"],
            progress_color=colors["accent"],
            button_color=colors["text"],
            button_hover_color=colors["text"],
            corner_radius=9,
            border_width=0,
            command=lambda: self.on_preferences_toggle(),
        )
        if self.settings.get("stop_on_missing_answer", True):
            self._stop_guard_switch.select()
        else:
            self._stop_guard_switch.deselect()
        self._stop_guard_switch.pack(anchor="w", pady=(12, 0))
        self._appearance_switches.append(self._stop_guard_switch)
        ui.describe_widget(
            self._stop_guard_switch,
            self._tr("prefs.stop_guard"),
            self._tr("prefs.stop_guard"),
        )
        self.auto_start_status_lbl = ctk.CTkLabel(
            auto_row,
            text="",
            text_color=colors["text"],
            font=_font("body", 11),
            anchor="w",
            justify="left",
            wraplength=450,
        )
        self.auto_start_status_lbl.pack(side="left", fill="x", expand=True)
        self._auto_start_switch = ctk.CTkSwitch(
            auto_row,
            text=self._tr("prefs.auto_start"),
            font=_font("body", 9),
            text_color=colors["muted"],
            fg_color=colors["track"],
            progress_color=colors["accent"],
            button_color=colors["text"],
            button_hover_color=colors["text"],
            corner_radius=9,
            border_width=0,
            width=200,
            command=lambda: self.on_preferences_toggle(),
        )
        if self.settings["auto_start"]:
            self._auto_start_switch.select()
        else:
            self._auto_start_switch.deselect()
        self._auto_start_switch.pack(side="right")
        self.auto_start_switch = self._auto_start_switch
        ui.describe_widget(
            self._auto_start_switch,
            self._tr("prefs.auto_start"),
            self._tr("prefs.auto_start"),
        )
        self._appearance_switches.append(self._auto_start_switch)

        # GlobalExam account: used by the hidden automatic sign-in.
        globalexam_body = settings_card("globalexam.section")
        globalexam_hint = self._static(
            ctk.CTkLabel(
                globalexam_body,
                text="",
                text_color=colors["muted"],
                font=_font("body", 9),
                anchor="w",
                justify="left",
                wraplength=560,
            ),
            "globalexam.hint",
        )
        globalexam_hint.pack(anchor="w", pady=(0, 8))
        globalexam_row = ctk.CTkFrame(globalexam_body, fg_color="transparent")
        globalexam_row.pack(fill="x")
        self._static(
            ctk.CTkLabel(
                globalexam_row,
                text="",
                text_color=colors["muted"],
                font=_font("body", 9),
                anchor="w",
                width=72,
            ),
            "globalexam.email",
        ).pack(side="left")
        self.globalexam_email_entry = ctk.CTkEntry(
            globalexam_row,
            width=320,
            height=34,
            corner_radius=10,
            border_width=0,
            fg_color=design_b.FIELD,
            text_color=colors["text"],
            font=_font("body", 10),
        )
        self.globalexam_email_entry.pack(side="left", fill="x", expand=True)
        if getattr(self, "_globalexam_email", ""):
            try:
                self.globalexam_email_entry.insert(0, self._globalexam_email)
            except Exception:
                pass
        globalexam_password_row = ctk.CTkFrame(globalexam_body, fg_color="transparent")
        globalexam_password_row.pack(fill="x", pady=(8, 0))
        self._static(
            ctk.CTkLabel(
                globalexam_password_row,
                text="",
                text_color=colors["muted"],
                font=_font("body", 9),
                anchor="w",
                width=72,
            ),
            "globalexam.password",
        ).pack(side="left")
        self.globalexam_password_entry = ctk.CTkEntry(
            globalexam_password_row,
            width=320,
            height=34,
            corner_radius=10,
            border_width=0,
            fg_color=design_b.FIELD,
            text_color=colors["text"],
            font=_font("body", 10),
            show="*",
        )
        self.globalexam_eye_btn = ctk.CTkButton(
            globalexam_password_row,
            text=self._tr("login.show_short"),
            width=56,
            height=34,
            corner_radius=10,
            font=_font("body", 8, "bold"),
            command=lambda: getattr(
                self, "toggle_globalexam_password_visibility", lambda: None
            )(),
            **ui.button_style("secondary", "light"),
        )
        self.globalexam_eye_btn.pack(side="right", padx=(6, 0))
        ui.describe_widget(
            self.globalexam_eye_btn,
            self._tr("login.show_password"),
            self._tr("login.a11y_password"),
        )
        if getattr(self, "_globalexam_password", ""):
            try:
                self.globalexam_password_entry.insert(0, self._globalexam_password)
            except Exception:
                pass
        self.globalexam_password_entry.pack(side="left", fill="x", expand=True)
        self.globalexam_password_saved_lbl = ctk.CTkLabel(
            globalexam_body,
            text=(
                self._tr("globalexam.password_saved")
                if getattr(self, "_globalexam_password_saved", False)
                else ""
            ),
            text_color=colors["ok"],
            font=_font("body", 9, "bold"),
            anchor="w",
            justify="left",
        )
        self.globalexam_password_saved_lbl.pack(anchor="w", pady=(4, 0))
        globalexam_actions = ctk.CTkFrame(globalexam_body, fg_color="transparent")
        globalexam_actions.pack(fill="x", pady=(10, 0))
        self.globalexam_save_btn = self._static(
            self._button(
                globalexam_actions,
                role="primary",
                text="",
                width=170,
                height=34,
                corner_radius=10,
                font=_font("body", 9, "bold"),
                command=lambda: getattr(self, "save_globalexam_account", lambda: None)(),
            ),
            "globalexam.save",
        )
        self.globalexam_save_btn.pack(side="left")
        self.globalexam_status_lbl = ctk.CTkLabel(
            globalexam_actions,
            text="",
            text_color=colors["muted"],
            font=_font("body", 9),
            anchor="w",
            justify="left",
            wraplength=360,
        )
        self.globalexam_status_lbl.pack(side="left", padx=(10, 0), fill="x", expand=True)

        # Language.
        language_body = settings_card("settings.language")
        language_row = ctk.CTkFrame(language_body, fg_color="transparent")
        language_row.pack(fill="x")
        self.language_value_lbl = ctk.CTkLabel(
            language_row,
            text="Français" if i18n.get_language() == "fr" else "English",
            text_color=colors["text"],
            font=_font("body", 11),
            anchor="w",
        )
        self.language_value_lbl.pack(side="left")
        self.settings_language_switch = LanguageSwitch(
            language_row, command=self.on_language_toggle, appearance="light"
        )
        self.settings_language_switch.pack(side="right")
        self.settings_language_switch.set("FR" if i18n.get_language() == "fr" else "EN")

        # Actions moved from the old left column.
        actions_body = settings_card("settings.actions")
        actions_grid = ctk.CTkFrame(actions_body, fg_color="transparent")
        actions_grid.pack(fill="x", expand=True)
        self.settings_action_buttons = {}
        support_command = (
            getattr(self, "create_support_report", None)
            or getattr(self, "export_support_bundle", None)
            or (lambda: None)
        )
        action_rows = (
            ("prefs.history", lambda: getattr(self, "open_history")()),
            ("prefs.setup", lambda: getattr(self, "open_setup_check")()),
            ("prefs.devices", lambda: getattr(self, "open_devices")()),
            ("prefs.restart", lambda: getattr(self, "restart_engine")()),
            ("prefs.click_test", lambda: getattr(self, "test_validation_click")()),
            ("prefs.analyze_page", lambda: getattr(self, "analyze_current_page")()),
            ("prefs.rollback", lambda: getattr(self, "rollback_app")()),
            ("prefs.about", lambda: getattr(self, "show_about")()),
            ("prefs.support_report", lambda: support_command()),
            ("prefs.open_data", lambda: getattr(self, "_open_data_folder")()),
            ("history.export", lambda: getattr(self, "export_history")()),
            ("history.clear", lambda: getattr(self, "clear_history")()),
        )
        for index, (key, command) in enumerate(action_rows):
            width = max(270, self._stable_button_width(key, minimum=270, padding=24))
            button = self._static(
                self._button(
                    actions_grid,
                    role="outline",
                    text="",
                    width=width,
                    height=38,
                    corner_radius=10,
                    font=_font("body", 9, "bold"),
                    command=lambda handler=command: handler(),
                ),
                key,
            )
            row, column = divmod(index, 2)
            button.grid(row=row, column=column, padx=(0, 10) if column == 0 else 0, pady=(0, 8), sticky="w")
            self.settings_action_buttons[key] = button

        # Plan controls: sliders, preset and auto-chain (same 640 px width).
        self.plan_frame = card_frame(settings_inner, width=design_b.SETTINGS_CARD_WIDTH)
        self.plan_frame.pack(anchor="w", pady=(0, 14))
        plan_inner = ctk.CTkFrame(self.plan_frame, fg_color="transparent")
        plan_inner.pack(fill="both", expand=True, padx=18, pady=18)
        plan_head = ctk.CTkFrame(plan_inner, fg_color="transparent")
        plan_head.pack(fill="x")
        kicker(plan_head, "plan.kicker").pack(side="left")
        self.preset_menu = ctk.CTkOptionMenu(
            plan_head,
            values=self._preset_menu_values(),
            width=140,
            height=28,
            corner_radius=8,
            font=_font("body", 9),
            dropdown_font=_font("body", 10),
            fg_color=colors["soft"],
            button_color=colors["soft"],
            button_hover_color=colors["line"],
            text_color=colors["text"],
            dropdown_fg_color=colors["surface"],
            dropdown_hover_color=colors["soft"],
            dropdown_text_color=colors["text"],
            command=self.on_preset_change,
        )
        self.preset_menu.pack(side="right")
        self.preset_menu.set(self._preset_display(orbit_state.match_preset(self.settings)))
        self._appearance_menus.append(self.preset_menu)
        ui.describe_widget(self.preset_menu, self._tr("a11y.preset"), self._tr("a11y.preset"))

        controls = ctk.CTkFrame(plan_inner, fg_color="transparent")
        controls.pack(fill="x", pady=(12, 0))
        slider_grid = ctk.CTkFrame(controls, fg_color="transparent")
        slider_grid.pack(fill="x")
        for column in range(3):
            slider_grid.grid_columnconfigure(column, weight=1, uniform="controls")

        def slider_cell(column, label_key):
            box = ctk.CTkFrame(slider_grid, fg_color="transparent")
            box.grid(row=0, column=column, sticky="ew", padx=(0, 14) if column < 2 else 0)
            label = self._static(
                ctk.CTkLabel(
                    box,
                    text="",
                    text_color=colors["muted"],
                    font=_font("body", 9),
                    anchor="w",
                    height=14,
                ),
                label_key,
            )
            label.pack(anchor="w", pady=(0, 2))
            top = ctk.CTkFrame(box, fg_color="transparent")
            top.pack(fill="x")
            value = ctk.CTkLabel(
                top,
                text="",
                text_color=colors["text"],
                font=_font("display", 16, "bold"),
                anchor="w",
                height=22,
            )
            value.pack(side="left")
            return box, value

        def make_slider(parent, low, high, steps, value, a11y_key):
            slider = ctk.CTkSlider(
                parent,
                from_=low,
                to=high,
                number_of_steps=steps,
                width=80,
                height=14,
                fg_color=colors["track"],
                progress_color=colors["accent"],
                button_color=colors["accent"],
                button_hover_color=colors["accent_press"],
                command=lambda *args: self.on_settings_change(*args)
            )
            slider.set(value)
            slider.pack(fill="x", pady=(4, 0))
            self._appearance_sliders.append(slider)
            ui.describe_widget(slider, self._tr(a11y_key), self._tr(a11y_key))
            return slider

        act_cell, self.act_val_lbl = slider_cell(0, "activities.label")
        self.act_slider = make_slider(
            act_cell, 1, 25, 24, self.settings["activities"], "a11y.activities"
        )
        time_cell, self.time_val_lbl = slider_cell(1, "minutes.label")
        self.time_slider = make_slider(
            time_cell, 5, 60, 55, self.settings["minutes"], "a11y.minutes"
        )
        acc_cell, self.acc_val_lbl = slider_cell(2, "accuracy.label")
        self.acc_slider = make_slider(
            acc_cell, 75, 95, 20, self.settings["accuracy"], "a11y.accuracy"
        )
        auto_row2 = ctk.CTkFrame(plan_inner, fg_color="transparent")
        auto_row2.pack(fill="x", pady=(10, 0))
        auto_label = self._static(
            ctk.CTkLabel(
                auto_row2,
                text="",
                text_color=colors["muted"],
                font=_font("body", 9),
                anchor="w",
                height=16,
            ),
            "auto_chain",
        )
        auto_label.pack(side="left", padx=(0, 8))
        self.auto_chain_switch = ctk.CTkSwitch(
            auto_row2,
            text="",
            width=40,
            switch_width=34,
            switch_height=18,
            corner_radius=9,
            border_width=0,
            fg_color=colors["track"],
            progress_color=colors["accent"],
            button_color=colors["text"],
            button_hover_color=colors["text"],
            command=lambda *args: self.on_settings_change(*args)
        )
        if self.settings["auto_chain"]:
            self.auto_chain_switch.select()
        else:
            self.auto_chain_switch.deselect()
        self.auto_chain_switch.pack(side="left")
        self._appearance_switches.append(self.auto_chain_switch)
        ui.describe_widget(
            self.auto_chain_switch, self._tr("a11y.auto_chain"), self._tr("a11y.auto_chain")
        )

        # Remaining preferences: notifications, motion, update source.
        extra_body = settings_card("prefs.title")
        self._notifications_switch = ctk.CTkSwitch(
            extra_body,
            text=self._tr("prefs.notifications"),
            font=_font("body", 10, "bold"),
            text_color=colors["text"],
            fg_color=colors["track"],
            progress_color=colors["accent"],
            button_color=colors["text"],
            button_hover_color=colors["text"],
            corner_radius=9,
            border_width=0,
            command=lambda: self.on_preferences_toggle(),
        )
        if self.settings["notifications"]:
            self._notifications_switch.select()
        self._notifications_switch.pack(anchor="w", pady=(0, 8))
        self._reduce_motion_switch = ctk.CTkSwitch(
            extra_body,
            text=self._tr("prefs.reduce_motion"),
            font=_font("body", 10, "bold"),
            text_color=colors["text"],
            fg_color=colors["track"],
            progress_color=colors["accent"],
            button_color=colors["text"],
            button_hover_color=colors["text"],
            corner_radius=9,
            border_width=0,
            command=lambda: self.on_preferences_toggle(),
        )
        if self.settings["reduce_motion"]:
            self._reduce_motion_switch.select()
        self._reduce_motion_switch.pack(anchor="w", pady=(0, 8))
        self._appearance_switches.extend([self._notifications_switch, self._reduce_motion_switch])
        ctk.CTkLabel(
            extra_body,
            text=self._tr("prefs.update_source"),
            text_color=colors["text"],
            font=_font("body", 10, "bold"),
            anchor="w",
        ).pack(anchor="w", pady=(8, 4))
        source_row = ctk.CTkFrame(extra_body, fg_color="transparent")
        source_row.pack(fill="x")
        self._update_source_entry = ctk.CTkEntry(
            source_row,
            placeholder_text="https://...",
            height=32,
            corner_radius=10,
            border_width=0,
            fg_color=design_b.FIELD,
            text_color=colors["text"],
            placeholder_text_color=colors["muted"],
            font=_font("mono", 9),
        )
        self._update_source_entry.pack(side="left", fill="x", expand=True, padx=(0, 6))
        if self.settings.get("update_url"):
            self._update_source_entry.insert(0, self.settings["update_url"])
        self._static(
            self._button(
                source_row,
                role="primary",
                text="",
                width=84,
                height=32,
                corner_radius=10,
                font=_font("body", 9, "bold"),
                command=lambda: self.on_update_source_change(),
            ),
            "prefs.update_source_apply",
        ).pack(side="right")
        self._prefs_source_lbl = ctk.CTkLabel(
            extra_body,
            text="",
            text_color=colors["accent"],
            font=_font("mono", 8),
            anchor="w",
        )
        self._prefs_source_lbl.pack(anchor="w", pady=(4, 0))
        self._prefs_source_lbl.configure(text_color=colors["ok"])

        # ==================================================================
        # 5 -- HISTORIQUE (200 px stat cards + 640 px chart card)
        # ==================================================================
        self.history_page, history_inner = page_inner("history")
        stats_row = ctk.CTkFrame(history_inner, fg_color="transparent")
        stats_row.pack(anchor="w")
        self._history_account_filter = "all"
        history_filter_row = ctk.CTkFrame(history_inner, fg_color="transparent")
        history_filter_row.pack(anchor="w", pady=(10, 0))
        self.history_filter_buttons = {}
        for filter_key in history.ACCOUNT_FILTERS:
            button = self._static(
                self._button(
                    history_filter_row,
                    role="outline",
                    text="",
                    width=120,
                    height=32,
                    corner_radius=10,
                    font=_font("body", 9, "bold"),
                    command=lambda value=filter_key: self._set_history_filter(value),
                ),
                "history.filter." + ("all" if filter_key == "all" else "account_" + filter_key),
            )
            button.pack(side="left", padx=(0, 8))
            self.history_filter_buttons[filter_key] = button
        self.history_account_totals_lbl = ctk.CTkLabel(
            history_inner,
            text="",
            text_color=colors["muted"],
            font=_font("body", 9),
            anchor="w",
            justify="left",
            wraplength=660,
        )
        self.history_account_totals_lbl.pack(anchor="w", pady=(8, 0))
        stat_specs = (
            ("history.today", "_history_today_value_lbl"),
            ("history.answers", "_history_answers_value_lbl"),
            ("history.time", "_history_time_value_lbl"),
        )
        self.history_stat_cards = []
        for index, (key, attribute) in enumerate(stat_specs):
            stat = card_frame(stats_row, width=design_b.HISTORY_STAT_WIDTH)
            stat.pack(side="left", padx=(0, 14 if index < 2 else 0))
            stat_inner = ctk.CTkFrame(stat, fg_color="transparent")
            stat_inner.pack(fill="both", expand=True, padx=18, pady=18)
            kicker(stat_inner, key).pack(anchor="w")
            value = ctk.CTkLabel(
                stat_inner,
                text="—",
                text_color=colors["text"],
                font=_font("display", 20, "bold"),
                anchor="w",
                justify="left",
            )
            value.pack(anchor="w", pady=(6, 0))
            setattr(self, attribute, value)
            self.history_stat_cards.append(stat)

        self.history_chart_card = card_frame(
            history_inner, width=design_b.HISTORY_CHART_WIDTH
        )
        self.history_chart_card.pack(anchor="w", pady=(14, 0))
        chart_body = ctk.CTkFrame(self.history_chart_card, fg_color="transparent")
        chart_body.pack(fill="both", expand=True, padx=18, pady=18)
        kicker(chart_body, "history.chart_title").pack(anchor="w")
        canvas_factory = getattr(self, "_history_canvas", None)
        self._history_chart_canvas = (
            canvas_factory(chart_body, colors, height=210)
            if callable(canvas_factory)
            else ctk.CTkFrame(chart_body, fg_color=colors["log_bg"], height=210)
        )
        self._history_chart_canvas.pack(fill="x", padx=2, pady=(10, 0))
        self.history_canvas = self._history_chart_canvas
        draw_chart = getattr(self, "_draw_history_chart", None)
        if callable(draw_chart):
            try:
                self._history_chart_canvas.bind(
                    "<Configure>", lambda event: draw_chart()
                )
            except (tk.TclError, AttributeError):
                pass

        # ==================================================================
        # 6 -- MODE MULTI (one 600 px card)
        # ==================================================================
        self.multi_page, multi_inner = page_inner("multi")
        self.multi_card = card_frame(multi_inner, width=design_b.MULTI_CARD_WIDTH)
        self.multi_card.pack(anchor="w")
        multi_body = ctk.CTkFrame(self.multi_card, fg_color="transparent")
        multi_body.pack(fill="both", expand=True, padx=18, pady=18)
        kicker(multi_body, "multi.kicker").pack(anchor="w", pady=(0, 10))
        self.multi_account_frames = {}
        self.multi_account_labels = {}
        for number in (1, 2):
            row_frame = ctk.CTkFrame(
                multi_body,
                fg_color=design_b.FIELD,
                corner_radius=10,
                width=design_b.MULTI_ROW_WIDTH,
            )
            row_frame.pack(anchor="w", pady=(0, 8))
            label = ctk.CTkLabel(
                row_frame,
                text="",
                text_color=colors["text"],
                font=_font("body", 10),
                anchor="w",
                justify="left",
                wraplength=520,
                padx=12,
                pady=12,
            )
            label.pack(fill="x")
            self.multi_account_frames[number] = row_frame
            self.multi_account_labels[number] = label
        self.multi_account_1_lbl = self.multi_account_labels[1]
        self.multi_account_2_lbl = self.multi_account_labels[2]
        self.multi_explain_lbl = self._static(
            ctk.CTkLabel(
                multi_body,
                text="",
                text_color=colors["muted"],
                font=_font("body", 9),
                anchor="w",
                justify="left",
                wraplength=550,
            ),
            "multi.explain",
        )
        self.multi_explain_lbl.pack(anchor="w", pady=(2, 10))
        self.multi_missing_lbl = ctk.CTkLabel(
            multi_body,
            text="",
            text_color=colors["danger"],
            font=_font("body", 10, "bold"),
            anchor="w",
            justify="left",
            wraplength=550,
        )
        self.multi_download_btn = self._button(
            multi_body,
            role="outline",
            text="",
            width=280,
            height=38,
            corner_radius=10,
            font=_font("body", 9, "bold"),
            command=lambda: getattr(self, "_multi_open_download")(),
        )
        self.multi_enable_btn = self._static(
            self._button(
                multi_body,
                role="primary",
                text="",
                width=design_b.MULTI_BUTTON_WIDTH,
                height=42,
                corner_radius=10,
                font=_font("body", 10, "bold"),
                command=lambda: getattr(self, "activate_multi_mode")(),
            ),
            "multi.enable",
        )
        self.multi_enable_btn.pack(anchor="w", pady=(2, 4))
        self.multi_action_row = ctk.CTkFrame(multi_body, fg_color="transparent")
        self.multi_open1_btn = self._static(
            self._button(
                self.multi_action_row,
                role="outline",
                text="",
                width=design_b.MULTI_ACTION_WIDTH,
                height=38,
                corner_radius=10,
                font=_font("body", 9, "bold"),
                command=lambda: getattr(self, "open_multi_account")(1),
            ),
            "multi.open_account_1",
        )
        self.multi_open2_btn = self._static(
            self._button(
                self.multi_action_row,
                role="outline",
                text="",
                width=design_b.MULTI_ACTION_WIDTH,
                height=38,
                corner_radius=10,
                font=_font("body", 9, "bold"),
                command=lambda: getattr(self, "open_multi_account")(2),
            ),
            "multi.open_account_2",
        )
        self.multi_disable_btn = self._static(
            self._button(
                self.multi_action_row,
                role="secondary",
                text="",
                width=design_b.MULTI_ACTION_WIDTH,
                height=38,
                corner_radius=10,
                font=_font("body", 9, "bold"),
                command=lambda: getattr(self, "disable_multi_mode")(),
            ),
            "multi.disable",
        )
        self.multi_confirm_btn = self._static(
            self._button(
                multi_body,
                role="ghost",
                text="",
                width=design_b.MULTI_ACTION_WIDTH,
                height=34,
                corner_radius=10,
                font=_font("body", 9, "bold"),
                command=lambda: getattr(self, "confirm_multi_login")(),
            ),
            "multi.confirm_login",
        )
        self.multi_check_row = ctk.CTkFrame(multi_body, fg_color="transparent")
        self.multi_check_row.pack(anchor="w", pady=(10, 4))
        self.multi_test_btn = self._static(
            self._button(
                self.multi_check_row,
                role="outline",
                text="",
                width=200,
                height=36,
                corner_radius=10,
                font=_font("body", 9, "bold"),
                command=lambda: getattr(self, "run_multi_self_test")(),
            ),
            "multi.check.button",
        )
        self.multi_test_btn.pack(side="left", padx=(0, 8))
        self.multi_copy_report_btn = self._static(
            self._button(
                self.multi_check_row,
                role="ghost",
                text="",
                width=170,
                height=36,
                corner_radius=10,
                font=_font("body", 9, "bold"),
                command=lambda: getattr(self, "copy_multi_report")(),
            ),
            "multi.check.copy",
        )
        self.multi_copy_report_btn.pack(side="left")
        self.multi_check_lbl = ctk.CTkLabel(
            multi_body,
            text="",
            text_color=colors["muted"],
            font=_font("mono", 8),
            anchor="w",
            justify="left",
            wraplength=550,
        )
        self.multi_check_lbl.pack(anchor="w", pady=(0, 8))

        # ==================================================================
        # 6b -- MISE À JOUR (600 px card + 340 px column)
        # ==================================================================
        self.update_page, self.update_inner = page_inner("update")
        update_row = ctk.CTkFrame(self.update_inner, fg_color="transparent")
        update_row.pack(anchor="w")
        update_row.grid_columnconfigure(0, minsize=design_b.UPDATE_LEFT_WIDTH)
        update_row.grid_columnconfigure(1, minsize=design_b.UPDATE_RIGHT_WIDTH)

        self.update_left_card = card_frame(
            update_row, width=design_b.UPDATE_LEFT_WIDTH
        )
        self.update_left_card.grid(row=0, column=0, sticky="nw")
        update_left_body = ctk.CTkFrame(
            self.update_left_card, fg_color="transparent"
        )
        update_left_body.pack(fill="both", expand=True, padx=20, pady=20)
        self.update_caption_lbl = ctk.CTkLabel(
            update_left_body,
            text="",
            text_color=colors["muted"],
            font=_font("mono", 8, "bold"),
            anchor="w",
            height=14,
        )
        self.update_caption_lbl.pack(anchor="w")
        self.update_version_lbl = ctk.CTkLabel(
            update_left_body,
            text="",
            text_color=colors["text"],
            font=_font("display", 21, "bold"),
            anchor="w",
            height=28,
        )
        self.update_version_lbl.pack(anchor="w", pady=(6, 0))
        self.update_line_lbl = ctk.CTkLabel(
            update_left_body,
            text="",
            text_color=colors["muted"],
            font=_font("body", 9),
            anchor="w",
            height=16,
        )
        self.update_line_lbl.pack(anchor="w", pady=(2, 0))
        self.update_bar = SegmentBar(
            update_left_body,
            segments=10,
            height=design_b.UPDATE_BAR_HEIGHT,
            appearance="light",
            gap=0,
        )
        self.update_bar.set(0.0)
        self.update_bar.pack(fill="x", pady=(14, 0))
        self._appearance_bars.append(self.update_bar)
        self.update_percent_lbl = ctk.CTkLabel(
            update_left_body,
            text="",
            text_color=colors["text"],
            font=_font("mono", 10, "bold"),
            anchor="e",
            height=16,
        )
        self.update_percent_lbl.pack(anchor="e", pady=(6, 10))
        self.update_step_keys = (
            "update.screen.step.verify",
            "update.screen.step.download",
            "update.screen.step.install",
            "update.screen.step.restart",
        )
        self.update_step_rows = []
        self.update_step_labels = []
        for key in self.update_step_keys:
            row = ctk.CTkFrame(
                update_left_body,
                fg_color=design_b.FIELD,
                corner_radius=10,
                width=design_b.UPDATE_STEP_ROW_WIDTH,
            )
            row.pack(anchor="w", fill="x", pady=(0, 8))
            label = ctk.CTkLabel(
                row,
                text="",
                text_color=colors["muted"],
                font=_font("body", 10),
                anchor="w",
                height=22,
                padx=12,
                pady=6,
            )
            label.pack(fill="x")
            self.update_step_rows.append(row)
            self.update_step_labels.append(label)
        self.update_now_btn = self._static(
            self._button(
                update_left_body,
                role="primary",
                text="",
                width=design_b.UPDATE_NOW_WIDTH,
                height=44,
                corner_radius=10,
                font=_font("body", 10, "bold"),
                command=lambda: getattr(self, "start_update_from_screen")(),
            ),
            "update.prompt.now",
        )

        update_right = ctk.CTkFrame(update_row, fg_color="transparent")
        update_right.grid(
            row=0,
            column=1,
            sticky="nw",
            padx=(design_b.UPDATE_ROW_GAP, 0),
        )
        self.update_state_card = card_frame(
            update_right, width=design_b.UPDATE_RIGHT_WIDTH
        )
        self.update_state_card.pack(fill="x")
        update_state_body = ctk.CTkFrame(
            self.update_state_card, fg_color="transparent"
        )
        update_state_body.pack(fill="both", expand=True, padx=18, pady=18)
        kicker(update_state_body, "update.screen.state_title").pack(anchor="w")
        self.update_state_lbl = ctk.CTkLabel(
            update_state_body,
            text="",
            text_color=colors["text"],
            font=_font("body", 11, "bold"),
            anchor="w",
            justify="left",
            wraplength=290,
        )
        self.update_state_lbl.pack(anchor="w", pady=(8, 0))
        self.update_error_lbl = ctk.CTkLabel(
            update_state_body,
            text="",
            text_color=colors["danger"],
            font=_font("body", 9),
            anchor="w",
            justify="left",
            wraplength=290,
        )
        self._static(
            ctk.CTkLabel(
                update_state_body,
                text="",
                text_color=colors["muted"],
                font=_font("body", 9),
                anchor="w",
                justify="left",
                wraplength=290,
            ),
            "update.screen.dont_close",
        ).pack(anchor="w", pady=(8, 0))

        self.update_failure_card = card_frame(
            update_right, width=design_b.UPDATE_RIGHT_WIDTH
        )
        self.update_failure_card.pack(fill="x", pady=(14, 0))
        update_failure_body = ctk.CTkFrame(
            self.update_failure_card, fg_color="transparent"
        )
        update_failure_body.pack(fill="both", expand=True, padx=18, pady=18)
        kicker(update_failure_body, "update.screen.failure_title").pack(anchor="w")
        self.update_failure_lbl = ctk.CTkLabel(
            update_failure_body,
            text="",
            text_color=colors["text"],
            font=_font("body", 10),
            anchor="w",
            justify="left",
            wraplength=290,
        )
        self.update_failure_lbl.pack(anchor="w", pady=(8, 12))
        self.update_screen_download_btn = self._button(
            update_failure_body,
            role="secondary",
            text="",
            width=_stable_width_for(
                ["update.download_release"], minimum=200, padding=28, version="0.0.0"
            ),
            height=38,
            corner_radius=10,
            font=_font("body", 9, "bold"),
            command=lambda: getattr(self, "open_update_release_page")(),
        )
        self.update_screen_download_btn.pack(anchor="w")

        # ==================================================================
        # 7 -- ESPACE PROPRIÉTAIRE (tabs + 600 px request row)
        # ==================================================================
        self.owner_page, owner_inner = page_inner("owner")
        self.owner_card = card_frame(owner_inner, width=design_b.OWNER_CARD_WIDTH)
        self.owner_card.pack(anchor="w")
        owner_body = ctk.CTkFrame(self.owner_card, fg_color="transparent")
        owner_body.pack(fill="both", expand=True, padx=18, pady=18)
        self._owner_status_lbl = ctk.CTkLabel(
            owner_body,
            text="",
            text_color=colors["muted"],
            font=_font("body", 9, "bold"),
            anchor="w",
            justify="left",
            wraplength=550,
        )
        self._owner_status_lbl.pack(fill="x", pady=(0, 8))
        tabs_row = ctk.CTkFrame(owner_body, fg_color="transparent")
        tabs_row.pack(fill="x", pady=(0, 10))
        self.owner_tab_buttons = {}
        self._owner_tab_widths = {"requests": 150, "licences": 200, "tickets": 110}
        for tab in ("requests", "licences", "tickets"):
            button = ctk.CTkButton(
                tabs_row,
                text="",
                width=self._owner_tab_widths[tab],
                height=36,
                corner_radius=10,
                border_width=0,
                fg_color="transparent",
                hover_color=colors["soft"],
                text_color=colors["muted"],
                font=_font("body", 9, "bold"),
                command=lambda value=tab: getattr(self, "_owner_select_tab", lambda *_: None)(value),
            )
            button.pack(side="left", padx=(0, 8))
            self.owner_tab_buttons[tab] = button
        self.owner_tab_content = ctk.CTkFrame(owner_body, fg_color="transparent")
        self.owner_tab_content.pack(fill="both", expand=True)
        self._owner_requests_box = ctk.CTkFrame(
            self.owner_tab_content, fg_color="transparent"
        )
        self._owner_licences_box = ctk.CTkFrame(
            self.owner_tab_content, fg_color="transparent"
        )
        self._owner_tickets_box = ctk.CTkFrame(
            self.owner_tab_content, fg_color="transparent"
        )
        self._owner_active_tab = "requests"
        owner_tabs_update = getattr(self, "_owner_update_tab_labels", None)
        if callable(owner_tabs_update):
            owner_tabs_update(0, 0)
        owner_tab_select = getattr(self, "_owner_select_tab", None)
        if callable(owner_tab_select):
            owner_tab_select("requests")

        # Finish the first paint.
        for helper_name in (
            "_multi_status",
            "_activity_question_count",
            "_sync_nav_icons",
            "_refresh_history_page",
            "_draw_history_chart",
            "_refresh_multi_state",
            "_refresh_activity_rows",
            "_owner_update_tab_labels",
            "_owner_refresh_tab_counts",
            "_is_owner_account",
        ):
            if not callable(getattr(self, helper_name, None)):
                setattr(
                    self,
                    helper_name,
                    types.MethodType(getattr(GlobalExamDashboard, helper_name), self),
                )
        for name, args in (
            ("_refresh_licence_plan", ()),
            ("_refresh_activity_rows", ()),
            ("_sync_question_buttons", ()),
            ("_refresh_update_view", ()),
            ("_reset_update_button", ()),
            ("on_settings_change", ()),
            ("_update_auto_start_label", ()),
            ("_sync_action_buttons", ()),
            ("_refresh_multi_state", ()),
            ("_refresh_history_window", ()),
        ):
            handler = getattr(self, name, None)
            if not callable(handler):
                handler = types.MethodType(getattr(GlobalExamDashboard, name), self)
                setattr(self, name, handler)
            handler(*args)
        page_handler = getattr(self, "show_page", None)
        if not callable(page_handler):
            page_handler = types.MethodType(GlobalExamDashboard.show_page, self)
            setattr(self, "show_page", page_handler)
        page_handler("console")
        ui.describe_widget(
            self.language_switch, self._tr("a11y.language"), self._tr("a11y.language")
        )
        ui.describe_widget(
            self.update_btn, self._tr("a11y.updates"), self._tr("a11y.updates")
        )
        if getattr(self, "support_btn", None) is not None:
            ui.describe_widget(
                self.support_btn, self._tr("support.button"), self._tr("support.button")
            )
        for code, button in self.question_buttons.items():
            ui.describe_widget(
                button, self._tr("questions." + code), self._tr("a11y.questions")
            )
        ui.describe_widget(
            self.question_custom_btn,
            self._tr("questions.other"),
            self._tr("a11y.questions_other"),
        )
        ui.describe_widget(
            self.question_custom_entry,
            self._tr("questions.custom_label"),
            self._tr("questions.custom_label"),
        )
        ui.describe_widget(
            self.question_custom_ok,
            self._tr("questions.custom_ok"),
            self._tr("questions.custom_ok"),
        )
    # -- design B screens, activity selection, chart, multi mode ---------
    def show_page(self, name):
        """Show one screen inside the shared scrolled content area."""
        pages = getattr(self, "pages", None) or {}
        if name not in pages:
            return
        if name == "owner" and not self._is_owner_account():
            return
        for page_name, page in pages.items():
            try:
                if page_name == name:
                    page.pack(fill="x", anchor="nw")
                else:
                    page.pack_forget()
            except (tk.TclError, AttributeError):
                pass
        self.current_page = name
        key = design_b.RAIL_LABEL_KEYS.get(name, "nav.console")
        title = getattr(self, "page_title_lbl", None)
        if title is not None:
            try:
                title.configure(text=self._tr(key))
            except (tk.TclError, AttributeError):
                pass
        self._sync_nav_icons(name)
        if name == "history":
            self._refresh_history_page()
        elif name == "multi":
            self._refresh_multi_state()
        elif name == "activities":
            self._refresh_activity_rows()
        elif name == "planning":
            refresh = getattr(self, "_refresh_planner_ui", None)
            if callable(refresh):
                refresh()
        elif name == "owner":
            self._owner_refresh_tab_counts()
        elif name == "update":
            refresh = getattr(self, "_refresh_update_view", None)
            if callable(refresh):
                refresh()
        refresh_pill = getattr(self, "_refresh_update_pill", None)
        if callable(refresh_pill):
            refresh_pill()

    def _sync_nav_icons(self, active):
        for page_name, button in (getattr(self, "nav_buttons", None) or {}).items():
            try:
                button.configure(
                    text_color=(
                        design_b.ON_DARK
                        if page_name == active
                        else design_b.STRIP_MUTED
                    ),
                    fg_color="transparent",
                )
            except (tk.TclError, AttributeError):
                pass
        owner_btn = getattr(self, "owner_btn", None)
        if owner_btn is not None:
            try:
                owner_btn.configure(
                    text_color=(
                        design_b.ON_DARK
                        if active == "owner"
                        else design_b.STRIP_ORANGE
                    ),
                    fg_color="transparent",
                )
            except (tk.TclError, AttributeError):
                pass

    def open_console(self):
        self.show_page("console")

    def open_activities(self):
        self.show_page("activities")

    def open_multi_mode(self):
        self.show_page("multi")

    def _activity_question_count(self):
        try:
            return int(getattr(self, "question_count", 20) or 20)
        except (TypeError, ValueError):
            return 20

    def _refresh_activity_rows(self):
        """Paint the 640 px activity rows and their chosen/unchosen style."""
        buttons = getattr(self, "activity_buttons", None)
        if not buttons:
            return
        colors = getattr(self, "_design_colors", None) or ui.design_b_style()
        selected = getattr(self, "_selected_activities", list(buttons))
        try:
            count = int(getattr(self, "question_count", 20) or 20)
        except (TypeError, ValueError):
            count = 20
        for code, button in buttons.items():
            mark = "✓" if code in selected else "○"
            text = f"{mark}  {self._tr('activities.item.' + code, questions=count)}"
            try:
                button.configure(
                    text=text,
                    fg_color=colors["soft"] if code in selected else colors["surface"],
                    text_color=colors["text"],
                    border_width=1,
                    border_color=colors["accent"] if code in selected else colors["line"],
                )
            except (tk.TclError, AttributeError):
                pass

    def toggle_activity(self, code):
        selected = list(getattr(self, "_selected_activities", []))
        if code in selected:
            selected.remove(code)
        else:
            selected.append(code)
        order = getattr(self, "_activity_order", ("oral", "written", "grammar"))
        self._selected_activities = [item for item in order if item in selected]
        self._refresh_activity_rows()
        status = getattr(self, "activities_status_lbl", None)
        if status is not None:
            try:
                status.configure(text="")
            except (tk.TclError, AttributeError):
                pass

    def save_activities(self):
        order = getattr(self, "_activity_order", ("oral", "written", "grammar"))
        selected = [
            code
            for code in order
            if code in getattr(self, "_selected_activities", list(order))
        ] or list(order)
        self._selected_activities = selected
        try:
            directory = config.DATA_DIR
            os.makedirs(directory, mode=0o700, exist_ok=True)
            path = os.path.join(directory, "activities.json")
            with open(path, "w", encoding="utf-8") as handle:
                json.dump({"modes": selected}, handle, separators=(",", ":"))
        except (OSError, TypeError, ValueError):
            pass
        label = getattr(self, "activities_status_lbl", None)
        if label is not None:
            try:
                label.configure(text=self._tr("activities.saved"))
            except (tk.TclError, AttributeError):
                pass
        if callable(getattr(self, "append_log", None)):
            self.append_log(f"[ACTIVITIES] Saved: {', '.join(selected)}")
        self._refresh_activity_rows()

    # -- semester planner -------------------------------------------------
    def _planner_enabled(self):
        state = getattr(self, "_planner_state", None)
        return bool(isinstance(state, dict) and state.get("enabled"))

    def _planner_owned_active(self):
        state = getattr(self, "_planner_state", None)
        active = state.get("active_session") if isinstance(state, dict) else None
        return bool(isinstance(active, dict) and active.get("owned"))

    def _planner_event_text(self, event):
        kind = event.get("type")
        if kind == "slot_started":
            return self._tr(
                "planner.log.slot_started",
                minutes=planner.format_duration(event.get("planned_minutes", 0)),
                until=event.get("until", ""),
            )
        if kind == "already_running":
            return self._tr("planner.log.already_running")
        if kind == "batch_restarted":
            return self._tr("planner.log.batch_restarted")
        if kind == "slot_ended":
            actual = planner.format_duration(event.get("actual_minutes", 0))
            status = event.get("status")
            if status == "manual":
                return self._tr("planner.log.slot_ended_manual", actual=actual)
            if status == "incomplete":
                return self._tr("planner.log.slot_ended_incomplete", actual=actual)
            if status == "not_started":
                return self._tr("planner.log.slot_ended_not_started")
            return self._tr("planner.log.slot_ended", actual=actual)
        if kind == "session_paused":
            return self._tr("planner.log.session_paused")
        if kind == "session_cancelled":
            return self._tr("planner.log.session_cancelled")
        if kind == "slot_missed":
            return self._tr(
                "planner.log.slot_missed", count=int(event.get("count", 0))
            )
        if kind == "goal_reached":
            return self._tr(
                "planner.log.goal_reached",
                done=planner.format_duration(event.get("minutes_done", 0)),
                needed=planner.format_duration(event.get("needed_minutes", 0)),
            )
        return ""

    def _planner_launch_bot(self):
        if getattr(self, "_closed", False):
            return False
        if getattr(self.bot, "running", False):
            return False
        # A planner session runs until its planned time or the daily goal.
        # Always chain activities, even if an old settings file saved False.
        try:
            self.bot.auto_chain = True
        except Exception:
            pass
        setter = getattr(self.bot, "set_rhythm", None)
        if callable(setter):
            setter(getattr(self, "rhythm_name", pacing.DEFAULT_RHYTHM))
        if not getattr(self.bot, "browser_ready", False):
            self._planner_waiting_ready = True
            if not getattr(self.bot, "engine_alive", False):
                restarter = getattr(self, "restart_engine", None)
                if callable(restarter):
                    restarter()
            return False
        self._planner_waiting_ready = False
        starter = getattr(self, "_start_batch_now", None)
        if callable(starter):
            starter()
            return True
        return False

    def _planner_handle_actions(self, actions):
        for action in actions or []:
            if not isinstance(action, dict):
                continue
            if action.get("type") == "start_bot":
                self._planner_launch_bot()
            elif action.get("type") == "stop_bot":
                stopper = getattr(self, "stop_bot", None)
                if callable(stopper):
                    try:
                        stopper(reason="planner")
                    except TypeError:
                        stopper()

    def _planner_record_progress(self, payload, persist=True):
        """Add completed activities and answers from the engine to the goal."""
        state = getattr(self, "_planner_state", None)
        if not isinstance(state, dict):
            state = planner.default_state()
            self._planner_state = state
        try:
            new_state, changed = planner.record_progress(state, payload)
        except Exception:
            return state
        if not changed:
            return state
        self._planner_state = new_state
        if persist:
            planner.save_state(config.PLANNER_STATE_PATH, new_state)
        refresher = getattr(self, "_refresh_planner_ui", None)
        if callable(refresher):
            try:
                refresher(new_state)
            except Exception:
                pass
        return new_state

    def _planner_tick(self, reschedule=True):
        if reschedule:
            self._planner_tick_job = None
        if getattr(self, "_closed", False):
            return
        state = getattr(self, "_planner_state", None)
        if not isinstance(state, dict):
            state = planner.default_state()
            self._planner_state = state
        batch_completed = bool(getattr(self, "_planner_batch_completed", False))
        try:
            new_state, actions, events, changed = planner.tick(
                state,
                now=datetime.now(),
                bot_running=bool(getattr(self.bot, "running", False)),
                batch_completed=batch_completed,
            )
        except Exception as exc:
            config.emit(f"[PLANNER] tick error: {exc.__class__.__name__}: {exc}")
            new_state, actions, events, changed = state, [], [], False
        self._planner_state = new_state
        if batch_completed:
            self._planner_batch_completed = False
        if changed:
            planner.save_state(config.PLANNER_STATE_PATH, new_state)
        for event in events:
            text = self._planner_event_text(event)
            if text:
                emitter = getattr(self, "append_log", None)
                if callable(emitter):
                    emitter(text)
        self._planner_handle_actions(actions)
        self._refresh_planner_ui(new_state)
        cadran_refresh = getattr(self, "_cadran_refresh_planner", None)
        if callable(cadran_refresh):
            try:
                cadran_refresh(animate=False)
            except Exception:
                pass
        missed_event = next(
            (event for event in events if event.get("type") == "slot_missed"), None
        )
        if missed_event and getattr(self, "_cadran_tab", None) != "planner":
            toast = getattr(self, "_cadran_toast", None)
            if callable(toast):
                try:
                    toast(
                        self._tr(
                            "cadran.catchup.notice",
                            count=int(missed_event.get("count") or 1),
                        )
                    )
                except Exception:
                    pass
        if reschedule and not getattr(self, "_closed", False):
            try:
                self._planner_tick_job = self.after(10000, self._planner_tick)
            except tk.TclError:
                self._planner_tick_job = None

    def _planner_warning_text(self, plan):
        parts = []
        for warning in plan.get("warnings") or []:
            code = warning.get("code")
            if code == "too_little_time" and warning.get("deadline_passed"):
                continue
            if code == "deadline_missing":
                parts.append(self._tr("planner.warn.deadline_missing"))
            elif code == "needed_missing":
                parts.append(self._tr("planner.warn.needed_missing"))
            elif code == "deadline_passed":
                parts.append(self._tr("planner.warn.deadline_passed"))
            elif code == "too_little_time":
                if warning.get("no_free_time"):
                    parts.append(
                        self._tr(
                            "planner.warn.no_free_time",
                            remaining=planner.format_duration(
                                warning.get("remaining_minutes", 0)
                            ),
                        )
                    )
                else:
                    parts.append(
                        self._tr(
                            "planner.warn.too_little_time",
                            shortfall=planner.format_duration(
                                warning.get("shortfall_minutes", 0)
                            ),
                            available=planner.format_duration(
                                warning.get("available_minutes", 0)
                            ),
                            remaining=planner.format_duration(
                                warning.get("remaining_minutes", 0)
                            ),
                        )
                    )
            elif code == "score_below_target":
                parts.append(
                    self._tr(
                        "planner.warn.score_below_target",
                        current="%g" % float(warning.get("current_percent", 0.0)),
                        target="%g" % float(warning.get("target_percent", 0.0)),
                        gap="%g" % float(warning.get("gap_percent", 0.0)),
                    )
                )
        return " ".join(parts)

    def _refresh_planner_ui(self, state=None):
        if getattr(self, "planner_progress_lbl", None) is None:
            return
        colors = getattr(self, "_design_colors", None) or ui.design_b_style()
        if not isinstance(state, dict):
            state = getattr(self, "_planner_state", None)
        if not isinstance(state, dict):
            state = planner.default_state()
        plan = planner.calculate_plan(state)
        try:
            self.planner_progress_bar.set(plan["progress_ratio"])
            self.planner_progress_lbl.configure(
                text=self._tr(
                    "planner.progress.summary",
                    done=planner.format_duration(plan["done_minutes"]),
                    needed=planner.format_duration(plan["needed_minutes"]),
                    percent=int(round(plan["progress_ratio"] * 100)),
                )
            )
            goal_lines = []
            goal_activities = int(plan.get("goal_activities") or 0)
            if goal_activities > 0:
                goal_lines.append(
                    self._tr(
                        "planner.goal.activities_progress",
                        done=plan.get("activities_done", 0),
                        goal=goal_activities,
                        percent=int(
                            round(plan.get("activities_progress_ratio", 0.0) * 100)
                        ),
                    )
                )
            else:
                goal_lines.append(self._tr("planner.goal.activities_none"))
            target_score = float(plan.get("target_score_percent") or 0.0)
            score_total = int(plan.get("score_total") or 0)
            score_percent = plan.get("score_percent")
            if target_score > 0:
                if score_total > 0 and score_percent is not None:
                    goal_lines.append(
                        self._tr(
                            "planner.goal.score_progress_met"
                            if plan.get("score_target_met")
                            else "planner.goal.score_progress_pending",
                            percent="%g" % float(score_percent),
                            correct=plan.get("score_correct", 0),
                            total=score_total,
                            target="%g" % target_score,
                        )
                    )
                else:
                    goal_lines.append(
                        self._tr(
                            "planner.goal.score_progress_empty",
                            target="%g" % target_score,
                        )
                    )
            elif score_total > 0 and score_percent is not None:
                goal_lines.append(
                    self._tr(
                        "planner.goal.score_only",
                        percent="%g" % float(score_percent),
                        correct=plan.get("score_correct", 0),
                        total=score_total,
                    )
                )
            goals_label = getattr(self, "planner_goals_lbl", None)
            if goals_label is not None:
                goals_label.configure(text="\n".join(goal_lines))
            if plan["deadline"]:
                deadline_text = self._tr(
                    "planner.summary.deadline",
                    date=plan["deadline"],
                    days=plan["days_left"],
                )
            else:
                deadline_text = self._tr("planner.summary.no_deadline")
            free_text = self._tr(
                "planner.summary.free",
                available=planner.format_duration(plan["available_minutes"]),
                days=len(plan["per_day"]),
            )
            remaining_text = self._tr(
                "planner.summary.remaining",
                remaining=planner.format_duration(plan["remaining_minutes"]),
            )
            self.planner_summary_lbl.configure(
                text=f"{deadline_text}\n{free_text}\n{remaining_text}"
            )
            next_slot = plan.get("next_slot")
            if next_slot:
                if next_slot.get("is_current"):
                    next_text = self._tr(
                        "planner.next.now",
                        end=next_slot["end"],
                        planned=planner.format_duration(
                            next_slot["planned_minutes"]
                        ),
                    )
                else:
                    next_text = self._tr(
                        "planner.next.slot",
                        date=next_slot["date"],
                        start=next_slot["start"],
                        end=next_slot["end"],
                        planned=planner.format_duration(
                            next_slot["planned_minutes"]
                        ),
                    )
            else:
                next_text = self._tr("planner.next.none")
            self.planner_next_lbl.configure(text=next_text)

            active = state.get("active_session")
            if not state.get("enabled"):
                status_text = self._tr("planner.status.disabled")
            elif isinstance(active, dict):
                if active.get("owned"):
                    if active.get("started"):
                        try:
                            until = datetime.fromtimestamp(
                                float(
                                    active.get("stop_at_ts")
                                    or active.get("slot_end_ts")
                                    or 0
                                )
                            ).strftime("%H:%M")
                        except (TypeError, ValueError, OSError, OverflowError):
                            until = str(active.get("end") or "")
                        status_text = self._tr("planner.status.running", until=until)
                    else:
                        status_text = self._tr("planner.status.starting")
                else:
                    status_text = self._tr("planner.status.manual")
            elif plan["needed_minutes"] > 0 and plan["remaining_minutes"] <= 0:
                status_text = self._tr("planner.status.done")
            elif plan.get("next_slot") is not None:
                status_text = self._tr("planner.status.waiting")
            else:
                status_text = self._tr("planner.status.waiting_none")
            self.planner_status_lbl.configure(text=status_text)

            warnings = self._planner_warning_text(plan)
            self.planner_warning_lbl.configure(
                text=warnings,
                text_color=colors.get("warn") if warnings else colors.get("muted"),
            )

            rows = getattr(self, "planner_plan_rows", None)
            if rows is not None and hasattr(rows, "winfo_children"):
                for child in list(rows.winfo_children()):
                    child.destroy()
                per_day = plan.get("per_day") or []
                if not per_day:
                    ctk.CTkLabel(
                        rows,
                        text=self._tr("planner.plan.empty"),
                        text_color=colors["muted"],
                        font=_font("body", 9),
                        anchor="w",
                        justify="left",
                        wraplength=580,
                    ).pack(anchor="w")
                else:
                    for day in per_day[:8]:
                        weekday_key = planner.WEEKDAYS[
                            int(day.get("weekday") or 0) % 7
                        ]
                        date_label = (
                            f"{day.get('date', '')} "
                            f"{self._tr('planner.day.' + weekday_key)}"
                        )
                        slot_parts = [
                            self._tr(
                                "planner.plan.slot",
                                start=slot.get("start", ""),
                                end=slot.get("end", ""),
                                planned=planner.format_duration(
                                    slot.get("planned_minutes", 0)
                                ),
                            )
                            for slot in day.get("slots") or []
                        ]
                        ctk.CTkLabel(
                            rows,
                            text=self._tr(
                                "planner.plan.day",
                                date=date_label,
                                free=planner.format_duration(
                                    day.get("free_minutes", 0)
                                ),
                                planned=planner.format_duration(
                                    day.get("planned_minutes", 0)
                                ),
                                slots=", ".join(slot_parts),
                            ),
                            text_color=colors["text"],
                            font=_font("body", 9),
                            anchor="w",
                            justify="left",
                            wraplength=580,
                        ).pack(anchor="w", pady=(0, 2))
                    if len(per_day) > 8:
                        ctk.CTkLabel(
                            rows,
                            text=self._tr("planner.plan.more", count=len(per_day) - 8),
                            text_color=colors["muted"],
                            font=_font("body", 8),
                            anchor="w",
                        ).pack(anchor="w")

            sessions = state.get("sessions") or []
            if sessions:
                last = sessions[-1]
                status = self._tr(
                    "planner.history.status."
                    + str(last.get("status") or "completed")
                )
                self.planner_last_lbl.configure(
                    text=self._tr(
                        "planner.history.last",
                        status=status,
                        actual=planner.format_duration(last.get("actual_minutes", 0)),
                    )
                )
            else:
                self.planner_last_lbl.configure(text="")

            switch = getattr(self, "planner_enabled_switch", None)
            if switch is not None and bool(switch.get()) != bool(state.get("enabled")):
                if state.get("enabled"):
                    switch.select()
                else:
                    switch.deselect()
        except (tk.TclError, AttributeError, TypeError, ValueError):
            return

    def _planner_set_form_status(self, key="", tone="muted", **kwargs):
        label = getattr(self, "planner_form_status_lbl", None)
        if label is None:
            return
        colors = getattr(self, "_design_colors", None) or ui.design_b_style()
        try:
            label.configure(
                text=self._tr(key, **kwargs) if key else "",
                text_color=colors.get(tone, colors["muted"]),
            )
        except (tk.TclError, AttributeError):
            pass

    def toggle_planner_hour(self, day_index, hour):
        """Toggle one hour in the weekly auto-launch calendar."""
        selected = getattr(self, "_planner_selected_hours", {}).get(day_index)
        buttons = getattr(self, "planner_hour_buttons", {}).get(day_index) or {}
        button = buttons.get(hour)
        if selected is None or button is None:
            return
        if hour in selected:
            selected.discard(hour)
            active = False
        else:
            selected.add(hour)
            active = True
        colors = getattr(self, "_design_colors", None) or ui.design_b_style()
        try:
            button.configure(
                fg_color=colors["accent"] if active else colors["soft"],
                hover_color=colors["accent_press"] if active else colors["line"],
                text_color=colors["accent_text"] if active else colors["muted"],
                font=_font("mono", 7, "bold" if active else "normal"),
            )
        except (tk.TclError, AttributeError):
            pass

    def _read_planner_form(self):
        deadline_entry = getattr(self, "planner_deadline_entry", None)
        needed_entry = getattr(self, "planner_needed_entry", None)
        if deadline_entry is None or needed_entry is None:
            return None, ("planner.error.deadline", {})
        deadline_text = str(deadline_entry.get() or "").strip()
        if deadline_text and planner.parse_deadline(deadline_text) is None:
            return None, ("planner.error.deadline", {})
        needed_text = str(needed_entry.get() or "").strip().replace(",", ".")
        if needed_text:
            try:
                hours = float(needed_text)
            except (TypeError, ValueError, OverflowError):
                return None, ("planner.error.needed", {})
            if not math.isfinite(hours) or hours <= 0 or hours > 8760:
                return None, ("planner.error.needed", {})
            needed_minutes = int(round(hours * 60))
        else:
            needed_minutes = 0
        activities_entry = getattr(self, "planner_activities_entry", None)
        activities_text = (
            str(activities_entry.get() or "").strip()
            if activities_entry is not None
            else ""
        )
        if activities_text:
            try:
                activities_value = float(activities_text.replace(",", "."))
            except (TypeError, ValueError, OverflowError):
                return None, ("planner.error.activities", {})
            if (
                not math.isfinite(activities_value)
                or activities_value < 0
                or activities_value > 100000
                or abs(activities_value - round(activities_value)) > 1e-9
            ):
                return None, ("planner.error.activities", {})
            goal_activities = int(round(activities_value))
        else:
            goal_activities = 0
        score_entry = getattr(self, "planner_score_entry", None)
        score_text = (
            str(score_entry.get() or "").strip().replace(",", ".")
            if score_entry is not None
            else ""
        )
        if score_text:
            try:
                score_value = float(score_text)
            except (TypeError, ValueError, OverflowError):
                return None, ("planner.error.score", {})
            if not math.isfinite(score_value) or score_value < 0 or score_value > 100:
                return None, ("planner.error.score", {})
            target_score_percent = round(score_value, 1)
        else:
            target_score_percent = 0.0
        slots = {str(index): [] for index in range(7)}
        hour_buttons = getattr(self, "planner_hour_buttons", None)
        selected_hours = getattr(self, "_planner_selected_hours", None)
        if hour_buttons is not None and selected_hours is not None:
            for index in range(7):
                hours = sorted(
                    hour
                    for hour in (selected_hours.get(index) or set())
                    if 0 <= int(hour) <= 23
                )
                start_hour = None
                previous_hour = None
                for hour in hours:
                    if start_hour is None:
                        start_hour = hour
                    elif hour != previous_hour + 1:
                        slots[str(index)].append(
                            {
                                "start": planner.format_time(start_hour * 60),
                                "end": planner.format_end_time((previous_hour + 1) * 60),
                            }
                        )
                        start_hour = hour
                    previous_hour = hour
                if start_hour is not None:
                    slots[str(index)].append(
                        {
                            "start": planner.format_time(start_hour * 60),
                            "end": planner.format_end_time((previous_hour + 1) * 60),
                        }
                    )
        else:
            # Backwards-compatible path for callers that still provide the
            # 3.7.15 start/end entries (unit tests and saved schedulers).
            day_switches = getattr(self, "planner_day_switches", {}) or {}
            day_starts = getattr(self, "planner_day_starts", {}) or {}
            day_ends = getattr(self, "planner_day_ends", {}) or {}
            for index in range(7):
                switch = day_switches.get(index)
                if switch is None or not bool(switch.get()):
                    continue
                day_name = self._tr("planner.day." + planner.WEEKDAYS[index])
                start_entry = day_starts.get(index)
                end_entry = day_ends.get(index)
                start_text = str(
                    start_entry.get() if start_entry is not None else ""
                ).strip()
                end_text = str(
                    end_entry.get() if end_entry is not None else ""
                ).strip()
                start = planner.parse_time(start_text)
                end = planner.parse_end_time(end_text)
                if start is None or end is None:
                    return None, ("planner.error.time", {"day": day_name})
                if end <= start:
                    return None, (
                        "planner.error.end_after_start",
                        {"day": day_name},
                    )
                slots[str(index)] = [
                    {
                        "start": planner.format_time(start),
                        "end": planner.format_end_time(end),
                    }
                ]
        return {
            "deadline": deadline_text,
            "needed_minutes": needed_minutes,
            "goal_activities": goal_activities,
            "target_score_percent": target_score_percent,
            "slots": slots,
        }, None

    def save_planner(self, silent=False):
        payload, error = self._read_planner_form()
        if error is not None:
            key, kwargs = error
            self._planner_set_form_status(key, "danger", **kwargs)
            return False
        state = getattr(self, "_planner_state", None)
        if not isinstance(state, dict):
            state = planner.default_state()
        updated = dict(state)
        updated["deadline"] = payload["deadline"]
        updated["needed_minutes"] = payload["needed_minutes"]
        updated["goal_activities"] = int(payload.get("goal_activities") or 0)
        updated["target_score_percent"] = float(
            payload.get("target_score_percent") or 0.0
        )
        updated["slots"] = payload["slots"]
        goal_open = (
            float(payload["needed_minutes"])
            > float(state.get("minutes_done") or 0)
            or int(payload.get("goal_activities") or 0)
            > int(state.get("activities_done") or 0)
        )
        if goal_open and bool(state.get("goal_announced")):
            updated["goal_announced"] = False
        now_ts = time.time()
        if float(updated.get("tracking_since") or 0) <= 0:
            updated["tracking_since"] = now_ts
        updated["updated_at"] = now_ts
        normalized = planner.normalise_state(updated)
        self._planner_state = normalized
        if not planner.save_state(config.PLANNER_STATE_PATH, normalized):
            self._planner_set_form_status("planner.save_failed", "danger")
            return False
        self._planner_set_form_status("planner.saved", "accent")
        if not silent:
            emitter = getattr(self, "append_log", None)
            if callable(emitter):
                week_slots = sum(
                    len(items) for items in normalized["slots"].values()
                )
                emitter(
                    self._tr(
                        "planner.log.saved",
                        needed=planner.format_duration(normalized["needed_minutes"]),
                        date=normalized["deadline"] or "-",
                        slots=week_slots,
                    )
                )
        self._refresh_planner_ui(normalized)
        ticker = getattr(self, "_planner_tick", None)
        if callable(ticker):
            try:
                ticker(reschedule=False)
            except TypeError:
                ticker()
        return True

    def on_planner_enabled_toggle(self):
        switch = getattr(self, "planner_enabled_switch", None)
        if switch is None:
            return
        want = bool(switch.get())
        if want and not self.save_planner(silent=True):
            try:
                switch.deselect()
            except (tk.TclError, AttributeError):
                pass
            return
        state = getattr(self, "_planner_state", None)
        if not isinstance(state, dict):
            state = planner.default_state()
        updated = planner.set_enabled(state, want, now=datetime.now())
        self._planner_state = updated
        if not planner.save_state(config.PLANNER_STATE_PATH, updated):
            self._planner_set_form_status("planner.save_failed", "danger")
            try:
                if state.get("enabled"):
                    switch.select()
                else:
                    switch.deselect()
            except (tk.TclError, AttributeError):
                pass
            return
        try:
            if want:
                switch.select()
            else:
                switch.deselect()
        except (tk.TclError, AttributeError):
            pass
        emitter = getattr(self, "append_log", None)
        if callable(emitter):
            emitter(
                self._tr("planner.log.enabled" if want else "planner.log.disabled")
            )
        self._planner_set_form_status(
            "planner.enabled_on" if want else "planner.enabled_off", "accent"
        )
        self._refresh_planner_ui(updated)
        ticker = getattr(self, "_planner_tick", None)
        if callable(ticker):
            try:
                ticker(reschedule=False)
            except TypeError:
                ticker()

    def on_planner_login_toggle(self):
        switch = getattr(self, "planner_login_switch", None)
        if switch is None:
            return
        enabled = bool(switch.get())
        settings = getattr(self, "settings", None)
        if isinstance(settings, dict):
            settings["auto_start"] = enabled
        saver = getattr(self, "_save_settings_now", None)
        if callable(saver):
            saver()
        existing = getattr(self, "_auto_start_switch", None)
        if existing is not None:
            try:
                if enabled:
                    existing.select()
                else:
                    existing.deselect()
            except (tk.TclError, AttributeError):
                pass
        updater = getattr(self, "_update_auto_start_label", None)
        if callable(updater):
            updater()
        apply_auto = getattr(self, "_apply_auto_start", None)
        if callable(apply_auto):
            try:
                apply_auto(enabled)
            except Exception:
                pass

    # -- history page and real in-window chart --------------------------
    def _set_history_filter(self, account):
        """Filter the history page by account (all, account 1 or account 2)."""
        self._history_account_filter = str(account or "all")
        self._refresh_history_page()

    def _refresh_history_page(self):
        """Update the 200 px stat cards and the 14-day chart card."""
        if getattr(self, "history_page", None) is None:
            return
        loader = getattr(self, "_history_entries", None)
        all_entries = (
            loader()
            if callable(loader)
            else history.load_entries(config.HISTORY_PATH)
        )
        active = getattr(self, "_history_account_filter", "all")
        entries = history.filter_entries(all_entries, active)
        totals = history.totals(entries)
        series = history.daily_series(entries, design_b.HISTORY_CHART_DAYS)
        self._history_series = series
        account_totals = history.account_totals(all_entries)
        totals_label = getattr(self, "history_account_totals_lbl", None)
        if totals_label is not None:
            try:
                totals_label.configure(
                    text=self._tr(
                        "history.account_totals",
                        all_batches=account_totals["all"]["batches"],
                        all_answers=account_totals["all"]["answers"],
                        account1_batches=account_totals["1"]["batches"],
                        account1_answers=account_totals["1"]["answers"],
                        account2_batches=account_totals["2"]["batches"],
                        account2_answers=account_totals["2"]["answers"],
                    )
                )
            except (tk.TclError, AttributeError):
                pass
        for filter_key, button in (getattr(self, "history_filter_buttons", {}) or {}).items():
            try:
                button.configure(state="disabled" if filter_key == active else "normal")
            except (tk.TclError, AttributeError):
                pass
        today = totals["today"]
        for attribute, value in (
            ("_history_today_value_lbl", str(today["batches"])),
            ("_history_answers_value_lbl", str(today["answers"])),
            ("_history_time_value_lbl", ui.format_duration(today["seconds"])),
        ):
            label = getattr(self, attribute, None)
            if label is None:
                continue
            try:
                label.configure(text=value)
            except (tk.TclError, AttributeError):
                pass
        self._draw_history_chart()

    def _draw_history_chart(self):
        """Draw 14 real day bars and the score line inside the Tk canvas."""
        raw = list(getattr(self, "_history_series", None) or [])
        series = raw[-design_b.HISTORY_CHART_DAYS:]
        while len(series) < design_b.HISTORY_CHART_DAYS:
            series.insert(
                0, {"date": None, "seconds": 0, "batches": 0, "score": None}
            )
        minutes = [max(0, int(item.get("seconds") or 0)) / 60.0 for item in series]
        scores = [
            item.get("score") if isinstance(item.get("score"), (int, float)) else None
            for item in series
        ]
        colors = getattr(self, "_design_colors", None) or ui.design_b_style()
        plot_width = float(design_b.HISTORY_CHART_WIDTH - 40)
        plot_height = 165.0
        rects = history.bar_rects(minutes, plot_width, plot_height, gap=6)
        points = history.chart_points(scores, plot_width, plot_height, padding=8)
        self.history_chart_bars = list(rects)
        self.history_chart_score_points = list(points)
        self.history_chart_score_line = True
        self.history_bars = list(rects)
        self.history_score_line = True
        canvas = getattr(self, "_history_chart_canvas", None)
        if canvas is None or not hasattr(canvas, "create_rectangle"):
            return
        try:
            width_getter = getattr(canvas, "winfo_width", None)
            height_getter = getattr(canvas, "winfo_height", None)
            width = float(width_getter()) if callable(width_getter) else 0.0
            if width <= 1:
                width = float(design_b.HISTORY_CHART_WIDTH - 40)
            height = float(height_getter()) if callable(height_getter) else 0.0
            if height <= 1:
                height = 196.0
            canvas.delete("all")
            left = 4.0
            top = 8.0
            plot_w = max(80.0, width - 2 * left)
            plot_h = max(40.0, height - 30.0)
            rects = history.bar_rects(minutes, plot_w, plot_h, gap=6)
            points = history.chart_points(scores, plot_w, plot_h, padding=8)
            self.history_chart_bars = list(rects)
            self.history_chart_score_points = list(points)
            for fraction in (0.0, 0.5, 1.0):
                y = top + plot_h * fraction
                canvas.create_line(
                    left,
                    y,
                    left + plot_w,
                    y,
                    fill=colors["line"],
                    width=1,
                )
            bar_width = plot_w / design_b.HISTORY_CHART_DAYS
            for index, rect in enumerate(rects):
                if rect is None:
                    x0 = left + index * bar_width + 3
                    x1 = left + (index + 1) * bar_width - 3
                    y0 = top + plot_h
                    y1 = y0
                else:
                    x0, y0, x1, y1 = rect
                    x0 += left
                    x1 += left
                    y0 += top
                    y1 += top
                if y1 - y0 < 2:
                    y0 = y1 - 2
                canvas.create_rectangle(
                    x0,
                    y0,
                    x1,
                    y1,
                    fill=colors["accent"],
                    outline="",
                    tags=("history_bar",),
                )
            score_ids = []
            run = []
            for point in points + [None]:
                if point is not None:
                    run.append((left + point[0], top + point[1]))
                else:
                    if len(run) >= 2:
                        for first, second in zip(run, run[1:]):
                            score_ids.append(
                                canvas.create_line(
                                    first[0],
                                    first[1],
                                    second[0],
                                    second[1],
                                    fill=design_b.STRIP_ORANGE,
                                    width=2,
                                    tags=("history_score_line",),
                                )
                            )
                    run = []
            if not score_ids:
                score_ids.append(
                    canvas.create_line(
                        left,
                        top + plot_h - 1,
                        left + plot_w,
                        top + plot_h - 1,
                        fill=design_b.STRIP_ORANGE,
                        width=2,
                        tags=("history_score_line",),
                    )
                )
            self.history_chart_score_line = score_ids
            self.history_score_line = score_ids
            self.history_bars = list(rects)
            for index in range(0, design_b.HISTORY_CHART_DAYS, 2):
                day = series[index].get("date")
                label = day.strftime("%d/%m") if day is not None else ""
                if not label:
                    continue
                x = left + (index + 0.5) * bar_width
                canvas.create_text(
                    x,
                    height - 4,
                    text=label,
                    anchor="s",
                    fill=colors["muted"],
                    font=("TkDefaultFont", 7),
                )
        except (tk.TclError, AttributeError, TypeError, ValueError):
            pass

    # -- owner page tabs -------------------------------------------------
    def _owner_refresh_tab_counts(self):
        requests = owner.pending_requests(getattr(self, "_owner_request_rows", []))
        tickets = owner.newest_tickets(getattr(self, "_owner_ticket_rows", []))
        self._owner_update_tab_labels(len(requests), len(tickets))

    def _owner_update_tab_labels(self, requests_count=None, tickets_count=None):
        buttons = getattr(self, "owner_tab_buttons", None) or {}
        if not buttons:
            return
        if requests_count is None:
            requests_count = len(
                owner.pending_requests(getattr(self, "_owner_request_rows", []))
            )
        if tickets_count is None:
            tickets_count = len(
                owner.newest_tickets(getattr(self, "_owner_ticket_rows", []))
            )
        active = getattr(self, "_owner_active_tab", "requests")
        colors = getattr(self, "_design_colors", None) or ui.design_b_style()
        labels = {
            "requests": self._tr("owner.tabs.requests", count=requests_count),
            "licences": self._tr("owner.tabs.licences"),
            "tickets": self._tr("owner.tabs.tickets", count=tickets_count),
        }
        for tab, button in buttons.items():
            try:
                button.configure(
                    text=labels.get(tab, tab),
                    fg_color=colors["accent"] if tab == active else "transparent",
                    text_color="#ffffff" if tab == active else colors["muted"],
                )
            except (tk.TclError, AttributeError):
                pass

    def _owner_select_tab(self, tab):
        if tab not in ("requests", "licences", "tickets"):
            return
        self._owner_active_tab = tab
        boxes = {
            "requests": getattr(self, "_owner_requests_box", None),
            "licences": getattr(self, "_owner_licences_box", None),
            "tickets": getattr(self, "_owner_tickets_box", None),
        }
        for name, box in boxes.items():
            if box is None:
                continue
            try:
                if name == tab:
                    box.pack(fill="both", expand=True, anchor="nw")
                elif box.winfo_manager():
                    box.pack_forget()
            except (tk.TclError, AttributeError):
                pass
        self._owner_update_tab_labels()

    # -- multi mode ------------------------------------------------------
    def _multi_status(self):
        installed = detect_installed_browsers()
        return multi_mode.account_status(
            installed=installed,
            enabled=bool(getattr(self, "_multi_enabled", False)),
            connected={
                1: bool(getattr(self, "_multi_account1_connected", True)),
                2: bool(getattr(self, "_multi_account2_connected", False)),
            },
        )

    def _refresh_multi_state(self, status=None):
        status = status or self._multi_status()
        accounts = status.get("accounts") or {}
        colors = getattr(self, "_design_colors", None) or ui.design_b_style()
        labels = getattr(self, "multi_account_labels", {}) or {}
        missing = list(status.get("missing_browsers") or [])
        for number in (1, 2):
            account = accounts.get(number) or {}
            browser = account.get("browser") or ""
            if not browser and number == 2 and len(missing) == 1:
                browser = missing[0]
            if number == 1:
                connected = bool(browser) and bool(
                    getattr(self, "_multi_account1_connected", True)
                )
            else:
                connected = bool(browser) and bool(
                    getattr(self, "_multi_account2_connected", False)
                )
            text = multi_mode.status_text(number, browser, connected, self._tr)
            label = labels.get(number)
            if label is not None:
                try:
                    label.configure(
                        text=text,
                        text_color=colors["text"] if browser else colors["muted"],
                    )
                except (tk.TclError, AttributeError):
                    pass
        self._multi_missing_browser = status.get("missing_browser") or (
            missing[0] if missing else ""
        )
        missing_label = getattr(self, "multi_missing_lbl", None)
        if missing_label is not None:
            try:
                if len(missing) == 1:
                    missing_label.configure(
                        text=self._tr("multi.missing", browser=missing[0])
                    )
                    if not missing_label.winfo_manager():
                        missing_label.pack(anchor="w", pady=(0, 6))
                elif missing:
                    missing_label.configure(text=self._tr("multi.missing_none"))
                    if not missing_label.winfo_manager():
                        missing_label.pack(anchor="w", pady=(0, 6))
                else:
                    missing_label.configure(text="")
                    if missing_label.winfo_manager():
                        missing_label.pack_forget()
            except (tk.TclError, AttributeError):
                pass
        download = getattr(self, "multi_download_btn", None)
        url = status.get("download_url") or ""
        if download is not None:
            try:
                if missing and url:
                    download.configure(
                        text=self._tr(
                            "multi.download", browser=self._multi_missing_browser
                        ),
                        command=lambda: getattr(self, "_multi_open_download")(),
                    )
                    download.pack(anchor="w", pady=(0, 10))
                elif download.winfo_manager():
                    download.pack_forget()
            except (tk.TclError, AttributeError):
                pass
        enabled = bool(getattr(self, "_multi_enabled", False))
        enable = getattr(self, "multi_enable_btn", None)
        if enable is not None:
            try:
                if enabled:
                    enable.pack_forget()
                else:
                    enable.configure(state="disabled" if missing else "normal")
                    if not enable.winfo_manager():
                        enable.pack(anchor="w", pady=(2, 4))
            except (tk.TclError, AttributeError):
                pass
        action_row = getattr(self, "multi_action_row", None)
        if action_row is not None:
            try:
                if enabled:
                    action_row.pack(anchor="w", pady=(2, 4))
                    for key in (
                        "multi_open1_btn",
                        "multi_open2_btn",
                        "multi_disable_btn",
                    ):
                        button = getattr(self, key, None)
                        if button is not None and not button.winfo_manager():
                            button.pack(side="left", padx=(0, 8))
                elif action_row.winfo_manager():
                    action_row.pack_forget()
            except (tk.TclError, AttributeError):
                pass
        confirm = getattr(self, "multi_confirm_btn", None)
        if confirm is not None:
            try:
                if enabled and not getattr(self, "_multi_account2_connected", False):
                    confirm.configure(state="normal")
                    if not confirm.winfo_manager():
                        confirm.pack(anchor="w", pady=(6, 0))
                elif confirm.winfo_manager():
                    confirm.pack_forget()
            except (tk.TclError, AttributeError):
                pass

    def _launch_multi_browser(self, account, candidate, url=None):
        """Launch one account's browser on its own profile and port."""
        try:
            result = multi_mode.launch_login_browser(
                account, candidate, url=url or multi_mode.LOGIN_URL
            )
        except Exception as exc:
            message = self._tr("multi.missing_none")
            self.append_log(
                f"[MULTI] Could not open account {account} browser: {exc}"
            )
            self._multi_launch_error = str(exc)
            self._multi_missing_browser = message
            return None
        self._multi_launch_result = result
        results = getattr(self, "_multi_launch_results", None)
        if not isinstance(results, dict):
            results = {}
            self._multi_launch_results = results
        results[account] = result
        process = getattr(result, "process", None)
        if account == 2:
            bot = getattr(self, "_multi_bot", None)
            if bot is not None:
                bot.browser_process = process
        elif account == 1:
            bot = getattr(self, "bot", None)
            if bot is not None:
                bot.browser_process = process
        return result

    def _configure_multi_account_bot(self, bot, account, account_config):
        """Give one controller its browser, profile, port and batch file."""
        if bot is None:
            return bot
        bot.account_number = account
        bot.profile_dir = account_config["profile_dir"]
        bot.browser_name = account_config["browser"]
        bot.debug_port = account_config["debug_port"]
        bot.cdp_port = account_config["debug_port"]
        bot.device_slot = account_config.get("device_slot", account)
        bot.batch_state_path = account_config.get("batch_state_path") or os.path.join(
            config.DATA_DIR, f"batch-compte-{account}.json"
        )
        bot.start_url = account_config.get("login_url") or multi_mode.LOGIN_URL
        return bot

    def _configure_multi_batch(self, bot):
        """Copy the Console targets and rhythm to a second account."""
        if bot is None:
            return
        for attribute in (
            "target_activities",
            "target_accuracy",
            "time_per_activity_mins",
            "auto_chain",
        ):
            try:
                setattr(bot, attribute, getattr(self.bot, attribute))
            except (AttributeError, TypeError, ValueError):
                pass
        bot.question_count = int(getattr(self, "question_count", 20) or 20)
        setter = getattr(bot, "set_rhythm", None)
        if callable(setter):
            try:
                setter(getattr(self, "rhythm_name", pacing.DEFAULT_RHYTHM))
            except Exception:
                pass

    def _start_multi_account_two(self, account_config):
        """Create and start the account 2 engine in its own browser."""
        def log(message):
            try:
                self.append_log(f"[ACCOUNT 2] {message}")
            except Exception:
                pass

        def status(message):
            log(message)

        def progress(ratio, label):
            return None

        def telemetry(sensor, active):
            return None

        def event(name, payload):
            self._multi_engine_event(2, name, payload)

        bot = BotController(
            log_callback=log,
            status_callback=status,
            progress_callback=progress,
            telemetry_callback=telemetry,
            ready_callback=None,
            event_callback=event,
            account_number=2,
            profile_dir=account_config["profile_dir"],
            browser_name=account_config["browser"],
            debug_port=account_config["debug_port"],
            batch_state_path=account_config.get("batch_state_path")
            or os.path.join(config.DATA_DIR, "batch-compte-2.json"),
            start_url=multi_mode.LOGIN_URL,
            cdp_port=account_config["debug_port"],
        )
        self._multi_bot = bot
        results = getattr(self, "_multi_launch_results", None)
        launch = results.get(2) if isinstance(results, dict) else None
        process = getattr(launch, "process", None) if launch is not None else None
        if process is not None:
            bot.browser_process = process
        self._configure_multi_batch(bot)
        self._start_multi_engine(bot)
        return bot

    def _start_multi_engine(self, bot):
        def runner():
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            bot.loop = loop
            try:
                loop.run_until_complete(bot.main_loop())
            except Exception as exc:
                try:
                    self.append_log(f"[ACCOUNT 2 ENGINE ERROR] {exc}")
                except Exception:
                    pass
            finally:
                try:
                    loop.close()
                except Exception:
                    pass

        thread = threading.Thread(target=runner, daemon=True)
        self._multi_thread = thread
        thread.start()

    def activate_multi_mode(self):
        """Turn on two-account mode and open account 2's login page."""
        status = self._multi_status()
        if status.get("missing_browsers"):
            self._refresh_multi_state(status)
            self.append_log(
                "[MULTI] Missing browser: "
                + ", ".join(status.get("missing_browsers") or [])
            )
            return False
        installed = detect_installed_browsers()
        config1 = multi_mode.account_config(1, installed)
        config2 = multi_mode.account_config(2, installed)
        self._multi_config_1 = config1
        self._multi_config_2 = config2
        self._multi_enabled = True
        self._multi_account1_connected = True
        self._multi_account2_connected = False
        multi_mode.set_enabled(True)
        self._configure_multi_account_bot(self.bot, 1, config1)
        launch1 = self._launch_multi_browser(1, config1["browser_candidate"])
        thread = getattr(self, "_engine_thread", None)
        thread_alive = bool(thread is not None and thread.is_alive())
        request_restart = getattr(self.bot, "request_restart", None)
        if thread_alive:
            if getattr(self.bot, "engine_alive", False) and callable(request_restart):
                request_restart()
            else:
                # The old loop is still closing; let its own retry start cleanly.
                starter = getattr(self, "_start_background_thread", None)
                if callable(starter):
                    starter()
        else:
            reset = getattr(self.bot, "reset_for_restart", None)
            if callable(reset):
                reset()
            starter = getattr(self, "_start_background_thread", None)
            if callable(starter):
                starter()
        launch2 = self._launch_multi_browser(2, config2["browser_candidate"])
        self._start_multi_account_two(config2)
        self.append_log(
            self._tr(
                "multi.opened", number=2, browser=config2["browser"]
            )
        )
        self.append_log(self._tr("multi.enabled_log"))
        self._refresh_multi_state()
        return bool(launch1 is not None and launch2 is not None)

    def disable_multi_mode(self):
        """Turn off multi mode and return to the normal single session."""
        bot = getattr(self, "_multi_bot", None)
        if bot is not None:
            bot.running = False
            bot.shutdown_requested = True
        self._multi_bot = None
        self._multi_thread = None
        self._multi_enabled = False
        self._multi_account2_connected = False
        multi_mode.set_enabled(False)
        for attribute, value in (
            ("account_number", 1),
            ("profile_dir", None),
            ("browser_name", None),
            ("debug_port", None),
            ("cdp_port", None),
            ("batch_state_path", config.BATCH_STATE_PATH),
        ):
            try:
                setattr(self.bot, attribute, value)
            except Exception:
                pass
        self.append_log(self._tr("multi.disabled_log"))
        self._refresh_multi_state()
        try:
            if getattr(self.bot, "engine_alive", False) and callable(
                getattr(self.bot, "request_restart", None)
            ):
                self.bot.request_restart()
            elif callable(getattr(self, "restart_engine", None)) and not getattr(
                self, "_closed", True
            ):
                self.restart_engine()
        except Exception:
            pass
        return True

    def open_multi_account(self, number):
        """Open account 1 or 2 again in its own browser and profile."""
        try:
            number = int(number)
        except (TypeError, ValueError):
            return None
        status = self._multi_status()
        account = (status.get("accounts") or {}).get(number) or {}
        candidate = account.get("browser_candidate")
        if candidate is None:
            self._refresh_multi_state(status)
            return None
        result = self._launch_multi_browser(number, candidate)
        if result is not None:
            self.append_log(
                self._tr(
                    "multi.opened",
                    number=number,
                    browser=account.get("browser") or "",
                )
            )
        self._refresh_multi_state()
        return result

    def confirm_multi_login(self):
        """Mark the manual account 2 sign-in as done."""
        self._multi_account2_connected = True
        multi_mode.set_connected(2, True)
        self.append_log(self._tr("multi.connected_log"))
        self._refresh_multi_state()
        return True

    def _multi_open_download(self):
        """Open the free download page for the missing browser."""
        browser = getattr(self, "_multi_missing_browser", "") or (
            multi_mode.missing_browser(detect_installed_browsers())
        )
        url = multi_mode.download_url(browser)
        if not url:
            return None
        try:
            webbrowser.open(url)
        except Exception as exc:
            self.append_log(f"[MULTI] Could not open download page: {exc}")
            return None
        self.append_log(f"[MULTI] Download page: {url}")
        return url

    def _multi_engine_event(self, number, name, payload):
        schedule_ui(self, self._multi_handle_event, number, name, payload or {})

    def _record_multi_history(self, number, status, payload=None):
        payload = payload or {}
        bot = getattr(self, "_multi_bot", None) or self.bot
        duration = payload.get("duration")
        if duration is None:
            started = getattr(bot, "_progress_started_at", None)
            duration = max(0, int(time.monotonic() - started)) if started else 0
        score = payload.get("score")
        if score is None:
            score = progress.score_percentage(
                getattr(bot, "score_correct", 0),
                getattr(bot, "score_total", 0),
                getattr(bot, "score_available", False),
            )
        activity = payload.get("activity")
        if not activity:
            try:
                activity = bot._activity_name()
            except Exception:
                activity = ""
        history.record_batch(
            config.HISTORY_PATH,
            target=payload.get("target", getattr(bot, "target_activities", 0)),
            completed=payload.get(
                "completed", getattr(bot, "completed_activities", 0)
            ),
            minutes=payload.get(
                "minutes", getattr(bot, "time_per_activity_mins", 15)
            ),
            accuracy=payload.get("accuracy", getattr(bot, "target_accuracy", 85)),
            status=status,
            answers=payload.get("answers", getattr(bot, "answers_given", 0)),
            score=score,
            duration=duration,
            restarts=payload.get("restarts", getattr(bot, "restart_count", 0)),
            licence_state=payload.get("licence_state", self._licence_state()),
            batch_id=payload.get("batch_id", getattr(bot, "batch_id", "")),
            activity=activity,
            account=str(number),
        )

    def _multi_handle_event(self, number, name, payload):
        if getattr(self, "_closed", False):
            return
        bot = getattr(self, "_multi_bot", None)
        if name == "batch_complete":
            self._record_multi_history(number, "completed", payload)
            if bot is not None:
                bot.running = False
            self.append_log(f"[ACCOUNT {number}] Batch completed.")
            self._refresh_history_window()
        elif name == "engine_paused":
            if bot is not None:
                bot.running = False
            self.append_log(f"[ACCOUNT {number}] Engine paused.")
        elif name == "engine_stopped":
            was_running = bool(bot is not None and getattr(bot, "running", False))
            if bot is not None:
                bot.running = False
            self.append_log(f"[ACCOUNT {number}] Engine stopped.")
            if (
                number == 2
                and getattr(self, "_multi_enabled", False)
                and getattr(self, "_multi_account2_connected", False)
            ):
                self.append_log("[ACCOUNT 2] Restarting the second engine.")
                restart = getattr(self, "_restart_multi_account_two", None)
                if callable(restart):
                    delay = getattr(self, "after", None)
                    if callable(delay):
                        try:
                            delay(400, lambda: restart(resume=was_running))
                        except Exception:
                            restart(resume=was_running)
                    else:
                        restart(resume=was_running)
        elif name == "licence_invalid":
            self.append_log(f"[ACCOUNT {number}] Licence invalid.")
        sync = getattr(self, "_sync_action_buttons", None)
        if callable(sync):
            sync()

    def _restart_multi_account_two(self, resume=False):
        """Recreate and restart account 2's engine with the other engines."""
        if getattr(self, "_closed", False):
            return False
        if not getattr(self, "_multi_enabled", False):
            return False
        if not getattr(self, "_multi_account2_connected", False):
            return False
        if getattr(self, "_multi_restart_pending", False):
            return False
        bot = getattr(self, "_multi_bot", None)
        if bot is not None and callable(getattr(bot, "request_restart", None)):
            if getattr(bot, "engine_alive", False):
                bot.running = False
                bot.request_restart()
                bot.resume_after_reconnect = bool(resume)
                return True
        config2 = getattr(self, "_multi_config_2", None)
        if not isinstance(config2, dict):
            try:
                config2 = multi_mode.account_config(2, detect_installed_browsers())
            except Exception:
                return False
        if not config2.get("browser_candidate"):
            return False
        self._multi_config_2 = config2
        self._multi_restart_pending = True
        try:
            launched = self._launch_multi_browser(2, config2["browser_candidate"])
            if launched is None:
                try:
                    ready = multi_mode.debug_endpoint_ready(config2["debug_port"])
                except Exception:
                    ready = False
                if not ready:
                    return False
            new_bot = self._start_multi_account_two(config2)
            if new_bot is not None and resume:
                self._configure_multi_batch(new_bot)
                new_bot.running = True
            return new_bot is not None
        finally:
            self._multi_restart_pending = False

    # -- presets, language and live retranslation -----------------------
    def _preset_menu_values(self):
        return [self._preset_display(name) for name in ("custom",) + orbit_state.PRESET_ORDER]

    def _preset_display(self, name):
        known = ("custom",) + orbit_state.PRESET_ORDER
        return self._tr("preset." + (name if name in known else "custom"))

    def on_preset_change(self, display):
        names = {self._preset_display(name): name for name in ("custom",) + orbit_state.PRESET_ORDER}
        name = names.get(display)
        if not name or name == "custom":
            return
        values = orbit_state.apply_preset(self._current_settings(), name)
        self._apply_settings_to_controls(values)
        self.on_settings_change()
        self.append_log(f"[SETTINGS] Preset: {name}.")

    def _apply_settings_to_controls(self, values):
        self._updating_controls = True
        try:
            self.act_slider.set(values["activities"])
            self.question_count = int(
                values.get("questions", orbit_state.DEFAULT_QUESTIONS)
            )
            self._sync_question_buttons()
            self.time_slider.set(values["minutes"])
            self.acc_slider.set(values["accuracy"])
            if values["auto_chain"]:
                self.auto_chain_switch.select()
            else:
                self.auto_chain_switch.deselect()
        finally:
            self._updating_controls = False

    def _sync_preset(self):
        menu = getattr(self, "preset_menu", None)
        if menu is None:
            return
        try:
            menu.set(self._preset_display(orbit_state.match_preset(self._current_settings())))
        except tk.TclError:
            pass

    def on_language_toggle(self, value):
        self.set_language_choice("en" if str(value).upper() == "EN" else "fr")

    def set_language_choice(self, choice):
        """Switch the whole UI language and persist the choice."""
        choice = i18n.normalise_language(choice)
        self.settings["language"] = choice
        i18n.set_language(i18n.resolve_language(choice))
        self._save_settings_now()
        self.retranslate()
        self.append_log(f"[SYSTEM] Language set to {i18n.get_language().upper()}.")

    def retranslate(self):
        """Re-apply the catalog without rebuilding the widgets or the queue."""
        alive = []
        for widget, option, key, kwargs in self._static_texts:
            try:
                widget.configure(**{option: self._tr(key, **kwargs)})
            except (tk.TclError, AttributeError):
                continue
            alive.append((widget, option, key, kwargs))
        self._static_texts = alive
        wordmark_lbl = getattr(self, "wordmark_lbl", None)
        if wordmark_lbl is not None:
            try:
                wordmark = self._tr("app.wordmark")
                first, _, rest = wordmark.partition(" ")
                wordmark_lbl.configure(text=first)
                self.wordmark_accent_lbl.configure(text=rest)
            except (tk.TclError, AttributeError):
                pass
        try:
            email_lbl = getattr(self, "email_lbl", None)
            if email_lbl is not None:
                email_lbl.configure(text=self._short_licence())
            if callable(getattr(self, "_refresh_licence_plan", None)):
                self._refresh_licence_plan()
            meta_lbl = getattr(self, "licence_meta_lbl", None)
            if meta_lbl is not None:
                meta_lbl.configure(
                    text=self._tr(
                        "licence.meta", version=self.version, platform=self.platform_name
                    ).upper()
                )
            for code, badge in getattr(self, "badges", {}).items():
                key = getattr(self, "_sensor_keys", {}).get(code)
                name_lbl = getattr(badge, "name_lbl", None)
                if key and name_lbl is not None:
                    name_lbl.configure(text=self._tr(key))
            current_language = "FR" if i18n.get_language() == "fr" else "EN"
            switch = getattr(self, "language_switch", None)
            if switch is not None:
                switch.set(current_language)
            settings_switch = getattr(self, "settings_language_switch", None)
            if settings_switch is not None:
                settings_switch.set(current_language)
            language_value = getattr(self, "language_value_lbl", None)
            if language_value is not None:
                language_value.configure(
                    text="Français" if i18n.get_language() == "fr" else "English"
                )
            menu = getattr(self, "preset_menu", None)
            if menu is not None:
                menu.configure(values=self._preset_menu_values())
                self._sync_preset()
            self._sync_question_buttons()
            self._sync_rhythm_buttons()
            self._fit_tool_widths()
            self._update_auto_start_label()
            eye_button = getattr(self, "globalexam_eye_btn", None)
            if eye_button is not None:
                eye_button.configure(
                    text=self._tr(
                        "login.hide_short"
                        if getattr(self, "_globalexam_show_password", False)
                        else "login.show_short"
                    )
                )
            tick_label = getattr(self, "globalexam_password_saved_lbl", None)
            if tick_label is not None:
                tick_label.configure(
                    text=self._tr("globalexam.password_saved")
                    if getattr(self, "_globalexam_password_saved", False)
                    else ""
                )
            self._refresh_activity_rows()
            self._refresh_multi_state()
            refresh_planner = getattr(self, "_refresh_planner_ui", None)
            if callable(refresh_planner):
                refresh_planner()
            self._owner_refresh_tab_counts()
            title = getattr(self, "page_title_lbl", None)
            if title is not None:
                page = getattr(self, "current_page", "console")
                title.configure(
                    text=self._tr(design_b.RAIL_LABEL_KEYS.get(page, "nav.console"))
                )
            self._sync_nav_icons(getattr(self, "current_page", "console"))
            refresh_update = getattr(self, "_refresh_update_view", None)
            if callable(refresh_update):
                refresh_update()
            self._draw_history_chart()
        except (tk.TclError, AttributeError, TypeError):
            pass

        if self.bot.running:
            status = self._tr("engine.running")
        elif self.bot.engine_error:
            status = self._tr("engine.error_stopped")
        elif self.bot.browser_ready:
            status = self._tr("common.ready")
        else:
            status = self._tr("common.idle")
        self._last_status = status
        self._status_error = bool(self.bot.engine_error)
        if self._status_error:
            self._status_tone = "danger"
        elif self.bot.running or self.bot.browser_ready:
            self._status_tone = "ok"
        else:
            self._status_tone = "accent"
        try:
            self.status_lbl.configure(text=f"{self._tr('status.prefix')} {status}".upper())
            self._paint_status()
            ui.refresh_description(self.status_lbl, status)
            self._reset_update_button()
        except (tk.TclError, AttributeError):
            pass

        openers = self._take_open_dialog_openers()
        self.on_settings_change()
        for opener in openers:
            try:
                opener()
            except tk.TclError:
                pass

    # -- guided setup ----------------------------------------------------
    def _dialog_frame(
        self, window, eyebrow_key, title_key, subtitle_key, width, height, min_width, min_height
    ):
        """Build the shared Night Orbit header, content and footer for dialogs."""
        colors = ui.dashboard_style(self.appearance)
        try:
            window.configure(fg_color=colors["bg"])
        except tk.TclError:
            pass
        screen_width, screen_height = window.winfo_screenwidth(), window.winfo_screenheight()
        scale = ui.window_scale(window)
        logical_w = max(1, int(round(screen_width / scale)))
        logical_h = max(1, int(round(screen_height / scale)))
        full_width, full_height = fit_window_size(
            width,
            height,
            logical_w,
            logical_h,
            top_margin=max(1, int(round(28 / scale))),
            bottom_margin=max(1, int(round(90 / scale))),
        )
        geometry = ui.center_geometry(full_width, full_height, logical_w, logical_h)
        window.geometry(ui.scale_geometry_origin(geometry, scale) or geometry)
        window.resizable(True, True)
        window.minsize(min(min_width, full_width), min(min_height, full_height))
        window.transient(self)
        outer = ctk.CTkFrame(window, fg_color=colors["bg"], corner_radius=0)
        outer.pack(fill="both", expand=True)
        header = ctk.CTkFrame(outer, fg_color=colors["bg"], corner_radius=0)
        header.pack(fill="x", padx=26, pady=(20, 0))
        _eyebrow_row(
            header, self._tr(eyebrow_key), colors, font_size=8
        ).pack(fill="x", pady=(0, 6))
        ctk.CTkLabel(
            header,
            text=self._tr(title_key),
            text_color=colors["text"],
            font=_font("display", 24, "bold"),
            anchor="w",
            justify="left",
            height=34,
        ).pack(anchor="w")
        ctk.CTkLabel(
            header,
            text=self._tr(subtitle_key),
            text_color=colors["muted"],
            font=_font("body", 10),
            wraplength=max(260, full_width - 180),
            justify="left",
            anchor="w",
            height=20,
        ).pack(anchor="w", pady=(4, 0))
        ctk.CTkFrame(
            outer, height=1, corner_radius=0, fg_color=colors["line"]
        ).pack(fill="x", padx=26, pady=(12, 0))
        footer = ctk.CTkFrame(outer, fg_color=colors["bg"], corner_radius=0)
        footer.pack(side="bottom", fill="x", padx=26, pady=(10, 18))
        content = ctk.CTkFrame(outer, fg_color=colors["bg"], corner_radius=0)
        content.pack(fill="both", expand=True, padx=26, pady=(14, 0))
        return content, footer, colors

    def _open_dialog(self, attribute, prefix, width, height, min_width, min_height):
        """Focus an open dialog or create one with the shared Night Orbit frame."""
        existing = getattr(self, attribute, None)
        if existing is not None and existing.winfo_exists():
            existing.lift()
            existing.focus_force()
            return None, None, None, None, None
        window = ctk.CTkToplevel(self)
        window.title(self._tr(prefix + ".title"))
        setattr(self, attribute, window)

        def close():
            setattr(self, attribute, None)
            window.destroy()

        window.protocol("WM_DELETE_WINDOW", close)
        content, footer, colors = self._dialog_frame(
            window,
            prefix + ".eyebrow",
            prefix + ".title",
            prefix + ".subtitle",
            width,
            height,
            min_width,
            min_height,
        )
        return window, close, content, footer, colors

    # -- owner panel -----------------------------------------------------
    def _is_owner_account(self):
        """The owner panel is visible only when the server flag is true."""
        return plans.is_owner(getattr(self, "license_data", {}))

    def _owner_plan_label(self, value):
        plan = plans.normalise_plan(value)
        return self._tr("plan." + plan) if plan else self._tr("plan.unknown")

    def _owner_status_label(self, value):
        status = str(value or "").strip().lower()
        if status in plans.LICENCE_STATUSES:
            return self._tr("owner.status." + status)
        return status or "—"

    def _owner_set_status(self, text, role="muted"):
        label = getattr(self, "_owner_status_lbl", None)
        if label is None:
            return
        colors = getattr(self, "_owner_colors", None) or ui.dashboard_style(
            getattr(self, "appearance", "dark")
        )
        tone = {
            "success": "ok",
            "danger": "danger",
            "warn": "warn",
        }.get(role, "muted")
        try:
            label.configure(text=text, text_color=colors.get(tone, colors["muted"]))
        except (tk.TclError, AttributeError):
            pass

    def _owner_conflict_username(self, result):
        result = result if isinstance(result, dict) else {}
        for key in ("existing_username", "conflicting_username", "username"):
            value = str(result.get(key) or "").strip()
            if value:
                return value
        return ""

    def _owner_error_text(self, result):
        result = result if isinstance(result, dict) else {}
        error = str(result.get("error") or "").strip()
        detail = str(result.get("detail") or result.get("message") or "").strip()
        if error in (
            "licence_belongs_to_other",
            "username_already_used",
            "username_taken",
        ):
            existing = self._owner_conflict_username(result)
            return self._tr(
                "owner.error.licence_belongs_to_other",
                existing_username=existing or "?",
            )
        if error:
            key = "owner.error." + error
            translated = self._tr(key)
            base = error if translated == key else translated
        else:
            base = self._tr("owner.error.server_error")
        if detail and detail not in base:
            return f"{base}: {detail}"
        return base

    def open_owner_panel(self):
        """Open the owner panel. Normal licences never get past this guard."""
        if not self._is_owner_account():
            return
        if getattr(self, "pages", None) is not None:
            self.show_page("owner")
            colors = ui.design_b_style()
            self._owner_colors = colors
            self._owner_window = getattr(self, "owner_page", None)
            self._owner_refresh_job = None
            self._owner_refreshing = False
            self._owner_admin_client = None
            self._owner_can_admin = False
            self._owner_prompt_window = None
            self._owner_confirm_window = None
            self._owner_pending_overwrite = None
            self._owner_request_cards = []
            self._owner_licence_cards = []
            self._owner_ticket_cards = []
            self._owner_request_rows = []
            self._owner_licence_rows = []
            self._owner_ticket_rows = []
            self._owner_licence_filter = "all"
            try:
                bundled_secrets, _ = load_secrets()
            except Exception:
                bundled_secrets = {}
            url, key, path = owner.load_owner_credentials(
                app_secrets=bundled_secrets or {}
            )
            if not owner.owner_credentials_ready(url, key):
                self._owner_set_status(
                    self._tr("owner.key_missing", path=path), "warn"
                )
                self._owner_render_requests([])
                self._owner_render_licences([])
                self._owner_render_tickets([])
                return
            try:
                self._owner_admin_client = owner.create_owner_client(url, key)
            except Exception as exc:
                self._owner_admin_client = None
                self._owner_can_admin = False
                self._owner_set_status(
                    self._tr("owner.key_error", error=str(exc)[:200]), "danger"
                )
                self._owner_render_requests([])
                self._owner_render_licences([])
                self._owner_render_tickets([])
                return
            self._owner_can_admin = True
            self._owner_refresh_async()
            self._owner_schedule_refresh()
            return
        window, _close, content, footer, colors = self._open_dialog(
            "_owner_window", "owner", 1320, 760, 1040, 600
        )
        if window is None:
            return
        self._owner_window = window
        self._owner_colors = colors
        self._owner_refresh_job = None
        self._owner_refreshing = False
        self._owner_admin_client = None
        self._owner_can_admin = False
        self._owner_prompt_window = None
        self._owner_confirm_window = None
        self._owner_pending_overwrite = None
        self._owner_request_cards = []
        self._owner_licence_cards = []
        self._owner_ticket_cards = []
        self._owner_request_rows = []
        self._owner_licence_rows = []
        self._owner_ticket_rows = []
        try:
            window.protocol("WM_DELETE_WINDOW", self._close_owner_panel)
        except Exception:
            pass

        self._owner_status_lbl = ctk.CTkLabel(
            content,
            text="",
            text_color=colors["muted"],
            font=_font("body", 10, "bold"),
            wraplength=1120,
            justify="left",
            anchor="w",
            height=18,
        )
        self._owner_status_lbl.pack(fill="x", pady=(0, 8))

        body = ctk.CTkFrame(content, fg_color="transparent")
        body.pack(fill="both", expand=True)
        requests_col = ctk.CTkFrame(
            body,
            fg_color=colors["surface"],
            border_width=1,
            border_color=colors["line"],
            corner_radius=12,
        )
        requests_col.pack(side="left", fill="both", expand=True, padx=(0, 6))
        ctk.CTkLabel(
            requests_col,
            text=self._tr("owner.requests.title"),
            text_color=colors["text"],
            font=_font("display", 14, "bold"),
            anchor="w",
            height=24,
        ).pack(fill="x", padx=14, pady=(12, 4))
        self._owner_requests_box = ctk.CTkScrollableFrame(
            requests_col, fg_color="transparent"
        )
        self._owner_requests_box.pack(fill="both", expand=True, padx=8, pady=(0, 8))

        licences_col = ctk.CTkFrame(
            body,
            fg_color=colors["surface"],
            border_width=1,
            border_color=colors["line"],
            corner_radius=12,
        )
        licences_col.pack(side="left", fill="both", expand=True, padx=(6, 0))
        ctk.CTkLabel(
            licences_col,
            text=self._tr("owner.licences.title"),
            text_color=colors["text"],
            font=_font("display", 14, "bold"),
            anchor="w",
            height=24,
        ).pack(fill="x", padx=14, pady=(12, 4))
        self._owner_licences_box = ctk.CTkScrollableFrame(
            licences_col, fg_color="transparent"
        )
        self._owner_licences_box.pack(fill="both", expand=True, padx=8, pady=(0, 8))

        tickets_col = ctk.CTkFrame(
            body,
            fg_color=colors["surface"],
            border_width=1,
            border_color=colors["line"],
            corner_radius=12,
        )
        tickets_col.pack(side="left", fill="both", expand=True, padx=(6, 0))
        ctk.CTkLabel(
            tickets_col,
            text=self._tr("owner.tickets.title"),
            text_color=colors["text"],
            font=_font("display", 14, "bold"),
            anchor="w",
            height=24,
        ).pack(fill="x", padx=14, pady=(12, 4))
        self._owner_tickets_box = ctk.CTkScrollableFrame(
            tickets_col, fg_color="transparent"
        )
        self._owner_tickets_box.pack(fill="both", expand=True, padx=8, pady=(0, 8))

        refresh_btn = self._dialog_button(
            footer, "common.refresh", self._owner_refresh_async, width=100, height=32
        )
        refresh_btn.pack(side="left")
        close_btn = self._dialog_button(
            footer, "common.close", self._close_owner_panel, width=96, height=32
        )
        close_btn.pack(side="right")

        try:
            bundled_secrets, _ = load_secrets()
        except Exception:
            bundled_secrets = {}
        url, key, path = owner.load_owner_credentials(
            app_secrets=bundled_secrets or {}
        )
        if not owner.owner_credentials_ready(url, key):
            self._owner_set_status(
                self._tr("owner.key_missing", path=path), "warn"
            )
            self._owner_render_requests([])
            self._owner_render_licences([])
            self._owner_render_tickets([])
            return
        try:
            self._owner_admin_client = owner.create_owner_client(url, key)
        except Exception as exc:
            self._owner_admin_client = None
            self._owner_can_admin = False
            self._owner_set_status(
                self._tr("owner.key_error", error=str(exc)[:200]), "danger"
            )
            self._owner_render_requests([])
            self._owner_render_licences([])
            self._owner_render_tickets([])
            return
        self._owner_can_admin = True
        self._owner_refresh_async()
        self._owner_schedule_refresh()

    def _owner_cancel_refresh(self):
        job = getattr(self, "_owner_refresh_job", None)
        if job is not None:
            try:
                self.after_cancel(job)
            except Exception:
                pass
            self._owner_refresh_job = None

    def _owner_schedule_refresh(self):
        self._owner_cancel_refresh()
        if not getattr(self, "_owner_can_admin", False):
            return
        if getattr(self, "_owner_window", None) is None:
            return
        try:
            self._owner_refresh_job = self.after(60000, self._owner_refresh_tick)
        except Exception:
            self._owner_refresh_job = None

    def _owner_refresh_tick(self):
        self._owner_refresh_job = None
        if not getattr(self, "_owner_can_admin", False):
            return
        if getattr(self, "_owner_window", None) is None:
            return
        self._owner_refresh_async()
        self._owner_schedule_refresh()

    def _owner_refresh_async(self):
        client = getattr(self, "_owner_admin_client", None)
        if not getattr(self, "_owner_can_admin", False) or client is None:
            return
        if getattr(self, "_owner_window", None) is None:
            return
        if getattr(self, "_owner_refreshing", False):
            return
        self._owner_refreshing = True

        def worker():
            requests_result = owner.list_account_requests(client)
            licences_result = owner.list_licences(client)
            tickets_result = owner.list_support_tickets(client)
            schedule_ui(
                self,
                self._owner_refresh_finished,
                requests_result,
                licences_result,
                tickets_result,
            )

        threading.Thread(target=worker, daemon=True).start()

    def _owner_refresh_finished(
        self, requests_result, licences_result, tickets_result=None
    ):
        self._owner_refreshing = False
        if getattr(self, "_closed", False):
            return
        if getattr(self, "_owner_window", None) is None:
            return
        results = [requests_result, licences_result]
        if tickets_result is not None:
            results.append(tickets_result)
        for result in results:
            if isinstance(result, dict) and result.get("ok") is False:
                self._owner_set_status(self._owner_error_text(result), "danger")
        if isinstance(requests_result, dict) and requests_result.get("ok"):
            self._owner_request_rows = requests_result.get("rows", [])
            self._owner_render_requests(self._owner_request_rows)
        if isinstance(licences_result, dict) and licences_result.get("ok"):
            self._owner_licence_rows = licences_result.get("rows", [])
            self._owner_render_licences(self._owner_licence_rows)
        if isinstance(tickets_result, dict) and tickets_result.get("ok"):
            self._owner_ticket_rows = tickets_result.get("rows", [])
            self._owner_render_tickets(self._owner_ticket_rows)

    def _owner_clear_cards(self, attribute):
        for card in getattr(self, attribute, []):
            try:
                card.destroy()
            except Exception:
                pass
        setattr(self, attribute, [])

    def _owner_render_requests(self, rows):
        box = getattr(self, "_owner_requests_box", None)
        if box is None:
            return
        self._owner_clear_cards("_owner_request_cards")
        colors = getattr(self, "_owner_colors", None) or ui.dashboard_style(
            getattr(self, "appearance", "dark")
        )
        pending = owner.pending_requests(rows)
        if not pending:
            empty = ctk.CTkLabel(
                box,
                text=self._tr("owner.requests.empty"),
                text_color=colors["muted"],
                font=_font("body", 10),
                anchor="w",
                justify="left",
            )
            empty.pack(fill="x", padx=8, pady=10)
            self._owner_request_cards = [empty]
            updater = getattr(self, "_owner_update_tab_labels", None)
            if callable(updater):
                updater(0, None)
            return
        cards = []
        for row in pending:
            card = ctk.CTkFrame(
                box,
                fg_color=colors["surface_2"],
                border_width=1,
                border_color=colors["line"],
                corner_radius=12,
            )
            card.pack(fill="x", padx=2, pady=4)
            username = str(row.get("username") or "—")
            lines = [
                f"{self._tr('owner.field.username')}: {username}",
                f"{self._tr('owner.field.email')}: {row.get('email') or '—'}",
                f"{self._tr('owner.field.licence_key')}: {row.get('license_key') or '—'}",
                f"{self._tr('owner.field.plan')}: {self._owner_plan_label(row.get('desired_plan'))}",
                f"{self._tr('owner.field.message')}: {row.get('message') or '—'}",
                f"{self._tr('owner.field.date')}: {str(row.get('created_at') or '—')[:16]}",
            ]
            ctk.CTkLabel(
                card,
                text="\n".join(lines),
                text_color=colors["text"],
                font=_font("body", 9),
                justify="left",
                anchor="w",
                wraplength=330,
            ).pack(fill="x", padx=12, pady=(10, 6))
            if getattr(self, "_owner_can_admin", False):
                actions = ctk.CTkFrame(card, fg_color="transparent")
                actions.pack(fill="x", padx=12, pady=(0, 10))
                accept = self._owner_action_button(
                    actions,
                    "owner.action.accept",
                    lambda request=row: self._owner_accept_request(request),
                    role="primary",
                )
                accept.pack(side="left", padx=(0, 6))
                refuse = self._owner_action_button(
                    actions,
                    "owner.action.refuse",
                    lambda request=row: self._owner_refuse_request(request),
                    role="secondary_danger",
                )
                refuse.pack(side="left")
            cards.append(card)
        self._owner_request_cards = cards
        updater = getattr(self, "_owner_update_tab_labels", None)
        if callable(updater):
            updater(len(cards), None)

    def _owner_action_button(self, parent, key, command, role="outline"):
        text = self._tr(key)
        return self._button(
            parent,
            role=role,
            text=text,
            width=design_b.OWNER_ACTION_WIDTH,
            height=36,
            corner_radius=10,
            font=_font("body", 9, "bold"),
            command=command,
        )

    def _owner_is_expiring_soon(self, row, days=7):
        row = row if isinstance(row, dict) else {}
        if str(row.get("status") or "").strip().lower() == "blocked":
            return False
        end = plans.parse_date(row.get("end_date") or row.get("expires_at"))
        if end is None:
            return False
        delta = (end - plans.today_date()).days
        return 0 <= delta <= int(days)

    def _owner_set_licence_filter(self, value):
        self._owner_licence_filter = value if value in ("all", "expiring") else "all"
        render = getattr(self, "_owner_render_licences", None)
        if callable(render):
            render(getattr(self, "_owner_licence_rows", []))
        return self._owner_licence_filter

    def _owner_extend_licence_days(self, row, days):
        row = row if isinstance(row, dict) else {}
        license_key = row.get("license_key")
        if not license_key:
            return None
        base = plans.parse_date(row.get("end_date") or row.get("expires_at"))
        today = plans.today_date()
        if base is None or base < today:
            base = today
        new_end = base + timedelta(days=int(days))
        self._owner_run_action(
            lambda client: owner.extend_licence(
                client, license_key, new_end.isoformat()
            ),
            "owner.success.extended",
        )
        return new_end.isoformat()

    def _owner_render_licences(self, rows):
        box = getattr(self, "_owner_licences_box", None)
        if box is None:
            return
        self._owner_clear_cards("_owner_licence_cards")
        self._owner_clear_cards("_owner_licence_filter_cards")
        colors = getattr(self, "_owner_colors", None) or ui.dashboard_style(
            getattr(self, "appearance", "dark")
        )
        rows = [row for row in (rows or []) if isinstance(row, dict)]
        expiring = []
        for row in rows:
            checker = getattr(self, "_owner_is_expiring_soon", None)
            if callable(checker):
                if checker(row, 7):
                    expiring.append(row)
            else:
                end = plans.parse_date(row.get("end_date") or row.get("expires_at"))
                status = str(row.get("status") or "").strip().lower()
                if end is not None and status != "blocked":
                    delta = (end - plans.today_date()).days
                    if 0 <= delta <= 7:
                        expiring.append(row)
        current_filter = getattr(self, "_owner_licence_filter", "all")
        if current_filter not in ("all", "expiring"):
            current_filter = "all"
        filter_cards = []
        filter_row = ctk.CTkFrame(box, fg_color="transparent")
        filter_row.pack(fill="x", padx=2, pady=(2, 6))
        filter_cards.append(filter_row)
        count_label = ctk.CTkLabel(
            filter_row,
            text=self._tr("owner.licences.expiring_count", count=len(expiring)),
            text_color=colors["text"],
            font=_font("body", 9, "bold"),
            anchor="w",
        )
        count_label.pack(side="left", padx=(0, 8))
        filter_cards.append(count_label)
        for value, key in (
            ("all", "owner.licences.filter_all"),
            ("expiring", "owner.licences.filter_expiring"),
        ):
            text = self._tr(key, count=len(expiring))
            button = ctk.CTkButton(
                filter_row,
                text=text,
                height=28,
                corner_radius=8,
                border_width=0,
                fg_color=colors["accent"] if current_filter == value else colors["soft"],
                hover_color=colors["soft"],
                text_color="#ffffff" if current_filter == value else colors["text"],
                font=_font("body", 9),
                command=lambda choice=value: self._owner_set_licence_filter(choice),
            )
            button.pack(side="left", padx=(0, 6))
            filter_cards.append(button)
        self._owner_licence_filter_cards = filter_cards
        cards = []
        display_rows = expiring if current_filter == "expiring" else rows
        if not rows:
            empty = ctk.CTkLabel(
                box,
                text=self._tr("owner.licences.empty"),
                text_color=colors["muted"],
                font=_font("body", 10),
                anchor="w",
                justify="left",
            )
            empty.pack(fill="x", padx=8, pady=10)
            cards.append(empty)
            self._owner_licence_cards = cards
            return
        if not display_rows:
            empty = ctk.CTkLabel(
                box,
                text=self._tr("owner.licences.expiring_empty"),
                text_color=colors["muted"],
                font=_font("body", 10),
                anchor="w",
                justify="left",
            )
            empty.pack(fill="x", padx=8, pady=10)
            cards.append(empty)
            self._owner_licence_cards = cards
            return
        for row in display_rows:
            card = ctk.CTkFrame(
                box,
                fg_color=colors["surface_2"],
                border_width=1,
                border_color=colors["line"],
                corner_radius=12,
            )
            card.pack(fill="x", padx=2, pady=4)
            username = str(row.get("username") or row.get("app_username") or "—")
            status = str(row.get("status") or "").strip().lower()
            devices = owner.licence_devices(row)
            device_names = ", ".join(devices) or self._tr("owner.devices.none")
            limit = row.get("device_limit")
            devices_line = self._tr(
                "owner.devices.line",
                devices=device_names,
                limit=limit if limit is not None else "—",
            )
            renew_text = (
                str(row.get("renew_url") or "").strip()
                or str(row.get("renew_message") or "").strip()
                or "—"
            )
            lines = [
                f"{self._tr('owner.field.username')}: {username}",
                f"{self._tr('owner.field.licence_key')}: {row.get('license_key') or '—'}",
                f"{self._tr('owner.field.plan')}: {self._owner_plan_label(row.get('plan'))}",
                f"{self._tr('owner.field.end_date')}: {row.get('end_date') or '—'}",
                f"{self._tr('owner.field.status')}: {self._owner_status_label(status)}",
                f"{self._tr('owner.field.devices')}: {devices_line}",
                f"{self._tr('owner.field.renew_url')}: {renew_text}",
            ]
            ctk.CTkLabel(
                card,
                text="\n".join(lines),
                text_color=colors["text"],
                font=_font("body", 9),
                justify="left",
                anchor="w",
                wraplength=330,
            ).pack(fill="x", padx=12, pady=(10, 6))
            if getattr(self, "_owner_can_admin", False):
                actions = ctk.CTkFrame(card, fg_color="transparent")
                actions.pack(fill="x", padx=12, pady=(0, 10))
                licence_actions = []
                if status == "blocked":
                    licence_actions.append(
                        self._owner_action_button(
                            actions,
                            "owner.action.unblock",
                            lambda licence=row: self._owner_unblock_licence(licence),
                            role="success",
                        )
                    )
                else:
                    licence_actions.append(
                        self._owner_action_button(
                            actions,
                            "owner.action.block",
                            lambda licence=row: self._owner_block_licence(licence),
                            role="secondary_danger",
                        )
                    )
                for key, handler in (
                    ("owner.action.extend", self._owner_extend_licence),
                    ("owner.action.extend_7", None),
                    ("owner.action.extend_30", None),
                    ("owner.action.change_plan", self._owner_change_plan),
                    ("owner.action.device_slots", self._owner_set_device_slots),
                    ("owner.action.renewal", self._owner_set_renewal),
                ):
                    if key == "owner.action.extend_7":
                        command = lambda licence=row: self._owner_extend_licence_days(licence, 7)
                    elif key == "owner.action.extend_30":
                        command = lambda licence=row: self._owner_extend_licence_days(licence, 30)
                    else:
                        command = lambda licence=row, fn=handler: fn(licence)
                    licence_actions.append(
                        self._owner_action_button(actions, key, command)
                    )
                for index, button in enumerate(licence_actions):
                    button.grid(
                        row=index // 2,
                        column=index % 2,
                        sticky="ew",
                        padx=(0, 4),
                        pady=(0, 4),
                    )
            cards.append(card)
        self._owner_licence_cards = cards

    def _owner_render_tickets(self, rows):
        box = getattr(self, "_owner_tickets_box", None)
        if box is None:
            return
        self._owner_clear_cards("_owner_ticket_cards")
        colors = getattr(self, "_owner_colors", None) or ui.dashboard_style(
            getattr(self, "appearance", "dark")
        )
        tickets = owner.newest_tickets(rows)
        if not tickets:
            empty = ctk.CTkLabel(
                box,
                text=self._tr("owner.tickets.empty"),
                text_color=colors["muted"],
                font=_font("body", 10),
                anchor="w",
                justify="left",
            )
            empty.pack(fill="x", padx=8, pady=10)
            self._owner_ticket_cards = [empty]
            updater = getattr(self, "_owner_update_tab_labels", None)
            if callable(updater):
                updater(None, 0)
            return
        cards = []
        for row in tickets:
            card = ctk.CTkFrame(
                box,
                fg_color=colors["surface_2"],
                border_width=1,
                border_color=colors["line"],
                corner_radius=12,
            )
            card.pack(fill="x", padx=2, pady=4)
            number = row.get("ticket_number")
            if number is None:
                number = "—"
            status = str(row.get("status") or "new").strip().lower()
            status_key = "owner.ticket.status." + status
            status_label = self._tr(status_key)
            if status_label == status_key:
                status_label = status
            username = str(
                row.get("app_username") or row.get("username") or "—"
            )
            lines = [
                f"{self._tr('owner.field.ticket')}: #{number} · {username} · {status_label}",
                f"{self._tr('owner.field.version')}: {row.get('app_version') or '—'}",
                f"{self._tr('owner.field.os')}: {row.get('os') or '—'}",
                f"{self._tr('owner.field.date')}: {str(row.get('created_at') or '—')[:16]}",
                f"{self._tr('owner.field.description')}: {row.get('description') or '—'}",
                f"{self._tr('owner.field.report')}:\n{owner.ticket_report_preview(row.get('masked_report')) or '—'}",
            ]
            reply_text = str(row.get("owner_reply") or "").strip()
            if reply_text:
                lines.append(f"{self._tr('owner.field.reply')}: {reply_text}")
            ctk.CTkLabel(
                card,
                text="\n".join(lines),
                text_color=colors["text"],
                font=_font("body", 9),
                justify="left",
                anchor="w",
                wraplength=330,
            ).pack(fill="x", padx=12, pady=(10, 6))
            if getattr(self, "_owner_can_admin", False) and status != "closed":
                reply_entry = ctk.CTkEntry(
                    card,
                    placeholder_text=self._tr("owner.tickets.reply_placeholder"),
                    fg_color=colors["surface"],
                    border_color=colors["line"],
                    text_color=colors["text"],
                    font=_font("body", 9),
                    height=30,
                )
                reply_entry.pack(fill="x", padx=12, pady=(0, 6))
                close_button = self._owner_action_button(
                    card,
                    "owner.action.close_ticket",
                    lambda ticket=row, entry=reply_entry: self._owner_close_ticket(
                        ticket, entry
                    ),
                    role="secondary_danger",
                )
                close_button.pack(anchor="w", padx=12, pady=(0, 10))
            cards.append(card)
        self._owner_ticket_cards = cards
        updater = getattr(self, "_owner_update_tab_labels", None)
        if callable(updater):
            updater(None, len(cards))

    def _owner_close_ticket(self, row, reply_entry=None):
        row = row if isinstance(row, dict) else {}
        number = row.get("ticket_number")
        reply = ""
        if isinstance(reply_entry, str):
            reply = reply_entry
        elif reply_entry is not None:
            try:
                reply = str(reply_entry.get() or "")
            except Exception:
                reply = ""
        if not self._owner_confirm(
            self._tr("owner.confirm.close_ticket_title"),
            self._tr("owner.confirm.close_ticket_body", number=number or "—"),
        ):
            return
        self._owner_run_action(
            lambda client: owner.close_support_ticket(
                client, number, reply
            ),
            "owner.success.ticket_closed",
        )

    def _close_owner_panel(self):
        self._owner_cancel_refresh()
        self._owner_pending_overwrite = None
        for attribute in ("_owner_prompt_window", "_owner_confirm_window"):
            window = getattr(self, attribute, None)
            if window is not None:
                try:
                    window.destroy()
                except Exception:
                    pass
                setattr(self, attribute, None)
        window = getattr(self, "_owner_window", None)
        self._owner_window = None
        if window is not None and window is not getattr(self, "owner_page", None):
            try:
                window.destroy()
            except Exception:
                pass

    def _owner_action_done(self, result, success_key, kwargs):
        if getattr(self, "_closed", False):
            return
        if getattr(self, "_owner_window", None) is None:
            return
        if isinstance(result, dict) and result.get("ok") is True:
            self._owner_pending_overwrite = None
            self._owner_set_status(self._tr(success_key, **kwargs), "success")
            self._owner_refresh_async()
            return
        pending = getattr(self, "_owner_pending_overwrite", None)
        self._owner_pending_overwrite = None
        error = str((result or {}).get("error") or "").strip() if isinstance(result, dict) else ""
        if pending is not None and error in (
            "licence_belongs_to_other",
            "username_already_used",
            "username_taken",
        ):
            existing = self._owner_conflict_username(result)
            requested = str(pending.get("username") or "")
            if self._owner_confirm(
                self._tr("owner.confirm.overwrite_title"),
                self._tr(
                    "owner.confirm.overwrite_body",
                    username=requested or "?",
                    existing_username=existing or "?",
                ),
            ):
                self._owner_accept_request(pending, overwrite=True)
            else:
                self._owner_set_status(
                    self._tr(
                        "owner.error.licence_belongs_to_other",
                        existing_username=existing or "?",
                    ),
                    "danger",
                )
            return
        self._owner_set_status(self._owner_error_text(result), "danger")

    def _owner_run_action(self, action, success_key, **kwargs):
        client = getattr(self, "_owner_admin_client", None)
        if not getattr(self, "_owner_can_admin", False) or client is None:
            self._owner_set_status(
                self._tr("owner.key_missing", path=owner.owner_key_path()), "warn"
            )
            return
        self._owner_set_status(self._tr("owner.working"), "muted")

        def worker():
            try:
                result = action(client)
            except Exception as exc:
                result = {
                    "ok": False,
                    "error": "request_failed",
                    "detail": str(exc)[:300],
                }
            schedule_ui(self, self._owner_action_done, result, success_key, kwargs)

        threading.Thread(target=worker, daemon=True).start()

    def _owner_confirm(self, title, message):
        if getattr(self, "_owner_confirm_window", None) is not None:
            return False
        colors = getattr(self, "_owner_colors", None) or ui.dashboard_style(
            getattr(self, "appearance", "dark")
        )
        window = ctk.CTkToplevel(self)
        self._owner_confirm_window = window
        result = {"value": False}
        window.title(title)
        try:
            window.configure(fg_color=colors["bg"])
            window.geometry("480x230")
            window.resizable(False, False)
            window.transient(self)
        except Exception:
            pass
        frame = ctk.CTkFrame(window, fg_color=colors["bg"], corner_radius=0)
        frame.pack(fill="both", expand=True, padx=24, pady=22)
        ctk.CTkLabel(
            frame,
            text=title,
            text_color=colors["text"],
            font=_font("display", 16, "bold"),
            anchor="w",
            justify="left",
        ).pack(fill="x")
        ctk.CTkLabel(
            frame,
            text=message,
            text_color=colors["muted"],
            font=_font("body", 10),
            anchor="w",
            justify="left",
            wraplength=420,
        ).pack(fill="x", pady=(10, 18))
        row = ctk.CTkFrame(frame, fg_color="transparent")
        row.pack(fill="x", side="bottom")

        def close(value):
            result["value"] = bool(value)
            if getattr(self, "_owner_confirm_window", None) is window:
                self._owner_confirm_window = None
            try:
                window.grab_release()
            except Exception:
                pass
            try:
                window.destroy()
            except Exception:
                pass

        cancel = self._button(
            row,
            role="outline",
            text=self._tr("common.cancel"),
            width=96,
            height=30,
            corner_radius=8,
            font=_font("body", 9, "bold"),
            command=lambda: close(False),
        )
        cancel.pack(side="right", padx=(6, 0))
        ok = self._button(
            row,
            role="primary",
            text=self._tr("owner.confirm.ok"),
            width=110,
            height=30,
            corner_radius=8,
            font=_font("body", 9, "bold"),
            command=lambda: close(True),
        )
        ok.pack(side="right")
        try:
            window.protocol("WM_DELETE_WINDOW", lambda: close(False))
        except Exception:
            pass
        try:
            window.grab_set()
            window.wait_window()
        except Exception:
            pass
        return result["value"]

    def _owner_prompt(
        self,
        title,
        label,
        value="",
        options=None,
        confirm_key="owner.confirm.ok",
    ):
        if getattr(self, "_owner_prompt_window", None) is not None:
            return None
        colors = getattr(self, "_owner_colors", None) or ui.dashboard_style(
            getattr(self, "appearance", "dark")
        )
        window = ctk.CTkToplevel(self)
        self._owner_prompt_window = window
        result = {"value": None}
        window.title(title)
        try:
            window.configure(fg_color=colors["bg"])
            window.geometry("480x250")
            window.resizable(False, False)
            window.transient(self)
        except Exception:
            pass
        frame = ctk.CTkFrame(window, fg_color=colors["bg"], corner_radius=0)
        frame.pack(fill="both", expand=True, padx=24, pady=22)
        ctk.CTkLabel(
            frame,
            text=title,
            text_color=colors["text"],
            font=_font("display", 16, "bold"),
            anchor="w",
            justify="left",
        ).pack(fill="x")
        ctk.CTkLabel(
            frame,
            text=label,
            text_color=colors["muted"],
            font=_font("body", 9),
            anchor="w",
            justify="left",
        ).pack(fill="x", pady=(10, 4))
        field = ctk.CTkFrame(frame, fg_color="transparent")
        field.pack(fill="x", pady=(0, 16))
        if options:
            labels = [str(item[0]) for item in options]
            mapping = {str(item[0]): item[1] for item in options}
            current = str(value or "")
            selected = next(
                (name for name, code in options if str(code) == current),
                labels[0],
            )
            menu = ctk.CTkOptionMenu(
                field,
                values=labels,
                fg_color=colors["surface"],
                button_color=colors["accent"],
                button_hover_color=colors["accent_press"],
                text_color=colors["text"],
                dropdown_fg_color=colors["surface"],
                dropdown_text_color=colors["text"],
                font=_font("body", 10),
            )
            menu.set(selected)
            menu.pack(fill="x")

            def getter():
                return mapping.get(menu.get(), menu.get())

        else:
            entry = ctk.CTkEntry(
                field,
                fg_color=colors["surface"],
                border_color=colors["line"],
                text_color=colors["text"],
                font=_font("body", 10),
            )
            entry.insert(0, str(value or ""))
            entry.pack(fill="x")

            def getter():
                return entry.get()

        row = ctk.CTkFrame(frame, fg_color="transparent")
        row.pack(fill="x", side="bottom")

        def close(confirmed):
            if confirmed:
                try:
                    result["value"] = getter()
                except Exception:
                    result["value"] = ""
            if getattr(self, "_owner_prompt_window", None) is window:
                self._owner_prompt_window = None
            try:
                window.grab_release()
            except Exception:
                pass
            try:
                window.destroy()
            except Exception:
                pass

        cancel = self._button(
            row,
            role="outline",
            text=self._tr("common.cancel"),
            width=96,
            height=30,
            corner_radius=8,
            font=_font("body", 9, "bold"),
            command=lambda: close(False),
        )
        cancel.pack(side="right", padx=(6, 0))
        ok = self._button(
            row,
            role="primary",
            text=self._tr(confirm_key),
            width=120,
            height=30,
            corner_radius=8,
            font=_font("body", 9, "bold"),
            command=lambda: close(True),
        )
        ok.pack(side="right")
        try:
            window.protocol("WM_DELETE_WINDOW", lambda: close(False))
        except Exception:
            pass
        try:
            window.grab_set()
            window.wait_window()
        except Exception:
            pass
        return result["value"]

    def _owner_accept_request(self, row, overwrite=False):
        username = str(row.get("username") or "")
        if not overwrite:
            if not self._owner_confirm(
                self._tr("owner.confirm.accept_title"),
                self._tr("owner.confirm.accept_body", username=username),
            ):
                return
            self._owner_pending_overwrite = row
        else:
            self._owner_pending_overwrite = None

        def action(client):
            options = {
                "license_key": row.get("license_key"),
                "plan": row.get("desired_plan"),
            }
            if overwrite:
                options["overwrite"] = True
            return owner.decide_account(
                client, row.get("id"), "approved", **options
            )

        self._owner_run_action(action, "owner.success.accepted")

    def _owner_refuse_request(self, row):
        reason = self._owner_prompt(
            self._tr("owner.prompt.refuse_title"),
            self._tr("owner.prompt.reason"),
            value="",
            confirm_key="owner.prompt.refuse_confirm",
        )
        if reason is None:
            return
        self._owner_run_action(
            lambda client: owner.decide_account(
                client,
                row.get("id"),
                "refused",
                note=str(reason),
            ),
            "owner.success.refused",
        )

    def _owner_block_licence(self, row):
        username = str(
            row.get("username") or row.get("app_username") or ""
        )
        if not self._owner_confirm(
            self._tr("owner.confirm.block_title"),
            self._tr("owner.confirm.block_body", username=username),
        ):
            return
        license_key = row.get("license_key")
        self._owner_run_action(
            lambda client: owner.set_licence_status(
                client, license_key, "blocked"
            ),
            "owner.success.blocked",
        )

    def _owner_unblock_licence(self, row):
        username = str(
            row.get("username") or row.get("app_username") or ""
        )
        if not self._owner_confirm(
            self._tr("owner.confirm.unblock_title"),
            self._tr("owner.confirm.unblock_body", username=username),
        ):
            return
        license_key = row.get("license_key")
        self._owner_run_action(
            lambda client: owner.set_licence_status(
                client, license_key, "active"
            ),
            "owner.success.unblocked",
        )

    def _owner_extend_licence(self, row):
        license_key = row.get("license_key")
        value = self._owner_prompt(
            self._tr("owner.prompt.extend_title"),
            self._tr("owner.prompt.extend_label"),
            value=str(row.get("end_date") or ""),
            confirm_key="owner.prompt.extend_confirm",
        )
        if value is None:
            return
        parsed = plans.parse_date(value)
        if parsed is None:
            self._owner_set_status(self._tr("owner.error.invalid_date"), "danger")
            return
        self._owner_run_action(
            lambda client: owner.extend_licence(
                client, license_key, parsed.isoformat()
            ),
            "owner.success.extended",
        )

    def _owner_change_plan(self, row):
        license_key = row.get("license_key")
        current = plans.normalise_plan(row.get("plan")) or plans.PLAN_ORDER[0]
        options = [
            (self._tr("plan." + code), code) for code in plans.PLAN_ORDER
        ]
        value = self._owner_prompt(
            self._tr("owner.prompt.plan_title"),
            self._tr("owner.prompt.plan_label"),
            value=current,
            options=options,
            confirm_key="owner.prompt.plan_confirm",
        )
        if value is None:
            return
        plan = plans.normalise_plan(value)
        if plan is None:
            for code in plans.PLAN_ORDER:
                if str(value) == self._tr("plan." + code):
                    plan = code
                    break
        if plan is None:
            self._owner_set_status(self._tr("owner.error.invalid_plan"), "danger")
            return
        self._owner_run_action(
            lambda client: owner.set_plan(client, license_key, plan),
            "owner.success.plan_changed",
        )

    def _owner_set_device_slots(self, row):
        license_key = row.get("license_key")
        value = self._owner_prompt(
            self._tr("owner.prompt.slots_title"),
            self._tr("owner.prompt.slots_label"),
            value=str(row.get("device_limit") or 1),
            confirm_key="owner.prompt.slots_confirm",
        )
        if value is None:
            return
        try:
            limit = int(str(value).strip())
        except (TypeError, ValueError):
            limit = 0
        if limit < 1 or limit > owner.MAX_DEVICE_SLOTS:
            self._owner_set_status(self._tr("owner.error.invalid_slots"), "danger")
            return
        self._owner_run_action(
            lambda client: owner.set_device_limit(client, license_key, limit),
            "owner.success.slots_changed",
        )

    def _owner_set_renewal(self, row):
        license_key = row.get("license_key")
        result = self._owner_renewal_dialog(row)
        if result is None:
            return
        url, message = result
        url = str(url or "").strip()
        lower = url.lower()
        if url and not (lower.startswith("https://") or lower.startswith("http://")):
            self._owner_set_status(self._tr("owner.error.invalid_url"), "danger")
            return
        self._owner_run_action(
            lambda client: owner.set_renewal(
                client, license_key, url, str(message or "").strip()
            ),
            "owner.success.renewal_changed",
            key=license_key,
        )

    def _owner_renewal_dialog(self, row):
        """Ask for the renewal URL and the fallback message in one dialog."""
        if getattr(self, "_owner_prompt_window", None) is not None:
            return None
        colors = getattr(self, "_owner_colors", None) or ui.dashboard_style(
            getattr(self, "appearance", "dark")
        )
        window = ctk.CTkToplevel(self)
        self._owner_prompt_window = window
        result = {"value": None}
        window.title(self._tr("owner.prompt.renewal_title"))
        try:
            window.configure(fg_color=colors["bg"])
            window.geometry("520x340")
            window.resizable(False, False)
            window.transient(self)
        except Exception:
            pass
        frame = ctk.CTkFrame(window, fg_color=colors["bg"], corner_radius=0)
        frame.pack(fill="both", expand=True, padx=24, pady=22)
        ctk.CTkLabel(
            frame,
            text=self._tr("owner.prompt.renewal_title"),
            text_color=colors["text"],
            font=_font("display", 16, "bold"),
            anchor="w",
            justify="left",
        ).pack(fill="x")
        fields = []
        for label_key, field_name in (
            ("owner.prompt.renew_url_label", "renew_url"),
            ("owner.prompt.renew_message_label", "renew_message"),
        ):
            ctk.CTkLabel(
                frame,
                text=self._tr(label_key),
                text_color=colors["muted"],
                font=_font("body", 9),
                anchor="w",
                justify="left",
                wraplength=460,
            ).pack(fill="x", pady=(10, 4))
            entry = ctk.CTkEntry(
                frame,
                fg_color=colors["surface"],
                border_color=colors["line"],
                text_color=colors["text"],
                font=_font("body", 10),
            )
            entry.insert(0, str(row.get(field_name) or ""))
            entry.pack(fill="x")
            fields.append(entry)
        actions = ctk.CTkFrame(frame, fg_color="transparent")
        actions.pack(fill="x", side="bottom")

        def close(confirmed):
            if confirmed:
                try:
                    result["value"] = (fields[0].get(), fields[1].get())
                except Exception:
                    result["value"] = ("", "")
            if getattr(self, "_owner_prompt_window", None) is window:
                self._owner_prompt_window = None
            try:
                window.grab_release()
            except Exception:
                pass
            try:
                window.destroy()
            except Exception:
                pass

        cancel = self._button(
            actions,
            role="outline",
            text=self._tr("common.cancel"),
            width=96,
            height=30,
            corner_radius=8,
            font=_font("body", 9, "bold"),
            command=lambda: close(False),
        )
        cancel.pack(side="right", padx=(6, 0))
        ok = self._button(
            actions,
            role="primary",
            text=self._tr("owner.prompt.renewal_confirm"),
            width=120,
            height=30,
            corner_radius=8,
            font=_font("body", 9, "bold"),
            command=lambda: close(True),
        )
        ok.pack(side="right")
        try:
            window.protocol("WM_DELETE_WINDOW", lambda: close(False))
        except Exception:
            pass
        try:
            window.grab_set()
            window.wait_window()
        except Exception:
            pass
        return result["value"]

    def open_setup_check(self):
        """Open the guided setup checklist; called once on a fresh install."""
        if self._closed:
            return
        window, close, content, footer, colors = self._open_dialog(
            "_setup_window", "setup", 700, 580, 620, 500
        )
        if window is None:
            return
        self._setup_rows = {}
        self._setup_repair_keys = {}
        self._setup_status_lbl = ctk.CTkLabel(
            content,
            text="",
            text_color=colors["muted"],
            font=_font("body", 10, "bold"),
            wraplength=510,
            justify="left",
            anchor="w",
            height=16,
        )
        self._setup_status_lbl.pack(fill="x", pady=(0, 10))

        rows_frame = ctk.CTkFrame(content, fg_color="transparent")
        rows_frame.pack(fill="both", expand=True)
        for check_id in health.CHECK_IDS:
            row = ctk.CTkFrame(
                rows_frame,
                corner_radius=12,
                border_width=1,
                border_color=colors["line"],
                fg_color=colors["surface"],
            )
            row.pack(fill="x", pady=3)
            name = ctk.CTkLabel(
                row,
                text=self._tr("setup.check." + check_id),
                text_color=colors["text"],
                font=_font("body", 10, "bold"),
                width=140,
                anchor="w",
                height=18,
            )
            name.pack(side="left", padx=(14, 8), pady=(9, 9))
            repair = self._button(
                row,
                role="outline",
                text=self._tr("setup.repair"),
                width=self._stable_button_width("setup.repair", minimum=80, padding=22),
                height=28,
                corner_radius=8,
                font=_font("body", 9, "bold"),
                command=lambda name=check_id: self._run_setup_repair(
                    self._setup_repair_keys.get(name, name)
                ),
            )
            repair.pack(side="right", padx=(4, 12))
            repair.pack_forget()
            status = ctk.CTkLabel(
                row,
                text="",
                text_color=colors["muted"],
                font=_font("mono", 7, "bold"),
                width=48,
                anchor="e",
                height=16,
            )
            status.pack(side="right", padx=(4, 4))
            detail = ctk.CTkLabel(
                row,
                text="",
                text_color=colors["muted"],
                font=_font("body", 9),
                anchor="w",
                wraplength=185,
                justify="left",
                height=18,
            )
            detail.pack(side="left", fill="x", expand=True, padx=(0, 4))
            self._setup_rows[check_id] = {
                "row": row,
                "detail": detail,
                "status": status,
                "repair": repair,
            }

        actions = ctk.CTkFrame(footer, fg_color="transparent")
        action_buttons = [
            self._dialog_button(
                actions,
                "setup.run",
                self._run_setup_checks,
                role="primary",
                width=124,
                height=32,
                font=_font("display", 9, "bold"),
            ),
            self._dialog_button(
                actions,
                "setup.repair.clear_locks",
                lambda: self._run_setup_repair("clear_locks"),
                width=132,
                height=32,
            ),
            self._dialog_button(
                actions,
                "setup.open_data",
                lambda: self._run_setup_repair("open_data_dir"),
                width=124,
                height=32,
            ),
        ]
        close_button = self._dialog_button(
            footer, "common.close", close, width=76, height=32
        )
        self._fit_dialog_footer(footer, actions, action_buttons, close_button)

        if not self._onboarded:
            self._onboarded = True
            self.settings["onboarded"] = True
            self._save_settings_now()
        self._run_setup_checks()

    def _run_setup_checks(self):
        try:
            self._setup_status_lbl.configure(
                text=self._tr("setup.running"), text_color=ui.text_color("info", self.appearance)
            )
        except (tk.TclError, AttributeError):
            pass

        def worker():
            try:
                report = health.check_report()
            except Exception as exc:  # a diagnostic must never crash the UI
                report = {"checks": [], "status": "unknown", "repairable": 0, "error": str(exc)}
            schedule_ui(self, self._show_setup_report, report)

        threading.Thread(target=worker, daemon=True).start()

    def _show_setup_report(self, report):
        if self._closed:
            return
        self._next_step_setup_report = report
        self._refresh_next_step()
        if self._setup_window is None:
            return
        checks = report.get("checks") or []
        color_roles = {
            "ok": "success",
            "warn": "warn",
            "fail": "danger",
            "unknown": "muted",
        }
        for check in checks:
            row = self._setup_rows.get(check.get("id"))
            if not row:
                continue
            self._setup_repair_keys[check.get("id")] = (
                check.get("repair") or check.get("id")
            )
            color = ui.text_color(
                color_roles.get(str(check.get("status")), "muted"), self.appearance
            )
            try:
                row["status"].configure(
                    text=self._tr("setup.status." + str(check.get("status", "unknown"))),
                    text_color=color,
                )
                row["detail"].configure(text=check.get("detail") or "")
                if check.get("repair"):
                    repair_label = self._tr("setup.repair." + check["repair"])
                    row["repair"].configure(
                        text=repair_label,
                        width=self._stable_button_width(
                            "setup.repair." + check["repair"],
                            minimum=80,
                            padding=22,
                        ),
                    )
                    if not row["repair"].winfo_manager():
                        row["repair"].pack(side="right", padx=8)
                else:
                    row["repair"].pack_forget()
            except tk.TclError:
                pass
        overall = report.get("status", "unknown")
        try:
            self._setup_status_lbl.configure(
                text=self._tr("setup.all_ok" if overall == "ok" else "setup.problems"),
                text_color=ui.text_color("success" if overall == "ok" else "warn", self.appearance),
            )
        except (tk.TclError, AttributeError):
            pass
        self.append_log(f"[SETUP] {health.summarise(report)}")

    def _run_setup_repair(self, name):
        if name == "clear_locks" and self.bot.engine_alive:
            tk_messagebox.showinfo(
                self._tr("setup.repair.clear_locks"),
                self._tr("setup.repair.clear_locks_busy"),
            )
            return
        try:
            self._setup_status_lbl.configure(text=self._tr("setup.running"))
        except (tk.TclError, AttributeError):
            pass

        def worker():
            ok, detail = health.run_repair(name, self.append_log)
            schedule_ui(self, self._setup_repair_done, ok, detail)

        threading.Thread(target=worker, daemon=True).start()

    def _setup_repair_done(self, ok, detail):
        if self._closed:
            return
        message = self._tr("setup.repaired" if ok else "setup.repair_failed", detail=detail)
        self.append_log(f"[SETUP] {message}")
        try:
            self._setup_status_lbl.configure(
                text=message, text_color=ui.text_color("success" if ok else "danger", self.appearance)
            )
        except (tk.TclError, AttributeError):
            pass
        self._next_step_setup_report = None
        self._refresh_next_step()
        self._run_setup_checks()

    # -- preferences -----------------------------------------------------
    def open_preferences(self):
        if getattr(self, "pages", None) is not None:
            self.show_page("settings")
            self._sync_rhythm_buttons()
            self._update_auto_start_label()
            return
        window, close, container, footer, colors = self._open_dialog(
            "_prefs_window", "prefs", 640, 740, 560, 620
        )
        if window is None:
            return

        def option_row(key, values, current, command):
            row = ctk.CTkFrame(
                container,
                fg_color=colors["surface"],
                corner_radius=12,
                border_width=1,
                border_color=colors["line"],
            )
            row.pack(fill="x", pady=3)
            ctk.CTkLabel(
                row,
                text=self._tr(key),
                text_color=colors["text"],
                font=_font("body", 10, "bold"),
                height=18,
            ).pack(side="left", padx=(14, 8), pady=9)
            menu = ctk.CTkOptionMenu(
                row,
                values=values,
                width=180,
                height=28,
                corner_radius=8,
                font=_font("body", 10),
                dropdown_font=_font("body", 10),
                fg_color=colors["surface_2"],
                button_color=colors["surface_2"],
                button_hover_color=colors["soft"],
                text_color=colors["text"],
                dropdown_fg_color=colors["surface"],
                dropdown_hover_color=colors["soft"],
                dropdown_text_color=colors["text"],
                command=command,
            )
            menu.set(current)
            menu.pack(side="right", padx=(8, 12), pady=6)
            return menu

        language_names = [self._tr("prefs.language.auto"), self._tr("prefs.language.en"), self._tr("prefs.language.fr")]
        language_values = {
            self._tr("prefs.language.auto"): "auto",
            self._tr("prefs.language.en"): "en",
            self._tr("prefs.language.fr"): "fr",
        }
        option_row(
            "prefs.language",
            language_names,
            self._tr("prefs.language." + self.settings["language"]),
            lambda value: self.set_language_choice(language_values.get(value, "auto")),
        )

        appearance_names = [
            self._tr("prefs.appearance.system"),
            self._tr("prefs.appearance.light"),
            self._tr("prefs.appearance.dark"),
        ]
        option_row(
            "prefs.appearance",
            appearance_names,
            self._tr("prefs.appearance." + self.settings.get("appearance", "system")),
            self.on_appearance_change,
        )

        channel_names = [self._tr("prefs.channel.stable"), self._tr("prefs.channel.beta")]
        option_row(
            "prefs.channel",
            channel_names,
            self._tr("prefs.channel." + self.settings["channel"]),
            self.on_channel_change,
        )

        source_head = ctk.CTkFrame(container, fg_color="transparent")
        source_head.pack(fill="x", pady=(8, 0))
        ctk.CTkLabel(
            source_head,
            text=self._tr("prefs.update_source"),
            text_color=colors["text"],
            font=_font("body", 10, "bold"),
            height=16,
        ).pack(anchor="w")
        source_row = ctk.CTkFrame(container, fg_color="transparent")
        source_row.pack(fill="x", pady=(3, 0))
        self._update_source_entry = ctk.CTkEntry(
            source_row,
            placeholder_text="https://...",
            height=32,
            corner_radius=ui.INPUT_RADIUS,
            border_width=1,
            border_color=colors["line"],
            fg_color=colors["surface"],
            text_color=colors["text"],
            placeholder_text_color=colors["faint"],
            font=_font("mono", 9),
        )
        self._update_source_entry.pack(side="left", fill="x", expand=True, padx=(0, 6))
        if self.settings.get("update_url"):
            self._update_source_entry.insert(0, self.settings["update_url"])
        ui.describe_widget(
            self._update_source_entry,
            self._tr("prefs.update_source"),
            self._tr("prefs.update_source_hint"),
        )
        self._static(
            self._button(
                source_row,
                role="primary",
                text="",
                width=84,
                height=32,
                corner_radius=ui.BUTTON_RADIUS,
                font=_font("display", 9, "bold"),
                command=self.on_update_source_change,
            ),
            "prefs.update_source_apply",
        ).pack(side="right")
        ctk.CTkLabel(
            container,
            text=self._tr("prefs.update_source_hint"),
            text_color=colors["muted"],
            font=_font("body", 9),
            wraplength=460,
            justify="left",
            anchor="w",
            height=16,
        ).pack(anchor="w", pady=(3, 0))
        self._prefs_source_lbl = ctk.CTkLabel(
            container,
            text="",
            text_color=colors["ok"],
            font=_font("mono", 8),
            anchor="w",
            height=14,
        )
        self._prefs_source_lbl.pack(anchor="w")

        def add_switch(attribute, setting_key, pad_y):
            label = self._tr("prefs." + setting_key)
            switch = ctk.CTkSwitch(
                container,
                text=label,
                font=_font("body", 10, "bold"),
                text_color=colors["text"],
                fg_color=colors["track"],
                progress_color=colors["accent"],
                button_color=colors["text"],
                button_hover_color=colors["text"],
                corner_radius=9,
                border_width=0,
                command=lambda: self.on_preferences_toggle(),
            )
            if self.settings[setting_key]:
                switch.select()
            switch.pack(anchor="w", pady=pad_y)
            setattr(self, attribute, switch)
            ui.describe_widget(switch, label, label)

        add_switch("_notifications_switch", "notifications", (8, 2))
        add_switch("_reduce_motion_switch", "reduce_motion", (2, 2))
        add_switch("_auto_start_switch", "auto_start", (2, 2))

        ctk.CTkLabel(
            container,
            text=self._tr("prefs.data_path", path=config.DATA_DIR),
            text_color=colors["muted"],
            font=_font("body", 9),
            wraplength=500,
            justify="left",
            anchor="w",
            height=16,
        ).pack(anchor="w", pady=(8, 1))
        ctk.CTkLabel(
            container,
            text=self._tr("prefs.auto_save"),
            text_color=colors["faint"],
            font=_font("mono", 7),
            anchor="w",
            height=12,
        ).pack(anchor="w", pady=(0, 2))

        actions = ctk.CTkFrame(footer, fg_color="transparent")
        support_command = (
            getattr(self, "create_support_report", None)
            or getattr(self, "export_support_bundle", None)
            or (lambda: None)
        )
        analyzer_command = getattr(self, "analyze_current_page", lambda: None)
        action_rows = (
            ("prefs.history", self.open_history),
            ("prefs.setup", self.open_setup_check),
            ("prefs.devices", self.open_devices),
            ("prefs.restart", self.restart_engine),
            ("prefs.click_test", self.test_validation_click),
            ("prefs.analyze_page", analyzer_command),
            ("prefs.rollback", self.rollback_app),
            ("prefs.about", self.show_about),
            ("prefs.support_report", support_command),
            ("prefs.open_data", lambda: self._run_setup_repair("open_data_dir")),
        )
        action_buttons = [
            self._dialog_button(
                actions,
                key,
                command,
                width=max(124, self._stable_button_width(key, minimum=124, padding=24)),
                height=30,
            )
            for key, command in action_rows
        ]
        close_button = self._dialog_button(
            footer, "common.close", close, width=76, height=30
        )
        self._fit_dialog_footer(footer, actions, action_buttons, close_button)

    # -- devices ---------------------------------------------------------
    def open_devices(self):
        """Show the computers registered on this licence."""
        window, close, container, footer, colors = self._open_dialog(
            "_devices_window", "devices", 560, 520, 480, 420
        )
        if window is None:
            return
        self._devices_rows = ctk.CTkFrame(container, fg_color="transparent")
        self._devices_rows.pack(fill="both", expand=True)
        self._devices_status = ctk.CTkLabel(
            container,
            text="",
            text_color=colors["muted"],
            font=_font("body", 9),
            anchor="w",
            justify="left",
            wraplength=480,
        )
        self._devices_status.pack(fill="x", pady=(6, 0))
        self._dialog_button(footer, "common.close", close, width=76, height=30).pack(
            side="right"
        )
        self._load_devices()

    def _load_devices(self):
        frame = getattr(self, "_devices_rows", None)
        if frame is None:
            return
        for child in frame.winfo_children():
            child.destroy()
        try:
            self._devices_status.configure(text=i18n.t("devices.subtitle"))
        except (tk.TclError, AttributeError):
            pass

        def worker():
            try:
                devices, limit = list_devices(
                    self.supabase,
                    self.username,
                    self.license_key,
                    candidate_hwids()[0],
                )
            except Exception as exc:
                config.emit(f"[!] Device list failed: {exc}")
                schedule_ui(self, self._devices_failed)
            else:
                schedule_ui(self, self._show_devices, devices, limit)

        threading.Thread(target=worker, daemon=True).start()

    def _devices_failed(self):
        try:
            self._devices_status.configure(text=i18n.t("devices.load_failed"))
        except (tk.TclError, AttributeError):
            pass

    def _show_devices(self, devices, limit):
        frame = getattr(self, "_devices_rows", None)
        if frame is None:
            return
        try:
            if not frame.winfo_exists():
                return
        except tk.TclError:
            return
        for child in frame.winfo_children():
            child.destroy()
        colors = ui.dashboard_style(self.appearance)
        if not devices:
            ctk.CTkLabel(
                frame,
                text=i18n.t("devices.empty"),
                text_color=colors["muted"],
                font=_font("body", 10),
                anchor="w",
            ).pack(anchor="w", pady=10)
        for device in devices:
            self._device_row(frame, device, colors)
        try:
            self._devices_status.configure(
                text=i18n.t(
                    "devices.slots",
                    used=len(devices),
                    limit=limit or len(devices),
                )
            )
        except (tk.TclError, AttributeError):
            pass

    def _device_row(self, parent, device, colors):
        """One registered computer: name, last seen time and a Remove button."""
        row = ctk.CTkFrame(
            parent,
            fg_color=colors["surface"],
            corner_radius=ui.CARD_RADIUS,
            border_width=1,
            border_color=colors["line"],
        )
        row.pack(fill="x", pady=4)
        text = ctk.CTkFrame(row, fg_color="transparent")
        text.pack(side="left", fill="x", expand=True, padx=14, pady=10)
        name = str(device.get("name") or "").strip() or i18n.t("devices.current")
        if device.get("current"):
            name = f"{name} · {i18n.t('devices.current')}"
        ctk.CTkLabel(
            text,
            text=name,
            text_color=colors["text"],
            font=_font("body", 10, "bold"),
            anchor="w",
        ).pack(fill="x")
        ctk.CTkLabel(
            text,
            text=i18n.t("devices.last_seen", when=_format_last_seen(device.get("last_seen"))),
            text_color=colors["muted"],
            font=_font("mono", 8),
            anchor="w",
        ).pack(fill="x", pady=(2, 0))
        remove_btn = self._button(
            row,
            role="ghost",
            text=i18n.t("devices.remove"),
            width=84,
            height=28,
            corner_radius=ui.BUTTON_RADIUS,
            font=_font("body", 8),
            command=lambda item=device: self._remove_device(item),
        )
        remove_btn.pack(side="right", padx=(0, 10))
        if device.get("running"):
            ctk.CTkLabel(
                row,
                text=i18n.t("devices.running"),
                text_color=ui.text_color("success", self.appearance),
                font=_font("mono", 8, "bold"),
            ).pack(side="right", padx=(0, 8))

    def _remove_device(self, device):
        name = str(device.get("name") or "").strip() or i18n.t("devices.current")
        if not tk_messagebox.askyesno(
            i18n.t("devices.title"), i18n.t("devices.remove_confirm", name=name)
        ):
            return
        device_id = device.get("id")
        if device_id is None:
            return

        def worker():
            try:
                ok = remove_device(
                    self.supabase,
                    self.username,
                    self.license_key,
                    candidate_hwids()[0],
                    device_id,
                )
            except Exception as exc:
                config.emit(f"[!] Device removal failed: {exc}")
                ok = False
            schedule_ui(self, self._device_removed, ok)

        threading.Thread(target=worker, daemon=True).start()

    def _device_removed(self, ok):
        try:
            self._devices_status.configure(
                text=i18n.t("devices.removed" if ok else "devices.remove_failed")
            )
        except (tk.TclError, AttributeError):
            pass
        if ok:
            self._load_devices()

    def on_channel_change(self, display):
        channel = "beta" if display == self._tr("prefs.channel.beta") else "stable"
        self.settings["channel"] = channel
        self._save_settings_now()
        self.append_log(f"[UPDATE] Channel: {channel}.")

    def on_appearance_change(self, display):
        values = {
            self._tr("prefs.appearance.system"): "system",
            self._tr("prefs.appearance.light"): "light",
            self._tr("prefs.appearance.dark"): "dark",
        }
        choice = values.get(display, "system")
        self.settings["appearance"] = choice
        try:
            ctk.set_appearance_mode(choice)
        except Exception:
            pass
        self.appearance = ui.resolve_appearance(choice, is_mac=IS_MAC)
        self._save_settings_now()
        self._apply_appearance()
        self.append_log(f"[APPEARANCE] Mode: {choice}.")
        self._schedule_dialog_retheme()

    def _schedule_dialog_retheme(self):
        """Rebuild any open Night Orbit dialog after a palette change."""
        if any(
            getattr(self, attr, None) is not None
            for attr in ("_prefs_window", "_history_window", "_setup_window")
        ):
            try:
                self.after(10, self._reopen_dialogs_for_appearance)
            except (tk.TclError, AttributeError):
                pass

    def _take_open_dialog_openers(self):
        """Close open dialogs and return the callbacks that rebuild them."""
        openers = []
        for attr, opener in (
            ("_prefs_window", self.open_preferences),
            ("_history_window", self.open_history),
            ("_setup_window", self.open_setup_check),
        ):
            window = getattr(self, attr, None)
            if window is None:
                continue
            setattr(self, attr, None)
            try:
                if window.winfo_exists():
                    window.destroy()
            except (tk.TclError, AttributeError):
                pass
            openers.append(opener)
        return openers

    def _reopen_dialogs_for_appearance(self):
        if getattr(self, "_closed", False):
            return
        for opener in self._take_open_dialog_openers():
            try:
                opener()
            except tk.TclError:
                pass

    def on_preferences_toggle(self):
        previous_auto_start = bool(self.settings.get("auto_start", False))
        self.settings["notifications"] = bool(self._notifications_switch.get())
        self.settings["reduce_motion"] = bool(self._reduce_motion_switch.get())
        auto_start_switch = getattr(self, "_auto_start_switch", None)
        if auto_start_switch is not None:
            self.settings["auto_start"] = bool(auto_start_switch.get())
        guard_switch = getattr(self, "_stop_guard_switch", None)
        if guard_switch is not None:
            self.settings["stop_on_missing_answer"] = bool(guard_switch.get())
        self._save_settings_now()
        guard_sync = getattr(self, "_sync_answer_guard", None)
        if callable(guard_sync):
            guard_sync()
        updater = getattr(self, "_update_auto_start_label", None)
        if callable(updater):
            updater()
        if (
            auto_start_switch is not None
            and bool(self.settings.get("auto_start", False)) != previous_auto_start
        ):
            self._apply_auto_start(bool(self.settings.get("auto_start", False)))

    def _update_auto_start_label(self):
        planner_login = getattr(self, "planner_login_switch", None)
        if planner_login is not None:
            try:
                if getattr(self, "settings", {}).get("auto_start"):
                    planner_login.select()
                else:
                    planner_login.deselect()
            except (tk.TclError, AttributeError):
                pass
        label = getattr(self, "auto_start_status_lbl", None)
        if label is None:
            return
        key = (
            "settings.auto_start_on"
            if self.settings.get("auto_start")
            else "settings.auto_start_off"
        )
        try:
            label.configure(text=self._tr(key))
        except (tk.TclError, AttributeError):
            pass

    def _apply_auto_start(self, enabled):
        """Apply the 24-7 login hook and report the result in plain words."""
        try:
            ok, detail = keepalive.apply_start_at_login(enabled)
        except Exception as exc:
            ok, detail = False, str(exc)
        if ok:
            key = (
                "keepalive.log.login_hook_enabled"
                if enabled
                else "keepalive.log.login_hook_disabled"
            )
            self.append_log(self._tr(key))
        else:
            self.append_log(self._tr("keepalive.log.login_hook_failed", detail=detail))

    def on_update_source_change(self):
        """Save the optional Gist/HTTPS manifest; an invalid value is refused."""
        value = self._update_source_entry.get().strip()
        if value and not value.lower().startswith("https://"):
            try:
                tk_messagebox.showwarning(
                    self._tr("prefs.update_source"),
                    self._tr("prefs.update_source_invalid"),
                )
            except (tk.TclError, RuntimeError):
                pass
            return
        self.settings["update_url"] = value
        self._save_settings_now()
        try:
            self._prefs_source_lbl.configure(text=self._tr("prefs.update_source_saved"))
        except (tk.TclError, AttributeError):
            pass
        self.append_log(f"[UPDATE] Source: {value or 'default'}")

    # -- batch history ---------------------------------------------------
    def _licence_state(self):
        if getattr(self, "_licence_invalid", False):
            return "invalid"
        return "valid" if getattr(self.bot, "authorized_email", "") else "unknown"

    def _record_batch_history(self, status, payload=None, account=None):
        """Write one small history line for a finished or stopped batch."""
        payload = payload or {}
        bot = self.bot
        if account is None:
            if getattr(self, "_multi_enabled", False):
                number = getattr(bot, "account_number", 1) or 1
                account = str(number)
            else:
                account = ""
        duration = payload.get("duration")
        if duration is None:
            started = getattr(bot, "_progress_started_at", None)
            duration = max(0, int(time.monotonic() - started)) if started else 0
        score = payload.get("score")
        if score is None:
            score = progress.score_percentage(
                getattr(bot, "score_correct", 0),
                getattr(bot, "score_total", 0),
                getattr(bot, "score_available", False),
            )
        activity = payload.get("activity")
        if not activity:
            try:
                activity = bot._activity_name()
            except Exception:
                activity = ""
        history.record_batch(
            config.HISTORY_PATH,
            target=payload.get("target", getattr(bot, "target_activities", 0)),
            completed=payload.get("completed", getattr(bot, "completed_activities", 0)),
            minutes=payload.get("minutes", getattr(bot, "time_per_activity_mins", 15)),
            accuracy=payload.get("accuracy", getattr(bot, "target_accuracy", 85)),
            status=status,
            answers=payload.get("answers", getattr(bot, "answers_given", 0)),
            score=score,
            duration=duration,
            restarts=payload.get("restarts", getattr(bot, "restart_count", 0)),
            licence_state=payload.get("licence_state", self._licence_state()),
            batch_id=payload.get("batch_id", getattr(bot, "batch_id", "")),
            activity=activity,
            account=account,
        )

    def open_history(self):
        if getattr(self, "pages", None) is not None:
            self.show_page("history")
            self._refresh_history_window()
            return
        window, close, container, footer, colors = self._open_dialog(
            "_history_window", "history", 800, 680, 640, 540
        )
        if window is None:
            self._refresh_history_window()
            return
        self._history_colors = colors
        self._history_series = []
        self._history_summary_lbl = ctk.CTkLabel(
            container,
            text="",
            text_color=colors["muted"],
            font=_font("body", 9),
            anchor="w",
            justify="left",
            wraplength=700,
        )
        self._history_summary_lbl.pack(anchor="w", pady=(0, 4))

        totals_row = ctk.CTkFrame(container, fg_color="transparent")
        totals_row.pack(fill="x", pady=(0, 8))
        self._history_today_lbl = ctk.CTkLabel(
            totals_row,
            text="",
            text_color=colors["text"],
            font=_font("body", 9, "bold"),
            anchor="w",
        )
        self._history_today_lbl.pack(side="left")
        self._history_week_lbl = ctk.CTkLabel(
            totals_row,
            text="",
            text_color=colors["muted"],
            font=_font("body", 9),
            anchor="e",
        )
        self._history_week_lbl.pack(side="right")

        charts = ctk.CTkFrame(container, fg_color="transparent")
        charts.pack(fill="x", pady=(0, 8))
        chart_specs = (
            ("_history_time_canvas", "history.time_chart"),
            ("_history_score_canvas", "history.score_chart"),
        )
        for index, (attribute, title_key) in enumerate(chart_specs):
            card = ctk.CTkFrame(
                charts,
                corner_radius=12,
                border_width=1,
                border_color=colors["line"],
                fg_color=colors["surface"],
            )
            card.pack(
                side="left",
                fill="both",
                expand=True,
                padx=(0, 6) if index == 0 else (6, 0),
            )
            title = ctk.CTkLabel(
                card,
                text=self._tr(title_key),
                text_color=colors["muted"],
                font=_font("mono", 8, "bold"),
                anchor="w",
            )
            title.pack(anchor="w", padx=10, pady=(8, 0))
            canvas_factory = getattr(self, "_history_canvas", None)
            canvas = (
                canvas_factory(card, colors)
                if callable(canvas_factory)
                else ctk.CTkFrame(card, fg_color=colors["log_bg"], height=110)
            )
            canvas.pack(fill="both", expand=True, padx=8, pady=(4, 8))
            try:
                canvas.bind("<Configure>", lambda event: self._draw_history_charts())
            except (tk.TclError, AttributeError):
                pass
            setattr(self, attribute, canvas)

        self._history_box = ctk.CTkTextbox(
            container,
            corner_radius=ui.LOG_RADIUS,
            border_width=0,
            fg_color=colors["log_bg"],
            text_color=colors["log_text"],
            font=_font("mono", 9),
            scrollbar_button_color=colors["scrollbar"],
            scrollbar_button_hover_color=colors["scrollbar"],
        )
        self._history_box.pack(fill="both", expand=True, pady=(0, 8))
        self._history_box.configure(state="disabled")
        ui.describe_widget(
            self._history_box, self._tr("a11y.history"), self._tr("a11y.history")
        )
        actions = ctk.CTkFrame(footer, fg_color="transparent")
        action_buttons = [
            self._dialog_button(
                actions,
                "history.export",
                self.export_history,
                role="primary",
                width=140,
                height=32,
                font=_font("display", 9, "bold"),
            ),
            self._dialog_button(
                actions,
                "history.clear",
                self.clear_history,
                role="secondary_danger",
                width=140,
                height=32,
            ),
        ]
        close_button = self._dialog_button(
            footer, "common.close", close, width=140, height=32
        )
        self._fit_dialog_footer(footer, actions, action_buttons, close_button)
        self._refresh_history_window()

    def _history_canvas(self, parent, colors, height=110):
        """Use a Tk canvas when available, with a quiet frame fallback for tests."""
        try:
            canvas = tk.Canvas(
                parent,
                background=colors["log_bg"],
                highlightthickness=0,
                borderwidth=0,
                height=height,
            )
            if not hasattr(canvas, "create_line"):
                raise AttributeError("canvas unavailable")
            return canvas
        except (tk.TclError, AttributeError, TypeError):
            return ctk.CTkFrame(parent, fg_color=colors["log_bg"], height=height)

    def _draw_history_charts(self):
        """Paint the two small charts with Tk canvas primitives."""
        series = getattr(self, "_history_series", [])
        colors = getattr(self, "_history_colors", None)
        if colors is None:
            return
        for attribute, kind in (
            ("_history_time_canvas", "time"),
            ("_history_score_canvas", "score"),
        ):
            canvas = getattr(self, attribute, None)
            if canvas is None or not hasattr(canvas, "create_line"):
                continue
            try:
                width = int(canvas.winfo_width())
                height = int(canvas.winfo_height())
                if width <= 1:
                    width = int(canvas.cget("width") or 320)
                if height <= 1:
                    height = 110
                canvas.delete("all")
                plot_h = max(20, height - 16)
                for fraction in (0.25, 0.5, 0.75):
                    y = plot_h * fraction
                    canvas.create_line(
                        0, y, width, y, fill=colors["line"], dash=(2, 4)
                    )
                if kind == "time":
                    values = [entry["seconds"] / 60 for entry in series]
                    rects = history.bar_rects(values, width, plot_h, gap=3)
                    for rect in rects:
                        if rect is None:
                            continue
                        x0, y0, x1, y1 = rect
                        canvas.create_rectangle(
                            x0, y0, x1, y1, fill=colors["accent"], outline=""
                        )
                    if not any(value > 0 for value in values):
                        canvas.create_text(
                            width / 2,
                            plot_h / 2,
                            text=self._tr("history.no_time"),
                            fill=colors["muted"],
                            font=("TkDefaultFont", 8),
                        )
                else:
                    values = [entry["score"] for entry in series]
                    points = history.chart_points(values, width, plot_h, padding=8)
                    for index in range(1, len(points)):
                        start, end = points[index - 1], points[index]
                        if start is None or end is None:
                            continue
                        canvas.create_line(
                            start[0], start[1], end[0], end[1],
                            fill=colors["sky"], width=2,
                        )
                    for point in points:
                        if point is None:
                            continue
                        canvas.create_oval(
                            point[0] - 2, point[1] - 2, point[0] + 2, point[1] + 2,
                            fill=colors["sky"], outline="",
                        )
                    if not any(value is not None for value in values):
                        canvas.create_text(
                            width / 2,
                            plot_h / 2,
                            text=self._tr("history.no_scores"),
                            fill=colors["muted"],
                            font=("TkDefaultFont", 8),
                        )
                if series:
                    step = max(1, len(series) // 4)
                    for index, entry in enumerate(series):
                        if index % step and index != len(series) - 1:
                            continue
                        x = (index + 0.5) * width / len(series)
                        canvas.create_text(
                            x,
                            height - 1,
                            text=entry["date"].strftime("%d/%m"),
                            anchor="s",
                            fill=colors["muted"],
                            font=("TkDefaultFont", 7),
                        )
            except (tk.TclError, AttributeError, TypeError, ValueError):
                continue

    def _sync_answer_guard(self):
        """Copy the Stop, do not skip setting to both engine controllers."""
        enabled = bool(self.settings.get("stop_on_missing_answer", True))
        for bot in (getattr(self, "bot", None), getattr(self, "_multi_bot", None)):
            if bot is not None:
                try:
                    bot.stop_on_missing_answer = enabled
                except Exception:
                    pass

    def _build_summary_card(self, colors, parent):
        """Build the hidden post-batch summary card on the Console page."""
        self.summary_card = ctk.CTkFrame(
            parent,
            fg_color=colors["surface"],
            border_width=1,
            border_color=colors["line"],
            corner_radius=12,
        )
        inner = ctk.CTkFrame(self.summary_card, fg_color="transparent")
        inner.pack(fill="x", padx=16, pady=14)
        self._static(
            ctk.CTkLabel(
                inner,
                text="",
                text_color=colors["muted"],
                font=_font("mono", 8, "bold"),
                anchor="w",
            ),
            "summary.kicker",
        ).pack(anchor="w")
        self.summary_title_lbl = ctk.CTkLabel(
            inner,
            text="",
            text_color=colors["text"],
            font=_font("display", 16, "bold"),
            anchor="w",
            justify="left",
        )
        self.summary_title_lbl.pack(anchor="w", pady=(4, 0))
        self.summary_stats_lbl = ctk.CTkLabel(
            inner,
            text="",
            text_color=colors["muted"],
            font=_font("body", 9),
            anchor="w",
            justify="left",
            wraplength=420,
        )
        self.summary_stats_lbl.pack(anchor="w", pady=(4, 0))
        actions = ctk.CTkFrame(inner, fg_color="transparent")
        actions.pack(anchor="w", pady=(10, 0))
        self.summary_history_btn = self._static(
            self._button(
                actions,
                role="outline",
                text="",
                width=150,
                height=34,
                corner_radius=10,
                font=_font("body", 9, "bold"),
                command=lambda: getattr(self, "open_history")(),
            ),
            "summary.history",
        )
        self.summary_history_btn.pack(side="left", padx=(0, 8))
        self.summary_again_btn = self._static(
            self._button(
                actions,
                role="primary",
                text="",
                width=180,
                height=34,
                corner_radius=10,
                font=_font("body", 9, "bold"),
                command=lambda: getattr(self, "start_bot")(),
            ),
            "summary.again",
        )
        self.summary_again_btn.pack(side="left")

    def _show_batch_summary(self, status, payload=None):
        """Fill and show the post-batch summary card."""
        payload = payload or {}
        bot = getattr(self, "bot", None)
        completed = payload.get("completed", getattr(bot, "completed_activities", 0))
        target = payload.get("target", getattr(bot, "target_activities", 0))
        answers = payload.get("answers", getattr(bot, "answers_given", 0))
        score = payload.get("score")
        if score is None:
            score = progress.score_percentage(
                getattr(bot, "score_correct", 0),
                getattr(bot, "score_total", 0),
                getattr(bot, "score_available", False),
            )
        duration = payload.get("duration")
        if duration is None:
            started = getattr(bot, "_progress_started_at", None)
            duration = max(0, int(time.monotonic() - started)) if started else 0
        reason = str(payload.get("reason") or status or "stopped")
        title_key = (
            "summary.title.completed" if status == "completed" else "summary.title.stopped"
        )
        reason_key = (
            "summary.reason." + reason
            if reason in ("completed", "stopped", "answer", "validation", "selector")
            else "summary.reason.other"
        )
        score_text = f"{score}%" if score is not None else "—"
        self._last_batch_summary = {
            "status": status,
            "completed": completed,
            "target": target,
            "answers": answers,
            "score": score,
            "duration": duration,
            "reason": reason,
        }
        labels = (
            ("summary_title_lbl", self._tr(title_key)),
            (
                "summary_stats_lbl",
                self._tr(
                    "summary.stats",
                    completed=completed,
                    target=target,
                    answers=answers,
                    score=score_text,
                    duration=ui.format_duration(duration),
                    reason=self._tr(reason_key),
                ),
            ),
        )
        for attribute, text in labels:
            label = getattr(self, attribute, None)
            if label is None:
                continue
            try:
                label.configure(text=text)
            except (tk.TclError, AttributeError):
                pass
        card = getattr(self, "summary_card", None)
        if card is not None:
            try:
                if not card.winfo_manager():
                    card.pack(fill="x")
            except (tk.TclError, AttributeError):
                pass

    def _history_entries(self):
        """Load the JSONL history, migrating the old JSON list once."""
        entries = history.load_entries(config.HISTORY_PATH)
        if entries:
            return entries
        legacy_path = getattr(config, "LEGACY_HISTORY_PATH", "")
        legacy = history.load_entries(legacy_path) if legacy_path else []
        if not legacy:
            return []
        for entry in reversed(legacy):
            history.record_entry(config.HISTORY_PATH, entry)
        return history.load_entries(config.HISTORY_PATH) or legacy

    def _refresh_history_window(self):
        if getattr(self, "history_page", None) is not None:
            self._refresh_history_page()
            return
        if self._history_window is None or not self._history_window.winfo_exists():
            return
        loader = getattr(self, "_history_entries", None)
        all_entries = loader() if callable(loader) else history.load_entries(config.HISTORY_PATH)
        entries = history.filter_entries(
            all_entries, getattr(self, "_history_account_filter", "all")
        )
        totals = history.totals(entries)
        series = history.daily_series(entries, 14)
        self._history_series = series
        try:
            old_totals = history.summary(entries)
            self._history_summary_lbl.configure(
                text=self._tr(
                    "history.summary",
                    batches=old_totals["batches"],
                    activities=old_totals["activities"],
                    minutes=old_totals["minutes"],
                )
            )
            self._history_today_lbl.configure(
                text=self._tr(
                    "history.summary_today",
                    batches=totals["today"]["batches"],
                    answers=totals["today"]["answers"],
                    duration=ui.format_duration(totals["today"]["seconds"]),
                )
            )
            self._history_week_lbl.configure(
                text=self._tr(
                    "history.summary_week",
                    batches=totals["week"]["batches"],
                    answers=totals["week"]["answers"],
                    duration=ui.format_duration(totals["week"]["seconds"]),
                )
            )
            rows = history.recent_entries(entries, 20)
            if not rows:
                text = self._tr("history.empty")
            else:
                lines = []
                for record in rows:
                    moment = str(record["finished_at"])[:16].replace("T", " ")
                    score = (
                        f"{record['score']}%"
                        if record["score"] is not None
                        else self._tr("history.no_score")
                    )
                    marker = ""
                    if record.get("account"):
                        marker = self._tr(
                            "history.account_mark", account=record["account"]
                        )
                    lines.append(
                        marker
                        + self._tr(
                            "history.row2",
                            date=moment,
                            activities=record["activities"],
                            answers=record["answers"],
                            duration=ui.format_duration(record["duration"]),
                            score=score,
                            status=self._tr("history.status." + record["status"]),
                        )
                    )
                text = "\n".join(lines)
            self._history_box.configure(state="normal")
            self._history_box.delete("1.0", "end")
            self._history_box.insert("1.0", text)
            self._history_box.configure(state="disabled")
            draw = getattr(self, "_draw_history_charts", None)
            if callable(draw):
                draw()
        except (tk.TclError, AttributeError):
            pass

    def export_history(self):
        loader = getattr(self, "_history_entries", None)
        records = loader() if callable(loader) else history.load_entries(config.HISTORY_PATH)
        if not records:
            tk_messagebox.showinfo(self._tr("history.title"), self._tr("history.empty"))
            return
        path = filedialog.asksaveasfilename(
            title=self._tr("history.export_title"),
            defaultextension=".csv",
            initialfile="OrbitAutoPilot-history.csv",
            filetypes=[("CSV", "*.csv"), ("All files", "*")],
        )
        if not path:
            return
        try:
            written = history.export_csv(path, records)
        except Exception as exc:
            written = False
            path = f"{path} ({exc})"
        if written:
            self.append_log(f"[HISTORY] Exported {len(records)} batch(es) to {path}")
            tk_messagebox.showinfo(self._tr("history.title"), self._tr("history.exported", path=path))
        else:
            tk_messagebox.showwarning(
                self._tr("history.title"),
                self._tr("history.export_failed", message=path),
            )

    def clear_history(self):
        if not tk_messagebox.askyesno(
            self._tr("history.title"), self._tr("history.confirm_clear")
        ):
            return
        history.clear_history(config.HISTORY_PATH)
        legacy_path = getattr(config, "LEGACY_HISTORY_PATH", "")
        if legacy_path:
            history.clear_history(legacy_path)
        self._refresh_history_window()
        self.append_log(f"[HISTORY] {self._tr('history.cleared')}")

    # -- engine events, notifications and rollback -----------------------
    def on_engine_event(self, name, payload):
        """Called from the engine thread; move the work to the Tk thread."""
        if name in ("batch_complete", "engine_stopped", "engine_paused"):
            report_idle = getattr(self.bot, "report_live_action", None)
            if callable(report_idle):
                try:
                    report_idle(self._tr("live.screen.idle"))
                except Exception:
                    pass

        def apply():
            if self._closed:
                return
            if name == "guard_alert":
                payload_data = payload if isinstance(payload, dict) else {}
                self.bot.running = False
                self.countdown_active = False
                handler = getattr(self, "_cadran_guard_event", None)
                if callable(handler):
                    try:
                        handler(payload_data)
                    except Exception:
                        pass
                reason = str(payload_data.get("reason") or "stuck")
                if reason not in ("logged_out", "stuck", "unknown_popup"):
                    reason = "stuck"
                sender = getattr(self, "_send_notification", None)
                if callable(sender):
                    try:
                        sender(
                            self._tr("cadran.guard." + reason + ".title"),
                            self._tr("cadran.guard." + reason + ".body"),
                            action="guard",
                        )
                    except Exception:
                        pass
                setter = getattr(self, "_set_live_progress_state", None)
                if callable(setter):
                    setter(progress.STATE_PAUSED)
                self._sync_action_buttons()
                self._refresh_next_step()
                return
            if name == "progress":
                planner_recorder = getattr(self, "_planner_record_progress", None)
                if callable(planner_recorder):
                    try:
                        planner_recorder(payload)
                    except Exception:
                        pass
                handler = getattr(self, "_apply_live_progress", None)
                if callable(handler):
                    handler(payload)
                return
            if name == "licence_invalid":
                setter = getattr(self, "_set_live_progress_state", None)
                if callable(setter):
                    setter(progress.STATE_LICENCE_INVALID)
                return
            if name == "batch_complete":
                planner_state = getattr(self, "_planner_state", None)
                planner_on = bool(
                    isinstance(planner_state, dict) and planner_state.get("enabled")
                )
                active = (
                    planner_state.get("active_session")
                    if isinstance(planner_state, dict)
                    else None
                )
                if isinstance(active, dict) and active.get("owned"):
                    self._planner_batch_completed = True
                recorder = getattr(self, "_record_batch_history", None)
                if callable(recorder):
                    recorder("completed", payload)
                else:
                    history.record_batch(
                        config.HISTORY_PATH,
                        target=payload.get("target", 0),
                        completed=payload.get("completed", 0),
                        minutes=payload.get("minutes", self.bot.time_per_activity_mins),
                        accuracy=payload.get("accuracy", self.bot.target_accuracy),
                        status="completed",
                    )
                self._refresh_history_window()
                farm_payload = payload.get("farm") if isinstance(payload, dict) else None
                if farm_payload is not None or getattr(self, "_farm_active", False):
                    self._farm_last_payload = payload if isinstance(payload, dict) else {}
                    self._farm_completed = bool(
                        isinstance(payload, dict)
                        and payload.get("reason") == "farm_reached"
                    )
                    self._farm_running_started = False
                    clearer = getattr(self, "_clear_farm_batch", None)
                    if callable(clearer):
                        clearer()
                self._paused_error = None
                self._saved_engine_error = None
                try:
                    clear_engine_error()
                except Exception:
                    pass
                self._send_notification(
                    self._tr("notify.batch_title"),
                    self._tr(
                        "notify.batch_body",
                        completed=payload.get("completed", 0),
                        target=payload.get("target", 0),
                    ),
                )
                setter = getattr(self, "_set_live_progress_state", None)
                if callable(setter):
                    setter(
                        progress.STATE_FINISHED,
                        {
                            "completed": payload.get("completed", 0),
                            "target": payload.get("target", 0),
                        },
                    )
                self._refresh_next_step()
                self._sync_action_buttons()
                show_summary = getattr(self, "_show_batch_summary", None)
                if callable(show_summary):
                    show_summary("completed", payload)
                if self.settings.get("auto_start") and not planner_on:
                    # 24-7 mode: a finished batch is a planned stop, so close
                    # the app and let the supervisor stop retrying. The planner
                    # keeps the app open so the next free slots can still run.
                    self.exit_code = keepalive.EXIT_BATCH_DONE
                    message = self._tr("keepalive.log.batch_done")
                    try:
                        self.append_log(message)
                    except Exception:
                        config.emit(message)
                    try:
                        self.after(1500, self.on_close)
                    except Exception:
                        pass
            elif name == "engine_stopped":
                self.bot.running = False
                self.countdown_active = False
                if getattr(self, "_farm_active", False) or getattr(
                    self, "_farm_start_requested", False
                ):
                    clearer = getattr(self, "_clear_farm_batch", None)
                    if callable(clearer):
                        clearer()
                    self._farm_completed = False
                    self._farm_running_started = False
                try:
                    stored = read_engine_error()
                except Exception:
                    stored = None
                if stored:
                    self._saved_engine_error = stored
                self._send_notification(
                    self._tr("notify.engine_title"), self._tr("notify.engine_body")
                )
                setter = getattr(self, "_set_live_progress_state", None)
                if callable(setter):
                    setter(progress.STATE_PAUSED)
                self._refresh_next_step()
                self._sync_action_buttons()
                show_summary = getattr(self, "_show_batch_summary", None)
                if callable(show_summary):
                    show_summary("stopped", payload)
                self._start_next_step_setup_check()
            elif name == "engine_paused":
                # The engine stops its own loop on a stuck slide. Sync the
                # buttons so START is enabled again and the user can retry.
                self.bot.running = False
                self.countdown_active = False
                if getattr(self, "_farm_active", False) or getattr(
                    self, "_farm_start_requested", False
                ):
                    clearer = getattr(self, "_clear_farm_batch", None)
                    if callable(clearer):
                        clearer()
                    self._farm_completed = False
                    self._farm_running_started = False
                if payload.get("reason") in ("validation", "answer"):
                    try:
                        slide = int(
                            payload.get("slide")
                            or getattr(self.bot, "current_question", 0)
                            or 0
                        )
                    except (TypeError, ValueError):
                        slide = 0
                    self._paused_error = {
                        "reason": payload.get("reason"),
                        "slide": slide,
                    }
                elif payload.get("reason") == "selector":
                    self._paused_error = {
                        "reason": "selector",
                        "step": payload.get("step", ""),
                        "report": payload.get("report", ""),
                        "screenshot": payload.get("screenshot", ""),
                    }
                setter = getattr(self, "_set_live_progress_state", None)
                if callable(setter):
                    setter(
                        progress.STATE_PAGE_CHANGED
                        if payload.get("reason") == "selector"
                        else progress.STATE_PAUSED
                    )
                self._sync_action_buttons()
                self._refresh_next_step()

        schedule_ui(self, apply)

    def _send_notification(self, title, message, action=None):
        if not self.settings.get("notifications", True):
            return
        if action == "guard":
            target = notify.send_guard_notification
            kwargs = {
                "enabled": True,
                "action_command": notify.focus_command(),
            }
        else:
            target = notify.send_notification
            kwargs = {"enabled": True}
        threading.Thread(
            target=target,
            args=(title, message),
            kwargs=kwargs,
            daemon=True,
        ).start()

    def rollback_app(self):
        """Restore the bundle saved by the last update."""
        if not has_rollback():
            tk_messagebox.showinfo(self._tr("rollback.title"), self._tr("rollback.none"))
            return
        if not tk_messagebox.askyesno(
            self._tr("rollback.title"), self._tr("rollback.confirm")
        ):
            return
        try:
            rollback_update()
        except UpdateError as exc:
            tk_messagebox.showwarning(
                self._tr("rollback.title"), self._tr("rollback.failed", message=str(exc))
            )
            return
        self.append_log("[UPDATE] Rolling back to the previous version.")
        self._force_quit = True
        self.after(300, self.on_close)

    def _open_data_folder(self):
        ok, detail = health.run_repair("open_data_dir", self.append_log)
        if not ok:
            tk_messagebox.showinfo(self._tr("setup.open_data"), detail)

    # -- native menu, diagnostics and updates -----------------------------
    def show_about(self):
        detail = self._tr(
            "about.body",
            app=APP_NAME,
            version=CURRENT_VERSION,
            machine=platform.machine(),
            system=f"{platform.system()} {platform.release()}".strip(),
            data=config.DATA_DIR,
        )
        self.append_log(f"[ABOUT] {APP_NAME} v{CURRENT_VERSION} ({platform.machine()})")
        try:
            tk_messagebox.showinfo(self._tr("about.title", app=APP_NAME), detail)
        except (tk.TclError, RuntimeError):
            pass

    # -- multi self-test and page analyzer --------------------------------
    def _multi_check_line(self, check):
        item = check if isinstance(check, dict) else {}
        params = item.get("params") or {}
        label_key = item.get("label_key") or "multi.check.port"
        label = self._tr(label_key, **params)
        detail_key = item.get("detail_key") or ""
        detail_params = item.get("detail_params") or {}
        if detail_key:
            detail = self._tr(detail_key, **detail_params)
        else:
            detail = str(item.get("detail") or "")
        mark = "PASS" if item.get("ok") else "FAIL"
        return f"[{mark}] {label}" + (f" — {detail}" if detail else "")

    def _multi_report_from_checks(self, checks):
        lines = [self._tr("multi.check.button")]
        lines.extend(self._multi_check_line(check) for check in checks or ())
        return "\n".join(lines)

    def run_multi_self_test(self, repair=True):
        """Run the Mode multi checks and repair safe failures."""
        if getattr(self, "_closed", False):
            return []
        self.append_log(self._tr("multi.check.running"))
        try:
            result = multi_check.run_multi_checks()
        except Exception as exc:
            result = {
                "ok": False,
                "checks": [
                    {
                        "id": "error",
                        "ok": False,
                        "label_key": "multi.check.button",
                        "params": {},
                        "detail": type(exc).__name__,
                        "detail_key": "",
                        "detail_params": {},
                    }
                ],
            }
        if repair and not result.get("ok"):
            try:
                multi_check.repair_multi()
                result = multi_check.run_multi_checks()
            except Exception:
                pass
        self._multi_check_done(result)
        return result.get("checks") or []

    def _multi_check_done(self, result):
        checks = result.get("checks") if isinstance(result, dict) else []
        checks = checks if isinstance(checks, list) else []
        self._multi_check_rows = checks
        self._multi_last_report = self._multi_report_from_checks(checks)
        label = getattr(self, "multi_check_lbl", None)
        if label is not None:
            try:
                colors = getattr(self, "_design_colors", None) or ui.design_b_style()
                label.configure(
                    text=self._multi_last_report,
                    text_color=(
                        colors.get("ok", colors["text"])
                        if isinstance(result, dict) and result.get("ok")
                        else colors.get("danger", colors["text"])
                    ),
                )
            except (tk.TclError, AttributeError):
                pass
        failed = sum(1 for item in checks if not item.get("ok"))
        if failed:
            self.append_log(self._tr("multi.check.problems", count=failed))
        elif checks:
            self.append_log(self._tr("multi.check.all_ok"))
        self._refresh_multi_state()

    def copy_multi_report(self):
        text = str(getattr(self, "_multi_last_report", "") or "")
        if not text:
            text = self._multi_report_from_checks(getattr(self, "_multi_check_rows", []))
        if not text:
            return False
        try:
            self.clipboard_clear()
            self.clipboard_append(text)
            self.update_idletasks()
        except (tk.TclError, AttributeError):
            return False
        self.append_log(self._tr("multi.check.copied"))
        return True

    def _format_analysis_report(self, result):
        data = result if isinstance(result, dict) else {}
        url = str(data.get("url") or "-")
        qtype = str(data.get("question_type") or "-")
        source_raw = str(data.get("options_source") or "none")
        source_key = "analyzer.source." + source_raw
        source = self._tr(source_key)
        if source == source_key:
            source = source_raw
        options = data.get("options") if isinstance(data.get("options"), list) else []
        lines = [
            self._tr("analyzer.report_url", url=url),
            self._tr("analyzer.report_type", qtype=qtype),
            self._tr("analyzer.report_options", count=len(options), source=source),
        ]
        for index, option in enumerate(options, 1):
            item = option if isinstance(option, dict) else {}
            right = self._tr("analyzer.report_right") if item.get("is_right") else ""
            lines.append(
                self._tr(
                    "analyzer.report_option",
                    index=index,
                    text=str(item.get("text") or ""),
                    right=right,
                )
            )
        validation = data.get("validation") if isinstance(data.get("validation"), dict) else {}
        if not validation.get("found"):
            state = "missing"
        elif validation.get("disabled"):
            state = "disabled"
        elif not validation.get("visible"):
            state = "hidden"
        elif validation.get("enabled"):
            state = "enabled"
        else:
            state = "visible"
        lines.append(
            self._tr(
                "analyzer.report_validation",
                state=self._tr("analyzer.validation." + state),
            )
        )
        selectors = data.get("selectors") if isinstance(data.get("selectors"), dict) else {}
        matched = selectors.get("matched") if isinstance(selectors.get("matched"), dict) else {}
        lines.append(self._tr("analyzer.report_selectors"))
        lines.append(
            self._tr(
                "analyzer.report_selector_area",
                selector=str(matched.get("question_area") or "-"),
            )
        )
        lines.append(
            self._tr(
                "analyzer.report_selector_validation",
                selector=str(matched.get("validation") or "-"),
            )
        )
        option_selectors = matched.get("options")
        if not isinstance(option_selectors, list):
            option_selectors = []
        lines.append(
            self._tr(
                "analyzer.report_selector_options",
                selectors=", ".join(str(value) for value in option_selectors) or "-",
            )
        )
        missing = data.get("missing") if isinstance(data.get("missing"), list) else []
        translated_missing = []
        for item in missing:
            key = "analyzer.missing." + str(item)
            label = self._tr(key)
            translated_missing.append(label if label != key else str(item))
        lines.append(
            self._tr(
                "analyzer.report_missing",
                items=", ".join(translated_missing) or "-",
            )
        )
        return "\n".join(lines)

    def analyze_current_page(self):
        """Read the current page without clicking, then show the dry-run report."""
        if getattr(self, "_closed", False):
            return None
        self.append_log(self._tr("analyzer.running"))
        bot = getattr(self, "bot", None)

        def worker():
            try:
                result = analyzer.analyze_bot_page(bot)
            except Exception as exc:
                result = {
                    "ok": False,
                    "url": "",
                    "question_type": "",
                    "options": [],
                    "options_source": "none",
                    "validation": {"found": False, "visible": False, "enabled": False, "disabled": False},
                    "selectors": {"matched": {}},
                    "missing": ["page"],
                    "error": type(exc).__name__ + ": " + str(exc),
                }
            schedule_ui(self, self._analyze_page_done, result)

        threading.Thread(target=worker, daemon=True).start()
        return True

    def _analyze_page_done(self, result):
        if getattr(self, "_closed", False):
            return
        self._analysis_result = result if isinstance(result, dict) else {}
        self._analysis_report_text = self._format_analysis_report(self._analysis_result)
        label = getattr(self, "_analysis_lbl", None)
        if label is not None:
            try:
                label.configure(text=self._analysis_report_text)
                window = getattr(self, "_analysis_window", None)
                if window is not None:
                    window.lift()
                return
            except (tk.TclError, AttributeError):
                pass
        window, _close, content, footer, colors = self._open_dialog(
            "_analysis_window", "analyzer", 660, 580, 540, 460
        )
        if window is None:
            return
        self._analysis_colors = colors
        self._analysis_lbl = ctk.CTkLabel(
            content,
            text=self._analysis_report_text,
            text_color=colors["text"],
            font=_font("mono", 8),
            wraplength=560,
            justify="left",
            anchor="w",
        )
        self._analysis_lbl.pack(fill="both", expand=True, anchor="w", pady=(0, 8))
        buttons = ctk.CTkFrame(content, fg_color="transparent")
        buttons.pack(anchor="w", pady=(4, 0))
        copy_button = self._dialog_button(
            buttons, "analyzer.copy", self.copy_analysis_report, width=110, height=30
        )
        copy_button.pack(side="left", padx=(0, 6))
        save_button = self._dialog_button(
            buttons, "analyzer.save", self.save_analysis_report, width=120, height=30
        )
        save_button.pack(side="left")

    def copy_analysis_report(self):
        text = str(getattr(self, "_analysis_report_text", "") or "")
        if not text:
            return False
        try:
            self.clipboard_clear()
            self.clipboard_append(text)
            self.update_idletasks()
        except (tk.TclError, AttributeError):
            return False
        self.append_log(self._tr("analyzer.copied"))
        return True

    def save_analysis_report(self):
        text = str(getattr(self, "_analysis_report_text", "") or "")
        if not text:
            return None
        try:
            path = filedialog.asksaveasfilename(
                title=self._tr("analyzer.save_title"),
                defaultextension=".txt",
                initialfile="page-analysis.txt",
                filetypes=[("Text", "*.txt"), ("All files", "*")],
            )
        except Exception:
            path = ""
        if not path:
            return None
        try:
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(text + "\n")
        except OSError as exc:
            self.append_log(self._tr("analyzer.save_failed", message=str(exc)))
            try:
                tk_messagebox.showwarning(
                    self._tr("analyzer.title"),
                    self._tr("analyzer.save_failed", message=str(exc)),
                )
            except (tk.TclError, RuntimeError):
                pass
            return None
        self.append_log(self._tr("analyzer.saved", path=path))
        try:
            tk_messagebox.showinfo(
                self._tr("analyzer.title"),
                self._tr("analyzer.saved", path=path),
            )
        except (tk.TclError, RuntimeError):
            pass
        return path

    def export_support_bundle(self):
        """Collect redacted diagnostics and the recent log on a worker thread."""
        self.append_log(self._tr("support.collecting"))
        probes = {
            "selector_health": dict(getattr(self.bot, "selector_report", {}) or {}),
            "last_engine_error": getattr(self.bot, "engine_error", "") or "",
        }

        def worker():
            try:
                path = support.write_support_bundle(
                    log_path=config.LOG_PATH, probes=probes
                )
            except Exception as exc:  # a failed export must not crash the UI
                schedule_ui(self, self._support_failed, f"{exc.__class__.__name__}: {exc}")
                return
            schedule_ui(self, self._support_ready, path)

        threading.Thread(target=worker, daemon=True).start()

    def _support_ready(self, path):
        self.append_log(self._tr("support.written", path=path))
        try:
            tk_messagebox.showinfo(
                self._tr("support.title"), self._tr("support.body", path=path)
            )
        except (tk.TclError, RuntimeError):
            pass

    def _support_failed(self, message):
        self.append_log(self._tr("support.failed_log", message=message))
        try:
            tk_messagebox.showwarning(
                self._tr("support.title"), self._tr("support.failed", message=message)
            )
        except (tk.TclError, RuntimeError):
            pass

    def create_support_report(self):
        """Build one redacted report zip without blocking the batch."""
        self.append_log(self._tr("support.report_collecting"))

        def worker():
            try:
                path, report_text = support.write_support_report(
                    data_dir=config.DATA_DIR,
                    log_path=config.LOG_PATH,
                    settings_path=config.SETTINGS_PATH,
                    batch_path=config.BATCH_STATE_PATH,
                    version=CURRENT_VERSION,
                    language=i18n.get_language(),
                    return_text=True,
                )
            except Exception as exc:
                schedule_ui(
                    self,
                    self._support_report_failed,
                    f"{exc.__class__.__name__}: {exc}",
                )
                return
            schedule_ui(self, self._support_report_ready, path, report_text)

        threading.Thread(target=worker, daemon=True).start()

    def _support_report_ready(self, path, report_text):
        self._support_report_path = path
        self._support_report_text = support.report_summary_text(report_text)
        self._support_ticket_pending = None
        self._support_ticket_sending = False
        self.append_log(self._tr("support.report_written", path=path))
        window, close, content, footer, colors = self._open_dialog(
            "_support_report_window", "support.report", 640, 600, 520, 430
        )
        if window is None:
            return
        self._support_report_colors = colors
        ctk.CTkLabel(
            content,
            text=self._tr(
                "support.report_saved", name=os.path.basename(path)
            ),
            text_color=colors["text"],
            font=_font("body", 11, "bold"),
            wraplength=540,
            justify="left",
            anchor="w",
        ).pack(fill="x", pady=(0, 6))
        ctk.CTkLabel(
            content,
            text=path,
            text_color=colors["muted"],
            font=_font("mono", 8),
            wraplength=540,
            justify="left",
            anchor="w",
        ).pack(fill="x", pady=(0, 12))
        ctk.CTkLabel(
            content,
            text=self._tr("support.ticket.description"),
            text_color=colors["text"],
            font=_font("body", 10, "bold"),
            anchor="w",
            justify="left",
        ).pack(fill="x", pady=(0, 4))
        self._support_ticket_entry = ctk.CTkEntry(
            content,
            placeholder_text=self._tr("support.ticket.description_placeholder"),
            height=34,
            corner_radius=ui.INPUT_RADIUS,
            border_width=1,
            border_color=colors["line"],
            fg_color=colors["surface"],
            text_color=colors["text"],
            placeholder_text_color=colors["faint"],
            font=_font("body", 10),
        )
        self._support_ticket_entry.pack(fill="x", pady=(0, 10))
        self._support_ticket_result_lbl = ctk.CTkLabel(
            content,
            text="",
            text_color=colors["ok"],
            font=_font("display", 18, "bold"),
            wraplength=540,
            justify="left",
            anchor="w",
        )
        self._support_ticket_result_lbl.pack(fill="x", pady=(0, 6))
        self._support_ticket_status_lbl = ctk.CTkLabel(
            content,
            text="",
            text_color=colors["muted"],
            font=_font("body", 9),
            wraplength=540,
            justify="left",
            anchor="w",
        )
        self._support_ticket_status_lbl.pack(fill="x", pady=(0, 4))
        ctk.CTkLabel(
            content,
            text=self._tr("support.tickets.title"),
            text_color=colors["text"],
            font=_font("body", 10, "bold"),
            anchor="w",
            justify="left",
        ).pack(fill="x", pady=(8, 2))
        tickets_head = ctk.CTkFrame(content, fg_color="transparent")
        tickets_head.pack(fill="x", pady=(0, 4))
        self._support_tickets_btn = self._dialog_button(
            tickets_head,
            "support.tickets.refresh",
            getattr(self, "refresh_my_tickets", lambda: None),
            width=170,
            height=28,
        )
        self._support_tickets_btn.pack(side="left")
        self._support_tickets_lbl = ctk.CTkLabel(
            content,
            text="",
            text_color=colors["muted"],
            font=_font("body", 9),
            wraplength=540,
            justify="left",
            anchor="w",
        )
        self._support_tickets_lbl.pack(fill="x", pady=(0, 6))
        actions = ctk.CTkFrame(footer, fg_color="transparent")
        self._support_ticket_send_btn = self._dialog_button(
            actions,
            "support.ticket.send",
            self._support_ticket_send,
            role="primary",
            width=190,
            height=30,
        )
        close_button = self._dialog_button(
            footer, "common.close", close, width=76, height=30
        )
        self._fit_dialog_footer(
            footer,
            actions,
            [self._support_ticket_send_btn],
            close_button,
        )
        refresh_tickets = getattr(self, "refresh_my_tickets", None)
        if callable(refresh_tickets):
            refresh_tickets()

    def _support_ticket_error_text(self, result):
        result = result if isinstance(result, dict) else {}
        error = str(result.get("error") or "").strip()
        if error == "request_failed":
            return self._tr("support.ticket.saved_local")
        key = "support.ticket.error." + error if error else ""
        translated = self._tr(key) if key else key
        if key and translated != key:
            base = translated
        else:
            base = self._tr("support.ticket.error.server_error")
            if error:
                detail = str(result.get("detail") or "").strip()
                base = f"{base} ({error}{': ' + detail if detail else ''})"
        return base

    def _support_ticket_send(self):
        if getattr(self, "_support_ticket_sending", False):
            return
        path = getattr(self, "_support_report_path", "")
        report_text = getattr(self, "_support_report_text", "")
        if not path:
            return
        entry = getattr(self, "_support_ticket_entry", None)
        try:
            description = str(entry.get() or "").strip()[:500]
        except Exception:
            description = ""
        pending = getattr(self, "_support_ticket_pending", None)
        if (
            isinstance(pending, dict)
            and pending.get("path") == path
            and pending.get("description") == description
            and isinstance(pending.get("report"), dict)
        ):
            report = pending["report"]
        else:
            report = support.build_ticket_report(path, report_text)
        self._support_ticket_pending = {
            "path": path,
            "description": description,
            "report": report,
        }
        self._support_ticket_sending = True
        button = getattr(self, "_support_ticket_send_btn", None)
        if button is not None:
            try:
                button.configure(
                    state="disabled", text=self._tr("support.ticket.sending")
                )
            except (tk.TclError, AttributeError):
                pass
        result_label = getattr(self, "_support_ticket_result_lbl", None)
        if result_label is not None:
            try:
                result_label.configure(text="")
            except (tk.TclError, AttributeError):
                pass
        status_label = getattr(self, "_support_ticket_status_lbl", None)
        if status_label is not None:
            try:
                status_label.configure(
                    text=self._tr("support.ticket.sending"),
                    text_color=getattr(
                        self, "_support_report_colors", {}
                    ).get("muted", ""),
                )
            except (tk.TclError, AttributeError):
                pass

        def worker():
            try:
                hwids = candidate_hwids()
                hwid = hwids[0] if hwids else ""
            except Exception:
                hwid = ""
            result = support.create_ticket(
                getattr(self, "supabase", None),
                username=getattr(self, "username", ""),
                license_key=getattr(self, "license_key", ""),
                hwid=hwid,
                version=getattr(self, "version", CURRENT_VERSION),
                os_name=support.system_label(),
                description=description,
                report=report,
            )
            schedule_ui(self, self._support_ticket_done, result)

        threading.Thread(target=worker, daemon=True).start()

    def _support_ticket_done(self, result):
        self._support_ticket_sending = False
        if getattr(self, "_closed", False):
            return
        colors = getattr(self, "_support_report_colors", {}) or {}
        button = getattr(self, "_support_ticket_send_btn", None)
        result_label = getattr(self, "_support_ticket_result_lbl", None)
        status_label = getattr(self, "_support_ticket_status_lbl", None)
        if isinstance(result, dict) and result.get("ok") is True:
            number = result.get("ticket_number")
            text = self._tr("support.ticket.created", number=number)
            if result_label is not None:
                try:
                    result_label.configure(
                        text=text, text_color=colors.get("ok", "")
                    )
                except (tk.TclError, AttributeError):
                    pass
            if status_label is not None:
                try:
                    status_label.configure(text="")
                except (tk.TclError, AttributeError):
                    pass
            if button is not None:
                try:
                    button.configure(
                        state="disabled", text=self._tr("support.ticket.send")
                    )
                except (tk.TclError, AttributeError):
                    pass
            self._support_ticket_pending = None
            self.append_log(self._tr("support.ticket.created_log", number=number))
            refresh = getattr(self, "refresh_my_tickets", None)
            if callable(refresh):
                refresh()
            return
        message = self._support_ticket_error_text(result)
        if result_label is not None:
            try:
                result_label.configure(text="")
            except (tk.TclError, AttributeError):
                pass
        if status_label is not None:
            try:
                status_label.configure(
                    text=message, text_color=colors.get("danger", "")
                )
            except (tk.TclError, AttributeError):
                pass
        if button is not None:
            try:
                button.configure(
                    state="normal", text=self._tr("support.ticket.retry")
                )
            except (tk.TclError, AttributeError):
                pass
        self.append_log(f"[SUPPORT] {message}")

    def refresh_my_tickets(self):
        """Load the signed-in user's own support tickets through the anon RPC."""
        label = getattr(self, "_support_tickets_lbl", None)
        if label is not None:
            try:
                colors = getattr(self, "_support_report_colors", {}) or {}
                label.configure(
                    text=self._tr("support.tickets.loading"),
                    text_color=colors.get("muted", ""),
                )
            except (tk.TclError, AttributeError):
                pass
        supabase = getattr(self, "supabase", None)
        username = str(getattr(self, "username", "") or "").strip()
        license_key = str(getattr(self, "license_key", "") or "").strip()
        if supabase is None or not username or not license_key:
            self._support_tickets_done({"ok": False, "error": "not_ready"})
            return None
        try:
            from .orbit.hwid import candidate_hwids

            hwid = str(candidate_hwids()[0] or "").strip()
        except Exception:
            hwid = ""
        if not hwid:
            self._support_tickets_done({"ok": False, "error": "not_ready"})
            return None

        def worker():
            try:
                result = support.list_my_tickets(
                    supabase,
                    username=username,
                    license_key=license_key,
                    hwid=hwid,
                )
            except Exception as exc:
                result = {"ok": False, "error": type(exc).__name__}
            schedule_ui(self, self._support_tickets_done, result)

        threading.Thread(target=worker, daemon=True).start()
        return True

    def _support_tickets_text(self, result):
        data = result if isinstance(result, dict) else {}
        if data.get("ok") is not True:
            return self._tr("support.tickets.failed")
        rows = data.get("rows")
        if not isinstance(rows, list):
            rows = data.get("tickets")
        if not isinstance(rows, list) or not rows:
            return self._tr("support.tickets.empty")
        lines = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            number = row.get("ticket_number")
            status = str(row.get("status") or "open").strip().lower()
            status_text = self._tr("support.tickets.status." + status)
            if status_text.startswith("support.tickets.status."):
                status_text = status
            date_text = str(
                row.get("created_at") or row.get("updated_at") or ""
            ).strip()[:16] or "—"
            lines.append(
                self._tr(
                    "support.tickets.line",
                    number=number if number is not None else "—",
                    status=status_text,
                    date=date_text,
                )
            )
            reply = str(row.get("owner_reply") or "").strip()
            if reply:
                lines.append(self._tr("support.tickets.reply", reply=reply))
            closed = str(row.get("closed_at") or "").strip()
            if closed:
                lines.append(self._tr("support.tickets.closed", date=closed[:16]))
        return "\n".join(lines) if lines else self._tr("support.tickets.empty")

    def _support_tickets_done(self, result):
        self._support_ticket_rows = (
            result.get("rows") if isinstance(result, dict) and result.get("ok") else []
        ) or []
        label = getattr(self, "_support_tickets_lbl", None)
        if label is None:
            return
        colors = getattr(self, "_support_report_colors", {}) or {}
        ok = isinstance(result, dict) and result.get("ok") is True
        try:
            label.configure(
                text=self._support_tickets_text(result),
                text_color=colors.get("text" if ok else "danger", ""),
            )
        except (tk.TclError, AttributeError):
            pass

    def copy_support_summary(self):
        """Copy report.txt text from the last support report."""
        text = str(getattr(self, "_support_report_text", "") or "")
        if not text:
            return
        try:
            self.clipboard_clear()
            self.clipboard_append(text)
            self.update_idletasks()
        except (tk.TclError, AttributeError):
            return
        self.append_log(self._tr("support.summary_copied"))

    def _support_report_failed(self, message):
        self.append_log(self._tr("support.report_failed", message=message))
        try:
            tk_messagebox.showwarning(
                self._tr("support.report.title"),
                self._tr("support.report_failed", message=message),
            )
        except (tk.TclError, RuntimeError):
            pass

    def _run_startup_update_check(self):
        if getattr(self, "_closed", False):
            return
        if getattr(self, "_cadran_auto_update", True) is False:
            return
        try:
            self.check_for_updates(silent=True)
        except Exception:
            pass

    def on_update_press(self):
        """The one update control: open the update screen, offer or check."""
        show_page = getattr(self, "show_page", None)
        if callable(show_page):
            show_page("update")
        if self._update_locked():
            return
        manifest = getattr(self, "_available_update", None)
        if not manifest:
            self.check_for_updates()
            return
        version = str(manifest.get("version") or "")
        notes = (manifest.get("notes") or "").strip()
        choice = self._update_prompt_choice(version, notes)
        if choice == "now":
            self._save_update_settings(
                orbit_state.accept_update_settings(self.settings, version)
            )
            self._begin_update_install(manifest)
            return
        self._update_prompt_dismissed = version
        self._hide_update_progress()
        self.append_log(self._tr("update.log_later", version=version))

    def start_update_from_screen(self):
        """The update screen's main action: start the found update now."""
        if getattr(self, "_update_locked", lambda: False)():
            return
        manifest = getattr(self, "_available_update", None)
        if not manifest:
            run_check = getattr(self, "check_for_updates", None)
            if callable(run_check):
                run_check()
            return
        version = str(manifest.get("version") or "")
        self._save_update_settings(
            orbit_state.accept_update_settings(self.settings, version)
        )
        begin = getattr(self, "_begin_update_install", None)
        if callable(begin):
            begin(manifest)

    def check_for_updates(self, silent=False):
        """Query the signed manifest without blocking the Tk thread.

        ``silent`` skips the pop-up dialogs so a startup check stays quiet.
        """
        if self._update_locked():
            return
        self._update_checking = True
        self._silent_update_check = bool(silent)
        self._hide_update_progress()
        self._updating_version = ""
        self._update_logged_percent = None
        self._update_release_url = RELEASE_PAGE_URL
        if isinstance(getattr(self, "_update_view", None), dict):
            self._update_view.update(
                {
                    "state": "checking",
                    "version": CURRENT_VERSION,
                    "ratio": 0.0,
                    "received": 0,
                    "total": 0,
                    "step": 1,
                    "error": "",
                    "percent": 0,
                }
            )
            refresh = getattr(self, "_refresh_update_view", None)
            if callable(refresh):
                refresh()
        self.append_log(self._tr("update.checking"))
        self.set_badge("NET", "busy", "CHECK")
        try:
            self.update_btn.configure(
                state="normal",
                text=self._tr("tools.checking"),
                width=self._update_button_width(),
                text_color=ui.button_style(
                    "outline", getattr(self, "appearance", "light")
                )["text_color"],
            )
        except (tk.TclError, AttributeError):
            pass

        silent_check = bool(silent)

        def worker():
            try:
                manifest = check_for_update(
                    manifest_url=self._manifest_url(),
                    manifest_urls=self._manifest_urls(),
                    channel=self.settings["channel"],
                    is_windows=IS_WINDOWS,
                )
            except UpdateError as exc:
                schedule_ui(
                    self,
                    self._update_failed,
                    str(exc),
                    silent_check,
                    getattr(exc, "kind", "check"),
                )
                return
            except Exception as exc:
                schedule_ui(
                    self,
                    self._update_failed,
                    str(exc).strip() or exc.__class__.__name__,
                    silent_check,
                    "check",
                )
                return
            schedule_ui(self, self._update_checked, manifest, silent_check)

        threading.Thread(target=worker, daemon=True).start()

    def _update_locked(self):
        """True while an update check, download or restart is in progress."""
        return bool(
            getattr(self, "_update_checking", False)
            or getattr(self, "_update_installing", False)
            or getattr(self, "_update_restart_pending", False)
        )

    def _reset_update_button(self):
        if self._update_locked():
            return
        manifest = getattr(self, "_available_update", None)
        if manifest:
            self._set_update_button_available(manifest.get("version", ""))
            return
        try:
            self.update_btn.configure(
                state="normal",
                text=self._tr("tools.current_version", version=CURRENT_VERSION),
                width=self._update_button_width(),
                text_color=ui.button_style(
                    "outline", getattr(self, "appearance", "light")
                )["text_color"],
            )
        except (tk.TclError, AttributeError):
            pass

    def _show_update_progress(self, text, ratio):
        try:
            button = getattr(self, "update_download_btn", None)
            if button is not None:
                try:
                    button.pack_forget()
                except (tk.TclError, AttributeError):
                    pass
            self.update_note.configure(text=text)
            self.update_bar.set(max(0.0, min(1.0, float(ratio))))
            if not self.update_panel.winfo_manager():
                self.update_panel.pack(
                    fill="x", padx=28, pady=(8, 0), before=self.hero_frame
                )
        except (tk.TclError, AttributeError):
            pass

    def _hide_update_progress(self):
        try:
            button = getattr(self, "update_download_btn", None)
            if button is not None:
                button.pack_forget()
        except (tk.TclError, AttributeError):
            pass
        try:
            self.update_panel.pack_forget()
        except (tk.TclError, AttributeError):
            pass

    def open_update_release_page(self):
        """Open the release page from the update error button."""
        url = getattr(self, "_update_release_url", "") or RELEASE_PAGE_URL
        self.append_log(self._tr("update.log_open_release", url=url))
        try:
            webbrowser.open(url)
        except Exception:
            pass

    def _refresh_update_pill(self):
        """Show the small available-version pill in the update header only."""
        pill = getattr(self, "update_pill", None)
        label = getattr(self, "update_pill_lbl", None)
        if pill is None or label is None:
            return
        manifest = getattr(self, "_available_update", None) or {}
        version = str(manifest.get("version") or "")
        try:
            if getattr(self, "current_page", "console") == "update" and version and version != CURRENT_VERSION:
                label.configure(text=self._tr("update.pill", version=version))
                if not pill.winfo_manager():
                    pill.pack(side="right", padx=(8, 0))
            elif pill.winfo_manager():
                pill.pack_forget()
        except (tk.TclError, AttributeError):
            pass

    def _refresh_update_view(self):
        """Paint the approved update screen from the real update state."""
        view = getattr(self, "_update_view", None)
        version_lbl = getattr(self, "update_version_lbl", None)
        if not isinstance(view, dict) or version_lbl is None:
            return
        colors = getattr(self, "_design_colors", None) or ui.design_b_style()
        state = str(view.get("state") or "idle")
        if state not in (
            "idle",
            "checking",
            "available",
            "downloading",
            "installing",
            "restarting",
            "up_to_date",
            "failed",
        ):
            state = "idle"
        manifest = getattr(self, "_available_update", None) or {}
        target_version = str(
            view.get("version")
            or manifest.get("version")
            or getattr(self, "_updating_version", "")
            or CURRENT_VERSION
        )
        shown_version = CURRENT_VERSION if state == "up_to_date" else target_version
        try:
            self.update_caption_lbl.configure(
                text=self._tr("update.screen.caption." + state)
            )
            version_lbl.configure(
                text=self._tr("update.screen.title", version=shown_version)
            )
            ratio = max(0.0, min(1.0, float(view.get("ratio") or 0.0)))
            self.update_bar.set(ratio)
            percent = int(view.get("percent") or round(ratio * 100))
            self.update_percent_lbl.configure(
                text=self._tr("update.screen.percent", percent=percent)
            )
            step = max(1, min(4, int(view.get("step") or 1)))
            if state == "downloading":
                total = int(view.get("total") or 0)
                received = int(view.get("received") or 0)
                if total:
                    detail = self._tr(
                        "update.screen.detail.download",
                        received=int(round(received / (1024 * 1024))),
                        total=int(round(total / (1024 * 1024))),
                    )
                else:
                    detail = self._tr(
                        "update.screen.detail.download_unknown",
                        received=int(round(received / (1024 * 1024))),
                    )
            elif state == "installing":
                detail = self._tr("update.screen.detail.install")
            elif state == "restarting":
                detail = self._tr("update.screen.detail.restart")
            elif state == "available":
                detail = self._tr("update.screen.detail.ready")
            elif state == "up_to_date" and ratio >= 1.0:
                detail = self._tr("update.screen.detail.done")
            else:
                detail = self._tr("update.screen.detail.verify")
            self.update_line_lbl.configure(
                text=self._tr("update.screen.line", step=step, detail=detail)
            )
            if state == "up_to_date" and ratio >= 1.0:
                statuses = ["done", "done", "done", "done"]
            elif state in ("available", "up_to_date"):
                statuses = ["done", "pending", "pending", "pending"]
            else:
                statuses = []
                for index in range(4):
                    if index < step - 1:
                        statuses.append("done")
                    elif index == step - 1:
                        statuses.append("current")
                    else:
                        statuses.append("pending")
            marks = {"done": "✓", "current": "…", "pending": "○"}
            step_colors = {
                "done": colors["accent"],
                "current": colors["text"],
                "pending": colors["muted"],
            }
            for index, label in enumerate(self.update_step_labels):
                status = statuses[index]
                label.configure(
                    text=f"{marks[status]} {self._tr(self.update_step_keys[index])}",
                    text_color=step_colors[status],
                )
            if state == "up_to_date":
                state_text = self._tr(
                    "update.screen.state.up_to_date", version=CURRENT_VERSION
                )
            else:
                state_text = self._tr("update.screen.state." + state)
            self.update_state_lbl.configure(text=state_text)
            error = str(view.get("error") or "")
            if error and state == "failed":
                self.update_error_lbl.configure(text=error)
                if not self.update_error_lbl.winfo_manager():
                    self.update_error_lbl.pack(anchor="w", pady=(6, 0))
            else:
                self.update_error_lbl.configure(text="")
                if self.update_error_lbl.winfo_manager():
                    self.update_error_lbl.pack_forget()
            self.update_failure_lbl.configure(
                text=self._tr("update.screen.failure_body", version=target_version)
            )
            self.update_screen_download_btn.configure(
                text=self._tr("update.download_release", version=target_version)
            )
            if state in ("available", "failed") and manifest:
                if not self.update_now_btn.winfo_manager():
                    self.update_now_btn.pack(anchor="w", pady=(6, 0))
            elif self.update_now_btn.winfo_manager():
                self.update_now_btn.pack_forget()
            refresh_pill = getattr(self, "_refresh_update_pill", None)
            if callable(refresh_pill):
                refresh_pill()
        except (tk.TclError, AttributeError, TypeError, ValueError):
            pass

    def _update_step(self, step, **details):
        """Write one update-log line per stage so a remote failure is visible."""
        version = str(details.get("version") or self._updating_version or "update")
        if step == "verified":
            self._update_step_sha_logged = True
            if isinstance(getattr(self, "_update_view", None), dict):
                self._update_view.update(
                    {
                        "state": "installing",
                        "version": self._updating_version or self._update_view.get("version") or CURRENT_VERSION,
                        "ratio": 1.0,
                        "percent": 100,
                        "step": 3,
                        "error": "",
                    }
                )
                refresh = getattr(self, "_refresh_update_view", None)
                if callable(refresh):
                    refresh()
            self.append_log(
                self._tr(
                    "update.log_sha_verified",
                    version=version,
                    name=details.get("name", ""),
                )
            )
        elif step == "helper_started":
            self._update_step_helper_logged = True
            if isinstance(getattr(self, "_update_view", None), dict):
                self._update_view.update(
                    {
                        "state": "restarting",
                        "version": self._updating_version or self._update_view.get("version") or CURRENT_VERSION,
                        "ratio": 1.0,
                        "percent": 100,
                        "step": 4,
                        "error": "",
                    }
                )
                refresh = getattr(self, "_refresh_update_view", None)
                if callable(refresh):
                    refresh()
            self.append_log(
                self._tr(
                    "update.log_helper_started",
                    helper=details.get("helper", ""),
                )
            )

    def _update_progress(self, received, total):
        schedule_ui(self, self._apply_update_progress, received, total)

    def _apply_update_progress(self, received, total):
        version = self._updating_version or "update"
        percent = 0
        megabytes = received / (1024 * 1024)
        if total:
            ratio = received / total
            percent = int(ratio * 100)
            text = self._tr(
                "update.downloading",
                version=version,
                percent=percent,
                done=megabytes,
                total=total / (1024 * 1024),
            )
            bucket = 100 if percent >= 100 else (percent // 10) * 10
            if bucket != getattr(self, "_update_logged_percent", None):
                self._update_logged_percent = bucket
                self.append_log(
                    self._tr(
                        "update.log_download_percent",
                        version=version,
                        percent=percent,
                        done=megabytes,
                        total=total / (1024 * 1024),
                    )
                )
            if received >= total:
                text = self._tr("update.verifying", version=version)
        else:
            ratio = 0.0
            text = self._tr(
                "update.downloading_unknown", version=version, done=megabytes
            )
            if getattr(self, "_update_logged_percent", None) != "unknown":
                self._update_logged_percent = "unknown"
                self.append_log(
                    self._tr(
                        "update.log_download_percent_unknown",
                        version=version,
                        done=megabytes,
                    )
                )
        if isinstance(getattr(self, "_update_view", None), dict):
            self._update_view.update(
                {
                    "state": "downloading",
                    "version": self._updating_version or self._update_view.get("version") or CURRENT_VERSION,
                    "ratio": ratio,
                    "received": int(received or 0),
                    "total": int(total or 0),
                    "step": 2,
                    "error": "",
                    "percent": percent if total else 0,
                }
            )
            refresh = getattr(self, "_refresh_update_view", None)
            if callable(refresh):
                refresh()
        self._show_update_progress(text, ratio)

    def _update_failed(self, message, silent=None, kind="check"):
        self._update_checking = False
        self._update_installing = False
        self._update_restart_pending = False
        if isinstance(getattr(self, "_update_view", None), dict):
            failing_version = str(
                (getattr(self, "_available_update", None) or {}).get("version")
                or getattr(self, "_updating_version", "")
                or CURRENT_VERSION
            )
            view = self._update_view
            view.update(
                {
                    "state": "failed",
                    "version": failing_version,
                    "error": str(message or ""),
                }
            )
            refresh = getattr(self, "_refresh_update_view", None)
            if callable(refresh):
                refresh()
        if getattr(self, "_update_restart_job", None) is not None:
            try:
                self.after_cancel(self._update_restart_job)
            except (tk.TclError, ValueError):
                pass
            self._update_restart_job = None
        self._hide_update_progress()
        self.set_badge("NET", "error", "OFFLINE")
        self._reset_update_button()
        kind = kind if kind in ("check", "download", "install") else "check"
        self.append_log(self._tr("update.failed_log." + kind))
        self.append_log(f"[UPDATE] {message}")
        if kind in ("download", "install"):
            self._update_release_url = RELEASE_PAGE_URL
            self._show_update_progress(
                self._tr("update.failed_note", message=message), 0.0
            )
            version = self._updating_version or str(
                (getattr(self, "_available_update", None) or {}).get("version")
                or CURRENT_VERSION
            )
            button = getattr(self, "update_download_btn", None)
            if button is not None:
                try:
                    button.configure(
                        state="normal",
                        text=self._tr("update.download_release", version=version),
                    )
                except (tk.TclError, AttributeError):
                    pass
                try:
                    button.pack(anchor="w", pady=(8, 0))
                except (tk.TclError, AttributeError, ValueError):
                    pass
        silent = getattr(self, "_silent_update_check", False) if silent is None else silent
        if silent:
            return
        try:
            tk_messagebox.showwarning(
                self._tr("update.failed_title"),
                self._tr(
                    "update.failed_body." + kind,
                    message=message,
                    url=RELEASE_PAGE_URL,
                ),
            )
        except (tk.TclError, RuntimeError):
            pass

    def _set_update_button_available(self, version):
        label = self._tr("tools.update_available", version=version)
        try:
            self.update_btn.configure(
                state="normal",
                text=label,
                width=self._update_button_width(),
                text_color=ui.design_b_style()["accent"],
            )
        except (tk.TclError, AttributeError):
            pass

    def _save_update_settings(self, settings):
        """Persist the accepted update version so a failed swap is remembered."""
        self.settings = orbit_state.normalise_settings(settings)
        try:
            values = self._current_settings()
        except Exception:
            values = dict(self.settings)
        orbit_state.save_settings(config.SETTINGS_PATH, values)

    def _update_prompt_choice(self, version, notes=""):
        """Design B update popup: Later (170 px) or Update now (260 px)."""
        choice = {"value": "later"}
        colors = ui.design_b_style()
        existing = getattr(self, "_update_prompt_window", None)
        if existing is not None:
            try:
                if existing.winfo_exists():
                    existing.lift()
                    existing.focus_force()
                    return "later"
            except (tk.TclError, AttributeError):
                pass
        window = ctk.CTkToplevel(self)
        self._update_prompt_window = window
        try:
            window.title(self._tr("update.prompt.title"))
            window.configure(fg_color=colors["bg"])
            window.transient(self)
            screen_w = int(window.winfo_screenwidth())
            screen_h = int(window.winfo_screenheight())
            popup_w = design_b.UPDATE_CARD_WIDTH + 80
            popup_h = 420
            window.geometry(
                ui.center_geometry(popup_w, popup_h, screen_w, screen_h)
            )
            window.resizable(False, False)
        except (tk.TclError, AttributeError, TypeError):
            pass

        card = ctk.CTkFrame(
            window,
            fg_color=colors["surface"],
            corner_radius=design_b.DIALOG_RADIUS,
            border_width=0,
            width=design_b.UPDATE_CARD_WIDTH,
        )
        card.pack(padx=30, pady=26)
        inner = ctk.CTkFrame(card, fg_color="transparent")
        inner.pack(fill="both", expand=True, padx=26, pady=26)
        title_lbl = ctk.CTkLabel(
            inner,
            text=self._tr("update.prompt.title"),
            text_color=colors["text"],
            font=_font("display", 21, "bold"),
            anchor="w",
            justify="left",
            height=30,
        )
        title_lbl.pack(fill="x")
        body_lbl = ctk.CTkLabel(
            inner,
            text=self._tr("update.prompt.body", version=version),
            text_color=colors["text"],
            font=_font("body", 11),
            wraplength=design_b.UPDATE_CARD_WIDTH - 52,
            justify="left",
            anchor="w",
        )
        body_lbl.pack(fill="x", pady=(12, 8))
        detail_lbl = ctk.CTkLabel(
            inner,
            text=self._tr("update.prompt.detail", current=CURRENT_VERSION),
            text_color=colors["muted"],
            font=_font("body", 9),
            wraplength=design_b.UPDATE_CARD_WIDTH - 52,
            justify="left",
            anchor="w",
        )
        detail_lbl.pack(fill="x")
        if notes:
            notes_lbl = ctk.CTkLabel(
                inner,
                text=notes[:700],
                text_color=colors["muted"],
                font=_font("body", 9),
                wraplength=design_b.UPDATE_CARD_WIDTH - 52,
                justify="left",
                anchor="w",
            )
            notes_lbl.pack(fill="x", pady=(8, 0))
        buttons = ctk.CTkFrame(inner, fg_color="transparent")
        buttons.pack(fill="x", pady=(18, 0))

        def choose(value):
            choice["value"] = value
            if getattr(self, "_update_prompt_window", None) is window:
                self._update_prompt_window = None
            try:
                window.destroy()
            except (tk.TclError, AttributeError):
                pass

        self._update_prompt_later = self._button(
            buttons,
            role="secondary",
            text=self._tr("update.prompt.later"),
            width=design_b.UPDATE_LATER_WIDTH,
            height=44,
            corner_radius=10,
            font=_font("body", 10, "bold"),
            command=lambda: choose("later"),
        )
        self._update_prompt_later.pack(side="right")
        self._update_prompt_now = self._button(
            buttons,
            role="primary",
            text=self._tr("update.prompt.now"),
            width=design_b.UPDATE_NOW_WIDTH,
            height=44,
            corner_radius=10,
            font=_font("body", 10, "bold"),
            command=lambda: choose("now"),
        )
        self._update_prompt_now.pack(side="right", padx=(0, 12))
        try:
            window.protocol("WM_DELETE_WINDOW", lambda: choose("later"))
        except (tk.TclError, AttributeError):
            pass
        try:
            window.lift()
            window.focus_force()
            window.grab_set()
        except (tk.TclError, AttributeError, RuntimeError):
            pass
        wait = getattr(window, "wait_window", None)
        if callable(wait):
            try:
                wait()
            except (tk.TclError, RuntimeError):
                pass
        try:
            window.grab_release()
        except (tk.TclError, AttributeError, RuntimeError):
            pass
        return choice["value"]

    def _update_checked(self, manifest, silent=None):
        self._update_checking = False
        self._available_update = manifest or None
        self._reset_update_button()
        self.set_badge("NET", "ok", "ONLINE")
        silent = getattr(self, "_silent_update_check", False) if silent is None else silent
        if isinstance(getattr(self, "_update_view", None), dict):
            if manifest:
                self._update_view.update(
                    {
                        "state": "available",
                        "version": manifest.get("version", CURRENT_VERSION),
                        "ratio": 0.0,
                        "received": 0,
                        "total": 0,
                        "step": 1,
                        "error": "",
                        "percent": 0,
                    }
                )
            else:
                self._update_view.update(
                    {
                        "state": "up_to_date",
                        "version": CURRENT_VERSION,
                        "ratio": 0.0,
                        "received": 0,
                        "total": 0,
                        "step": 1,
                        "error": "",
                        "percent": 0,
                    }
                )
            refresh = getattr(self, "_refresh_update_view", None)
            if callable(refresh):
                refresh()
        if not manifest:
            self._hide_update_progress()
            self.append_log(self._tr("update.log_up_to_date", version=CURRENT_VERSION))
            if not silent:
                try:
                    tk_messagebox.showinfo(
                        self._tr("update.failed_title"),
                        self._tr("update.up_to_date", version=CURRENT_VERSION),
                    )
                except (tk.TclError, RuntimeError):
                    pass
            return

        self._updating_version = manifest["version"]
        notes = (manifest.get("notes") or "").strip()
        self.append_log(self._tr("update.log_manifest_found", version=manifest["version"]))
        if notes:
            self.append_log(
                self._tr("update.log_notes", notes=notes.splitlines()[0][:200])
            )
        decision = orbit_state.update_prompt_decision(
            manifest["version"], CURRENT_VERSION, self.settings
        )
        self._set_update_button_available(manifest["version"])
        if decision != "offer" or (
            getattr(self, "_update_prompt_dismissed", "") == manifest["version"]
        ):
            self._hide_update_progress()
            return
        self._hide_update_progress()
        choice = self._update_prompt_choice(manifest["version"], notes)
        if choice == "now":
            self._save_update_settings(
                orbit_state.accept_update_settings(self.settings, manifest["version"])
            )
            self._begin_update_install(manifest)
            return
        # "Later" closes the popup for this launch only. Nothing is written to
        # the settings, so the next launch offers the update again.
        self._update_prompt_dismissed = manifest["version"]
        self._hide_update_progress()
        self.append_log(self._tr("update.log_later", version=manifest["version"]))

    def _begin_update_install(self, manifest):
        """Start the verified download for an accepted update."""
        self._update_installing = True
        self._updating_version = manifest["version"]
        self._silent_update_check = False
        self._update_logged_percent = None
        self._update_step_sha_logged = False
        self._update_step_helper_logged = False
        self.set_badge("NET", "busy", "UPDATE")
        if isinstance(getattr(self, "_update_view", None), dict):
            self._update_view.update(
                {
                    "state": "downloading",
                    "version": manifest["version"],
                    "ratio": 0.0,
                    "received": 0,
                    "total": 0,
                    "step": 2,
                    "error": "",
                    "percent": 0,
                }
            )
            refresh = getattr(self, "_refresh_update_view", None)
            if callable(refresh):
                refresh()
        show_page = getattr(self, "show_page", None)
        if callable(show_page):
            show_page("update")
        try:
            target_info = update_target_info(is_windows=IS_WINDOWS)
            self.append_log(
                self._tr("update.log_running_exe", path=target_info["running"])
            )
            self.append_log(
                self._tr("update.log_target", target=target_info["target"])
            )
        except Exception:
            pass
        self.append_log(
            self._tr("update.log_downloading", version=manifest["version"])
        )
        self._show_update_progress(
            self._tr("update.starting", version=manifest["version"]), 0.0
        )
        # A 150 MB download must never block the Tk thread. The worker only
        # pushes events into a queue; the Tk thread polls it so the UI always
        # reacts and closes the app before the detached helper swaps the exe.
        events = queue.Queue()
        self._update_events = events
        self._update_poll_job = None
        after = getattr(self, "after", None)
        poll = getattr(self, "_poll_update_events", None)
        if callable(after) and callable(poll):
            try:
                self._update_poll_job = after(100, poll)
            except (tk.TclError, RuntimeError):
                self._update_poll_job = None
        threading.Thread(target=self._install_update, daemon=True).start()

    def _install_update(self):
        events = getattr(self, "_update_events", None)

        def emit(kind, *args):
            if events is not None:
                events.put((kind, args))

        try:
            applied = run_update(
                self._manifest_url(),
                manifest_urls=self._manifest_urls(),
                force=True,
                progress=lambda received, total: emit(
                    "progress", received, total
                ),
                channel=self.settings["channel"],
                is_windows=IS_WINDOWS,
                result_path=config.UPDATE_RESULT_PATH,
                on_step=lambda step, **details: emit("step", step, details),
            )
        except UpdateError as exc:
            kind = getattr(exc, "kind", "install")
            if events is not None:
                emit("error", str(exc), kind)
            else:
                schedule_ui(self, self._update_failed, str(exc), None, kind)
            return
        except Exception as exc:
            message = str(exc).strip() or exc.__class__.__name__
            if events is not None:
                emit("error", message, "install")
            else:
                schedule_ui(self, self._update_failed, message, None, "install")
            return
        if events is not None:
            emit("ready", applied)
        else:
            schedule_ui(self, self._update_ready, applied)

    def _poll_update_events(self):
        """Drain update events on the Tk thread and keep the UI moving."""
        self._update_poll_job = None
        if getattr(self, "_closed", False):
            return
        events = getattr(self, "_update_events", None)
        if events is None:
            return
        terminal = False
        while True:
            try:
                kind, args = events.get_nowait()
            except queue.Empty:
                break
            if kind == "progress" and len(args) >= 2:
                self._apply_update_progress(args[0], args[1])
            elif kind == "step" and args:
                details = args[1] if len(args) > 1 and isinstance(args[1], dict) else {}
                step_handler = getattr(self, "_update_step", None)
                if callable(step_handler):
                    step_handler(args[0], **details)
            elif kind == "error" and args:
                message = str(args[0] or "")
                failure_kind = args[1] if len(args) > 1 else "install"
                self._update_failed(message, None, failure_kind)
                terminal = True
            elif kind == "ready" and args:
                self._update_ready(args[0])
                terminal = True
        if terminal:
            self._update_events = None
            return
        after = getattr(self, "after", None)
        if callable(after):
            try:
                self._update_poll_job = after(100, self._poll_update_events)
            except (tk.TclError, RuntimeError):
                self._update_poll_job = None

    def _update_ready(self, applied):
        self.set_badge("NET", "ok", "UPDATE")
        self._updating_version = applied["version"]
        self._update_restart_pending = True
        if isinstance(getattr(self, "_update_view", None), dict):
            self._update_view.update(
                {
                    "state": "restarting",
                    "version": applied["version"],
                    "ratio": 1.0,
                    "percent": 100,
                    "step": 4,
                    "error": "",
                }
            )
            refresh = getattr(self, "_refresh_update_view", None)
            if callable(refresh):
                refresh()
        if not getattr(self, "_update_step_sha_logged", False):
            self._update_step_sha_logged = True
            self.append_log(
                self._tr(
                    "update.log_sha_verified",
                    version=self._updating_version,
                    name=os.path.basename(str(applied.get("staged") or "update")),
                )
            )
        if not getattr(self, "_update_step_helper_logged", False):
            self._update_step_helper_logged = True
            self.append_log(
                self._tr(
                    "update.log_helper_started",
                    helper=str(applied.get("helper") or applied.get("staged") or ""),
                )
            )
        if applied.get("staged"):
            self.append_log(
                self._tr(
                    "update.log_staged_ok",
                    version=self._updating_version,
                    path=applied["staged"],
                )
            )
        multi_busy = bool(
            getattr(getattr(self, "_multi_bot", None), "running", False)
        )
        if (
            self.bot.running
            or getattr(self, "_start_when_ready", False)
            or multi_busy
        ):
            # Never cut off a batch or a queued start. Close the app as soon as
            # the batch ends, and keep the ready message visible meanwhile.
            self._show_update_progress(
                self._tr("update.ready_waiting", version=self._updating_version),
                1.0,
            )
            self.append_log(
                self._tr("update.log_ready_waiting", version=self._updating_version)
            )
            self._wait_for_update_idle()
            return
        self._finish_update_restart()

    def _wait_for_update_idle(self):
        self._update_restart_job = None
        if self._closed or not self._update_restart_pending:
            return
        multi_busy = bool(
            getattr(getattr(self, "_multi_bot", None), "running", False)
        )
        if (
            self.bot.running
            or getattr(self, "_start_when_ready", False)
            or multi_busy
        ):
            try:
                self._update_restart_job = self.after(1000, self._wait_for_update_idle)
            except tk.TclError:
                pass
            return
        self._finish_update_restart()

    def _check_update_result(self):
        """Reconcile the last update attempt with the version actually running."""
        result = read_update_result(config.UPDATE_RESULT_PATH)
        if not result:
            return
        verdict = evaluate_update_result(result, CURRENT_VERSION)
        clear_update_result(config.UPDATE_RESULT_PATH)
        if not verdict:
            return
        if verdict["ok"]:
            if isinstance(getattr(self, "_update_view", None), dict):
                self._update_view.update(
                    {
                        "state": "up_to_date",
                        "version": CURRENT_VERSION,
                        "ratio": 1.0,
                        "received": 0,
                        "total": 0,
                        "step": 4,
                        "error": "",
                        "percent": 100,
                    }
                )
                refresh = getattr(self, "_refresh_update_view", None)
                if callable(refresh):
                    refresh()
            self.append_log(
                self._tr("update.log_running_after_update", version=CURRENT_VERSION)
            )
            try:
                self._show_update_progress(
                    self._tr("update.running_version", version=CURRENT_VERSION), 1.0
                )
            except Exception:
                pass
            return
        url = verdict.get("download_url") or RELEASE_PAGE_URL
        self._update_release_url = url
        detail = str(verdict.get("detail") or "").strip()
        failure_body = self._tr(
            "update.restart_failed_body",
            expected=verdict["expected"],
            actual=CURRENT_VERSION,
            url=url,
        )
        if detail:
            failure_body += "\n\n" + self._tr(
                "update.restart_failed_detail", detail=detail
            )
        if isinstance(getattr(self, "_update_view", None), dict):
            self._update_view.update(
                {
                    "state": "failed",
                    "version": verdict["expected"],
                    "ratio": 1.0,
                    "percent": 100,
                    "step": 4,
                    "error": failure_body,
                }
            )
            refresh = getattr(self, "_refresh_update_view", None)
            if callable(refresh):
                refresh()
            show_page = getattr(self, "show_page", None)
            if callable(show_page):
                show_page("update")
        self.append_log(
            self._tr(
                "update.log_restart_failed",
                expected=verdict["expected"],
                actual=CURRENT_VERSION,
                url=url,
            )
        )
        try:
            self._show_update_progress(
                self._tr(
                    "update.failed_note",
                    message=failure_body,
                ),
                0.0,
            )
        except Exception:
            pass
        try:
            button = getattr(self, "update_download_btn", None)
            if button is not None:
                button.configure(
                    state="normal",
                    text=self._tr(
                        "update.download_release", version=verdict["expected"]
                    ),
                )
                button.pack(anchor="w", pady=(8, 0))
        except (tk.TclError, AttributeError, ValueError):
            pass
        try:
            tk_messagebox.showwarning(
                self._tr("update.restart_failed_title"), failure_body
            )
        except (tk.TclError, RuntimeError):
            pass

    def _finish_update_restart(self):
        if self._closed or not self._update_restart_pending:
            return
        self._update_restart_pending = False
        version = self._updating_version
        if isinstance(getattr(self, "_update_view", None), dict):
            self._update_view.update(
                {
                    "state": "restarting",
                    "version": version or self._update_view.get("version") or CURRENT_VERSION,
                    "ratio": 1.0,
                    "percent": 100,
                    "step": 4,
                    "error": "",
                }
            )
            refresh = getattr(self, "_refresh_update_view", None)
            if callable(refresh):
                refresh()
        self._show_update_progress(self._tr("update.ready", version=version), 1.0)
        self.append_log(self._tr("update.log_restart", version=version))
        self.append_log(self._tr("update.log_ready", version=version))
        self._send_notification(
            self._tr("notify.update_title"),
            self._tr("notify.update_body", version=version),
        )
        watchdog = getattr(self, "_start_update_exit_watchdog", None)
        if callable(watchdog):
            watchdog()
        self._force_quit = True
        try:
            self.after(300, self.on_close)
        except tk.TclError:
            self.on_close()

    def _start_update_exit_watchdog(self):
        """Force the process to exit if the Tk close callback ever stalls.

        The detached helper waits for this PID before replacing the exe. A
        watchdog guarantees the update can never hang with the old window open.
        """
        if getattr(self, "_update_exit_started", False):
            return
        if not isinstance(self, tk.Tk):
            return
        self._update_exit_started = True

        def watch():
            time.sleep(8)
            try:
                config.emit("[UPDATE] Forcing process exit so the helper can finish.")
            except Exception:
                pass
            os._exit(0)

        threading.Thread(target=watch, daemon=True).start()

    def _paint_status(self):
        """Apply the state colour to the status line and headline."""
        style = ui.dashboard_style(self.appearance)
        try:
            branch = getattr(self.bot, "running", False)
            error = bool(
                self._status_error or getattr(self.bot, "engine_error", None)
            )
            if error:
                headline_key = "hero.headline.error"
            elif branch:
                headline_key = "hero.headline.running"
            elif getattr(self.bot, "browser_ready", False):
                headline_key = "hero.headline.ready"
            else:
                headline_key = "hero.headline.idle"
            color_key = "danger" if error else self._status_tone
            color = style.get(color_key, style["accent"])
            self.status_dot.configure(fg_color=color)
            self.status_lbl.configure(text_color=color)
            self.headline_lbl.configure(text=self._tr(headline_key))
        except (tk.TclError, AttributeError):
            pass

    def _apply_appearance(self):
        """Re-colour the main window after a light/dark switch."""
        if getattr(self, "pages", None) is not None:
            self.appearance = "light"
        style = ui.dashboard_style(self.appearance)
        try:
            self.configure(fg_color=style["bg"])
        except tk.TclError:
            pass
        for frame, fill_role, border_role in self._appearance_frames:
            options = {"fg_color": style[fill_role]}
            if border_role:
                options["border_color"] = style[border_role]
            try:
                frame.configure(**options)
            except tk.TclError:
                pass
        for line in self._appearance_lines:
            try:
                line.configure(fg_color=style["line"])
            except tk.TclError:
                pass
        for line in getattr(self, "_strong_lines", []):
            try:
                line.configure(fg_color=style["border_strong"])
            except tk.TclError:
                pass
        for label, role in self._appearance_labels:
            if role == "nav":
                continue
            try:
                label.configure(text_color=style[role])
            except (tk.TclError, KeyError):
                pass
        for widget, role in self._appearance_textboxes:
            try:
                widget.configure(
                    fg_color=style["log_bg"],
                    text_color=style[role],
                    scrollbar_button_color=style["scrollbar"],
                    scrollbar_button_hover_color=style["scrollbar"],
                )
            except tk.TclError:
                pass
        for slider in self._appearance_sliders:
            try:
                slider.configure(
                    fg_color=style["track"],
                    progress_color=style["accent"],
                    button_color=style["accent"],
                    button_hover_color=style["accent_press"],
                )
            except tk.TclError:
                pass
        for menu in self._appearance_menus:
            try:
                menu.configure(
                    corner_radius=8,
                    fg_color=style["surface_2"],
                    button_color=style["surface_2"],
                    button_hover_color=style["soft"],
                    text_color=style["text"],
                    dropdown_fg_color=style["surface"],
                    dropdown_hover_color=style["soft"],
                    dropdown_text_color=style["text"],
                )
            except tk.TclError:
                pass
        for switch in self._appearance_switches:
            try:
                switch.configure(
                    fg_color=style["track"],
                    progress_color=style["accent"],
                    button_color=style["surface"],
                    button_hover_color=style["surface"],
                    text_color=style["muted"],
                )
            except tk.TclError:
                pass
        for bar in self._appearance_bars:
            try:
                bar.configure(fg_color=style["track"], progress_color=style["accent"])
            except tk.TclError:
                pass
        self.brand_mark.set_background(style["rail"])
        dial = getattr(self, "hero_dial", None)
        if dial is not None:
            try:
                dial.set_appearance(self.appearance, background=style["bg"])
            except (tk.TclError, AttributeError):
                pass
        for badge in self.badges.values():
            badge.set_appearance(self.appearance)
        self.language_switch.set_appearance(self.appearance)
        alive = []
        for button, role in self._themed_buttons:
            try:
                button.configure(**ui.button_style(role, self.appearance))
            except tk.TclError:
                continue
            alive.append((button, role))
        self._themed_buttons = alive
        self._fit_tool_widths()
        self._paint_status()
        self._refresh_next_step()

    def _watch_scaling(self):
        """Re-pin Tk scaling and re-colour badges after a display/theme change."""
        self._scale_dpi = macos_module.refresh_scaling(
            tk, self, self._scale_dpi, is_mac=IS_MAC
        )
        try:
            appearance = ui.normalise_appearance(ctk.get_appearance_mode())
        except Exception:
            appearance = self.appearance
        if getattr(self, "pages", None) is not None:
            appearance = "light"
        if appearance != self.appearance:
            self.appearance = appearance
            self._apply_appearance()
            self._schedule_dialog_retheme()
        if self._closed:
            return
        try:
            self._scale_job = self.after(2000, self._watch_scaling)
        except tk.TclError:
            self._scale_job = None

    def update_telemetry(self, sensor, active):
        if sensor == "ENG":
            # Connected but idle is healthy; only failures turn this pill red.
            self.set_badge("ENG", "ok" if active else "idle", "READY" if active else "IDLE")

    def set_badge(self, name, state, detail=None):
        """Update a telemetry pill from any thread."""
        badge = self.badges.get(name)
        if badge is not None:
            schedule_ui(self, badge.set, state, detail)

    def on_settings_change(self, val=None):
        if getattr(self, "_updating_controls", False):
            return
        acts = int(round(self.act_slider.get()))
        acc = int(round(self.acc_slider.get()))
        mins = int(round(self.time_slider.get()))
        auto_chain = self.auto_chain_switch.get() == 1

        self.act_val_lbl.configure(
            text=self._tr(
                "activities.value_one" if acts == 1 else "activities.value_many",
                count=acts,
            )
        )
        self.acc_val_lbl.configure(text=self._tr("accuracy.value", count=acc))
        self.time_val_lbl.configure(text=self._tr("minutes.value", count=mins))

        self.bot.target_activities = acts
        self.bot.target_accuracy = acc
        self.bot.time_per_activity_mins = mins
        self.bot.question_count = int(getattr(self, "question_count", 20))
        self.bot.auto_chain = auto_chain
        setter = getattr(self.bot, "set_rhythm", None)
        if callable(setter):
            setter(self.rhythm_name)
        self.settings = orbit_state.normalise_settings(self._current_settings())
        self._sync_preset()
        self._sync_rhythm_buttons()
        if self.bot.running:
            # A settings change during a batch must move the estimate at once.
            self._refresh_estimate()

        if getattr(self, "_initialising_settings", True):
            self._refresh_next_step()
            return
        self._schedule_settings_save()

        if not self.bot.running:
            saved = orbit_state.load_batch(config.BATCH_STATE_PATH)
            if saved and saved["target"] != acts:
                orbit_state.clear_batch(config.BATCH_STATE_PATH)
                saved = None
            if saved:
                label = self._tr(
                    "progress.status", completed=saved["completed"], total=acts
                )
                self.prog_lbl.configure(
                    text=self._tr(
                        "progress.label", label=f"{label} ({self._tr('progress.saved')})"
                    )
                )
                self.prog_bar.set(saved["completed"] / acts)
                self.prog_pct_lbl.configure(
                    text="%d %%" % int(round(100 * saved["completed"] / max(1, acts)))
                )
                self.start_btn.configure(text=self._tr("resume"))
                remaining = self._estimated_remaining(acts, saved["completed"])
            else:
                self.prog_lbl.configure(
                    text=self._tr(
                        "progress.label",
                        label=self._tr("progress.status", completed=0, total=acts),
                    )
                )
                self.prog_bar.set(0.0)
                self.prog_pct_lbl.configure(text="0 %")
                self.start_btn.configure(text=self._tr("start"))
                remaining = self._estimated_remaining(acts, 0)
            self.remaining_seconds = remaining
            self.est_val_lbl.configure(text=ui.format_duration(remaining))
            self._update_orbit_dial(saved["completed"] if saved else 0, acts)
        self._refresh_next_step()

    def set_rhythm(self, code):
        """Choose the human rhythm and update the estimate at once."""
        self.rhythm_name = pacing.normalise_rhythm(code)
        setter = getattr(self.bot, "set_rhythm", None)
        if callable(setter):
            setter(self.rhythm_name)
        else:
            self.bot.rhythm_name = self.rhythm_name
        self._sync_rhythm_buttons()
        self.settings = orbit_state.normalise_settings(self._current_settings())
        if not getattr(self, "_initialising_settings", True):
            self._schedule_settings_save()
        self._refresh_estimate()

    def _sync_rhythm_buttons(self):
        """Show the chosen rhythm as the filled button."""
        buttons = getattr(self, "rhythm_buttons", None)
        if not buttons:
            return
        current = getattr(self, "rhythm_name", pacing.DEFAULT_RHYTHM)
        for code, button in buttons.items():
            role = "primary" if code == current else "outline"
            try:
                button.configure(**ui.button_style(role, self.appearance))
            except (tk.TclError, AttributeError):
                continue
            self._themed_buttons = [
                (item, role if item is button else item_role)
                for item, item_role in self._themed_buttons
            ]

    def _sync_question_buttons(self):
        """Show the chosen length as the filled button."""
        buttons = getattr(self, "question_buttons", None)
        if not buttons:
            return
        current = int(getattr(self, "question_count", 20))
        for code, button in buttons.items():
            value = orbit_state.QUESTION_CHOICES.get(code)
            role = "primary" if value == current else "outline"
            try:
                button.configure(**ui.button_style(role, self.appearance))
            except (tk.TclError, AttributeError):
                continue
            self._themed_buttons = [
                (item, role if item is button else item_role)
                for item, item_role in self._themed_buttons
            ]
        custom = getattr(self, "question_custom_btn", None)
        if custom is not None:
            is_custom = current not in tuple(orbit_state.QUESTION_CHOICES.values())
            role = "primary" if is_custom else "ghost"
            try:
                custom.configure(**ui.button_style(role, self.appearance))
            except (tk.TclError, AttributeError):
                pass
            self._themed_buttons = [
                (item, role if item is custom else item_role)
                for item, item_role in self._themed_buttons
            ]

    def _store_question_choice(self):
        self.settings = orbit_state.normalise_settings(self._current_settings())
        self._refresh_estimate()
        self._refresh_next_step()
        if not getattr(self, "_initialising_settings", True):
            self._schedule_settings_save()

    def on_questions_change(self, value):
        """Pick one of the three fixed lengths."""
        try:
            self.question_count = max(0, min(999, int(value)))
        except (TypeError, ValueError):
            return
        row = getattr(self, "question_custom_row", None)
        if row is not None:
            try:
                if row.winfo_manager():
                    row.pack_forget()
            except (tk.TclError, AttributeError):
                pass
        self._sync_question_buttons()
        self._store_question_choice()

    def toggle_custom_questions(self):
        """Open or close the small exact-number field."""
        row = getattr(self, "question_custom_row", None)
        entry = getattr(self, "question_custom_entry", None)
        if row is None or entry is None:
            return
        try:
            if row.winfo_manager():
                row.pack_forget()
                return
            entry.delete(0, "end")
            current = int(getattr(self, "question_count", 20))
            if current not in tuple(orbit_state.QUESTION_CHOICES.values()):
                entry.insert(0, str(current))
            row.pack(fill="x", pady=(8, 0))
            msg = getattr(self, "question_custom_msg", None)
            if msg is not None:
                msg.configure(text="")
            entry.focus_set()
        except (tk.TclError, AttributeError):
            pass

    def save_custom_questions(self):
        """Store an exact number from 1 to 999."""
        entry = getattr(self, "question_custom_entry", None)
        msg = getattr(self, "question_custom_msg", None)
        try:
            raw = entry.get().strip() if entry is not None else ""
        except (tk.TclError, AttributeError):
            raw = ""
        parts = raw.split()
        if len(parts) != 1:
            value = None
        else:
            try:
                value = int(parts[0])
            except ValueError:
                value = None
        if value is None or not 1 <= value <= 999:
            if msg is not None:
                try:
                    msg.configure(
                        text=self._tr("questions.invalid"),
                        text_color=ui.text_color("warn", self.appearance),
                    )
                except (tk.TclError, AttributeError):
                    pass
            return
        self.question_count = value
        row = getattr(self, "question_custom_row", None)
        try:
            if row is not None and row.winfo_manager():
                row.pack_forget()
        except (tk.TclError, AttributeError):
            pass
        self._sync_question_buttons()
        self._store_question_choice()

    def _estimated_remaining(self, acts, completed=0):
        """Seconds left: questions left x average time per question, pauses included."""
        left = max(0, int(acts or 0) - int(completed or 0))
        chosen = int(getattr(self, "question_count", 20) or 0)
        if chosen > 0:
            questions = chosen
        else:
            questions = max(
                1, int(getattr(self.bot, "current_total_questions", 0) or 0) or 20
            )
        minutes = int(getattr(self.bot, "time_per_activity_mins", 15) or 15)
        per_activity = minutes * 60.0 + pacing.average_pause(self.rhythm_name) * questions
        return int(round(left * per_activity))

    def _refresh_estimate(self):
        """Recompute the remaining time with the chosen rhythm's pauses."""
        label = getattr(self, "est_val_lbl", None)
        if label is None:
            return
        if getattr(self.bot, "running", False):
            acts = int(
                getattr(self.bot, "batch_target", 0)
                or getattr(self.bot, "target_activities", 0)
                or 0
            )
            completed = int(getattr(self.bot, "completed_activities", 0) or 0)
        else:
            try:
                acts = int(round(self.act_slider.get()))
            except (tk.TclError, AttributeError):
                acts = int(getattr(self.bot, "target_activities", 0) or 0)
            saved = orbit_state.load_batch(config.BATCH_STATE_PATH)
            completed = int(saved["completed"]) if saved else 0
        self.remaining_seconds = self._estimated_remaining(acts, completed)
        try:
            label.configure(text=ui.format_duration(self.remaining_seconds))
        except (tk.TclError, AttributeError):
            pass

    def _current_settings(self):
        return {
            "activities": int(round(self.act_slider.get())),
            "questions": int(getattr(self, "question_count", 20)),
            "minutes": int(round(self.time_slider.get())),
            "accuracy": int(round(self.acc_slider.get())),
            "rhythm": getattr(self, "rhythm_name", pacing.DEFAULT_RHYTHM),
            "auto_chain": self.auto_chain_switch.get() == 1,
            "language": self.settings.get("language", "auto"),
            "appearance": self.settings.get("appearance", "system"),
            "channel": self.settings.get("channel", "stable"),
            "notifications": bool(self.settings.get("notifications", True)),
            "reduce_motion": bool(self.settings.get("reduce_motion", False)),
            "auto_start": bool(self.settings.get("auto_start", False)),
            "onboarded": bool(self.settings.get("onboarded", False)),
            "update_url": self.settings.get("update_url", ""),
            "update_snooze_version": self.settings.get("update_snooze_version", ""),
            "update_snooze_until": self.settings.get("update_snooze_until", 0),
            "update_installed_version": self.settings.get("update_installed_version", ""),
        }

    def _manifest_url(self):
        """Release manifest for this platform, with the user's source first."""
        return default_manifest_url(
            is_windows=IS_WINDOWS, override=self.settings.get("update_url", "")
        )

    def _manifest_urls(self):
        """All manifest sources compared before an update is offered."""
        return candidate_manifest_urls(
            is_windows=IS_WINDOWS, override=self.settings.get("update_url", "")
        )

    def _schedule_settings_save(self):
        if self._settings_job is not None:
            try:
                self.after_cancel(self._settings_job)
            except (tk.TclError, ValueError):
                pass
        try:
            self._settings_job = self.after(400, self._save_settings_now)
        except tk.TclError:
            self._settings_job = None

    def _save_settings_now(self):
        self._settings_job = None
        values = self._current_settings()
        self.settings = orbit_state.normalise_settings(values)
        orbit_state.save_settings(config.SETTINGS_PATH, values)

    def _tick_timer(self):
        if self._closed or not self.countdown_active or not self.bot.running:
            return

        if self.remaining_seconds > 0:
            self.remaining_seconds -= 1
            self.est_val_lbl.configure(text=ui.format_duration(self.remaining_seconds))
            self.after(1000, self._tick_timer)
        else:
            self.est_val_lbl.configure(text=ui.format_duration(0))

    def on_engine_ready(self):
        """Called by the engine thread when the browser is usable."""
        schedule_ui(self, self._on_engine_ready)

    def _on_engine_ready(self):
        if self._closed:
            return
        self._reset_restart_button()
        self._sync_action_buttons()
        self._clear_engine_failure()
        self.set_badge("ENG", "ok", "RUN" if self.bot.running else "READY")
        self._paint_status()
        resume = self.bot.consume_resume_intent()
        if resume:
            self.append_log("[RESUME] Browser reconnected. Continuing the batch...")
            self.update_status(self._tr("engine.reconnected"))
        if getattr(self, "_planner_waiting_ready", False) and not getattr(
            self.bot, "running", False
        ):
            self._planner_waiting_ready = False
            ticker = getattr(self, "_planner_tick", None)
            if callable(ticker):
                try:
                    ticker(reschedule=False)
                except TypeError:
                    ticker()
        if self._start_when_ready or resume:
            self._start_when_ready = False
            self.start_bot()
        elif getattr(self, "_auto_resume_pending", False):
            self._auto_resume_pending = False
            try:
                saved = orbit_state.load_batch(config.BATCH_STATE_PATH)
            except Exception:
                saved = None
            if saved and not getattr(self.bot, "running", False):
                self.append_log(
                    self._tr("keepalive.log.auto_resume", slide=saved.get("question") or 0)
                )
                self.start_bot()
        self._refresh_next_step()

    def _sync_action_buttons(self):
        """Enable exactly one of Start/Pause for the current queue state."""
        states = ui.action_states(
            getattr(self.bot, "running", False), getattr(self, "_start_when_ready", False)
        )
        for button, state in ((self.start_btn, states["start"]), (self.stop_btn, states["pause"])):
            try:
                button.configure(state=state)
            except tk.TclError:
                pass

    def _clear_engine_failure(self):
        """Drop a handled failure so the next-step card leaves the error state."""
        self.bot.engine_error = None
        self._saved_engine_error = None
        self._paused_error = None
        try:
            clear_engine_error()
        except Exception:
            pass

    def _start_next_step_setup_check(self):
        """Run the existing setup probes once when the card shows a failure."""
        if getattr(self, "_closed", False) or getattr(self, "_next_step_setup_pending", False):
            return
        self._next_step_setup_pending = True

        def worker():
            try:
                report = health.check_report()
            except Exception as exc:
                report = {
                    "checks": [],
                    "status": "unknown",
                    "repairable": 0,
                    "error": str(exc),
                }
            schedule_ui(self, self._next_step_setup_ready, report)

        threading.Thread(target=worker, daemon=True).start()

    def _next_step_setup_ready(self, report):
        self._next_step_setup_pending = False
        if getattr(self, "_closed", False):
            return
        self._next_step_setup_report = report
        self._refresh_next_step()

    def _next_step_primary(self):
        """Run Resume, Retry or Start from the next-step card."""
        result = getattr(self, "_next_step_result", {}) or {}
        if result.get("primary_action") in ("resume", "retry", "start"):
            self.start_bot()

    def _next_step_repair(self):
        """Run the repair suggested by the existing setup check report."""
        result = getattr(self, "_next_step_result", {}) or {}
        repair = str(result.get("repair") or "")
        if repair in health.REPAIRS:
            self._run_setup_repair(repair)

    def _refresh_next_step(self):
        """Repaint the top card from saved batch, engine failure and setup checks."""
        if self._closed:
            return
        card = self.next_frame
        bot = self.bot
        try:
            saved = orbit_state.load_batch(config.BATCH_STATE_PATH)
        except Exception:
            saved = None
        if saved:
            try:
                if int(saved.get("target", 0)) != int(
                    getattr(bot, "target_activities", saved.get("target", 0))
                ):
                    saved = None
            except (TypeError, ValueError):
                saved = None
        settings = self.settings or {}
        activities = int(
            settings.get("activities", getattr(bot, "target_activities", 5)) or 5
        )
        minutes = int(
            settings.get("minutes", getattr(bot, "time_per_activity_mins", 15)) or 15
        )
        chosen_questions = int(
            settings.get("questions", getattr(self, "question_count", 20)) or 0
        )
        pause_seconds = (
            pacing.average_pause(
                getattr(self, "rhythm_name", pacing.DEFAULT_RHYTHM)
            )
            if chosen_questions > 0
            else 0.0
        )
        preset_name = orbit_state.match_preset(settings) if settings else "custom"
        paused_error = self._paused_error
        error = None
        if not paused_error:
            error = self._saved_engine_error or getattr(bot, "engine_error", None) or None
        result = orbit_state.resolve_next_step(
            running=bool(getattr(bot, "running", False)),
            queued=bool(self._start_when_ready),
            saved=saved,
            engine_error=error,
            paused_error=paused_error,
            selector_report=dict(getattr(bot, "selector_report", {}) or {}),
            setup_report=self._next_step_setup_report,
            preset=preset_name,
            preset_label=self._preset_display(preset_name),
            activities=activities,
            minutes=minutes,
            questions=chosen_questions,
            pause_seconds=pause_seconds,
        )
        self._next_step_result = result
        visible = result.get("kind") != "hidden"
        try:
            style = ui.dashboard_style(self.appearance)
            if not visible:
                if card.winfo_manager():
                    card.pack_forget()
                plan_head_idle = getattr(self, "plan_head_idle", None)
                if plan_head_idle is not None and not plan_head_idle.winfo_manager():
                    plan_head_idle.pack(fill="x")
                next_actions = getattr(self, "next_actions", None)
                if next_actions is not None and next_actions.winfo_manager():
                    next_actions.pack_forget()
                if not self.btn_frame.winfo_manager():
                    self.btn_frame.pack(fill="x")
                plan = getattr(self, "plan_frame", None)
                if plan is not None:
                    plan.configure(border_color=style["line"])
                self._fit_hero_wraps()
                self._update_orbit_dial()
                return
            is_error = result.get("kind") == "error"
            if is_error:
                border = style["danger"]
            elif result.get("kind") == "resume":
                border = style["accent"]
            else:
                border = style["line"]
            plan = getattr(self, "plan_frame", None)
            if plan is not None:
                plan.configure(border_color=border)
            plan_head_idle = getattr(self, "plan_head_idle", None)
            if plan_head_idle is not None and plan_head_idle.winfo_manager():
                plan_head_idle.pack_forget()
            if not card.winfo_manager():
                card.pack(fill="x")
            if self.btn_frame.winfo_manager():
                self.btn_frame.pack_forget()
            next_actions = getattr(self, "next_actions", None)
            if next_actions is not None and not next_actions.winfo_manager():
                next_actions.pack(fill="x")
            title = self._tr(result["title_key"])
            params = dict(result.get("body_params") or {})
            params["duration"] = ui.format_duration(result.get("duration_seconds", 0))
            body = self._tr(result["body_key"], **params)
            self.next_title.configure(
                text=title,
                text_color=style["danger"] if is_error else style["text"],
            )
            self.next_body.configure(text=body, text_color=style["muted"])
            ui.refresh_description(self.next_title, self._tr("a11y.next_card"))
            secondary_row = self.next_secondary_row

            def show_action(button):
                if button.winfo_manager():
                    return
                padx = (0, 6) if button is self.next_primary_btn else 0
                button.pack(side="left", fill="x", expand=True, padx=padx)

            primary_label = self._tr(result["primary_key"])
            self.next_primary_btn.configure(
                text=primary_label,
                width=self._stable_button_width(
                    result["primary_key"], minimum=120, padding=30
                ),
                state="normal",
            )
            show_action(self.next_primary_btn)
            ui.describe_widget(
                self.next_primary_btn, primary_label, self._tr("a11y.next_primary")
            )
            repair = str(result.get("repair") or "")
            if is_error and repair in health.REPAIRS:
                repair_label = self._tr("setup.repair." + repair)
                self.next_repair_btn.configure(
                    text=repair_label,
                    width=self._stable_button_width(
                        "setup.repair." + repair, minimum=100
                    ),
                    state="normal",
                )
                show_action(self.next_repair_btn)
                ui.describe_widget(
                    self.next_repair_btn, repair_label, self._tr("a11y.next_repair")
                )
            elif self.next_repair_btn.winfo_manager():
                self.next_repair_btn.pack_forget()
            if is_error:
                if not secondary_row.winfo_manager():
                    secondary_row.pack(fill="x", pady=(6, 0))
                support_key = (
                    "next.action.support_report"
                    if result.get("error_kind") == "selector"
                    else "next.action.support"
                )
                for index, (button, key, a11y_key, min_width) in enumerate(
                    (
                        (self.next_setup_btn, "next.action.setup", "a11y.next_setup", 120),
                        (self.next_support_btn, support_key, "a11y.next_support", 110),
                    )
                ):
                    label = self._tr(key)
                    button.configure(
                        text=label,
                        width=self._stable_button_width(key, minimum=min_width),
                        state="normal",
                    )
                    if not button.winfo_manager():
                        button.pack(
                            side="left",
                            fill="x",
                            expand=True,
                            padx=(0, 6) if index == 0 else 0,
                        )
                    ui.describe_widget(button, label, self._tr(a11y_key))
            else:
                if secondary_row.winfo_manager():
                    secondary_row.pack_forget()
                for button in (self.next_setup_btn, self.next_support_btn):
                    if button.winfo_manager():
                        button.pack_forget()
            self._fit_hero_wraps()
            self._update_orbit_dial()
        except tk.TclError:
            return

    def start_bot(self):
        if self.bot.running or getattr(self, "_preflight_running", False):
            return
        # A resume after a browser reconnect keeps the Farm limits of the
        # running batch; only a fresh Start clears them.
        if not getattr(self, "_farm_start_requested", False) and not getattr(
            self, "_farm_active", False
        ):
            clearer = getattr(self, "_clear_farm_batch", None)
            if callable(clearer):
                clearer()
        self._clear_engine_failure()
        guard_sync = getattr(self, "_sync_answer_guard", None)
        if callable(guard_sync):
            guard_sync()
        summary = getattr(self, "summary_card", None)
        if summary is not None:
            try:
                if summary.winfo_manager():
                    summary.pack_forget()
            except (tk.TclError, AttributeError):
                pass
        if not self.bot.browser_ready:
            # START is never a dead end: queue it and let the engine recover.
            self._start_when_ready = True
            if self.bot.engine_alive:
                self.append_log(self._tr("engine.start_queued_log"))
                self.update_status(self._tr("engine.start_queued_status"))
            else:
                self.append_log(self._tr("engine.start_restart_log"))
                self.restart_engine()
            self._sync_action_buttons()
            self._refresh_next_step()
            return
        setter = getattr(self.bot, "set_rhythm", None)
        if callable(setter):
            setter(self.rhythm_name)
        self._begin_preflight()

    def _begin_preflight(self):
        """Open the preflight panel and run the three checks in the background."""
        if self._closed or getattr(self, "_preflight_running", False):
            return
        if not self._open_preflight_dialog():
            return
        self._preflight_generation = getattr(self, "_preflight_generation", 0) + 1
        generation = self._preflight_generation
        self._preflight_running = True
        self._preflight_report = {}
        self._set_preflight_running_ui()
        self.append_log(self._tr("preflight.log.running"))
        self._launch_preflight_worker(generation)

    def _open_preflight_dialog(self):
        """Create or focus the Night Orbit preflight panel."""
        existing = getattr(self, "_preflight_window", None)
        if existing is not None and existing.winfo_exists():
            existing.lift()
            existing.focus_force()
            return True
        window, _close, content, footer, colors = self._open_dialog(
            "_preflight_window", "preflight", 680, 480, 560, 440
        )
        if window is None:
            return False
        window.protocol("WM_DELETE_WINDOW", self._close_preflight_window)
        self._preflight_rows = {}
        self._preflight_status_lbl = ctk.CTkLabel(
            content,
            text="",
            text_color=colors["muted"],
            font=_font("body", 10, "bold"),
            wraplength=560,
            justify="left",
            anchor="w",
            height=18,
        )
        self._preflight_status_lbl.pack(fill="x", pady=(0, 10))
        for check_id in preflight.PREFLIGHT_IDS:
            card = ctk.CTkFrame(
                content,
                corner_radius=12,
                border_width=1,
                border_color=colors["line"],
                fg_color=colors["surface"],
            )
            card.pack(fill="x", pady=4)
            head = ctk.CTkFrame(card, fg_color="transparent")
            head.pack(fill="x", padx=14, pady=(9, 2))
            ctk.CTkLabel(
                head,
                text=self._tr("preflight.check." + check_id),
                text_color=colors["text"],
                font=_font("body", 10, "bold"),
                anchor="w",
                height=18,
            ).pack(side="left")
            status = ctk.CTkLabel(
                head,
                text="…",
                text_color=colors["muted"],
                font=_font("mono", 8, "bold"),
                anchor="e",
                height=16,
            )
            status.pack(side="right")
            detail = ctk.CTkLabel(
                card,
                text="",
                text_color=colors["muted"],
                font=_font("body", 9),
                anchor="w",
                justify="left",
                wraplength=590,
                height=18,
            )
            detail.pack(fill="x", padx=14, pady=(0, 9))
            hint = ctk.CTkLabel(
                card,
                text="",
                text_color=ui.text_color("warn", self.appearance),
                font=_font("body", 9),
                anchor="w",
                justify="left",
                wraplength=590,
                height=18,
            )
            self._preflight_rows[check_id] = {
                "row": card,
                "status": status,
                "detail": detail,
                "hint": hint,
            }
        actions = ctk.CTkFrame(footer, fg_color="transparent")
        self._preflight_retry_btn = self._dialog_button(
            actions,
            "preflight.retry",
            self._retry_preflight,
            role="primary",
            width=176,
            height=32,
            font=_font("display", 9, "bold"),
        )
        action_buttons = [self._preflight_retry_btn]
        close_button = self._dialog_button(
            footer, "common.close", self._close_preflight_window, width=76, height=32
        )
        self._fit_dialog_footer(footer, actions, action_buttons, close_button)
        return True

    def _close_preflight_window(self, cancelled=True):
        """Close the panel and cancel any pending automatic start."""
        if cancelled and not getattr(self, "_farm_running_started", False):
            if getattr(self, "_farm_start_requested", False) and not getattr(
                self.bot, "running", False
            ):
                clearer = getattr(self, "_clear_farm_batch", None)
                if callable(clearer):
                    clearer()
        self._preflight_running = False
        self._preflight_generation = getattr(self, "_preflight_generation", 0) + 1
        window = getattr(self, "_preflight_window", None)
        self._preflight_window = None
        if window is not None:
            try:
                window.destroy()
            except tk.TclError:
                pass

    def _set_preflight_running_ui(self):
        try:
            for check_id, row in self._preflight_rows.items():
                row["status"].configure(
                    text="…", text_color=ui.text_color("muted", self.appearance)
                )
                row["detail"].configure(
                    text=self._tr(
                        "preflight.running_one",
                        check=self._tr("preflight.check." + check_id),
                    )
                )
                if row["hint"].winfo_manager():
                    row["hint"].pack_forget()
            self._preflight_status_lbl.configure(
                text=self._tr("preflight.running"),
                text_color=ui.text_color("info", self.appearance),
            )
            self._preflight_retry_btn.configure(state="disabled")
        except (tk.TclError, AttributeError):
            pass

    def _launch_preflight_worker(self, generation):
        def worker():
            try:
                report = self._run_preflight_checks()
            except Exception as exc:
                checks = [
                    {
                        "id": check_id,
                        "status": "fail",
                        "reason": "unexpected",
                        "detail": str(exc) or exc.__class__.__name__,
                    }
                    for check_id in preflight.PREFLIGHT_IDS
                ]
                report = preflight.resolve_report(checks)
            schedule_ui(self, self._preflight_finished, generation, report)

        threading.Thread(target=worker, daemon=True).start()

    def _run_preflight_checks(self):
        """Run the three checks in parallel; called from the worker thread."""
        try:
            hwids = candidate_hwids()
        except Exception:
            hwids = []
        hwid = hwids[0] if hwids else ""
        jobs = (
            (
                "licence",
                lambda: preflight.check_licence(
                    self.supabase,
                    self.username,
                    self.license_key,
                    hwid,
                    cache_path=config.LICENCE_CACHE_PATH,
                ),
            ),
            (
                "browser",
                lambda: preflight.check_browser(
                    assume_launchable=bool(
                        getattr(self.bot, "browser_ready", False)
                    )
                ),
            ),
            (
                "globalexam",
                lambda: preflight.check_globalexam(
                    probe=self._probe_live_globalexam_page,
                    require_activity=not getattr(
                        self.bot, "has_globalexam_credentials", lambda: False
                    )(),
                ),
            ),
        )
        results = {}

        def capture(check_id, call):
            try:
                results[check_id] = call()
            except Exception as exc:
                results[check_id] = {
                    "id": check_id,
                    "status": "fail",
                    "reason": "unexpected",
                    "detail": str(exc) or exc.__class__.__name__,
                }

        workers = [
            threading.Thread(target=capture, args=job, daemon=True)
            for job in jobs
        ]
        for worker in workers:
            worker.start()
        deadline = time.monotonic() + preflight.PAGE_PROBE_TIMEOUT + 3.0
        for worker in workers:
            worker.join(max(0.0, deadline - time.monotonic()))
        checks = []
        for check_id, _call in jobs:
            checks.append(
                results.get(check_id)
                or {
                    "id": check_id,
                    "status": "fail",
                    "reason": "timeout",
                    "detail": "preflight timeout",
                }
            )
        return preflight.resolve_report(checks)

    def _probe_live_globalexam_page(self):
        """Probe the engine's live page on its event loop; no second browser."""
        bot = self.bot
        page = getattr(bot, "page", None)
        loop = getattr(bot, "loop", None)
        if (
            not getattr(bot, "browser_ready", False)
            or page is None
            or loop is None
            or not loop.is_running()
        ):
            return {"not_ready": True, "url": "", "reachable": False}
        try:
            future = asyncio.run_coroutine_threadsafe(
                preflight.probe_globalexam_page(page), loop
            )
            return future.result(timeout=preflight.PAGE_PROBE_TIMEOUT + 2.0)
        except Exception as exc:
            config.emit(f"[PREFLIGHT] GlobalExam page probe failed: {exc}")
            return {"url": "", "reachable": False}

    def _preflight_ago(self, report):
        checks = report.get("checks") or []
        licence = next(
            (item for item in checks if item.get("id") == "licence"), {}
        ) or {}
        try:
            seconds = max(0.0, float(licence.get("age_seconds")))
        except (TypeError, ValueError):
            seconds = 0.0
        return ui.format_duration(seconds)

    def _preflight_detail_text(self, check):
        check_id = str(check.get("id") or "")
        reason = str(check.get("reason") or "unknown")
        fallback = {
            "licence": "preflight.detail.licence.invalid",
            "browser": "preflight.detail.browser.launch_failed",
            "globalexam": "preflight.detail.globalexam.unreachable",
        }.get(check_id, "preflight.hint.generic")
        key = self._preflight_key("preflight.detail", check_id, reason, fallback)
        return self._tr(key, ago=self._preflight_ago({"checks": [check]}))

    def _preflight_hint_text(self, check):
        check_id = str(check.get("id") or "")
        reason = str(check.get("reason") or "unknown")
        aliases = {
            ("licence", "offline_grace_expired"): "preflight.hint.licence.offline",
            ("licence", "offline_no_cache"): "preflight.hint.licence.offline",
            ("browser", "launch_timeout"): "preflight.hint.browser.launch_failed",
        }
        key = aliases.get((check_id, reason)) or self._preflight_key(
            "preflight.hint", check_id, reason, "preflight.hint.generic"
        )
        return self._tr(key)

    def _preflight_key(self, base, check_id, reason, fallback):
        for key in (f"{base}.{check_id}.{reason}", fallback):
            if key in i18n.CATALOG.get("en", {}):
                return key
        return "preflight.hint.generic"

    def _apply_preflight_licence(self, report):
        licence = next(
            (
                item
                for item in (report.get("checks") or [])
                if item.get("id") == "licence"
            ),
            None,
        )
        data = report.get("licence")
        if isinstance(data, dict) and data:
            self.license_data = {
                **getattr(self, "license_data", {}),
                **data,
            }
            self._refresh_licence_plan()
        if not licence:
            return
        status = licence.get("status")
        reason = str(licence.get("reason") or "")
        self._licence_offline = status == "warn"
        if status in ("ok", "warn"):
            self._licence_invalid = False
            try:
                self.set_badge("LIC", "warn" if status == "warn" else "ok", "OFFLINE" if status == "warn" else "OK")
            except Exception:
                pass
        elif status == "fail":
            # Every refused licence keeps the LIC badge and the history state
            # in error, not only blocked and expired.
            self._licence_invalid = True
            try:
                self.set_badge("LIC", "error", (reason or "fail").upper())
            except Exception:
                pass

    def _preflight_finished(self, generation, report):
        if self._closed or generation != getattr(self, "_preflight_generation", 0):
            return
        self._preflight_running = False
        self._preflight_report = report
        self._apply_preflight_licence(report)
        self._show_preflight_report(report)
        try:
            self._preflight_retry_btn.configure(state="normal")
        except (tk.TclError, AttributeError):
            pass
        if report.get("ok"):
            if report.get("offline"):
                ago = self._preflight_ago(report)
                self.append_log(self._tr("preflight.log.offline", ago=ago))
                self.update_status(
                    self._tr("preflight.detail.licence.offline_grace", ago=ago)
                )
            else:
                self.append_log(self._tr("preflight.log.passed"))
            try:
                self.after(700, lambda: self._complete_preflight_start(generation))
            except tk.TclError:
                self._complete_preflight_start(generation)
            return
        details = []
        for check in report.get("checks") or []:
            if check.get("status") in ("ok", "warn"):
                continue
            name = self._tr("preflight.check." + str(check.get("id")))
            text = f"{name}: {check.get('reason') or 'unknown'}"
            raw = str(check.get("detail") or "").strip()
            if raw:
                text += f" ({raw})"
            details.append(text)
        self.append_log(self._tr("preflight.log.failed", details="; ".join(details)))

    def _show_preflight_report(self, report):
        if self._closed or self._preflight_window is None:
            return
        checks = {
            item.get("id"): item for item in (report.get("checks") or [])
        }
        color_roles = {
            "ok": "success",
            "warn": "warn",
            "fail": "danger",
            "unknown": "muted",
        }
        for check_id in preflight.PREFLIGHT_IDS:
            row = self._preflight_rows.get(check_id)
            if not row:
                continue
            check = checks.get(check_id) or {
                "id": check_id,
                "status": "unknown",
                "reason": "unexpected",
                "detail": "",
            }
            status = str(check.get("status") or "unknown")
            color = ui.text_color(color_roles.get(status, "muted"), self.appearance)
            hint = self._preflight_hint_text(check) if status == "fail" else ""
            try:
                row["status"].configure(
                    text=self._tr("preflight.status." + status), text_color=color
                )
                row["detail"].configure(text=self._preflight_detail_text(check))
                if hint:
                    row["hint"].configure(text=hint)
                    if not row["hint"].winfo_manager():
                        row["hint"].pack(fill="x", padx=14, pady=(0, 9))
                elif row["hint"].winfo_manager():
                    row["hint"].pack_forget()
            except tk.TclError:
                pass
        passed = bool(report.get("ok"))
        try:
            self._preflight_status_lbl.configure(
                text=self._tr("preflight.passed" if passed else "preflight.failed"),
                text_color=ui.text_color("success" if passed else "danger", self.appearance),
            )
        except (tk.TclError, AttributeError):
            pass

    def _complete_preflight_start(self, generation):
        if self._closed or generation != getattr(self, "_preflight_generation", 0):
            return
        report = getattr(self, "_preflight_report", {}) or {}
        if not report.get("ok") or getattr(self, "_preflight_running", False):
            return
        self._close_preflight_window(cancelled=False)
        self._start_batch_now()

    def _retry_preflight(self):
        if self._closed or getattr(self, "_preflight_running", False):
            return
        if getattr(self, "_preflight_window", None) is None:
            return
        self._preflight_generation = getattr(self, "_preflight_generation", 0) + 1
        generation = self._preflight_generation
        self._preflight_running = True
        self._preflight_report = {}
        self._set_preflight_running_ui()
        self.append_log(self._tr("preflight.log.running"))
        self._launch_preflight_worker(generation)

    def _start_batch_now(self):
        """Start the queue after the preflight checks have passed."""
        if self.bot.running:
            return
        if getattr(self, "_farm_start_requested", False):
            self._farm_active = True
            self._farm_start_requested = False
            self._farm_running_started = True
        elif getattr(self, "_farm_active", False):
            # Resume after a reconnect: keep the Farm limits of the batch.
            self._farm_running_started = True
        else:
            self._farm_running_started = False
            clearer = getattr(self, "_clear_farm_batch", None)
            if callable(clearer):
                clearer()
            else:
                restore = getattr(self, "_restore_normal_activity_target", None)
                if callable(restore):
                    restore()
            # Cadran has no Auto-chain switch. Keep a planner or normal batch
            # moving until its target or the user's Stop.
            try:
                planner_on = bool(getattr(self, "_planner_enabled", lambda: False)())
            except Exception:
                planner_on = False
            if getattr(self, "_use_cadran", False) or planner_on:
                try:
                    self.bot.auto_chain = True
                except Exception:
                    pass
        self._start_when_ready = False
        self.bot.running = True
        self._batch_paused_recorded = False
        tracker = getattr(self, "_live_progress_tracker", None)
        if tracker is not None:
            tracker.reset(
                time.monotonic(), completed=getattr(self.bot, "completed_activities", 0)
            )
            self._live_progress_payload = {}
            self._set_live_progress_state(progress.STATE_RUNNING)

        if not self.countdown_active:
            self.countdown_active = True
            self._tick_timer()

        multi_bot = getattr(self, "_multi_bot", None)
        if getattr(self, "_multi_enabled", False) and multi_bot is not None:
            self._configure_multi_batch(multi_bot)
            multi_bot.running = True
            self.append_log(
                f"\n[ACCOUNT 2 STARTED] Queue: {self.bot.target_activities} activities"
            )
        self.set_badge("ENG", "ok", "RUN")
        self.update_status(self._tr("engine.running"))
        self.append_log(f"\n[STARTED] Queue: {self.bot.target_activities} activities")
        self._sync_action_buttons()
        self._refresh_next_step()

    def stop_bot(self, reason="user"):
        multi_bot = getattr(self, "_multi_bot", None)
        multi_interrupted = bool(
            multi_bot is not None and getattr(multi_bot, "running", False)
        )
        if not self.bot.running and not self._start_when_ready and not multi_interrupted:
            return
        self._start_when_ready = False
        interrupted = bool(self.bot.running and self.bot.target_activities > 0)
        self.bot.running = False
        if multi_bot is not None:
            multi_bot.running = False
        self.countdown_active = False
        self._paused_error = None
        setter = getattr(self, "_set_live_progress_state", None)
        if callable(setter):
            setter(progress.STATE_PAUSED)
        self.set_badge("ENG", "ok" if self.bot.browser_ready else "idle", "READY" if self.bot.browser_ready else "IDLE")
        self.update_status(self._tr("engine.paused"))
        report_idle = getattr(self.bot, "report_live_action", None)
        if callable(report_idle):
            report_idle(self._tr("live.screen.idle"))
        if reason != "planner":
            self.append_log("[PAUSED] Bot paused by user.")
        if interrupted and not self._batch_paused_recorded:
            recorder = getattr(self, "_record_batch_history", None)
            if callable(recorder):
                recorder("stopped")
            else:
                history.record_batch(
                    config.HISTORY_PATH,
                    target=self.bot.target_activities,
                    completed=self.bot.completed_activities,
                    minutes=self.bot.time_per_activity_mins,
                    accuracy=self.bot.target_accuracy,
                    status="stopped",
                )
            self._batch_paused_recorded = True
            self._refresh_history_window()
        if getattr(self, "_farm_active", False) or getattr(
            self, "_farm_start_requested", False
        ):
            clearer = getattr(self, "_clear_farm_batch", None)
            if callable(clearer):
                clearer()
            self._farm_completed = False
            self._farm_running_started = False
        if multi_interrupted:
            self._record_multi_history(2, "stopped")
            if reason != "planner":
                self.append_log("[ACCOUNT 2 PAUSED] Bot paused by user.")
            self._refresh_history_window()
        self._sync_action_buttons()
        self._refresh_next_step()

    def test_validation_click(self):
        """Run one detection pass on the current page and report the result."""
        if self._closed:
            return
        probe = getattr(self.bot, "probe_validation_click", None)
        result = probe() if callable(probe) else None
        if not isinstance(result, dict):
            result = {"found": False, "count": 0, "reason": "no_page"}
        if result.get("reason") == "no_page":
            text = self._tr("click_test.no_page")
        elif not result.get("found"):
            text = self._tr("click_test.none", count=int(result.get("count") or 0))
        else:
            box = result.get("box") or {}
            try:
                box_text = "x={:.0f} y={:.0f} w={:.0f} h={:.0f}".format(
                    float(box.get("x") or 0),
                    float(box.get("y") or 0),
                    float(box.get("width") or 0),
                    float(box.get("height") or 0),
                )
            except (TypeError, ValueError):
                box_text = "-"
            text = self._tr(
                "click_test.found",
                count=int(result.get("count") or 0),
                frame=result.get("frame") or "main",
                box=box_text,
                clickable=(
                    self._tr("click_test.yes")
                    if result.get("clickable")
                    else self._tr("click_test.no")
                ),
                text=str(result.get("text") or "")[:40],
            )
        self.append_log("[CLICK TEST] " + text)
        try:
            tk_messagebox.showinfo(self._tr("click_test.title"), text, parent=self)
        except (tk.TclError, RuntimeError):
            pass

    def restart_engine(self):
        """Reconnect the browser without making the user relaunch the app."""
        if self._closed:
            return
        self._clear_engine_failure()
        was_running = self.bot.running
        multi_bot = getattr(self, "_multi_bot", None)
        multi_was_running = bool(
            multi_bot is not None and getattr(multi_bot, "running", False)
        )
        self.bot.running = False
        self.countdown_active = False
        if multi_was_running and multi_bot is not None:
            multi_bot.running = False
        if getattr(self, "_multi_enabled", False) and multi_bot is not None:
            restart_multi = getattr(self, "_restart_multi_account_two", None)
            if callable(restart_multi):
                restart_multi(resume=multi_was_running)
        self._sync_action_buttons()
        self.append_log("[ENGINE] " + self._tr("engine.restarting"))
        self.update_status(self._tr("engine.restarting"))
        self.set_badge("ENG", "busy", "RESTART")
        restart_button = getattr(self, "restart_btn", None)
        if restart_button is not None:
            try:
                restart_button.configure(state="disabled")
            except tk.TclError:
                pass
        if self.bot.engine_alive:
            self.bot.request_restart()
            # request_restart() saw running=False; keep the batch intent from
            # before this manual restart so the queue continues by itself.
            self.bot.resume_after_reconnect = was_running
            # Covers the race where the loop ends just before it sees the flag.
            try:
                self.after(250, self._restart_if_idle)
            except tk.TclError:
                pass
            self._refresh_next_step()
            return
        # The loop is finished; reset it and start a new engine thread. If the
        # old thread is still unwinding, _start_background_thread retries.
        self.bot.reset_for_restart()
        # A manual restart must continue the batch even when the old loop died
        # before it could consume request_restart().
        self.bot.resume_after_reconnect = was_running
        self._start_background_thread()
        self._refresh_next_step()

    def _restart_if_idle(self):
        if self._closed or self.bot.engine_alive:
            return
        self.bot.reset_for_restart(preserve_resume=True)
        self._start_background_thread()

    def _reset_restart_button(self):
        button = getattr(self, "restart_btn", None)
        if button is None:
            return
        try:
            button.configure(state="normal")
        except tk.TclError:
            pass

    def copy_log(self):
        """Copy the visible activity log for a bug report or support message."""
        try:
            text = self.log_box.get("1.0", "end-1c")
            if not text.strip():
                return
            self.clipboard_clear()
            self.clipboard_append(text)
            self.update_idletasks()
        except (tk.TclError, AttributeError):
            return
        self.append_log(f"[SYSTEM] {self._tr('log.copied')}")

    def append_log(self, msg):
        # Mirror engine lifecycle, warnings and selector probes into the rotating
        # log, so a support bundle contains the real failure without exam content.
        if msg.startswith(("[FATAL]", "[ENGINE]", "[CRITICAL", "[SYSTEM]", "[WARNING]", "[SEL]", "[UPDATE]")):
            config.emit(msg)

        def _write():
            self.log_box.configure(state="normal")
            self.log_box.insert("end", msg + "\n")
            self.log_box.see("end")
            self.log_box.configure(state="disabled")
        schedule_ui(self, _write)

    def update_status(self, text):
        lower = text.lower()
        self._last_status = text

        def _apply():
            failed = lower.startswith(("error", "erreur"))
            self._status_error = failed
            if failed:
                self._status_tone = "danger"
                self.set_badge("ENG", "error", "STOP")
            elif self.bot.running:
                self._status_tone = "ok"
                self.set_badge("ENG", "ok", "RUN")
            elif "restart" in lower or "redémar" in lower:
                self._status_tone = "accent"
                self.set_badge("ENG", "busy", "RESTART")
            elif self.bot.browser_ready:
                self._status_tone = "ok"
                self.set_badge("ENG", "ok", "READY")
            else:
                self._status_tone = "accent"
                self.set_badge("ENG", "idle", "IDLE")
            self.status_lbl.configure(text=f"{self._tr('status.prefix')} {text}".upper())
            self._paint_status()
            ui.refresh_description(self.status_lbl, text)

        schedule_ui(self, _apply)

    def update_progress(self, ratio, label_text):
        target = max(0.0, min(1.0, float(ratio)))

        def _upd():
            # Animate instead of jumping: the bar reads as a native progress
            # indicator and a burst of engine updates cancels the previous run.
            self._progress_animation += 1
            token = self._progress_animation
            try:
                start = float(self.prog_bar.get())
            except (AttributeError, TypeError, ValueError):
                start = 0.0
            if self.settings.get("reduce_motion"):
                steps = [target]
            else:
                steps = ui.progress_steps(start, target, 10)

            def advance(index=0):
                if self._closed or token != self._progress_animation:
                    return
                self.prog_bar.set(steps[index])
                if index < len(steps) - 1:
                    self.after(16, lambda: advance(index + 1))

            advance()
            style = ui.dashboard_style(self.appearance)
            try:
                self.prog_bar.configure(
                    progress_color=style["ok"] if target >= 1.0 else style["accent"]
                )
                self.prog_pct_lbl.configure(text="%d %%" % int(round(target * 100)))
            except tk.TclError:
                pass
            self.prog_lbl.configure(
                text=self._tr("progress.label", label=label_text)
            )
            try:
                total = int(
                    getattr(self.bot, "target_activities", 0)
                    or self.settings.get("activities", 5)
                )
            except (AttributeError, TypeError, ValueError):
                total = 5
            self._update_orbit_dial(int(round(target * total)), total)
            if target >= 1.0:
                self.remaining_seconds = 0
                self.est_val_lbl.configure(text=ui.format_duration(0))
                self.start_btn.configure(text=self._tr("start"))

        schedule_ui(self, _upd)

    def _set_live_progress_state(self, state, extra=None):
        """Set a clear live state without waiting for the next engine event."""
        tracker = getattr(self, "_live_progress_tracker", None)
        if tracker is None:
            return
        now = time.monotonic()
        payload = dict(
            self._live_progress_payload or self._live_progress_tracker.payload or {}
        )
        if isinstance(extra, dict):
            payload.update(extra)
        payload["state"] = progress.normalise_state(state)
        payload["running"] = payload["state"] == progress.STATE_RUNNING
        self._live_progress_payload = payload
        self._live_progress_state = payload["state"]
        self._live_progress_tracker.update(payload, now)
        self._paint_live_progress(now)

    def _apply_live_progress(self, payload):
        """Store the latest small event and paint at most once per second."""
        if self._closed or not hasattr(self, "_live_progress_tracker"):
            return
        now = time.monotonic()
        payload = dict(payload or {})
        self._live_progress_payload = payload
        self._live_progress_pending = payload
        self._live_progress_state = progress.normalise_state(
            payload.get("state"), running=payload.get("running")
        )
        self._live_progress_tracker.update(payload, now)
        if self._live_progress_throttle.allow(now):
            self._paint_live_progress(now)
            return
        if self._live_progress_job is None:
            last = self._live_progress_throttle.last or now
            delay = max(
                50,
                int(
                    (self._live_progress_throttle.interval - (now - last))
                    * 1000
                ),
            )
            try:
                self._live_progress_job = self.after(
                    delay, self._flush_live_progress
                )
            except tk.TclError:
                self._live_progress_job = None

    def _flush_live_progress(self):
        self._live_progress_job = None
        if self._closed:
            return
        now = time.monotonic()
        self._live_progress_pending = None
        if not self._live_progress_throttle.allow(now):
            try:
                self._live_progress_job = self.after(
                    100, self._flush_live_progress
                )
            except tk.TclError:
                self._live_progress_job = None
            return
        self._paint_live_progress(now)

    def _paint_live_progress(self, now=None):
        """Paint one snapshot on the Tk thread; a broken widget cannot crash it."""
        if self._closed or not hasattr(self, "_live_progress_tracker"):
            return
        now = time.monotonic() if now is None else now
        try:
            snapshot = self._live_progress_tracker.snapshot(now)
            state = snapshot["state"]
            if state == progress.STATE_FINISHED:
                state_text = self._tr(
                    "engine.completed",
                    completed=snapshot["completed"],
                    target=snapshot["target"],
                )
            else:
                state_text = self._tr(snapshot["state_key"])
            style = ui.dashboard_style(self.appearance)
            if state in (progress.STATE_PAGE_CHANGED, progress.STATE_LICENCE_INVALID):
                state_color = style["danger"]
            elif state == progress.STATE_FINISHED:
                state_color = style["ok"]
            elif state == progress.STATE_PAUSED:
                state_color = style["muted"]
            else:
                state_color = style["sky"]
            self.live_state_lbl.configure(text=state_text, text_color=state_color)
            activity = snapshot["activity"] or self._tr("live.activity_unknown")
            self.live_activity_lbl.configure(text=activity)
            if snapshot["question"] > 0 and snapshot["questions"] > 0:
                step = self._tr(
                    "live.step",
                    question=snapshot["question"],
                    total=snapshot["questions"],
                )
            elif snapshot["question"] > 0:
                step = self._tr("live.step_unknown", question=snapshot["question"])
            else:
                step = ""
            self.live_step_lbl.configure(text=step)
            self.live_activity_bar.set(snapshot["activity_ratio"] or 0.0)
            self.live_elapsed_lbl.configure(
                text=self._tr(
                    "live.elapsed",
                    time=ui.format_duration(snapshot["elapsed_seconds"]),
                )
            )
            if snapshot["eta_minutes"] is None:
                eta = self._tr("live.eta_estimating")
            else:
                eta = self._tr("live.eta", minutes=snapshot["eta_minutes"])
            self.live_eta_lbl.configure(text=eta)
            self.live_answers_lbl.configure(
                text=self._tr("live.answers", count=snapshot["answers"])
            )
            if snapshot["score_available"]:
                score = self._tr("live.score", percent=snapshot["score"])
                score_color = style["ok"]
            else:
                score = self._tr("live.score_unavailable")
                score_color = style["muted"]
            self.live_score_lbl.configure(text=score, text_color=score_color)
        except (tk.TclError, AttributeError, TypeError, ValueError):
            return

    def _tick_live_progress(self):
        """Refresh elapsed time and ETA once per second, on the UI thread."""
        if self._closed or not hasattr(self, "_live_progress_tracker"):
            return
        try:
            now = time.monotonic()
            if self._live_progress_payload and self._live_progress_throttle.allow(now):
                self._paint_live_progress(now)
        except (tk.TclError, AttributeError, TypeError, ValueError):
            pass
        try:
            self.after(1000, self._tick_live_progress)
        except tk.TclError:
            pass

    def _stop_for_invalid_licence(self, reason="invalid"):
        """Log why 24-7 mode stops and close with the licence exit code."""
        self._licence_invalid = True
        setter = getattr(self, "_set_live_progress_state", None)
        if callable(setter):
            setter(progress.STATE_LICENCE_INVALID)
        self.exit_code = keepalive.EXIT_LICENCE_INVALID
        if reason in ("blocked", "expired", "pending", "refused"):
            message = self._tr("auth." + reason)
            try:
                self.update_status(message)
            except Exception:
                pass
        else:
            message = self._tr("keepalive.log.licence_invalid")
        try:
            self.append_log(message)
        except Exception:
            config.emit(message)
        self.on_close()

    def _stop_for_too_many(self, message):
        """Stop the app when two other computers already run this licence."""
        self._licence_invalid = True
        setter = getattr(self, "_set_live_progress_state", None)
        if callable(setter):
            setter(progress.STATE_LICENCE_INVALID)
        self.exit_code = keepalive.EXIT_LICENCE_INVALID
        try:
            tk_messagebox.showinfo(i18n.t("devices.title"), message)
        except tk.TclError:
            pass
        try:
            self.append_log(message)
        except Exception:
            config.emit(message)
        self.on_close()

    def _start_heartbeat(self):
        def ping():
            while not self.bot.shutdown_requested:
                if self.supabase:
                    try:
                        status, license_data = check_saved_licence_details(
                            self.supabase,
                            self.username,
                            self.license_key,
                            candidate_hwids()[0],
                        )
                    except Exception as exc:
                        status, license_data = "unavailable", None
                        config.emit(f"[!] Heartbeat failed: {exc}")
                    if status == "valid":
                        if license_data:
                            self.license_data = {
                                **getattr(self, "license_data", {}),
                                **license_data,
                            }
                            schedule_ui(self, self._refresh_licence_plan)
                        try:
                            preflight.save_licence_cache(
                                license_data or getattr(self, "license_data", {}),
                                licence_key=self.license_key,
                            )
                        except Exception:
                            pass
                        self.set_badge("NET", "ok", "ONLINE")
                    elif status in ("too_many_running", "device_not_registered"):
                        if status == "too_many_running":
                            message = i18n.t("auth.too_many_running")
                        else:
                            message = i18n.t(
                                "auth.device_not_registered",
                                code=candidate_hwids()[0],
                            )
                        config.emit(message)
                        schedule_ui(self, self._stop_for_too_many, message)
                        return
                    elif status in ("invalid", "blocked", "expired", "pending", "refused"):
                        try:
                            preflight.clear_licence_cache()
                        except Exception:
                            pass
                        self.set_badge("NET", "error", "AUTH")
                        message = (
                            i18n.t("auth." + status)
                            if status in ("blocked", "expired", "pending", "refused")
                            else i18n.t("keepalive.log.licence_invalid")
                        )
                        config.emit(message)
                        schedule_ui(self, self._stop_for_invalid_licence, status)
                        return
                    else:
                        self.set_badge("NET", "error", "OFFLINE")
                time.sleep(60)

        t = threading.Thread(target=ping, daemon=True)
        t.start()

    def _start_background_thread(self):
        if self._closed:
            return
        if self._engine_thread is not None and self._engine_thread.is_alive():
            if not self.bot.engine_alive:
                # The previous event loop is still closing. Do not leave the
                # Restart Engine button dead: try again once it has exited.
                try:
                    self.after(100, self._start_background_thread)
                except tk.TclError:
                    pass
            return

        def _runner():
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            self.bot.loop = loop
            try:
                loop.run_until_complete(self.bot.main_loop())
            except Exception as exc:
                self.append_log(f"\n[CRITICAL ENGINE ERROR] {exc}")
                self.update_status(self._tr("engine.crashed"))
            finally:
                try:
                    loop.close()
                except Exception:
                    pass
                schedule_ui(self, self._reset_restart_button)

        self._engine_thread = threading.Thread(target=_runner, daemon=True)
        self._engine_thread.start()

    # -- background mode, tray and live Bot screen ----------------------
    def _setup_tray(self):
        """Start the Windows tray / macOS menu bar icon when pystray is ready."""
        self._tray = None
        self._tray_ready = False
        if not (IS_MAC or IS_WINDOWS):
            return False
        try:
            controller = tray_module.TrayController(
                on_show=lambda: schedule_ui(self, self._show_from_tray),
                on_quit=lambda: schedule_ui(self, self.quit_app),
                title=self._tr("app.window_title", version=self.version),
                tr=self._tr,
            )
            if controller.start():
                self._tray = controller
                self._tray_ready = True
                self.append_log(self._tr("tray.ready"))
                return True
            if controller.error:
                config.emit("[TRAY] " + controller.error)
        except Exception as exc:
            config.emit(f"[TRAY] {exc.__class__.__name__}: {exc}")
        return False

    def hide_to_tray(self):
        """Hide the main window; the engine and licence heartbeat keep running."""
        if getattr(self, "_closed", False):
            return
        try:
            geometry = _logical_window_geometry(self)
            ui.save_window_geometry(config.WINDOW_STATE_PATH, geometry)
        except (tk.TclError, AttributeError):
            pass
        save = getattr(self, "_save_settings_now", None)
        if callable(save):
            try:
                save()
            except Exception:
                pass
        live = getattr(self, "_live_window", None)
        if live is not None:
            try:
                if live.winfo_exists():
                    live.withdraw()
            except (tk.TclError, AttributeError):
                pass
        try:
            self.withdraw()
        except (tk.TclError, AttributeError):
            pass
        self._hidden_to_tray = True

    def _show_from_tray(self):
        """Bring the hidden main window back from the tray/menu bar."""
        if getattr(self, "_closed", False):
            return
        self._hidden_to_tray = False
        try:
            self.deiconify()
        except (tk.TclError, AttributeError):
            pass
        try:
            self.lift()
        except (tk.TclError, AttributeError):
            pass
        try:
            self.focus_force()
        except (tk.TclError, AttributeError):
            pass
        live = getattr(self, "_live_window", None)
        if live is not None:
            try:
                if live.winfo_exists():
                    live.deiconify()
                    live.lift()
            except (tk.TclError, AttributeError):
                pass

    def focus_guard_card(self):
        """Show the window on Activity with the waiting watchdog card."""
        self._show_from_tray()
        show_tab = getattr(self, "_cadran_show_tab", None)
        if callable(show_tab):
            try:
                show_tab("activity", animate=False)
            except Exception:
                pass
        alert = getattr(self, "_cadran_guard_alert", None)
        update = getattr(self, "_cadran_guard_update", None)
        if isinstance(alert, dict) and alert and callable(update):
            try:
                update(alert)
            except Exception:
                pass

    def _poll_guard_focus_request(self):
        if getattr(self, "_closed", False):
            return
        try:
            if notify.consume_focus_request(config.GUARD_FOCUS_PATH):
                self.focus_guard_card()
        except Exception:
            pass
        finally:
            if not getattr(self, "_closed", False):
                try:
                    self.after(300, self._poll_guard_focus_request)
                except Exception:
                    pass

    def quit_app(self):
        """Explicit Quit button / tray menu: really stop the app."""
        self._force_quit = True
        self.on_close()

    def toggle_globalexam_password_visibility(self):
        """Show or hide the GlobalExam password in Settings."""
        entry = getattr(self, "globalexam_password_entry", None)
        button = getattr(self, "globalexam_eye_btn", None)
        if entry is None:
            return
        show = not bool(getattr(self, "_globalexam_show_password", False))
        self._globalexam_show_password = show
        try:
            entry.configure(show="" if show else "*")
            if button is not None:
                button.configure(
                    text=self._tr("login.hide_short" if show else "login.show_short")
                )
                ui.describe_widget(
                    button,
                    self._tr("login.hide_password" if show else "login.show_password"),
                    self._tr("login.a11y_password"),
                )
        except (tk.TclError, AttributeError):
            pass

    def open_support_form(self):
        """Visible Support button: build the report, then open the ticket form."""
        existing = getattr(self, "_support_report_window", None)
        if existing is not None:
            try:
                if existing.winfo_exists():
                    existing.deiconify()
                    existing.lift()
                    existing.focus_force()
                    return existing
            except (tk.TclError, AttributeError):
                pass
        creator = getattr(self, "create_support_report", None)
        if callable(creator):
            creator()
        return None

    def _create_globalexam_store(self):
        hwids = [str(hwid) for hwid in (candidate_hwids() or []) if hwid]
        if not hwids:
            return None
        return SessionStore(
            hwid=hwids[0],
            alternate_hwids=hwids[1:],
            path=config.GLOBALEXAM_SESSION_PATH,
            service="OrbitAutoPilotGlobalExam",
            account="globalexam",
        )

    def _load_globalexam_credentials(self):
        """Reload the encrypted GlobalExam account from the user data folder."""
        self._globalexam_email = ""
        self._globalexam_password = ""
        self._globalexam_password_saved = False
        try:
            store = self._create_globalexam_store()
            if store is None:
                self._globalexam_store = None
                return False
            self._globalexam_store = store
            stored = store.load()
        except Exception as exc:
            self._globalexam_store = None
            config.emit(f"[GLOBALEXAM] Could not load saved account: {exc}")
            return False
        if not isinstance(stored, dict):
            return False
        stored_email = str(stored.get("email") or "").strip()
        stored_password = str(stored.get("password") or "")
        if not (stored_email and stored_password):
            return False
        self._globalexam_email = stored_email
        self._globalexam_password = stored_password
        self._globalexam_password_saved = True
        return True

    def save_globalexam_account(self):
        """Persist the GlobalExam account and restart hidden sign-in."""
        email_entry = getattr(self, "globalexam_email_entry", None)
        password_entry = getattr(self, "globalexam_password_entry", None)
        try:
            email = str(email_entry.get() or "").strip() if email_entry else ""
            password = str(password_entry.get() or "") if password_entry else ""
        except Exception:
            email, password = "", ""
        label = getattr(self, "globalexam_status_lbl", None)
        tick = getattr(self, "globalexam_password_saved_lbl", None)
        if not email or not password:
            self._globalexam_password_saved = False
            if tick is not None:
                try:
                    tick.configure(text="")
                except (tk.TclError, AttributeError):
                    pass
            if label is not None:
                try:
                    label.configure(
                        text=self._tr("globalexam.missing"),
                        text_color=ui.text_color("danger", self.appearance),
                    )
                except (tk.TclError, AttributeError):
                    pass
            return False
        store = getattr(self, "_globalexam_store", None)
        if store is None:
            try:
                creator = getattr(self, "_create_globalexam_store", None)
                store = creator() if callable(creator) else None
            except Exception as exc:
                config.emit(f"[GLOBALEXAM] Could not open account storage: {exc}")
                store = None
            self._globalexam_store = store
        stored_ok = False
        if store is not None:
            try:
                stored_ok = bool(store.save({"email": email, "password": password}))
                if stored_ok:
                    reloaded = store.load()
                    stored_ok = (
                        isinstance(reloaded, dict)
                        and str(reloaded.get("email") or "").strip() == email
                        and str(reloaded.get("password") or "") == password
                    )
            except Exception as exc:
                config.emit(f"[GLOBALEXAM] Could not save account: {exc}")
                stored_ok = False
        if not stored_ok:
            config.emit(
                "[GLOBALEXAM] Account was not persisted to "
                + str(config.GLOBALEXAM_SESSION_PATH)
            )
        self._globalexam_password_saved = bool(stored_ok)
        if not stored_ok:
            if tick is not None:
                try:
                    tick.configure(text="")
                except (tk.TclError, AttributeError):
                    pass
            if label is not None:
                try:
                    label.configure(
                        text=self._tr("globalexam.save_failed"),
                        text_color=ui.text_color("danger", self.appearance),
                    )
                except (tk.TclError, AttributeError):
                    pass
            return False
        self._globalexam_email = email
        self._globalexam_password = password
        setter = getattr(self.bot, "set_globalexam_credentials", None)
        if callable(setter):
            setter(email, password)
        else:
            try:
                self.bot.globalexam_email = email
                self.bot.globalexam_password = password
            except Exception:
                pass
        if tick is not None:
            try:
                tick.configure(text=self._tr("globalexam.password_saved"))
            except (tk.TclError, AttributeError):
                pass
        if label is not None:
            try:
                label.configure(
                    text=self._tr("globalexam.saved"),
                    text_color=ui.text_color("success", self.appearance),
                )
            except (tk.TclError, AttributeError):
                pass
        self.append_log(self._tr("globalexam.saved_log"))
        if (
            getattr(self.bot, "engine_alive", False)
            and getattr(self.bot, "browser_ready", False)
            and not getattr(self.bot, "running", False)
        ):
            restart = getattr(self, "restart_engine", None)
            if callable(restart):
                try:
                    restart()
                except Exception:
                    pass
        return True

    def open_live_screen(self):
        """Open the small live popup with bot screenshots and action line."""
        existing = getattr(self, "_live_window", None)
        if existing is not None:
            try:
                if existing.winfo_exists():
                    existing.lift()
                    existing.focus_force()
                    return existing
            except (tk.TclError, AttributeError):
                pass
            self._live_window = None
        window, _close, content, footer, colors = self._open_dialog(
            "_live_window", "live.screen", 1280, 900, 640, 480
        )
        if window is None:
            return None
        window.protocol("WM_DELETE_WINDOW", self._close_live_screen)
        self._live_frame_data = None
        self._live_frame_key = None
        self._live_photo = None
        self._live_frame_lbl = ctk.CTkLabel(
            content,
            text=self._tr("live.screen.waiting"),
            text_color=colors["muted"],
            font=_font("body", 10),
            anchor="center",
            justify="center",
        )
        self._live_frame_lbl.pack(fill="both", expand=True, pady=(0, 8))
        self._live_action_lbl = ctk.CTkLabel(
            content,
            text="",
            text_color=colors["text"],
            font=_font("body", 10, "bold"),
            anchor="w",
            justify="left",
            wraplength=1040,
        )
        self._live_action_lbl.pack(fill="x", pady=(0, 4))
        close_button = self._dialog_button(
            footer, "common.close", self._close_live_screen, width=90, height=32
        )
        close_button.pack(side="right")
        activate = getattr(self.bot, "set_live_view_active", None)
        if callable(activate):
            try:
                activate(True)
            except Exception:
                pass
        self._refresh_live_screen()
        return window

    def _live_frame_box(self, frame_lbl):
        """Display box in real pixels: the label size, or the scaled default."""
        width = height = 0
        for getter_name in ("winfo_width", "winfo_height"):
            getter = getattr(frame_lbl, getter_name, None)
            if not callable(getter):
                continue
            try:
                value = int(getter() or 0)
            except (tk.TclError, TypeError, ValueError):
                value = 0
            if getter_name == "winfo_width":
                width = value
            else:
                height = value
        if width > 4 and height > 4:
            return width, height
        try:
            scale = max(1.0, ui.window_scale(self))
        except Exception:
            scale = 1.0
        return int(round(720 * scale)), int(round(420 * scale))

    def _paint_live_snapshot(self, snapshot):
        action_lbl = getattr(self, "_live_action_lbl", None)
        if action_lbl is not None:
            try:
                action_lbl.configure(
                    text=liveview.format_live_status(snapshot, self._tr)
                )
            except (tk.TclError, AttributeError):
                pass
        frame_lbl = getattr(self, "_live_frame_lbl", None)
        if frame_lbl is None:
            return
        frame = (snapshot or {}).get("frame")
        if frame:
            box_width, box_height = self._live_frame_box(frame_lbl)
            key = (frame, box_width, box_height)
            if key != getattr(self, "_live_frame_key", None):
                image = liveview.decode_frame(
                    frame,
                    max_width=box_width,
                    max_height=box_height,
                )
                if image is not None:
                    try:
                        from PIL import ImageTk

                        photo = ImageTk.PhotoImage(image)
                    except Exception:
                        photo = None
                    if photo is not None:
                        self._live_photo = photo
                        self._live_frame_data = frame
                        self._live_frame_key = key
                        try:
                            frame_lbl.configure(image=photo, text="")
                        except (tk.TclError, AttributeError):
                            pass
                        return
        if not frame and not getattr(self, "_live_photo", None):
            try:
                frame_lbl.configure(text=self._tr("live.screen.no_frame"))
            except (tk.TclError, AttributeError):
                pass

    def _refresh_live_screen(self):
        """Poll the engine snapshot once per second until the popup closes."""
        window = getattr(self, "_live_window", None)
        if getattr(self, "_closed", False) or window is None:
            return
        try:
            if not window.winfo_exists():
                self._close_live_screen()
                return
        except (tk.TclError, AttributeError):
            return
        snapshot = {}
        getter = getattr(self.bot, "live_view_snapshot", None)
        if callable(getter):
            try:
                snapshot = getter() or {}
            except Exception:
                snapshot = {}
        self._paint_live_snapshot(snapshot if isinstance(snapshot, dict) else {})
        try:
            self._live_job = self.after(
                liveview.LIVE_REFRESH_MS, self._refresh_live_screen
            )
        except (tk.TclError, AttributeError):
            self._live_job = None

    def _close_live_screen(self):
        window = getattr(self, "_live_window", None)
        self._live_window = None
        job = getattr(self, "_live_job", None)
        self._live_job = None
        if job is not None:
            try:
                self.after_cancel(job)
            except (tk.TclError, ValueError, AttributeError):
                pass
        activate = getattr(self.bot, "set_live_view_active", None)
        if callable(activate):
            try:
                activate(False)
            except Exception:
                pass
        if window is not None:
            try:
                window.destroy()
            except (tk.TclError, AttributeError):
                pass

    def on_close(self):
        if getattr(self, "_closed", False):
            return
        if (
            not getattr(self, "_force_quit", False)
            and not getattr(self, "_licence_invalid", False)
            and getattr(self, "exit_code", keepalive.EXIT_OK) == keepalive.EXIT_OK
            and getattr(self, "_tray_ready", False)
            and getattr(self, "_cadran_minimize_to_tray", True)
            and not getattr(self, "_update_restart_pending", False)
        ):
            self.hide_to_tray()
            return
        self._closed = True
        if getattr(self, "_update_restart_job", None) is not None:
            try:
                self.after_cancel(self._update_restart_job)
            except (tk.TclError, ValueError):
                pass
            self._update_restart_job = None
        self._update_restart_pending = False
        poll_job = getattr(self, "_update_poll_job", None)
        if poll_job is not None:
            try:
                self.after_cancel(poll_job)
            except (tk.TclError, ValueError):
                pass
            self._update_poll_job = None
        self._update_events = None
        try:
            geometry = _logical_window_geometry(self)
            ui.save_window_geometry(config.WINDOW_STATE_PATH, geometry)
        except (tk.TclError, AttributeError):
            pass
        if self._scale_job is not None:
            try:
                self.after_cancel(self._scale_job)
            except (tk.TclError, ValueError):
                pass
            self._scale_job = None
        if self._settings_job is not None:
            try:
                self.after_cancel(self._settings_job)
            except (tk.TclError, ValueError):
                pass
            self._settings_job = None
        planner_job = getattr(self, "_planner_tick_job", None)
        if planner_job is not None:
            try:
                self.after_cancel(planner_job)
            except (tk.TclError, ValueError):
                pass
            self._planner_tick_job = None
        self._save_settings_now()
        self.bot.running = False
        self.bot.shutdown_requested = True
        multi_bot = getattr(self, "_multi_bot", None)
        if multi_bot is not None:
            try:
                multi_bot.running = False
                multi_bot.shutdown_requested = True
            except Exception:
                pass
        close_live = getattr(self, "_close_live_screen", None)
        if callable(close_live):
            try:
                close_live()
            except Exception:
                pass
        tray = getattr(self, "_tray", None)
        if tray is not None:
            try:
                tray.stop()
            except Exception:
                pass
        self._tray = None
        self._tray_ready = False
        # Report offline in the background: a network round trip here froze the
        # window on quit (macOS shows the spinning beachball until it times out).
        threading.Thread(target=self._report_offline_status, daemon=True).start()
        self.destroy()

    def _report_offline_status(self):
        if not self.supabase:
            return
        try:
            report_session_status(
                self.supabase,
                self.username,
                self.license_key,
                candidate_hwids()[0],
                "OFFLINE",
            )
        except Exception as exc:
            config.emit(f"[!] Could not report offline status: {exc}")


# =====================================================================
# APPLICATION ENTRY POINT
# =====================================================================
SMOKE_REPORT_ENV = "ORBIT_SMOKE_REPORT"


def smoke_test(report_path=None):
    """``--smoke-test``: exercise the real macOS integrations a release depends on.

    ``--self-test`` only proves the bundle can import its dependencies. This mode
    additionally touches the machine (ioreg, Keychain, Chromium cache, Tk, bundle
    metadata), so the release workflow can verify the DMG on a real runner instead
    of trusting mocked unit tests. Every check reports and continues: one failure
    must not hide the others.
    """
    from . import launcher as updater
    from .orbit.engine import clear_singleton_locks
    from .orbit.hwid import legacy_hwid, read_platform_uuid
    from .orbit.macos import desired_tk_scaling, fit_window_size
    from .orbit.session import SessionStore, keychain_probe

    results = []
    lines = []

    def record(name, ok, detail=""):
        ok = bool(ok)
        results.append(ok)
        suffix = f" {detail}" if detail else ""
        lines.append(f"{name}={'OK' if ok else 'FAIL'}{suffix}")
        config.emit(lines[-1])

    def guarded(name, check):
        try:
            ok, detail = check()
        except Exception as exc:  # a diagnostic mode must report, never abort
            ok, detail = False, f"{exc.__class__.__name__}: {exc}"
        record(name, ok, detail)

    record("version", config.CURRENT_VERSION != "0.0.0", config.CURRENT_VERSION)
    record("platform", platform.system() == "Darwin", f"{platform.system()} {platform.machine()}")

    def data_dir_check():
        chosen = config.pick_writable_dir(config.candidate_data_dirs())
        return chosen == config.DATA_DIR, f"{chosen}"

    guarded("data_dir_writable", data_dir_check)

    def hwid_check():
        platform_uuid, source = read_platform_uuid(is_mac=True)
        primary = candidate_hwids()[0]
        ok = (
            bool(platform_uuid)
            and source in ("ioreg", "system_profiler")
            and primary.startswith("mac-")
            and len(primary) == 20
        )
        return ok, f"source={source} hwid={primary}"

    guarded("hwid_platform_uuid", hwid_check)

    def legacy_check():
        values = candidate_hwids()
        legacy = legacy_hwid()
        if legacy == values[0]:
            return True, f"legacy==primary ({legacy})"
        return len(values) == 2 and values[1] == legacy, f"legacy={legacy} candidates={len(values)}"

    guarded("hwid_legacy_fallback", legacy_check)

    def secrets_check():
        data, error = load_secrets()
        if error:
            return False, error
        return True, ",".join(sorted(data))

    guarded("bundled_secrets", secrets_check)

    workdir = tempfile.mkdtemp(prefix="orbit-smoke-")
    try:
        hwid_value = candidate_hwids()[0]
        keychain_available = keychain_probe(is_mac=IS_MAC)

        def keychain_check():
            service = f"{APP_NAME}.smoke.{os.getpid()}"
            path = os.path.join(workdir, "session.bin")
            payload = {"username": "smoke", "license_key": "SMOKE-1234"}
            writer = SessionStore(hwid=hwid_value, path=path, service=service, is_mac=True)
            if not writer.save(payload):
                return False, "neither the Keychain nor session.bin accepted the write"
            backend = writer.backend
            token = ""
            if os.path.isfile(path):
                with open(path, "r", encoding="ascii") as handle:
                    token = handle.read()
            reader = SessionStore(hwid=hwid_value, path=path, service=service, is_mac=True)
            restored = reader.load()
            writer.clear()
            cleared = SessionStore(
                hwid=hwid_value, path=path, service=service, is_mac=True
            ).load() is None
            readable = bool(token) and "smoke" not in token and "SMOKE-1234" not in token
            ok = restored == payload and cleared and readable
            if backend != "keychain" and os.environ.get("ORBIT_SMOKE_ALLOW_KEYCHAIN_FALLBACK") == "1":
                return True, f"backend={backend} (file fallback accepted)"
            return ok, f"backend={backend}"

        guarded("keychain_session", keychain_check)

        def file_session_check():
            path = os.path.join(workdir, "file-session.bin")
            store = SessionStore(hwid=hwid_value, path=path, is_mac=True, keychain=False)
            payload = {"username": "smoke", "license_key": "SMOKE-5678"}
            saved = store.save(payload) and store.backend == "file"
            restored = SessionStore(hwid=hwid_value, path=path, is_mac=True, keychain=False).load()
            mode = stat.S_IMODE(os.stat(path).st_mode) if os.path.exists(path) else None
            return saved and restored == payload and mode == 0o600, f"backend={store.backend} mode={mode}"

        guarded("file_session_fallback", file_session_check)

        def profile_lock_check():
            profile = os.path.join(workdir, "profile")
            os.makedirs(profile, exist_ok=True)
            os.symlink("stale-host-999999", os.path.join(profile, "SingletonLock"))
            os.symlink(
                f"{socket.gethostname()}-{os.getpid()}", os.path.join(profile, "SingletonCookie")
            )
            removed = clear_singleton_locks(profile)
            ok = "SingletonLock" in removed and "SingletonCookie" not in removed
            return ok, f"removed={','.join(removed) or 'none'}"

        guarded("profile_lock_recovery", profile_lock_check)
    finally:
        shutil.rmtree(workdir, ignore_errors=True)

    def browser_check():
        installed = detect_installed_browsers()
        names = ", ".join(browser.name for browser in installed) or "none"
        return True, f"installed={names} chromium={playwright_chromium_installed()}"

    guarded("browser_probe", browser_check)

    def health_check():
        # Browsers are probed above; the other setup checks are real machine
        # probes. Warn is acceptable on a runner (unsigned build, no Keychain).
        report = health.check_report(probes={"browser": True})
        return report["status"] != "fail", health.summarise(report)

    guarded("setup_health", health_check)

    def shortcuts_check():
        bindings = shortcut_bindings(is_mac=True)
        required = ("<Command-c>", "<Command-v>", "<Command-x>", "<Command-a>", "<Command-q>")
        return all(sequence in bindings for sequence in required), ",".join(sorted(bindings))

    guarded("macos_shortcuts", shortcuts_check)

    def geometry_check():
        retina = desired_tk_scaling(144, is_mac=True) == 2.0 and desired_tk_scaling(72, is_mac=True) == 1.0
        bounds = fit_window_size(680, 780, 1280, 800)
        return retina and bounds == (680, 682), f"retina={retina} bounds={bounds}"

    guarded("retina_geometry", geometry_check)

    def ui_polish_check():
        steps = ui.progress_steps(0.0, 1.0, 6)
        retina = macos_module.dpi_changed(None, 144.0) and not macos_module.dpi_changed(
            144.0, 146.0
        )
        badges = ui.badge_palette("ok", "dark")["dot"] != ui.badge_palette("error", "dark")["dot"]
        return steps[-1] == 1.0 and retina and badges, f"steps={len(steps)} retina={retina}"

    guarded("ui_polish", ui_polish_check)

    def native_menu_check():
        """The interface has no native menu bar and no menu helpers."""
        ok = (
            not hasattr(ui, "menu_spec")
            and not hasattr(ui, "build_menu")
            and not hasattr(GlobalExamDashboard, "_install_menu")
        )
        return ok, "menus=removed"

    guarded("native_menu", native_menu_check)

    def support_bundle_check():
        installed = detect_installed_browsers()
        report = support.gather_diagnostics(
            probes={
                "browsers": [browser.name for browser in installed],
                "chromium": playwright_chromium_installed(),
                "keychain": keychain_available,
                "hwid": hwid_value,
                "session_file": False,
            }
        )
        archive = support.write_support_bundle(
            workdir, report=report, timestamp=datetime(2024, 1, 1, 12, 0, 0)
        )
        with zipfile.ZipFile(archive) as bundle:
            names = set(bundle.namelist())
            stored = json.loads(bundle.read("diagnostics.json").decode("utf-8"))
        redacted = stored["security"]["hwid_redacted"]
        ok = {"diagnostics.json", "diagnostics.txt"} <= names
        ok = ok and bool(redacted) and redacted not in ("", hwid_value)
        ok = ok and stored["security"]["secrets_redacted"] is True
        return ok, f"files={','.join(sorted(names))} hwid={redacted}"

    guarded("support_bundle", support_bundle_check)

    def tk_check():
        interpreter = tk.Tcl()
        patchlevel = interpreter.eval("info patchlevel")
        try:
            root = tk.Tk()
        except tk.TclError as exc:
            first_line = str(exc).strip().splitlines()[0][:80] if str(exc).strip() else "TclError"
            return True, f"tcl={patchlevel} window=unavailable ({first_line})"
        try:
            root.withdraw()
            factor = apply_scaling(tk, root)
            screen = f"{root.winfo_screenwidth()}x{root.winfo_screenheight()}"
        finally:
            root.destroy()
        return True, f"tcl={patchlevel} window=ok scaling={factor} screen={screen}"

    guarded("tk_runtime", tk_check)

    def bundle_check():
        if not getattr(sys, "frozen", False):
            return True, "not frozen (source run)"
        contents = os.path.dirname(os.path.dirname(os.path.realpath(sys.executable)))
        with open(os.path.join(contents, "Info.plist"), "rb") as handle:
            info = plistlib.load(handle)
        version = str(info.get("CFBundleShortVersionString") or "")
        icon = str(info.get("CFBundleIconFile") or "")
        resources = os.path.join(contents, "Resources")
        icons = (
            sorted(name for name in os.listdir(resources) if name.endswith(".icns"))
            if os.path.isdir(resources)
            else []
        )
        icon_ok = bool(icon) and (icon in icons or f"{icon}.icns" in icons)
        archs = subprocess.run(
            ["lipo", "-archs", os.path.realpath(sys.executable)],
            capture_output=True,
            text=True,
            check=False,
        )
        arch_text = (getattr(archs, "stdout", "") or "").strip()
        retina = info.get("NSHighResolutionCapable") is True
        minimum = str(info.get("LSMinimumSystemVersion") or "")
        detail = (
            f"plist={version} icon={icon or 'missing'} icns={','.join(icons) or 'none'} "
            f"archs={arch_text} retina={retina} min={minimum or 'unset'}"
        )
        return (
            version == config.CURRENT_VERSION
            and icon_ok
            and bool(arch_text)
            and retina
            and bool(minimum)
        ), detail

    guarded("bundle_metadata", bundle_check)

    def updater_contract_check():
        good = {"version": "9.9.9", "macos_url": "https://example.com/a.dmg", "sha256": "a" * 64}
        parsed = updater.parse_manifest(good)
        rejected = False
        try:
            updater.parse_manifest(dict(good, macos_url="http://example.com/a.dmg"))
        except updater.UpdateError:
            rejected = True
        script = updater.build_helper_script(
            "/tmp/staged/OrbitAutoPilot.app",
            "/Applications/OrbitAutoPilot.app",
            4242,
            relaunch=False,
        )
        ok = parsed["version"] == "9.9.9" and rejected and "kill -0 4242" in script
        ok = ok and "open " not in script and updater.current_version() == config.CURRENT_VERSION
        return ok, f"launcher_version={updater.current_version()}"

    guarded("updater_contract", updater_contract_check)

    report_path = report_path or os.environ.get(SMOKE_REPORT_ENV)
    passed = all(results)
    lines.append(f"SMOKE RESULT: {'PASS' if passed else 'FAIL'} ({sum(results)}/{len(results)} checks)")
    config.emit(lines[-1])
    if report_path:
        try:
            with open(report_path, "w", encoding="utf-8") as handle:
                handle.write("\n".join(lines) + "\n")
        except OSError as exc:
            config.emit(f"FAIL cannot write smoke report: {exc}")
            return 1
    return 0 if passed else 1


def show_info(message, title=None):
    """Show a short information dialog; a --windowed .app has no console."""
    name = f"{config.DISPLAY_NAME} v{CURRENT_VERSION}"
    try:
        tk_messagebox.showinfo(title or name, message)
        return
    except (tk.TclError, RuntimeError):
        pass
    if IS_WINDOWS:
        try:
            import ctypes

            ctypes.windll.user32.MessageBoxW(
                0, str(message), title or name, 0x40
            )
        except Exception:
            pass


def show_fatal_error(message):
    """Surface a startup failure: a --windowed .app has no console to print to."""
    config.emit(f"[!] FATAL: {message}")
    try:
        tk_messagebox.showerror(f"{APP_NAME} v{CURRENT_VERSION}", message)
        return
    except (tk.TclError, RuntimeError):
        pass
    if IS_WINDOWS:
        try:
            import ctypes

            ctypes.windll.user32.MessageBoxW(
                0, str(message), f"{APP_NAME} v{CURRENT_VERSION}", 0x10
            )
        except Exception:
            pass


def self_test():
    """`--self-test`: prove a built bundle can import its dependencies and read its secrets."""
    failures = []
    config.emit(f"{APP_NAME} v{CURRENT_VERSION} self-test")
    config.emit(f"frozen={getattr(sys, 'frozen', False)} platform={platform.platform()} machine={platform.machine()}")
    config.emit(f"version_file={config.CURRENT_VERSION}")
    if config.CURRENT_VERSION == "0.0.0":
        failures.append("client/VERSION missing from the bundle")

    config.emit(f"app_dir={config.APP_DIR}")
    config.emit(f"data_dir={config.DATA_DIR}")

    try:
        interpreter = tk.Tcl()
        config.emit(f"tcl={interpreter.eval('info patchlevel')}")
    except (tk.TclError, RuntimeError) as exc:
        failures.append(f"Tk/Tcl unavailable: {exc}")

    config.emit(f"customtkinter={getattr(ctk, '__version__', 'unknown')}")

    secrets, error = load_secrets()
    if error:
        failures.append(error)
    else:
        config.emit("secrets=OK")

    driver = playwright_driver_command()
    if driver and os.path.isfile(driver[0]):
        config.emit("playwright_driver=OK")
    else:
        failures.append("Playwright driver missing from the bundle")

    installed = detect_installed_browsers()
    chromium_ready = playwright_chromium_installed()
    config.emit(f"browsers={', '.join(browser.name for browser in installed) or 'none'} chromium={chromium_ready}")

    if config.pick_writable_dir([config.DATA_DIR]) == config.DATA_DIR:
        config.emit("data_dir_writable=True")
    else:
        failures.append(f"{config.DATA_DIR} is not writable")

    if failures:
        for problem in failures:
            config.emit(f"FAIL {problem}")
        return 1
    config.emit("OK")
    return 0


def resume_saved_session(secrets, hwids=None):
    """Reopen a 24-7 run from the saved session, without asking for a password.

    Returns ``(status, data)`` where status is ``valid``, ``invalid``,
    ``unavailable`` or ``no_session``. Only the heartbeat function is called:
    it checks the licence key, the machine binding and the blacklist.
    """
    try:
        from supabase import create_client
    except Exception:
        return "unavailable", None
    try:
        hwids = list(hwids) if hwids is not None else candidate_hwids()
        if not hwids:
            return "no_session", None
        saved = SessionStore(hwid=hwids[0], alternate_hwids=hwids[1:]).load() or {}
        username = str(saved.get("username") or "").strip()
        license_key = str(saved.get("license_key") or "").strip()
        if not username or not license_key:
            return "no_session", None
        client = create_client(secrets["SUPABASE_URL"], secrets["SUPABASE_KEY"])
    except Exception:
        return "unavailable", None
    status, license_data = check_saved_licence_details(
        client, username, license_key, hwids[0]
    )
    if status == "valid":
        return "valid", {
            "email": (license_data or {}).get("ge_email") or "",
            "supabase": client,
            "username": username,
            "db_connected": True,
            "license_key": license_key,
            "license_data": license_data or {},
        }
    return status, None


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    ui.enable_windows_dpi_awareness()
    saved_settings = orbit_state.load_settings(config.SETTINGS_PATH)
    manifest_url = default_manifest_url(
        is_windows=IS_WINDOWS, override=saved_settings.get("update_url", "")
    )
    i18n.set_language(
        i18n.resolve_language(saved_settings.get("language", "auto"))
    )
    if getattr(sys, "frozen", False) or os.environ.get("ORBIT_LOG_TO_FILE") == "1":
        try:
            logging_setup.configure()
        except OSError:
            pass
    if "--supervise" in argv:
        return keepalive.run_supervisor()
    if "--diagnostics" in argv:
        # emit() tolerates a windowed bundle where sys.stdout is None.
        config.emit(json.dumps(support.gather_diagnostics(), indent=2, sort_keys=True))
        return 0
    if "--live-check" in argv:
        from .orbit import live_check

        return live_check.run_cli()
    if "--export-support-bundle" in argv:
        index = argv.index("--export-support-bundle")
        directory = argv[index + 1] if index + 1 < len(argv) else None
        try:
            path = support.write_support_bundle(directory)
        except OSError as exc:
            config.emit("[!] " + i18n.t("support.failed", message=exc))
            return 1
        config.emit(path)
        return 0
    if "--health-check" in argv:
        report = health.check_report()
        config.emit(json.dumps(report, indent=2, sort_keys=True))
        return 0 if report.get("status") != "fail" else 1
    if "--check-update" in argv:
        try:
            manifest = check_for_update(
                manifest_url=manifest_url,
                manifest_urls=candidate_manifest_urls(
                    is_windows=IS_WINDOWS,
                    override=saved_settings.get("update_url", ""),
                ),
                channel=saved_settings.get("channel", "stable"),
                is_windows=IS_WINDOWS,
            )
        except UpdateError as exc:
            config.emit("[!] " + str(exc))
            return 1
        if manifest:
            config.emit(json.dumps(manifest, sort_keys=True))
        else:
            config.emit(
                i18n.t("update.up_to_date", app=APP_NAME, version=CURRENT_VERSION)
            )
        return 0
    if "--smoke-test" in argv:
        report = None
        if "--smoke-report" in argv:
            index = argv.index("--smoke-report")
            report = argv[index + 1] if index + 1 < len(argv) else None
        return smoke_test(report)
    if "--self-test" in argv:
        return self_test()
    if "--version" in argv:
        config.emit(f"{APP_NAME} v{CURRENT_VERSION}")
        return 0
    if "--uninstall" in argv:
        if IS_WINDOWS and uninstall_windows():
            return 0
        config.emit("[!] Global Exam Bot could not start the uninstall helper.")
        return 1
    if "--update" in argv:
        try:
            manifest = run_update(
                manifest_url,
                manifest_urls=candidate_manifest_urls(
                    is_windows=IS_WINDOWS,
                    override=saved_settings.get("update_url", ""),
                ),
                channel=saved_settings.get("channel", "stable"),
                is_windows=IS_WINDOWS,
                result_path=config.UPDATE_RESULT_PATH,
            )
        except UpdateError as exc:
            config.emit("[!] " + str(exc))
            return 1
        config.emit(i18n.t("update.ready", version=manifest["version"]))
        return 0
    if "--focus-guard" in argv or any(
        str(item).lower().startswith(notify.FOCUS_SCHEME + ":")
        for item in argv
    ):
        notify.write_focus_request(config.GUARD_FOCUS_PATH)
        return 0

    # A manually extracted Windows exe or a second macOS copy is removed
    # before the GUI starts, so only the canonical install stays.
    if getattr(sys, "frozen", False):
        try:
            if IS_WINDOWS:
                if relocate_windows_install():
                    return 0
            elif sys.platform == "darwin":
                # Same role as the Windows relocation: an app opened from the
                # DMG, Downloads or a translocated path installs itself in
                # /Applications (or ~/Applications) and restarts from there.
                if relocate_macos_install(running_app=running_app_path()):
                    return 0
                cleanup_macos_installs(running_app=running_app_path())
        except Exception:
            logger = logging.getLogger(logging_setup.LOGGER_NAME)
            try:
                logger.exception("Startup relocation/cleanup failed")
            except Exception:
                pass
            config.emit("[!] " + traceback.format_exc())

    # Never run two copies at once. The 24-7 supervisor already holds the
    # lock and passes the flag to its child.
    lock = None
    if os.environ.get("ORBIT_INSTANCE_LOCK_HELD") != "1":
        lock = keepalive.SingleInstanceLock()
        if not lock.acquire():
            config.emit(i18n.t("keepalive.log.already_running"))
            show_info(
                i18n.t("keepalive.already_running.body"),
                i18n.t("keepalive.already_running.title"),
            )
            return 0
    try:
        return _run_gui(saved_settings, argv)
    except Exception as exc:
        _report_startup_failure(exc)
        return 1
    finally:
        if lock is not None:
            lock.release()


def _report_startup_failure(exc):
    """Log a pre-window startup failure and show a readable dialog."""
    details = traceback.format_exc()
    if details.strip() == "NoneType: None":
        details = f"{exc.__class__.__name__}: {exc}"
    report = "Startup failed:\n" + details
    logger = logging.getLogger(logging_setup.LOGGER_NAME)
    if not logger.handlers:
        try:
            logging_setup.configure()
        except Exception:
            pass
        logger = logging.getLogger(logging_setup.LOGGER_NAME)
    try:
        logger.error(report)
    except Exception:
        pass
    config.emit(report)
    show_fatal_error(
        i18n.t(
            "startup.failed",
            detail=f"{exc.__class__.__name__}: {exc}",
            url=RELEASE_PAGE_URL,
        )
    )


_MAC_POST_LOGIN_ERRORS = []


def _log_post_login_failure(exc):
    """Log a post-login failure with its traceback and return the details."""
    # Keep the exception (and its frames) alive: a dashboard that failed during
    # __init__ still owns a Tk root, and freeing it on macOS would destroy that
    # root while the login root is about to run its event loop again.
    _MAC_POST_LOGIN_ERRORS.append(exc)
    details = traceback.format_exc()
    if details.strip() == "NoneType: None":
        details = f"{exc.__class__.__name__}: {exc}"
    report = "Post-login dashboard startup failed:\n" + details
    logger = logging.getLogger(logging_setup.LOGGER_NAME)
    if not logger.handlers:
        try:
            logging_setup.configure()
        except Exception:
            pass
        logger = logging.getLogger(logging_setup.LOGGER_NAME)
    try:
        logger.error(report)
    except Exception:
        pass
    config.emit(report)
    return details


def _restore_login_after_failure(login, exc):
    """Show the error and bring the sign-in window back (macOS only)."""
    message = i18n.t(
        "login.dashboard_failed",
        detail=f"{exc.__class__.__name__}: {exc}",
    )
    restore = getattr(login, "restore_after_dashboard_failure", None)
    if callable(restore):
        try:
            restore(message)
        except Exception:
            pass
    try:
        tk_messagebox.showerror(
            i18n.t("login.dashboard_failed_title"), message, parent=login
        )
    except Exception:
        pass
    return message


def _login_license_data(login):
    return dict(getattr(login, "license_data", {}) or {})


def _run_macos_dashboard_after_login(login):
    """Open the dashboard on macOS without destroying the login root.

    The login root stays hidden and alive while the dashboard is built. A
    failure is logged with its traceback and the sign-in window comes back
    with the error, so the app never closes silently after a login.
    """
    while True:
        try:
            dashboard = GlobalExamDashboard(
                login.authorized_email,
                login.supabase,
                login.logged_username,
                login.db_connected,
                license_key=login.licensed_key,
                license_data=_login_license_data(login),
            )
        except Exception as exc:
            _log_post_login_failure(exc)
            _restore_login_after_failure(login, exc)
            login.mainloop()
            if not login.authenticated:
                return 0
            continue
        try:
            refresh_plan = getattr(dashboard, "_refresh_licence_plan", None)
            if callable(refresh_plan):
                refresh_plan()
            dashboard.mainloop()
            return getattr(dashboard, "exit_code", keepalive.EXIT_OK)
        except Exception as exc:
            _log_post_login_failure(exc)
            try:
                handover_tk_root_on_macos(dashboard)
            except Exception:
                pass
            _restore_login_after_failure(login, exc)
            login.mainloop()
            if not login.authenticated:
                return 0


def _run_gui(saved_settings, argv):
    secrets, error = load_secrets()
    if error:
        show_fatal_error(error)
        return 1

    appearance_setting = saved_settings.get("appearance", "system")
    try:
        ctk.set_appearance_mode(
            appearance_setting if appearance_setting in ("light", "dark") else "system"
        )
    except Exception:
        pass
            # Load the bundled Night Orbit TTFs for this process before any window opens.
    ui.register_bundled_fonts()
    loading = LoadingWindow(
        version=CURRENT_VERSION,
        appearance=appearance_setting,
        browser_probe=lambda: bool(
            detect_installed_browsers() or playwright_chromium_installed()
        ),
    )
    if not loading.run():
        return 0

    if saved_settings.get("auto_start"):
        try:
            saved_batch = orbit_state.load_batch(config.BATCH_STATE_PATH)
        except Exception:
            saved_batch = None
        if saved_batch:
            status, resumed = resume_saved_session(secrets)
            if status == "valid":
                config.emit(
                    i18n.t(
                        "keepalive.log.resume_auto",
                        completed=saved_batch["completed"],
                        total=saved_batch["target"],
                        slide=saved_batch.get("question") or 0,
                    )
                )
                resumed_license_data = resumed.get("license_data") or {}
                dashboard = GlobalExamDashboard(
                    resumed["email"],
                    resumed["supabase"],
                    resumed["username"],
                    resumed["db_connected"],
                    license_key=resumed["license_key"],
                    license_data=resumed_license_data,
                )
                refresh_plan = getattr(dashboard, "_refresh_licence_plan", None)
                if callable(refresh_plan):
                    refresh_plan()
                dashboard.mainloop()
                return getattr(dashboard, "exit_code", keepalive.EXIT_OK)
            if status in (
                "invalid",
                "blocked",
                "expired",
                "pending",
                "refused",
                "too_many_running",
                "device_not_registered",
            ):
                if status == "too_many_running":
                    message = i18n.t("auth.too_many_running")
                elif status == "device_not_registered":
                    message = i18n.t(
                        "auth.device_not_registered",
                        code=(candidate_hwids() or ["?"])[0],
                    )
                elif status in ("blocked", "expired", "pending", "refused"):
                    message = i18n.t("auth." + status)
                else:
                    message = i18n.t("keepalive.log.licence_invalid")
                config.emit(message)
                return keepalive.EXIT_LICENCE_INVALID
            if (
                status == "unavailable"
                and os.environ.get("ORBIT_SUPERVISED") == "1"
            ):
                config.emit(i18n.t("keepalive.log.network_unavailable"))
                return keepalive.EXIT_TRANSIENT

    login = LoginWindow(
        secrets["SUPABASE_URL"],
        secrets["SUPABASE_KEY"],
        appearance=appearance_setting,
    )
    login.mainloop()
    if not login.authenticated:
        return 0
    if IS_MAC:
        return _run_macos_dashboard_after_login(login)

    dashboard = GlobalExamDashboard(
        login.authorized_email,
        login.supabase,
        login.logged_username,
        login.db_connected,
        license_key=login.licensed_key,
        license_data=dict(getattr(login, "license_data", {}) or {}),
    )
    refresh_plan = getattr(dashboard, "_refresh_licence_plan", None)
    if callable(refresh_plan):
        refresh_plan()
    dashboard.mainloop()
    return getattr(dashboard, "exit_code", keepalive.EXIT_OK)


if __name__ == "__main__":
    sys.exit(main())
