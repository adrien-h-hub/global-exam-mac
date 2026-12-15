"""CustomTkinter UI and application entry point."""

import asyncio
import json
import os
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
import zipfile
from datetime import datetime
from tkinter import filedialog
from tkinter import messagebox as tk_messagebox

import customtkinter as ctk

from .launcher import (
    RELEASE_PAGE_URL,
    UpdateError,
    candidate_manifest_urls,
    check_for_update,
    clear_update_result,
    default_manifest_url,
    evaluate_update_result,
    has_rollback,
    read_update_result,
    rollback as rollback_update,
    run as run_update,
    update_target_info,
)
from .orbit import config
from .orbit import (
    auth,
    health,
    history,
    i18n,
    keepalive,
    logging_setup,
    macos as macos_module,
    notify,
    owner,
    pacing,
    plans,
    preflight,
    progress,
    renewal,
    state as orbit_state,
    support,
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
    browser_status_message,
    clear_engine_error,
    detect_installed_browsers,
    playwright_chromium_installed,
    playwright_driver_command,
    read_engine_error,
)
from .orbit.hwid import candidate_hwids
from .orbit.macos import apply_scaling, fit_window_size, shortcut_bindings
from .orbit.session import SessionStore

# Follow the macOS appearance: CustomTkinter restyles its chrome live and the
# badge/text palettes are re-synced by the dashboard's low-frequency watcher.
ctk.set_appearance_mode("system")
ctk.set_default_color_theme("blue")


def _font(role, size, weight="normal"):
    """Night Orbit type: Bricolage, Atkinson Hyperlegible or JetBrains Mono."""
    return ctk.CTkFont(family=ui.font_family(role), size=size, weight=weight)


def _canvas_font(role, size, weight="normal"):
    """Font tuple for tk.Canvas text drawn by the orbit dials."""
    return (ui.font_family(role), int(size), weight)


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


def _eyebrow_row(parent, text, style, font_size=8, pad=0):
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


def _window_header(parent, style, meta_key, version, platform_name, padx):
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


def schedule_ui(widget, callback, *args):
    """Run callback on the Tk thread, tolerating a window that is already gone.

    The browser engine and the heartbeat run in daemon threads and keep notifying
    the UI while the window closes, which raised TclError / "main thread is not in
    main loop" tracebacks on macOS.
    """
    if getattr(widget, "_closed", False):
        return

    def runner():
        if getattr(widget, "_closed", False):
            return
        callback(*args)

    try:
        widget.after(0, runner)
    except (tk.TclError, RuntimeError):
        pass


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


class BrandMark(tk.Canvas):
    """The Night Orbit orbit tile shown at the top left of each window."""

    def __init__(self, parent, size=30, background="#08111A"):
        super().__init__(
            parent,
            width=size,
            height=size,
            bg=background,
            highlightthickness=0,
            bd=0,
        )
        self.size = int(size)
        self.draw()

    def set_background(self, color):
        try:
            self.configure(bg=color)
        except tk.TclError:
            pass

    def draw(self):
        self.delete("all")
        size = float(self.size)
        self.create_polygon(
            _rounded_points(1, 1, size - 1, size - 1, size * 0.28),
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


class OrbitDial(tk.Canvas):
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
            highlightthickness=0,
            bd=0,
        )
        self._ratio = 0.0
        self._done = 0
        self._total = 0
        self._pct = 0
        self._caption = ""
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
        size = float(self.size)
        cx = cy = size / 2
        outer = size * 0.47
        self.create_oval(
            cx - outer,
            cy - outer,
            cx + outer,
            cy + outer,
            fill=colors["surface_2"] if self.variant == "loading" else "",
            outline=colors["line"],
            width=1,
            dash=(2, 8),
        )
        self.create_polygon(
            _orbit_points(cx, cy, outer * 0.92, outer * 0.40, -24),
            fill="",
            outline=colors["sky"],
            width=1.4,
        )
        self.create_polygon(
            _orbit_points(cx, cy, outer * 0.68, outer * 0.28, 32),
            fill="",
            outline=colors["accent"],
            width=1.1,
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
        size = float(self.size)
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
                font=_canvas_font("display", max(12, int(size * 0.13)), "bold"),
                tags="dynamic",
            )
            if self._caption:
                self.create_text(
                    cx,
                    cy + size * 0.095,
                    text=self._caption.upper(),
                    fill=on_planet,
                    font=_canvas_font("mono", max(5, int(size * 0.028)), "bold"),
                    tags="dynamic",
                )
        else:
            self.create_text(
                cx - size * 0.035,
                cy - size * 0.025,
                text=str(self._done),
                anchor="e",
                fill=colors["text"],
                font=_canvas_font("display", max(12, int(size * 0.17)), "bold"),
                tags="dynamic",
            )
            self.create_text(
                cx - size * 0.02,
                cy - size * 0.005,
                text=f"/{self._total}",
                anchor="w",
                fill=colors["muted"],
                font=_canvas_font("display", max(7, int(size * 0.075)), "bold"),
                tags="dynamic",
            )
            if self._caption:
                self.create_text(
                    cx,
                    cy + size * 0.095,
                    text=self._caption.upper(),
                    fill=colors["faint"],
                    font=_canvas_font("mono", max(5, int(size * 0.036)), "bold"),
                    tags="dynamic",
                )


class LanguageSwitch(ctk.CTkFrame):
    """The Night Orbit EN/FR switch: rounded border, amber active pill."""

    HALF_WIDTH = 32
    TOTAL_WIDTH = 72

    def __init__(self, parent, command=None, appearance="light"):
        self.appearance = ui.normalise_appearance(appearance)
        self.command = command
        self.value = "EN"
        colors = ui.dashboard_style(self.appearance)
        super().__init__(
            parent,
            corner_radius=8,
            border_width=1,
            fg_color="transparent",
            border_color=colors["line"],
            width=self.TOTAL_WIDTH,
            height=26,
        )
        self.pack_propagate(False)
        self.buttons = {}
        for code in ("EN", "FR"):
            button = ctk.CTkButton(
                self,
                text=code,
                width=self.HALF_WIDTH,
                height=20,
                corner_radius=5,
                border_width=0,
                font=_font("mono", 7, "bold"),
                command=lambda value=code: self.select(value),
            )
            button.pack(side="left", padx=(2, 0), pady=2)

            def on_key(_event, value=code):
                self.select(value)
                return "break"

            try:
                button._canvas.configure(takefocus=True)
                button._canvas.bind("<Return>", on_key)
                button._canvas.bind("<space>", on_key)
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
        colors = ui.dashboard_style(self.appearance)
        for code, button in self.buttons.items():
            if code == self.value:
                button.configure(
                    fg_color=colors["accent"],
                    hover_color=colors["accent"],
                    text_color=colors["accent_text"],
                )
            else:
                button.configure(
                    fg_color="transparent",
                    hover_color=colors["soft"],
                    text_color=colors["muted"],
                )
            ui.describe_widget(button, code, i18n.t("a11y.language"))

    def set_appearance(self, appearance):
        self.appearance = ui.normalise_appearance(appearance)
        colors = ui.dashboard_style(self.appearance)
        self.configure(fg_color="transparent", border_color=colors["line"])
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
        width, height = fit_window_size(860, 620, screen_width, screen_height)
        self.geometry(ui.center_geometry(width, height, screen_width, screen_height))
        self.resizable(False, False)
        self.minsize(720, 520)
        self.protocol("WM_DELETE_WINDOW", self.on_close)
        self._build_ui()
        apply_scaling(tk, self)

    def _build_ui(self):
        style = ui.dashboard_style(self.appearance)
        try:
            self.configure(fg_color=style["bg"])
        except tk.TclError:
            pass
        outer = ctk.CTkFrame(self, fg_color=style["bg"], corner_radius=0)
        outer.pack(fill="both", expand=True)

        _window_header(outer, style, "loading.meta.preflight", self.version, self.platform_name, 34)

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
        self.destroy()

    def on_close(self):
        if self._closed:
            return
        self.proceed = False
        self._closed = True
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
        width, height = fit_window_size(860, 650, screen_width, screen_height)
        self.geometry(ui.center_geometry(width, height, screen_width, screen_height))
        self.resizable(True, True)
        self.minsize(min(width, 760), min(height, 540))

        self.authenticated = False
        self.authorized_email = ""
        self.logged_username = ""
        self.licensed_key = ""
        self.license_data = {}
        self.show_pass = False
        self._closed = False
        self._verify_inflight = False
        self._approval_inflight = False
        self._renew_url = ""

        self.hwids = hwids or candidate_hwids()
        self.session = session or SessionStore(hwid=self.hwids[0])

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
        style = ui.dashboard_style(self.appearance)
        try:
            self.configure(fg_color=style["bg"])
        except tk.TclError:
            pass
        outer = ctk.CTkFrame(self, fg_color=style["bg"], corner_radius=0)
        outer.pack(fill="both", expand=True)

        _window_header(outer, style, "login.meta", self.version, self.platform_name, 34)

        body = ctk.CTkFrame(outer, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=34, pady=(18, 28))

        left = ctk.CTkFrame(body, fg_color="transparent")
        left.pack(side="left", fill="both", expand=True, padx=(0, 30))
        left_body = ctk.CTkFrame(left, fg_color="transparent")
        left_body.pack(anchor="w", expand=True)
        _eyebrow_row(left_body, i18n.t("login.eyebrow"), style, font_size=8).pack(
            anchor="w", pady=(0, 14)
        )
        ctk.CTkLabel(
            left_body,
            text=i18n.t("login.headline"),
            text_color=style["text"],
            font=_font("display", 36, "bold"),
            justify="left",
            anchor="w",
        ).pack(anchor="w")
        ctk.CTkLabel(
            left_body,
            text=i18n.t("login.lede"),
            text_color=style["muted"],
            font=_font("body", 11),
            wraplength=290,
            justify="left",
            anchor="w",
        ).pack(anchor="w", pady=(16, 0))
        ctk.CTkLabel(
            left,
            text=i18n.t("login.footer_note", version=self.version).upper(),
            text_color=style["faint"],
            font=_font("mono", 7),
            anchor="w",
            justify="left",
        ).pack(side="bottom", anchor="w")

        panel = ctk.CTkFrame(
            body,
            fg_color=style["surface"],
            border_width=1,
            border_color=style["line"],
            corner_radius=ui.DIALOG_RADIUS,
        )
        panel.pack(side="right", anchor="center")
        panel_head = ctk.CTkFrame(panel, fg_color="transparent")
        panel_head.pack(fill="x", padx=22, pady=(20, 10))
        _eyebrow_row(panel_head, i18n.t("login.panel"), style, font_size=8).pack(
            side="left"
        )

        saved = self.session.load() or {}
        saved_user = str(saved.get("username") or "")
        saved_key = str(saved.get("license_key") or "")
        form = ctk.CTkFrame(panel, fg_color="transparent")
        form.pack(fill="both", expand=True, padx=22, pady=(4, 18))

        def field_label(parent, key):
            ctk.CTkLabel(
                parent,
                text=i18n.t(key).upper(),
                text_color=style["muted"],
                font=_font("mono", 7, "bold"),
                anchor="w",
            ).pack(anchor="w", pady=(0, 5))

        def field_style():
            return {
                "width": 320,
                "height": 36,
                "corner_radius": ui.INPUT_RADIUS,
                "border_width": 1,
                "border_color": style["line"],
                "fg_color": style["rail"],
                "text_color": style["text"],
                "placeholder_text_color": style["faint"],
                "font": _font("body", 11),
            }

        field_label(form, "login.field.account")
        self.user_entry = ctk.CTkEntry(
            form, placeholder_text=i18n.t("login.username"), **field_style()
        )
        self.user_entry.pack(fill="x", pady=(0, 12))
        ui.describe_widget(
            self.user_entry, i18n.t("login.username"), i18n.t("login.a11y_username")
        )
        if saved_user:
            self.user_entry.insert(0, saved_user)

        field_label(form, "login.field.password")
        pass_row = ctk.CTkFrame(form, fg_color="transparent")
        pass_row.pack(fill="x", pady=(0, 12))
        self.pass_entry = ctk.CTkEntry(
            pass_row,
            placeholder_text=i18n.t("login.password"),
            show="*",
            **{**field_style(), "width": 250},
        )
        self.pass_entry.pack(side="left", fill="x", expand=True, padx=(0, 6))
        ui.describe_widget(
            self.pass_entry, i18n.t("login.password"), i18n.t("login.a11y_password")
        )
        self.eye_btn = ctk.CTkButton(
            pass_row,
            text=i18n.t("login.show_short"),
            width=64,
            height=36,
            corner_radius=ui.BUTTON_RADIUS,
            font=_font("mono", 8, "bold"),
            command=self.toggle_password_visibility,
            **ui.button_style("outline", self.appearance),
        )
        self.eye_btn.pack(side="right")
        ui.describe_widget(
            self.eye_btn, i18n.t("login.show_password"), i18n.t("login.a11y_password")
        )

        field_label(form, "login.field.key")
        self.key_entry = ctk.CTkEntry(
            form, placeholder_text=i18n.t("login.license_key"), **field_style()
        )
        self.key_entry.pack(fill="x", pady=(0, 16))
        ui.describe_widget(
            self.key_entry, i18n.t("login.license_key"), i18n.t("login.a11y_key")
        )
        if saved_key:
            self.key_entry.insert(0, saved_key)

        self.login_btn = ctk.CTkButton(
            form,
            text=i18n.t("login.authenticate"),
            width=320,
            height=40,
            corner_radius=ui.BUTTON_RADIUS,
            font=_font("display", 10, "bold"),
            command=self.verify_license,
            **ui.button_style("primary", self.appearance),
        )
        self.login_btn.pack(fill="x", pady=(0, 10))
        ui.describe_widget(
            self.login_btn, i18n.t("login.authenticate"), i18n.t("login.a11y_submit")
        )

        self.create_account_btn = ctk.CTkButton(
            form,
            text=i18n.t("login.create_account"),
            width=320,
            height=36,
            corner_radius=ui.BUTTON_RADIUS,
            font=_font("body", 9, "bold"),
            command=getattr(self, "open_account_request", lambda: None),
            **ui.button_style("outline", self.appearance),
        )
        self.create_account_btn.pack(fill="x", pady=(0, 10))
        ui.describe_widget(
            self.create_account_btn,
            i18n.t("login.create_account"),
            i18n.t("login.create_account"),
        )

        self.error_lbl = ctk.CTkLabel(
            form,
            text="",
            text_color=ui.text_color("danger", self.appearance),
            font=_font("body", 9),
            wraplength=310,
            justify="left",
            anchor="w",
        )
        self.error_lbl.pack(fill="x")

        # Shown only when the server says this computer has no device slot yet.
        self.approval_frame = ctk.CTkFrame(form, fg_color="transparent")
        self.machine_code_entry = ctk.CTkEntry(
            self.approval_frame,
            height=32,
            corner_radius=ui.INPUT_RADIUS,
            border_width=1,
            border_color=style["line"],
            fg_color=style["rail"],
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
            wraplength=310,
            justify="left",
            anchor="w",
        ).pack(fill="x", pady=(0, 6))
        code_row = ctk.CTkFrame(self.approval_frame, fg_color="transparent")
        code_row.pack(fill="x")
        self.approval_entry = ctk.CTkEntry(
            code_row,
            placeholder_text=i18n.t("login.approval_placeholder"),
            **{**field_style(), "width": 190, "height": 34},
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
            corner_radius=ui.BUTTON_RADIUS,
            font=_font("body", 8, "bold"),
            command=self.activate_device,
            **ui.button_style("primary", self.appearance),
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
            wraplength=310,
            justify="left",
            anchor="w",
        )
        self.renew_btn = ctk.CTkButton(
            self.renew_frame,
            text=i18n.t("renew.button"),
            width=320,
            height=36,
            corner_radius=ui.BUTTON_RADIUS,
            font=_font("body", 9, "bold"),
            command=self.open_renew_url,
            **ui.button_style("primary", self.appearance),
        )
        ui.describe_widget(
            self.renew_btn, i18n.t("renew.button"), i18n.t("renew.a11y")
        )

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
        self.destroy()

    def on_close(self):
        if getattr(self, "_closed", False):
            return
        self._closed = True
        self.destroy()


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
                "fg_color": style["rail"],
                "text_color": style["text"],
                "placeholder_text_color": style["faint"],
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


class GlobalExamDashboard(ctk.CTk):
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
        self._updating_version = ""
        self._update_checking = False
        self._update_installing = False
        self._update_restart_pending = False
        self._update_restart_job = None
        self._update_prompt_window = None
        self._available_update = None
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
        self._support_ticket_pending = None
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
        self.bot.set_rhythm(self.rhythm_name)
        if self.license_data:
            try:
                preflight.save_licence_cache(self.license_data)
            except Exception:
                pass

        self._closed = False
        self.appearance = ui.resolve_appearance(
            self.settings.get("appearance", "system"), is_mac=IS_MAC
        )
        _refresh_font_family(self)
        screen_width, screen_height = self.winfo_screenwidth(), self.winfo_screenheight()
        self._full_size = fit_window_size(920, 900, screen_width, screen_height)
        minimum = ui.window_minimums(*self._full_size, min_width=780, min_height=700)
        self._minimum_size = minimum
        self.resizable(True, True)
        self.minsize(*minimum)
        remembered = ui.clamp_geometry(
            ui.load_window_geometry(config.WINDOW_STATE_PATH),
            screen_width,
            screen_height,
            *minimum,
        )
        self._normal_geometry = remembered or ui.center_geometry(
            *self._full_size, screen_width, screen_height
        )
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

        apply_scaling(tk, self)
        self._build_ui()
        try:
            self.after(1000, self._tick_live_progress)
        except tk.TclError:
            pass
        self._initialising_settings = False
        self._paint_status()
        self.on_settings_change()
        if self._saved_engine_error:
            self._start_next_step_setup_check()
        bind_shortcuts(
            self,
            self.on_close,
            on_close=self.on_close,
            on_minimize=self.iconify,
            on_start=self.start_bot,
            on_pause=self.stop_bot,
        )
        self._start_background_thread()
        self._start_heartbeat()
        self._watch_scaling()
        self.protocol("WM_DELETE_WINDOW", self.on_close)
        # Report the result of a self-update once the window exists, then
        # check for a newer release without blocking startup.
        self.after(300, self._check_update_result)
        self.after(3000, self._run_startup_update_check)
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

    def _refresh_licence_plan(self):
        """Show the plan name and days left in the licence column."""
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
        self.btn_frame.grid_columnconfigure(0, weight=3)
        self.btn_frame.grid_columnconfigure(1, weight=2)
        self.start_btn = self._static(
            self._button(
                self.btn_frame,
                role="accent",
                text="",
                height=38,
                corner_radius=ui.BUTTON_RADIUS,
                font=_font("display", 10, "bold"),
                command=self.start_bot,
            ),
            "start",
        )
        self.start_btn.grid(row=0, column=0, sticky="ew", padx=(0, 8))
        self.stop_btn = self._static(
            self._button(
                self.btn_frame,
                role="outline",
                text="",
                height=38,
                corner_radius=ui.BUTTON_RADIUS,
                font=_font("display", 10, "bold"),
                command=self.stop_bot,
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
        self.QUESTION_BUTTON_WIDTH = 168
        self.CUSTOM_LINK_WIDTH = 124
        self._appearance_frames = []
        self._appearance_labels = []
        self._appearance_lines = []
        self._strong_lines = []
        self._appearance_sliders = []
        self._appearance_menus = []
        self._appearance_switches = []
        self._appearance_bars = []
        self._appearance_textboxes = []
        colors = ui.dashboard_style(self.appearance)
        self.configure(fg_color=colors["bg"])

        def section_label(parent, key, role="faint"):
            label = self._static(
                ctk.CTkLabel(
                    parent,
                    text="",
                    text_color=colors[role],
                    font=_font("mono", 8, "bold"),
                    anchor="w",
                    height=14,
                ),
                key,
            )
            self._appearance_labels.append((label, role))
            return label

        # -- left rail: brand, workspace nav, sensors, licence ------------
        self.rail_frame = ctk.CTkFrame(
            self, fg_color=colors["rail"], corner_radius=0, width=204
        )
        self.rail_frame.pack(side="left", fill="y")
        self.rail_frame.pack_propagate(False)
        self._appearance_frames.append((self.rail_frame, "rail", None))
        rail = self.rail_frame

        brand = ctk.CTkFrame(rail, fg_color="transparent")
        brand.pack(fill="x", padx=16, pady=(20, 0))
        self.brand_mark = BrandMark(brand, 34, colors["rail"])
        self.brand_mark.pack(side="left", padx=(0, 10))
        wordmark = _wordmark(brand, colors, stacked=True, size=13)
        wordmark.pack(side="left")
        self.wordmark_lbl = wordmark.primary_label
        self.wordmark_accent_lbl = wordmark.accent_label
        self._appearance_labels.append((self.wordmark_lbl, "text"))
        self._appearance_labels.append((self.wordmark_accent_lbl, "accent"))
        ui.describe_widget(self.wordmark_lbl, "Orbit AutoPilot", "Application title")

        self.nav_frame = ctk.CTkFrame(rail, fg_color="transparent")
        self.nav_frame.pack(fill="x", padx=12, pady=(24, 0))
        nav_title = self._static(
            ctk.CTkLabel(
                self.nav_frame,
                text="",
                text_color=colors["faint"],
                font=_font("mono", 7, "bold"),
                anchor="w",
                height=14,
            ),
            "nav.workspace",
        )
        nav_title.pack(fill="x", padx=8, pady=(0, 8))
        self._appearance_labels.append((nav_title, "faint"))
        active_nav = ctk.CTkFrame(
            self.nav_frame,
            fg_color=colors["nav_active"],
            corner_radius=ui.NAV_RADIUS,
            height=34,
        )
        active_nav.pack(fill="x", pady=(0, 3))
        active_nav.pack_propagate(False)
        self._appearance_frames.append((active_nav, "nav_active", None))
        active_dot = _dot(active_nav, colors["accent"], 6)
        active_dot.pack(side="left", padx=(12, 9))
        self._appearance_frames.append((active_dot, "accent", None))
        console_lbl = self._static(
            ctk.CTkLabel(
                active_nav,
                text="",
                text_color=colors["text"],
                font=_font("body", 10, "bold"),
                anchor="w",
                height=18,
            ),
            "nav.console",
        )
        console_lbl.pack(side="left")
        self._appearance_labels.append((console_lbl, "text"))

        self.activities_btn = self._tool_button(
            rail,
            "nav.activities",
            self.open_history,
            role="ghost",
            height=34,
            corner_radius=ui.NAV_RADIUS,
            font_role="body",
            font_size=10,
            anchor="w",
        )
        self.activities_btn.pack(fill="x", padx=12, pady=(0, 3))
        self.settings_btn = self._tool_button(
            rail,
            "nav.settings",
            self.open_preferences,
            role="ghost",
            height=34,
            corner_radius=ui.NAV_RADIUS,
            font_role="body",
            font_size=10,
            anchor="w",
        )
        self.settings_btn.pack(fill="x", padx=12, pady=(0, 3))

        sensors = ctk.CTkFrame(rail, fg_color="transparent")
        sensors.pack(fill="x", padx=16, pady=(20, 0))
        status_title_lbl = self._static(
            ctk.CTkLabel(
                sensors,
                text="",
                text_color=colors["faint"],
                font=_font("mono", 7, "bold"),
                anchor="w",
                height=14,
            ),
            "status.systems",
        )
        status_title_lbl.pack(fill="x", padx=4, pady=(0, 7))
        self._appearance_labels.append((status_title_lbl, "faint"))
        self.badges = {}
        self._sensor_keys = {
            "DB": "sensor.db",
            "LIC": "sensor.lic",
            "NET": "sensor.net",
            "ENG": "sensor.eng",
        }
        for name, key in self._sensor_keys.items():
            badge = StatusBadge(
                sensors, name, self.appearance, label=self._tr(key)
            )
            badge.pack(side="top", fill="x", pady=2)
            self.badges[name] = badge
        self.badges["DB"].set(
            "ok" if self.db_status else "error", "OK" if self.db_status else "DOWN"
        )
        self.badges["LIC"].set("ok", "OK")
        self.badges["NET"].set("idle", "-")
        self.badges["ENG"].set("idle", "IDLE")

        rail_footer = ctk.CTkFrame(rail, fg_color="transparent")
        self.rail_footer = rail_footer
        rail_footer.pack(side="bottom", fill="x", padx=16, pady=(0, 16))
        footer_line = ctk.CTkFrame(
            rail_footer, height=1, corner_radius=0, fg_color=colors["line"]
        )
        footer_line.pack(fill="x", pady=(0, 12))
        self._appearance_lines.append(footer_line)
        self.owner_btn = None
        if plans.is_owner(getattr(self, "license_data", {})):
            self.owner_btn = self._tool_button(
                rail_footer,
                "nav.owner",
                self.open_owner_panel,
                role="ghost",
                height=32,
                corner_radius=ui.NAV_RADIUS,
                font_role="body",
                font_size=9,
                anchor="w",
            )
            self.owner_btn.pack(fill="x", pady=(0, 10))
        licence_title_row = ctk.CTkFrame(rail_footer, fg_color="transparent")
        licence_title_row.pack(fill="x")
        licence_dot = _dot(licence_title_row, colors["ok"], 5)
        licence_dot.pack(side="left", padx=(0, 6))
        self._appearance_frames.append((licence_dot, "ok", None))
        licence_title = self._static(
            ctk.CTkLabel(
                licence_title_row,
                text="",
                text_color=colors["ok"],
                font=_font("body", 9, "bold"),
                anchor="w",
                height=14,
            ),
            "licence.active",
        )
        licence_title.pack(side="left")
        self._appearance_labels.append((licence_title, "ok"))
        self.email_lbl = ctk.CTkLabel(
            rail_footer,
            text=self._short_licence(),
            text_color=colors["text"],
            font=_font("body", 9),
            anchor="w",
            justify="left",
            wraplength=172,
            height=16,
        )
        self.email_lbl.pack(fill="x", pady=(4, 2))
        self._appearance_labels.append((self.email_lbl, "text"))
        self.licence_plan_lbl = ctk.CTkLabel(
            rail_footer,
            text="",
            text_color=colors["muted"],
            font=_font("body", 8),
            anchor="w",
            justify="left",
            wraplength=172,
            height=14,
        )
        self.licence_plan_lbl.pack(fill="x", pady=(0, 2))
        self._appearance_labels.append((self.licence_plan_lbl, "muted"))
        refresh_plan = getattr(self, "_refresh_licence_plan", None)
        if callable(refresh_plan):
            refresh_plan()
        meta_row = ctk.CTkFrame(rail_footer, fg_color="transparent")
        meta_row.pack(fill="x")
        licence_square = _dot(meta_row, colors["faint"], 4)
        licence_square.pack(side="left", padx=(0, 6))
        self._appearance_frames.append((licence_square, "faint", None))
        self.licence_meta_lbl = ctk.CTkLabel(
            meta_row,
            text=self._tr(
                "licence.meta", version=self.version, platform=self.platform_name
            ).upper(),
            text_color=colors["faint"],
            font=_font("mono", 7),
            anchor="w",
            justify="left",
            wraplength=160,
            height=12,
        )
        self.licence_meta_lbl.pack(side="left", fill="x", expand=True)
        self._appearance_labels.append((self.licence_meta_lbl, "faint"))
        lang_line = ctk.CTkFrame(
            rail_footer, height=1, corner_radius=0, fg_color=colors["line"]
        )
        lang_line.pack(fill="x", pady=(12, 10))
        self._appearance_lines.append(lang_line)
        # -- main column: top bar, hero, questions, plan, progress, log --
        self.main_frame = ctk.CTkFrame(self, fg_color=colors["bg"], corner_radius=0)
        self.main_frame.pack(side="left", fill="both", expand=True)
        self._appearance_frames.append((self.main_frame, "bg", None))

        self.header_frame = ctk.CTkFrame(
            self.main_frame, fg_color=colors["bg"], corner_radius=0
        )
        self.header_frame.pack(fill="x", padx=28, pady=(12, 0))
        self._appearance_frames.append((self.header_frame, "bg", None))
        self.breadcrumb_lbl = self._static(
            ctk.CTkLabel(
                self.header_frame,
                text="",
                text_color=colors["sky"],
                font=_font("mono", 8, "bold"),
                anchor="w",
                height=16,
            ),
            "nav.console",
        )
        self.breadcrumb_lbl.pack(side="left", pady=(4, 0))
        self._appearance_labels.append((self.breadcrumb_lbl, "sky"))
        self.tools_row = ctk.CTkFrame(self.header_frame, fg_color="transparent")
        self.tools_row.pack(side="right")
        self.update_btn = self._button(
            self.tools_row,
            role="outline",
            text="",
            width=self._update_button_width(),
            height=28,
            corner_radius=ui.NAV_RADIUS,
            font=_font("body", 9),
            command=self.on_update_press,
        )
        self.update_btn.pack(side="right", padx=(8, 0))
        self.language_switch = LanguageSwitch(
            self.tools_row, command=self.on_language_toggle, appearance=self.appearance
        )
        self.language_switch.pack(side="right")
        self.language_switch.set("FR" if i18n.get_language() == "fr" else "EN")

        # Renewal banner: shown when 5 days or less remain, or when expired.
        self.renew_frame = ctk.CTkFrame(
            self.main_frame,
            fg_color=colors["surface_2"],
            border_width=1,
            border_color=colors["line"],
            corner_radius=ui.CARD_RADIUS,
        )
        renew_row = ctk.CTkFrame(self.renew_frame, fg_color="transparent")
        renew_row.pack(fill="x", padx=16, pady=10)
        self.renew_lbl = ctk.CTkLabel(
            renew_row,
            text="",
            text_color=colors["text"],
            font=_font("body", 10, "bold"),
            anchor="w",
            justify="left",
            wraplength=430,
        )
        self.renew_lbl.pack(side="left", fill="x", expand=True)
        self.renew_btn = self._button(
            renew_row,
            role="primary",
            text="",
            width=120,
            height=30,
            corner_radius=ui.BUTTON_RADIUS,
            font=_font("body", 9, "bold"),
            command=self.open_renew_url,
        )
        self._static(self.renew_btn, "renew.button")
        ui.describe_widget(
            self.renew_btn, self._tr("renew.button"), self._tr("renew.a11y")
        )

        # The updater gets its own quiet progress line under the top bar. It
        # stays hidden until a download starts.
        self.update_panel = ctk.CTkFrame(
            self.main_frame, fg_color="transparent", corner_radius=0
        )
        self.update_note = ctk.CTkLabel(
            self.update_panel,
            text="",
            text_color=colors["accent"],
            font=_font("body", 9),
            anchor="w",
            justify="left",
        )
        self.update_note.pack(fill="x")
        self._appearance_labels.append((self.update_note, "accent"))
        self.update_bar = SegmentBar(
            self.update_panel, segments=10, height=4, appearance=self.appearance, gap=0
        )
        self.update_bar.set(0.0)
        self.update_bar.pack(fill="x", pady=(4, 0))
        self._appearance_bars.append(self.update_bar)

        # -- hero: editorial status + orbit dial -------------------------
        self.hero_frame = ctk.CTkFrame(
            self.main_frame, fg_color="transparent", corner_radius=0
        )
        self.hero_frame.pack(fill="x", padx=28, pady=(8, 0))
        self.hero_copy = ctk.CTkFrame(self.hero_frame, fg_color="transparent")
        self.status_row = ctk.CTkFrame(self.hero_copy, fg_color="transparent")
        self.status_row.pack(fill="x")
        self.status_dot = _dot(self.status_row, colors["accent"], 6)
        self.status_dot.pack(side="left", padx=(0, 8))
        installed = detect_installed_browsers()
        chromium_ready = playwright_chromium_installed()
        initial_status = browser_status_message(installed, chromium_ready)
        self.status_lbl = ctk.CTkLabel(
            self.status_row,
            text=f"{self._tr('status.prefix')} {initial_status}".upper(),
            text_color=colors["ok"],
            font=_font("mono", 8, "bold"),
            wraplength=520,
            justify="left",
            anchor="w",
            height=16,
        )
        self.status_lbl.pack(side="left", fill="x", expand=True)
        ui.describe_widget(self.status_lbl, self._tr("status.prefix"), initial_status)
        self.headline_lbl = ctk.CTkLabel(
            self.hero_copy,
            text=self._tr("hero.headline.idle"),
            text_color=colors["text"],
            font=_font("display", 30, "bold"),
            wraplength=500,
            justify="left",
            anchor="w",
        )
        self.headline_lbl.pack(fill="x", pady=(6, 0))
        self._appearance_labels.append((self.headline_lbl, "text"))
        self.hero_lede_lbl = self._static(
            ctk.CTkLabel(
                self.hero_copy,
                text="",
                text_color=colors["muted"],
                font=_font("body", 10),
                wraplength=500,
                justify="left",
                anchor="w",
                height=18,
            ),
            "hero.lede",
        )
        self.hero_lede_lbl.pack(anchor="w", pady=(8, 0))
        self._appearance_labels.append((self.hero_lede_lbl, "muted"))

        hero_meta = ctk.CTkFrame(self.hero_copy, fg_color="transparent")
        hero_meta.pack(fill="x", pady=(12, 0))

        def meta_item(label_key, value_text):
            group = ctk.CTkFrame(hero_meta, fg_color="transparent")
            group.pack(side="left", padx=(0, 16))
            label = self._static(
                ctk.CTkLabel(
                    group,
                    text="",
                    text_color=colors["faint"],
                    font=_font("mono", 7),
                    height=12,
                ),
                label_key,
            )
            label.pack(side="left", padx=(0, 5))
            self._appearance_labels.append((label, "faint"))
            value = ctk.CTkLabel(
                group,
                text=value_text,
                text_color=colors["text"],
                font=_font("mono", 7, "bold"),
                height=12,
            )
            value.pack(side="left")
            self._appearance_labels.append((value, "text"))
            return value

        today_text = datetime.now().strftime("%a %d %b").upper()
        if installed:
            browser_text = str(getattr(installed[0], "name", installed[0])).upper()
        elif chromium_ready:
            browser_text = "CHROMIUM"
        else:
            browser_text = self._tr("hero.browser.auto").upper()
        self.today_meta_lbl = meta_item("hero.meta.today", today_text)
        self.browser_meta_lbl = meta_item("hero.meta.browser", browser_text)

        self.hero_dial = OrbitDial(
            self.hero_frame,
            size=152,
            appearance=self.appearance,
            variant="dashboard",
            background=colors["bg"],
        )
        self.hero_dial.pack(side="right", padx=(14, 2), pady=(4, 0))
        self.hero_copy.pack(side="left", fill="both", expand=True)
        self.hero_frame.bind("<Configure>", self._fit_hero_wraps)

        # -- question length card: variant A, three fixed choices --------
        self.questions_frame = ctk.CTkFrame(
            self.main_frame,
            fg_color=colors["surface"],
            border_width=1,
            border_color=colors["line"],
            corner_radius=ui.CARD_RADIUS,
        )
        self.questions_frame.pack(fill="x", padx=28, pady=(10, 0))
        self._appearance_frames.append((self.questions_frame, "surface", "line"))
        q_inner = ctk.CTkFrame(self.questions_frame, fg_color="transparent")
        q_inner.pack(fill="x", padx=20, pady=(10, 12))
        q_head = ctk.CTkFrame(q_inner, fg_color="transparent")
        q_head.pack(fill="x")
        q_title = self._static(
            ctk.CTkLabel(
                q_head,
                text="",
                text_color=colors["muted"],
                font=_font("body", 9),
                anchor="w",
                height=14,
            ),
            "questions.label",
        )
        q_title.pack(side="left")
        self._appearance_labels.append((q_title, "muted"))
        q_hint = self._static(
            ctk.CTkLabel(
                q_head,
                text="",
                text_color=colors["faint"],
                font=_font("mono", 7),
                anchor="e",
                height=12,
            ),
            "questions.hint",
        )
        q_hint.pack(side="right")
        self._appearance_labels.append((q_hint, "faint"))
        q_row = ctk.CTkFrame(q_inner, fg_color="transparent")
        q_row.pack(fill="x", pady=(8, 0))
        self.question_buttons = {}
        for code in ("short", "normal", "all"):
            button = self._button(
                q_row,
                role="outline",
                text="",
                width=self.QUESTION_BUTTON_WIDTH,
                height=32,
                corner_radius=ui.BUTTON_RADIUS,
                font=_font("body", 9, "bold"),
                command=lambda value=orbit_state.QUESTION_CHOICES[code]: self.on_questions_change(
                    value
                ),
            )
            self._static(button, "questions." + code)
            button.pack(side="left", padx=(0, 8))
            self.question_buttons[code] = button
        self.question_custom_btn = self._tool_button(
            q_row,
            "questions.other",
            self.toggle_custom_questions,
            role="ghost",
            height=30,
            corner_radius=ui.NAV_RADIUS,
            font_role="body",
            font_size=9,
        )
        self.question_custom_btn.configure(width=self.CUSTOM_LINK_WIDTH)
        self.question_custom_btn.pack(side="right")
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
        self._appearance_labels.append((self.question_custom_lbl, "muted"))
        self.question_custom_entry = ctk.CTkEntry(
            self.question_custom_row,
            width=88,
            height=30,
            corner_radius=ui.INPUT_RADIUS,
            border_width=1,
            border_color=colors["line"],
            fg_color=colors["bg"],
            text_color=colors["text"],
            font=_font("mono", 9),
        )
        self.question_custom_entry.pack(side="left")
        self.question_custom_ok = self._button(
            self.question_custom_row,
            role="primary",
            text="",
            width=56,
            height=30,
            corner_radius=ui.BUTTON_RADIUS,
            font=_font("body", 9, "bold"),
            command=self.save_custom_questions,
        )
        self._static(self.question_custom_ok, "questions.custom_ok")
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

        # -- plan card: next batch, sliders, auto-chain and actions ------
        self.plan_frame = ctk.CTkFrame(
            self.main_frame,
            fg_color=colors["surface"],
            border_width=1,
            border_color=colors["line"],
            corner_radius=ui.CARD_RADIUS,
        )
        self.plan_frame.pack(fill="x", padx=28, pady=(10, 0))
        self._appearance_frames.append((self.plan_frame, "surface", "line"))
        plan_inner = ctk.CTkFrame(self.plan_frame, fg_color="transparent")
        plan_inner.pack(fill="x", padx=20, pady=(12, 12))

        plan_head = ctk.CTkFrame(plan_inner, fg_color="transparent")
        plan_head.pack(fill="x")
        self.next_slot = ctk.CTkFrame(plan_head, fg_color="transparent")
        self.preset_menu = ctk.CTkOptionMenu(
            plan_head,
            values=self._preset_menu_values(),
            width=140,
            height=28,
            corner_radius=8,
            font=_font("body", 9),
            dropdown_font=_font("body", 10),
            fg_color=colors["surface_2"],
            button_color=colors["surface_2"],
            button_hover_color=colors["soft"],
            text_color=colors["text"],
            dropdown_fg_color=colors["surface"],
            dropdown_hover_color=colors["soft"],
            dropdown_text_color=colors["text"],
            command=self.on_preset_change,
        )
        self.preset_menu.pack(side="right", anchor="n")
        self.next_slot.pack(side="left", fill="x", expand=True, padx=(0, 10))
        self.preset_menu.set(self._preset_display(orbit_state.match_preset(self.settings)))
        self._appearance_menus.append(self.preset_menu)
        ui.describe_widget(self.preset_menu, self._tr("a11y.preset"), self._tr("a11y.preset"))

        controls = ctk.CTkFrame(plan_inner, fg_color="transparent")
        controls.pack(fill="x", pady=(10, 0))
        slider_grid = ctk.CTkFrame(controls, fg_color="transparent")
        slider_grid.pack(fill="x")
        for column in range(3):
            slider_grid.grid_columnconfigure(column, weight=1, uniform="controls")

        def slider_cell(column, label_key):
            box = ctk.CTkFrame(slider_grid, fg_color="transparent")
            box.grid(
                row=0,
                column=column,
                sticky="ew",
                padx=(0, 14) if column < 2 else 0,
            )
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
            label.pack(anchor="w", pady=(0, 1))
            self._appearance_labels.append((label, "muted"))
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
            self._appearance_labels.append((value, "text"))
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
                command=self.on_settings_change,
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

        rhythm_row = ctk.CTkFrame(plan_inner, fg_color="transparent")
        rhythm_row.pack(fill="x", pady=(10, 0))
        rhythm_label = self._static(
            ctk.CTkLabel(
                rhythm_row,
                text="",
                text_color=colors["muted"],
                font=_font("body", 9),
                anchor="w",
                height=16,
            ),
            "rhythm.label",
        )
        rhythm_label.pack(side="left", padx=(0, 10))
        self._appearance_labels.append((rhythm_label, "muted"))
        self.rhythm_buttons = {}
        for code in pacing.RHYTHM_ORDER:
            button = self._button(
                rhythm_row,
                role="outline",
                text="",
                width=76,
                height=26,
                corner_radius=ui.NAV_RADIUS,
                font=_font("body", 8, "bold"),
                command=lambda value=code: self.set_rhythm(value),
            )
            self._static(button, "rhythm." + code)
            button.pack(side="left", padx=(0, 6))
            self.rhythm_buttons[code] = button
        self._sync_rhythm_buttons()

        auto_row = ctk.CTkFrame(plan_inner, fg_color="transparent")
        auto_row.pack(fill="x", pady=(8, 0))
        auto_left = ctk.CTkFrame(auto_row, fg_color="transparent")
        auto_left.pack(side="left")
        auto_label = self._static(
            ctk.CTkLabel(
                auto_left,
                text="",
                text_color=colors["muted"],
                font=_font("body", 9),
                anchor="w",
                height=16,
            ),
            "auto_chain",
        )
        auto_label.pack(side="left", padx=(0, 8))
        self._appearance_labels.append((auto_label, "muted"))
        self.auto_chain_switch = ctk.CTkSwitch(
            auto_left,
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
            command=self.on_settings_change,
        )
        if self.settings["auto_chain"]:
            self.auto_chain_switch.select()
        else:
            self.auto_chain_switch.deselect()
        self.auto_chain_switch.pack(side="left")
        self._appearance_switches.append(self.auto_chain_switch)
        ui.describe_widget(
            self.auto_chain_switch,
            self._tr("a11y.auto_chain"),
            self._tr("a11y.auto_chain"),
        )
        eta = ctk.CTkFrame(auto_row, fg_color="transparent")
        eta.pack(side="right")
        eta_label = self._static(
            ctk.CTkLabel(
                eta,
                text="",
                text_color=colors["muted"],
                font=_font("mono", 7),
                height=12,
            ),
            "eta.short",
        )
        eta_label.pack(side="left", padx=(0, 5))
        self._appearance_labels.append((eta_label, "muted"))
        self.est_val_lbl = ctk.CTkLabel(
            eta,
            text="",
            text_color=colors["text"],
            font=_font("mono", 8, "bold"),
            height=14,
        )
        self.est_val_lbl.pack(side="left")
        self._appearance_labels.append((self.est_val_lbl, "text"))

        self.action_area = ctk.CTkFrame(plan_inner, fg_color="transparent")
        self.action_area.pack(fill="x", pady=(10, 0))
        self._build_next_step_card(colors)

        # -- continuous batch progress -----------------------------------
        self.prog_frame = ctk.CTkFrame(self.main_frame, fg_color="transparent", corner_radius=0)
        self.prog_frame.pack(fill="x", padx=28, pady=(12, 0))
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
        self._appearance_labels.append((self.prog_lbl, "muted"))
        self.prog_pct_lbl = ctk.CTkLabel(
            batch_top,
            text="0 %",
            text_color=colors["text"],
            font=_font("mono", 8, "bold"),
            anchor="e",
        )
        self.prog_pct_lbl.pack(side="right")
        self._appearance_labels.append((self.prog_pct_lbl, "text"))
        self.prog_bar = SegmentBar(
            self.prog_frame, segments=10, height=6, appearance=self.appearance, gap=0
        )
        self.prog_bar.set(0.0)
        self.prog_bar.pack(fill="x", pady=(7, 0))
        self._appearance_bars.append(self.prog_bar)
        ui.describe_widget(
            self.prog_bar, self._tr("a11y.progress"), self._tr("a11y.progress")
        )

        # -- live batch and activity progress ----------------------------
        self.live_frame = ctk.CTkFrame(
            self.prog_frame,
            fg_color=colors["surface"],
            corner_radius=12,
            border_width=1,
            border_color=colors["line"],
        )
        self.live_frame.pack(fill="x", pady=(8, 0))
        self._appearance_frames.append((self.live_frame, "surface", "line"))
        live_top = ctk.CTkFrame(self.live_frame, fg_color="transparent")
        live_top.pack(fill="x", padx=12, pady=(8, 0))
        self.live_state_lbl = ctk.CTkLabel(
            live_top,
            text="",
            text_color=colors["sky"],
            font=_font("mono", 8, "bold"),
            anchor="w",
            height=14,
        )
        self.live_state_lbl.pack(side="left")
        self._appearance_labels.append((self.live_state_lbl, "sky"))
        self.live_activity_lbl = ctk.CTkLabel(
            live_top,
            text="",
            text_color=colors["text"],
            font=_font("body", 10, "bold"),
            anchor="w",
            height=16,
        )
        self.live_activity_lbl.pack(side="left", padx=(10, 0), fill="x", expand=True)
        self._appearance_labels.append((self.live_activity_lbl, "text"))
        self.live_step_lbl = ctk.CTkLabel(
            live_top,
            text="",
            text_color=colors["muted"],
            font=_font("mono", 8),
            anchor="e",
            height=14,
        )
        self.live_step_lbl.pack(side="right")
        self._appearance_labels.append((self.live_step_lbl, "muted"))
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
        self._appearance_labels.append((live_caption, "muted"))
        self.live_activity_bar = SegmentBar(
            self.live_frame, segments=10, height=4, appearance=self.appearance, gap=0
        )
        self.live_activity_bar.set(0.0)
        self.live_activity_bar.pack(fill="x", padx=12, pady=(4, 0))
        self._appearance_bars.append(self.live_activity_bar)
        live_bottom = ctk.CTkFrame(self.live_frame, fg_color="transparent")
        live_bottom.pack(fill="x", padx=12, pady=(6, 8))
        self.live_elapsed_lbl = ctk.CTkLabel(
            live_bottom,
            text="",
            text_color=colors["muted"],
            font=_font("mono", 8),
            anchor="w",
            height=14,
        )
        self.live_elapsed_lbl.pack(side="left")
        self._appearance_labels.append((self.live_elapsed_lbl, "muted"))
        self.live_eta_lbl = ctk.CTkLabel(
            live_bottom,
            text="",
            text_color=colors["text"],
            font=_font("mono", 8, "bold"),
            anchor="w",
            height=14,
        )
        self.live_eta_lbl.pack(side="left", padx=(12, 0))
        self._appearance_labels.append((self.live_eta_lbl, "text"))
        self.live_score_lbl = ctk.CTkLabel(
            live_bottom,
            text="",
            text_color=colors["muted"],
            font=_font("mono", 8),
            anchor="e",
            height=14,
        )
        self.live_score_lbl.pack(side="right")
        self._appearance_labels.append((self.live_score_lbl, "muted"))
        self.live_answers_lbl = ctk.CTkLabel(
            live_bottom,
            text="",
            text_color=colors["muted"],
            font=_font("mono", 8),
            anchor="e",
            height=14,
        )
        self.live_answers_lbl.pack(side="right", padx=(0, 12))
        self._appearance_labels.append((self.live_answers_lbl, "muted"))


        # -- dark rounded activity log -----------------------------------
        self.bottom_frame = ctk.CTkFrame(
            self.main_frame, fg_color="transparent", corner_radius=0
        )
        self.bottom_frame.pack(fill="both", expand=True, padx=28, pady=(12, 14))
        self.log_frame = ctk.CTkFrame(
            self.bottom_frame,
            corner_radius=ui.LOG_RADIUS,
            border_width=1,
            border_color=colors["line"],
            fg_color=colors["log_bg"],
        )
        self.log_frame.pack(fill="both", expand=True)
        self._appearance_frames.append((self.log_frame, "log_bg", "line"))
        log_toolbar = ctk.CTkFrame(self.log_frame, fg_color="transparent")
        log_toolbar.pack(fill="x", padx=16, pady=(12, 0))
        log_title = section_label(log_toolbar, "section.log", role="sky")
        log_title.pack(side="left")
        self.history_btn = self._button(
            log_toolbar,
            role="on_ink_ghost",
            text="",
            width=self._stable_tool_width("history.button"),
            height=24,
            corner_radius=8,
            font=_font("mono", 8),
            command=self.open_history,
        )
        self._static(self.history_btn, "history.button")
        self.history_btn.pack(side="right")
        self._tool_buttons.append((self.history_btn, "history.button"))
        ui.describe_widget(
            self.history_btn, self._tr("a11y.history"), self._tr("a11y.history")
        )
        self.copy_log_btn = self._tool_button(
            log_toolbar,
            "log.copy",
            self.copy_log,
            role="on_ink_ghost",
            height=24,
            corner_radius=8,
            font_role="mono",
            font_size=8,
        )
        self.copy_log_btn.pack(side="right", padx=(0, 4))
        ui.describe_widget(
            self.copy_log_btn, self._tr("a11y.log"), self._tr("log.copy")
        )

        log_min_height = 44
        self.log_box = ctk.CTkTextbox(
            self.log_frame,
            height=max(log_min_height, self._log_box_height),
            corner_radius=8,
            border_width=0,
            fg_color=colors["log_bg"],
            text_color=colors["log_text"],
            font=_font("mono", 9),
            scrollbar_button_color=colors["scrollbar"],
            scrollbar_button_hover_color=colors["scrollbar"],
        )
        self.log_box.pack(fill="both", expand=True, padx=12, pady=(8, 10))
        self.log_box.configure(state="disabled")
        self._appearance_textboxes.append((self.log_box, "log_text"))
        ui.describe_widget(self.log_box, self._tr("a11y.log"), self._tr("a11y.log"))

        ui.describe_widget(
            self.language_switch, self._tr("a11y.language"), self._tr("a11y.language")
        )
        ui.describe_widget(
            self.update_btn, self._tr("a11y.updates"), self._tr("a11y.updates")
        )
        ui.describe_widget(
            self.activities_btn, self._tr("a11y.history"), self._tr("a11y.history")
        )
        ui.describe_widget(
            self.settings_btn, self._tr("a11y.preferences"), self._tr("a11y.preferences")
        )
        for code, button in self.question_buttons.items():
            ui.describe_widget(
                button,
                self._tr("questions." + code),
                self._tr("a11y.questions"),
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

        self._sync_question_buttons()
        self._reset_update_button()
        self.on_settings_change()
        self._sync_action_buttons()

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
        try:
            wordmark = self._tr("app.wordmark")
            first, _, rest = wordmark.partition(" ")
            self.wordmark_lbl.configure(text=first)
            self.wordmark_accent_lbl.configure(text=rest)
            self.email_lbl.configure(text=self._short_licence())
            self._refresh_licence_plan()
            self.licence_meta_lbl.configure(
                text=self._tr(
                    "licence.meta", version=self.version, platform=self.platform_name
                ).upper()
            )
            for code, badge in getattr(self, "badges", {}).items():
                key = getattr(self, "_sensor_keys", {}).get(code)
                name_lbl = getattr(badge, "name_lbl", None)
                if key and name_lbl is not None:
                    name_lbl.configure(text=self._tr(key))
            self.language_switch.set("FR" if i18n.get_language() == "fr" else "EN")
            self.preset_menu.configure(values=self._preset_menu_values())
            self._sync_preset()
            self._sync_question_buttons()
            self._fit_tool_widths()
        except (tk.TclError, AttributeError):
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
        full_width, full_height = fit_window_size(width, height, screen_width, screen_height)
        window.geometry(ui.center_geometry(full_width, full_height, screen_width, screen_height))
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

    def _owner_error_text(self, result):
        result = result if isinstance(result, dict) else {}
        error = str(result.get("error") or "").strip()
        detail = str(result.get("detail") or result.get("message") or "").strip()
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

    def _owner_action_button(self, parent, key, command, role="outline"):
        text = self._tr(key)
        return self._button(
            parent,
            role=role,
            text=text,
            width=self._stable_button_width(key, minimum=64, padding=18),
            height=26,
            corner_radius=8,
            font=_font("body", 8, "bold"),
            command=command,
        )

    def _owner_render_licences(self, rows):
        box = getattr(self, "_owner_licences_box", None)
        if box is None:
            return
        self._owner_clear_cards("_owner_licence_cards")
        colors = getattr(self, "_owner_colors", None) or ui.dashboard_style(
            getattr(self, "appearance", "dark")
        )
        rows = [row for row in (rows or []) if isinstance(row, dict)]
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
            self._owner_licence_cards = [empty]
            return
        cards = []
        for row in rows:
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
                if status == "blocked":
                    unblock = self._owner_action_button(
                        actions,
                        "owner.action.unblock",
                        lambda licence=row: self._owner_unblock_licence(licence),
                        role="success",
                    )
                    unblock.pack(side="left", padx=(0, 4))
                else:
                    block = self._owner_action_button(
                        actions,
                        "owner.action.block",
                        lambda licence=row: self._owner_block_licence(licence),
                        role="secondary_danger",
                    )
                    block.pack(side="left", padx=(0, 4))
                for key, handler in (
                    ("owner.action.extend", self._owner_extend_licence),
                    ("owner.action.change_plan", self._owner_change_plan),
                    ("owner.action.device_slots", self._owner_set_device_slots),
                    ("owner.action.renewal", self._owner_set_renewal),
                ):
                    button = self._owner_action_button(
                        actions,
                        key,
                        lambda licence=row, fn=handler: fn(licence),
                    )
                    button.pack(side="left", padx=(0, 4))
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
        if window is not None:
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
            self._owner_set_status(self._tr(success_key, **kwargs), "success")
            self._owner_refresh_async()
        else:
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

    def _owner_accept_request(self, row):
        username = str(row.get("username") or "")
        if not self._owner_confirm(
            self._tr("owner.confirm.accept_title"),
            self._tr("owner.confirm.accept_body", username=username),
        ):
            return
        self._owner_run_action(
            lambda client: owner.decide_account(
                client,
                row.get("id"),
                "approved",
                license_key=row.get("license_key"),
                plan=row.get("desired_plan"),
            ),
            "owner.success.accepted",
        )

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
                command=self.on_preferences_toggle,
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
        action_rows = (
            ("prefs.history", self.open_history),
            ("prefs.setup", self.open_setup_check),
            ("prefs.devices", self.open_devices),
            ("prefs.restart", self.restart_engine),
            ("prefs.click_test", self.test_validation_click),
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
        self._save_settings_now()
        if (
            auto_start_switch is not None
            and bool(self.settings.get("auto_start", False)) != previous_auto_start
        ):
            self._apply_auto_start(bool(self.settings.get("auto_start", False)))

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

    def _record_batch_history(self, status, payload=None):
        """Write one small history line for a finished or stopped batch."""
        payload = payload or {}
        bot = self.bot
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
        )

    def open_history(self):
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

    def _history_canvas(self, parent, colors):
        """Use a Tk canvas when available, with a quiet frame fallback for tests."""
        try:
            canvas = tk.Canvas(
                parent,
                background=colors["log_bg"],
                highlightthickness=0,
                borderwidth=0,
                height=110,
            )
            if not hasattr(canvas, "create_line"):
                raise AttributeError("canvas unavailable")
            return canvas
        except (tk.TclError, AttributeError, TypeError):
            return ctk.CTkFrame(parent, fg_color=colors["log_bg"], height=110)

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
        if self._history_window is None or not self._history_window.winfo_exists():
            return
        loader = getattr(self, "_history_entries", None)
        entries = loader() if callable(loader) else history.load_entries(config.HISTORY_PATH)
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
                    lines.append(
                        self._tr(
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

        def apply():
            if self._closed:
                return
            if name == "progress":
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
                if self.settings.get("auto_start"):
                    # 24-7 mode: a finished batch is a planned stop, so close
                    # the app and let the supervisor stop retrying.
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
                self._start_next_step_setup_check()
            elif name == "engine_paused":
                # The engine stops its own loop on a stuck slide. Sync the
                # buttons so START is enabled again and the user can retry.
                self.bot.running = False
                self.countdown_active = False
                if payload.get("reason") == "validation":
                    try:
                        slide = int(getattr(self.bot, "current_question", 0) or 0)
                    except (TypeError, ValueError):
                        slide = 0
                    self._paused_error = {"reason": "validation", "slide": slide}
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

    def _send_notification(self, title, message):
        if not self.settings.get("notifications", True):
            return
        threading.Thread(
            target=notify.send_notification,
            args=(title, message),
            kwargs={"enabled": True},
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
        self.after(300, self.on_close)

    def _open_data_folder(self):
        ok, detail = health.run_repair("open_data_dir", self.append_log)
        if not ok:
            tk_messagebox.showinfo(self._tr("setup.open_data"), detail)

    # -- native menu, diagnostics and updates -----------------------------
    def _toggle_zoom(self):
        try:
            self.attributes("-zoomed", not bool(self.attributes("-zoomed")))
        except tk.TclError:
            pass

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
        opened, detail = support.open_folder(os.path.dirname(path))
        if not opened:
            self.append_log(
                self._tr("support.report_open_failed", message=detail)
            )
        window, close, content, footer, colors = self._open_dialog(
            "_support_report_window", "support.report", 620, 420, 500, 330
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
        actions = ctk.CTkFrame(footer, fg_color="transparent")
        self._support_ticket_send_btn = self._dialog_button(
            actions,
            "support.ticket.send",
            self._support_ticket_send,
            role="primary",
            width=190,
            height=30,
        )
        copy_button = self._dialog_button(
            actions,
            "support.copy_summary",
            self.copy_support_summary,
            width=130,
            height=30,
        )
        close_button = self._dialog_button(
            footer, "common.close", close, width=76, height=30
        )
        self._fit_dialog_footer(
            footer,
            actions,
            [self._support_ticket_send_btn, copy_button],
            close_button,
        )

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
        try:
            self.check_for_updates(silent=True)
        except Exception:
            pass

    def on_update_press(self):
        """The one update control: offer an available update, else check."""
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
        self._save_update_settings(
            orbit_state.snooze_update_settings(self.settings, version)
        )
        self._hide_update_progress()
        until = int(self.settings.get("update_snooze_until") or 0)
        self.append_log(
            self._tr(
                "update.log_snoozed",
                version=version,
                until=time.strftime("%Y-%m-%d %H:%M", time.localtime(until)),
            )
        )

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
        if not silent:
            self.append_log(self._tr("update.checking"))
        self.set_badge("NET", "busy", "CHECK")
        try:
            self.update_btn.configure(
                state="disabled",
                text=self._tr("tools.checking"),
                width=self._update_button_width(),
            )
        except tk.TclError:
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
                state="disabled",
                text=self._tr("tools.current_version", version=CURRENT_VERSION),
                width=self._update_button_width(),
            )
        except (tk.TclError, AttributeError):
            pass

    def _show_update_progress(self, text, ratio):
        try:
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
            self.update_panel.pack_forget()
        except (tk.TclError, AttributeError):
            pass

    def _update_progress(self, received, total):
        schedule_ui(self, self._apply_update_progress, received, total)

    def _apply_update_progress(self, received, total):
        version = self._updating_version or "update"
        megabytes = received / (1024 * 1024)
        if total:
            ratio = received / total
            text = self._tr(
                "update.downloading",
                version=version,
                percent=int(ratio * 100),
                done=megabytes,
                total=total / (1024 * 1024),
            )
            if received >= total:
                text = self._tr("update.verifying", version=version)
        else:
            ratio = 0.0
            text = self._tr(
                "update.downloading_unknown", version=version, done=megabytes
            )
        self._show_update_progress(text, ratio)

    def _update_failed(self, message, silent=None, kind="check"):
        self._update_checking = False
        self._update_installing = False
        self._update_restart_pending = False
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
            )
        except (tk.TclError, AttributeError):
            pass

    def _save_update_settings(self, settings):
        """Persist the snooze/accept choice immediately so a restart remembers it."""
        self.settings = orbit_state.normalise_settings(settings)
        try:
            values = self._current_settings()
        except Exception:
            values = dict(self.settings)
        orbit_state.save_settings(config.SETTINGS_PATH, values)

    def _update_prompt_choice(self, version, notes=""):
        """Night Orbit popup: Update now or Later (24 hour snooze)."""
        choice = {"value": "later"}
        window, close, content, footer, colors = self._open_dialog(
            "_update_prompt_window", "update.prompt", 520, 310, 420, 240
        )
        if window is None:
            return "later"
        ctk.CTkLabel(
            content,
            text=self._tr("update.prompt.body", version=version),
            text_color=colors["text"],
            font=_font("body", 12, "bold"),
            wraplength=460,
            justify="left",
            anchor="w",
        ).pack(fill="x", pady=(0, 8))
        ctk.CTkLabel(
            content,
            text=self._tr("update.prompt.detail", current=CURRENT_VERSION),
            text_color=colors["muted"],
            font=_font("body", 9),
            wraplength=460,
            justify="left",
            anchor="w",
        ).pack(fill="x", pady=(0, 8))
        if notes:
            ctk.CTkLabel(
                content,
                text=notes[:700],
                text_color=colors["muted"],
                font=_font("body", 9),
                wraplength=460,
                justify="left",
                anchor="w",
            ).pack(fill="x")

        def choose(value):
            choice["value"] = value
            close()

        later_button = self._dialog_button(
            footer, "update.prompt.later", lambda: choose("later"), width=120, height=32
        )
        now_button = self._dialog_button(
            footer,
            "update.prompt.now",
            lambda: choose("now"),
            role="primary",
            width=210,
            height=32,
        )
        now_button.pack(side="right", padx=(8, 0))
        later_button.pack(side="right")
        try:
            window.transient(self)
            window.grab_set()
            window.lift()
            window.focus_force()
            window.wait_window()
        except (tk.TclError, RuntimeError):
            pass
        finally:
            try:
                window.grab_release()
            except Exception:
                pass
        return choice["value"]

    def _update_checked(self, manifest, silent=None):
        self._update_checking = False
        self._available_update = manifest or None
        self._reset_update_button()
        self.set_badge("NET", "ok", "ONLINE")
        silent = getattr(self, "_silent_update_check", False) if silent is None else silent
        if not manifest:
            self._hide_update_progress()
            self.append_log(self._tr("update.log_up_to_date", version=CURRENT_VERSION))
            if not silent:
                try:
                    tk_messagebox.showinfo(
                        self._tr("update.failed_title"),
                        self._tr(
                            "update.up_to_date", app=APP_NAME, version=CURRENT_VERSION
                        ),
                    )
                except (tk.TclError, RuntimeError):
                    pass
            return

        self._updating_version = manifest["version"]
        notes = (manifest.get("notes") or "").strip()
        self.append_log(self._tr("update.log_available", version=manifest["version"]))
        if notes:
            self.append_log(
                self._tr("update.log_notes", notes=notes.splitlines()[0][:200])
            )
        decision = orbit_state.update_prompt_decision(
            manifest["version"], CURRENT_VERSION, self.settings
        )
        self._set_update_button_available(manifest["version"])
        if decision != "offer":
            self._hide_update_progress()
            if decision == "snoozed":
                until = int(self.settings.get("update_snooze_until") or 0)
                self.append_log(
                    self._tr(
                        "update.log_snoozed",
                        version=manifest["version"],
                        until=time.strftime("%Y-%m-%d %H:%M", time.localtime(until)),
                    )
                )
            return
        self._hide_update_progress()
        choice = self._update_prompt_choice(manifest["version"], notes)
        if choice == "now":
            self._save_update_settings(
                orbit_state.accept_update_settings(self.settings, manifest["version"])
            )
            self._begin_update_install(manifest)
            return
        self._save_update_settings(
            orbit_state.snooze_update_settings(self.settings, manifest["version"])
        )
        self._hide_update_progress()
        until = int(self.settings.get("update_snooze_until") or 0)
        self.append_log(
            self._tr(
                "update.log_snoozed",
                version=manifest["version"],
                until=time.strftime("%Y-%m-%d %H:%M", time.localtime(until)),
            )
        )

    def _begin_update_install(self, manifest, automatic=False):
        """Start the verified download for an accepted update."""
        self._update_installing = True
        self._updating_version = manifest["version"]
        self.set_badge("NET", "busy", "UPDATE")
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
        try:
            self.update_btn.configure(state="disabled")
        except (tk.TclError, AttributeError):
            pass
        # A 150 MB download must never block the Tk thread (beachball); the
        # detached helper still waits for this process to exit before swapping.
        threading.Thread(target=self._install_update, daemon=True).start()

    def _install_update(self):
        try:
            applied = run_update(
                self._manifest_url(),
                manifest_urls=self._manifest_urls(),
                force=True,
                progress=self._update_progress,
                channel=self.settings["channel"],
                is_windows=IS_WINDOWS,
                result_path=config.UPDATE_RESULT_PATH,
            )
        except UpdateError as exc:
            schedule_ui(
                self, self._update_failed, str(exc), None, getattr(exc, "kind", "install")
            )
            return
        except Exception as exc:
            schedule_ui(
                self,
                self._update_failed,
                str(exc).strip() or exc.__class__.__name__,
                None,
                "install",
            )
            return
        schedule_ui(self, self._update_ready, applied)

    def _update_ready(self, applied):
        self.set_badge("NET", "ok", "UPDATE")
        self._updating_version = applied["version"]
        self._update_restart_pending = True
        if applied.get("staged"):
            self.append_log(
                self._tr(
                    "update.log_staged_ok",
                    version=self._updating_version,
                    path=applied["staged"],
                )
            )
        if self.bot.running or getattr(self, "_start_when_ready", False):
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
        if self.bot.running or getattr(self, "_start_when_ready", False):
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
        self.append_log(
            self._tr(
                "update.log_restart_failed",
                expected=verdict["expected"],
                actual=CURRENT_VERSION,
                url=url,
            )
        )
        try:
            tk_messagebox.showwarning(
                self._tr("update.restart_failed_title"),
                self._tr(
                    "update.restart_failed_body",
                    expected=verdict["expected"],
                    actual=CURRENT_VERSION,
                    url=url,
                ),
            )
        except (tk.TclError, RuntimeError):
            pass

    def _finish_update_restart(self):
        if self._closed or not self._update_restart_pending:
            return
        self._update_restart_pending = False
        version = self._updating_version
        self._show_update_progress(self._tr("update.ready", version=version), 1.0)
        self.append_log(self._tr("update.log_ready", version=version))
        self._send_notification(
            self._tr("notify.update_title"),
            self._tr("notify.update_body", version=version),
        )
        try:
            self.after(300, self.on_close)
        except tk.TclError:
            self.on_close()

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
            try:
                label.configure(text_color=style[role])
            except tk.TclError:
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
        self._clear_engine_failure()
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

    def _close_preflight_window(self):
        """Close the panel and cancel any pending automatic start."""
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
                    probe=self._probe_live_globalexam_page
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
        elif reason in ("blocked", "expired"):
            self._licence_invalid = True
            try:
                self.set_badge("LIC", "error", reason.upper())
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
        self._close_preflight_window()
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

        self.set_badge("ENG", "ok", "RUN")
        self.update_status(self._tr("engine.running"))
        self.append_log(f"\n[STARTED] Queue: {self.bot.target_activities} activities")
        self._sync_action_buttons()
        self._refresh_next_step()

    def stop_bot(self):
        if not self.bot.running and not self._start_when_ready:
            return
        self._start_when_ready = False
        interrupted = bool(self.bot.running and self.bot.target_activities > 0)
        self.bot.running = False
        self.countdown_active = False
        self._paused_error = None
        setter = getattr(self, "_set_live_progress_state", None)
        if callable(setter):
            setter(progress.STATE_PAUSED)
        self.set_badge("ENG", "ok" if self.bot.browser_ready else "idle", "READY" if self.bot.browser_ready else "IDLE")
        self.update_status(self._tr("engine.paused"))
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
        self.bot.running = False
        self.countdown_active = False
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
        if msg.startswith(("[FATAL]", "[ENGINE]", "[CRITICAL", "[SYSTEM]", "[WARNING]", "[SEL]")):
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
                                license_data or getattr(self, "license_data", {})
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

    def on_close(self):
        if getattr(self, "_closed", False):
            return
        self._closed = True
        if getattr(self, "_update_restart_job", None) is not None:
            try:
                self.after_cancel(self._update_restart_job)
            except (tk.TclError, ValueError):
                pass
            self._update_restart_job = None
        self._update_restart_pending = False
        try:
            geometry = self.geometry()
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
        self._save_settings_now()
        self.bot.running = False
        self.bot.shutdown_requested = True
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
        """The 3.7.2 interface has no native menu bar and no menu helpers."""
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


def show_fatal_error(message):
    """Surface a startup failure: a --windowed .app has no console to print to."""
    config.emit(f"[!] FATAL: {message}")
    try:
        tk_messagebox.showerror(f"{APP_NAME} v{CURRENT_VERSION}", message)
    except (tk.TclError, RuntimeError):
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
        saved = SessionStore(hwid=hwids[0]).load() or {}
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

    # Never run two copies at once. The 24-7 supervisor already holds the
    # lock and passes the flag to its child.
    lock = None
    if os.environ.get("ORBIT_INSTANCE_LOCK_HELD") != "1":
        lock = keepalive.SingleInstanceLock()
        if not lock.acquire():
            config.emit(i18n.t("keepalive.log.already_running"))
            return 0
    try:
        return _run_gui(saved_settings, argv)
    finally:
        if lock is not None:
            lock.release()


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
                dashboard = GlobalExamDashboard(
                    resumed["email"],
                    resumed["supabase"],
                    resumed["username"],
                    resumed["db_connected"],
                    license_key=resumed["license_key"],
                )
                dashboard.license_data = resumed.get("license_data") or {}
                refresh_plan = getattr(dashboard, "_refresh_licence_plan", None)
                if callable(refresh_plan):
                    refresh_plan()
                dashboard.mainloop()
                return getattr(dashboard, "exit_code", keepalive.EXIT_OK)
            if status in ("invalid", "blocked", "expired", "pending", "refused"):
                message = (
                    i18n.t("auth." + status)
                    if status in ("blocked", "expired", "pending", "refused")
                    else i18n.t("keepalive.log.licence_invalid")
                )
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

    dashboard = GlobalExamDashboard(
        login.authorized_email,
        login.supabase,
        login.logged_username,
        login.db_connected,
        license_key=login.licensed_key,
    )
    dashboard.license_data = dict(getattr(login, "license_data", {}) or {})
    refresh_plan = getattr(dashboard, "_refresh_licence_plan", None)
    if callable(refresh_plan):
        refresh_plan()
    dashboard.mainloop()
    return getattr(dashboard, "exit_code", keepalive.EXIT_OK)


if __name__ == "__main__":
    sys.exit(main())
