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
from datetime import datetime, timezone
from tkinter import filedialog
from tkinter import messagebox as tk_messagebox

import customtkinter as ctk

from .launcher import (
    UpdateError,
    check_for_update,
    default_manifest_url,
    has_rollback,
    rollback as rollback_update,
    run as run_update,
)
from .orbit import config
from .orbit import (
    health,
    history,
    i18n,
    logging_setup,
    macos as macos_module,
    notify,
    state as orbit_state,
    support,
    ui,
)
from .orbit.auth import AuthError, authenticate_license, load_secrets
from .orbit.config import (
    APP_NAME,
    CURRENT_VERSION,
    IS_MAC,
    IS_WINDOWS,
    MONOSPACE_FONT_FAMILY,
)
from .orbit.engine import (
    BotController,
    browser_status_message,
    detect_installed_browsers,
    playwright_chromium_installed,
    playwright_driver_command,
)
from .orbit.hwid import candidate_hwids
from .orbit.macos import apply_scaling, fit_window_size, shortcut_bindings
from .orbit.session import SessionStore

# Follow the macOS appearance: CustomTkinter restyles its chrome live and the
# badge/text palettes are re-synced by the dashboard's low-frequency watcher.
ctk.set_appearance_mode("system")
ctk.set_default_color_theme("blue")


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


class StatusBadge:
    """Pill-shaped telemetry badge with a coloured dot and a live label."""

    def __init__(self, parent, name, appearance="dark"):
        self.name = name
        self.appearance = ui.normalise_appearance(appearance)
        palette = ui.badge_palette("idle", self.appearance)
        self.frame = ctk.CTkFrame(
            parent,
            corner_radius=9,
            border_width=1,
            fg_color=palette["background"],
            border_color=palette["border"],
        )
        self.dot = ctk.CTkLabel(
            self.frame,
            text="●",
            width=10,
            text_color=palette["dot"],
            font=ctk.CTkFont(size=10),
        )
        self.dot.pack(side="left", padx=(8, 3), pady=1)
        self.label = ctk.CTkLabel(
            self.frame,
            text=f"{name}: —",
            text_color=palette["text"],
            font=ctk.CTkFont(size=11, weight="bold"),
        )
        self.label.pack(side="left", padx=(0, 8), pady=1)
        ui.describe_widget(self.frame, f"{name} status", f"Live telemetry for {name}")

    def pack(self, **kwargs):
        self.frame.pack(**kwargs)

    def set(self, state, detail=None):
        self.state = ui.normalise_state(state)
        self.detail = detail
        palette = ui.badge_palette(self.state, self.appearance)
        label = detail or self.state.upper()
        try:
            self.frame.configure(
                fg_color=palette["background"], border_color=palette["border"]
            )
            self.dot.configure(text_color=palette["dot"])
            self.label.configure(text=f"{self.name}: {label}", text_color=palette["text"])
        except tk.TclError:
            pass

    def set_appearance(self, appearance):
        """Re-colour the pill after a live Light/Dark switch."""
        self.appearance = ui.normalise_appearance(appearance)
        self.set(getattr(self, "state", "idle"), getattr(self, "detail", None))


# =====================================================================
# SUPABASE LOGIN GATEWAY
# =====================================================================
class LoginWindow(ctk.CTk):
    def __init__(self, supabase_url, supabase_key, hwids=None, session=None, version=CURRENT_VERSION):
        super().__init__()
        self.appearance = ui.detect_appearance(is_mac=IS_MAC)
        self.title(i18n.t("login.window_title", version=version))
        self.geometry(
            ui.center_geometry(380, 440, self.winfo_screenwidth(), self.winfo_screenheight())
        )
        self.resizable(True, True)
        self.minsize(380, 440)

        self.authenticated = False
        self.authorized_email = ""
        self.logged_username = ""
        self.show_pass = False
        self._closed = False
        self._verify_inflight = False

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
        style = ui.card_style(self.appearance)
        container = ctk.CTkFrame(
            self,
            corner_radius=14,
            border_width=1,
            fg_color=style["surface"],
            border_color=style["border"],
        )
        container.pack(fill="both", expand=True, padx=25, pady=25)

        ctk.CTkLabel(
            container,
            text=i18n.t("login.restricted"),
            font=ctk.CTkFont(size=18, weight="bold"),
        ).pack(pady=(20, 15))

        saved = self.session.load() or {}
        saved_user = str(saved.get("username") or "")
        saved_key = str(saved.get("license_key") or "")

        self.user_entry = ctk.CTkEntry(
            container, placeholder_text=i18n.t("login.username"), height=40
        )
        self.user_entry.pack(fill="x", padx=30, pady=(0, 12))
        ui.describe_widget(
            self.user_entry, i18n.t("login.username"), i18n.t("login.a11y_username")
        )
        if saved_user:
            self.user_entry.insert(0, saved_user)

        pass_row = ctk.CTkFrame(container, fg_color="transparent")
        pass_row.pack(fill="x", padx=30, pady=(0, 12))

        self.pass_entry = ctk.CTkEntry(
            pass_row, placeholder_text=i18n.t("login.password"), show="*", height=40
        )
        self.pass_entry.pack(side="left", fill="x", expand=True, padx=(0, 8))
        ui.describe_widget(
            self.pass_entry, i18n.t("login.password"), i18n.t("login.a11y_password")
        )

        self.eye_btn = ctk.CTkButton(
            pass_row,
            text=i18n.t("login.show_short"),
            width=68,
            height=40,
            font=ctk.CTkFont(size=11, weight="bold"),
            command=self.toggle_password_visibility,
            **ui.button_style("secondary", self.appearance),
        )
        self.eye_btn.pack(side="right")
        ui.describe_widget(
            self.eye_btn, i18n.t("login.show_password"), i18n.t("login.a11y_password")
        )

        self.key_entry = ctk.CTkEntry(
            container, placeholder_text=i18n.t("login.license_key"), height=40
        )
        self.key_entry.pack(fill="x", padx=30, pady=(0, 20))
        ui.describe_widget(
            self.key_entry, i18n.t("login.license_key"), i18n.t("login.a11y_key")
        )
        if saved_key:
            self.key_entry.insert(0, saved_key)

        self.login_btn = ctk.CTkButton(
            container,
            text=i18n.t("login.authenticate"),
            height=40,
            font=ctk.CTkFont(weight="bold"),
            command=self.verify_license,
            **ui.button_style("primary", self.appearance),
        )
        self.login_btn.pack(fill="x", padx=30, pady=(0, 15))
        ui.describe_widget(
            self.login_btn, i18n.t("login.authenticate"), i18n.t("login.a11y_submit")
        )

        self.error_lbl = ctk.CTkLabel(
            container,
            text="",
            text_color=ui.text_color("danger", self.appearance),
            font=ctk.CTkFont(size=12),
            wraplength=300,
            justify="center",
        )
        self.error_lbl.pack(fill="x", padx=20)

    def _show_error(self, text, role="danger"):
        self.error_lbl.configure(
            text=text, text_color=ui.text_color(role, self.appearance)
        )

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
        password = self.pass_entry.get().strip()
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
                license_data = authenticate_license(
                    self.supabase, username, password, license_key, self.hwids
                )
            except AuthError as exc:
                schedule_ui(self, self._finish_error, str(exc))
            except Exception as exc:
                config.emit(f"[!] Licence check failed: {exc}")
                schedule_ui(self, self._finish_error, i18n.t("login.network_error"))
            else:
                schedule_ui(self, self._finish_success, license_data, username, license_key)

        threading.Thread(target=worker, daemon=True).start()

    def _finish_error(self, message):
        self._verify_inflight = False
        self._show_error(message)
        self.login_btn.configure(state="normal", text=i18n.t("login.authenticate"))

    def _finish_success(self, license_data, username, license_key):
        self.authenticated = True
        self.authorized_email = license_data.get("ge_email") or ""
        self.logged_username = username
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
class GlobalExamDashboard(ctk.CTk):
    def __init__(self, authorized_email, supabase_client, username, db_connected=False, version=CURRENT_VERSION):
        super().__init__()
        self.supabase = supabase_client
        self.username = username

        self.stealth_active = False
        self.db_status = db_connected

        self.countdown_active = False
        self.remaining_seconds = 0
        self._engine_thread = None
        self._start_when_ready = False
        self.settings = orbit_state.load_settings(config.SETTINGS_PATH)
        i18n.set_language(i18n.resolve_language(self.settings["language"]))
        self.title(self._tr("app.window_title", version=version))
        self._initialising_settings = True
        self._settings_job = None
        self._updating_version = ""
        self._static_texts = []
        self._updating_controls = False
        self._batch_paused_recorded = False
        self._history_window = None
        self._setup_window = None
        self._prefs_window = None
        self._last_status = ""
        self._onboarded = bool(self.settings["onboarded"])

        self.bot = BotController(
            log_callback=self.append_log,
            status_callback=self.update_status,
            progress_callback=self.update_progress,
            telemetry_callback=self.update_telemetry,
            ready_callback=self.on_engine_ready,
            event_callback=self.on_engine_event,
        )
        self.bot.authorized_email = authorized_email

        self._closed = False
        self.appearance = ui.detect_appearance(is_mac=IS_MAC)
        screen_width, screen_height = self.winfo_screenwidth(), self.winfo_screenheight()
        self._full_size = fit_window_size(680, 780, screen_width, screen_height)
        minimum = ui.window_minimums(*self._full_size, min_height=640)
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
        # Keep the log readable without pushing the buttons off a 13" MacBook screen.
        self._log_box_height = min(190, max(90, self._full_size[1] - 640))
        self._progress_animation = 0
        self._scale_dpi = None
        self._scale_job = None

        apply_scaling(tk, self)
        self._build_ui()
        self._initialising_settings = False
        self.on_settings_change()
        bind_shortcuts(
            self,
            self.on_close,
            on_close=self.on_close,
            on_minimize=self.iconify,
            on_start=self.start_bot,
            on_pause=self.stop_bot,
        )
        self._install_menu()
        self._start_background_thread()
        self._start_heartbeat()
        self._watch_scaling()
        self.protocol("WM_DELETE_WINDOW", self.on_close)
        # Check for updates once the window is ready, without blocking startup.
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
        """Create a themed button and remember it for live appearance changes."""
        button = ctk.CTkButton(
            parent, **ui.button_style(role, self.appearance), **kwargs
        )
        self._themed_buttons.append((button, role))
        return button

    def _build_ui(self):
        self._themed_buttons = []
        style = ui.card_style(self.appearance)
        self.header_frame = ctk.CTkFrame(
            self,
            corner_radius=16,
            border_width=1,
            fg_color=style["surface"],
            border_color=style["border"],
        )
        self.header_frame.pack(fill="x", padx=20, pady=(18, 10))

        top_bar = ctk.CTkFrame(self.header_frame, fg_color="transparent")
        top_bar.pack(fill="x", padx=18, pady=(14, 0))

        title_block = ctk.CTkFrame(top_bar, fg_color="transparent")
        title_block.pack(side="left")
        title_lbl = self._static(
            ctk.CTkLabel(
                title_block, text="", font=ctk.CTkFont(size=20, weight="bold")
            ),
            "app.brand",
        )
        title_lbl.pack(anchor="w")
        subtitle_lbl = self._static(
            ctk.CTkLabel(
                title_block,
                text="",
                text_color=ui.muted_text(self.appearance),
                font=ctk.CTkFont(size=11),
            ),
            "app.subtitle",
        )
        subtitle_lbl.pack(anchor="w")
        ui.describe_widget(title_lbl, "GlobalExam Auto-Pilot", "Application title")

        # Badges are packed right-to-left; ENG ends up rightmost so the reading
        # order matches the telemetry order DB, LIC, NET, ENG.
        self.badges = {}
        for name in ("ENG", "NET", "LIC", "DB"):
            badge = StatusBadge(top_bar, name, self.appearance)
            badge.pack(side="right", padx=3)
            self.badges[name] = badge
        self.badges["DB"].set("ok" if self.db_status else "error", "OK" if self.db_status else "DOWN")
        self.badges["LIC"].set("ok", "OK")
        self.badges["NET"].set("idle", "—")
        self.badges["ENG"].set("idle", "IDLE")

        tools_row = ctk.CTkFrame(self.header_frame, fg_color="transparent")
        tools_row.pack(fill="x", padx=18, pady=(10, 0))
        self.tools_row = tools_row
        tool_style = {
            "height": 28,
            "font": ctk.CTkFont(size=12, weight="bold"),
        }
        self.update_btn = self._static(
            self._button(
                tools_row, text="", width=96, command=self.check_for_updates, **tool_style
            ),
            "tools.updates",
        )
        self.update_btn.pack(side="left")
        self.support_btn = self._static(
            self._button(
                tools_row, text="", width=94, command=self.export_support_bundle, **tool_style
            ),
            "tools.support",
        )
        self.support_btn.pack(side="left", padx=(8, 0))
        self.setup_btn = self._static(
            self._button(
                tools_row, text="", width=98, command=self.open_setup_check, **tool_style
            ),
            "tools.setup",
        )
        self.setup_btn.pack(side="left", padx=(8, 0))
        self.restart_btn = self._static(
            self._button(
                tools_row, text="", width=102, command=self.restart_engine, **tool_style
            ),
            "tools.restart",
        )
        self.restart_btn.pack(side="left", padx=(8, 0))

        self.prefs_btn = self._button(
            tools_row,
            text=i18n.t("tools.preferences_short"),
            width=38,
            height=28,
            font=ctk.CTkFont(size=11, weight="bold"),
            command=self.open_preferences,
        )
        self.prefs_btn.pack(side="right")
        self.language_switch = ctk.CTkSegmentedButton(
            tools_row,
            values=["EN", "FR"],
            width=82,
            height=28,
            font=ctk.CTkFont(size=11, weight="bold"),
            command=self.on_language_toggle,
        )
        self.language_switch.pack(side="right", padx=(0, 8))
        self.language_switch.set("FR" if i18n.get_language() == "fr" else "EN")
        ui.describe_widget(
            self.update_btn, self._tr("a11y.updates"), self._tr("a11y.updates")
        )
        ui.describe_widget(
            self.support_btn, self._tr("a11y.support"), self._tr("a11y.support")
        )
        ui.describe_widget(
            self.setup_btn, self._tr("a11y.setup"), self._tr("a11y.setup")
        )
        ui.describe_widget(
            self.restart_btn, self._tr("a11y.restart"), self._tr("a11y.restart")
        )
        ui.describe_widget(
            self.prefs_btn, self._tr("a11y.preferences"), self._tr("a11y.preferences")
        )
        ui.describe_widget(
            self.language_switch, self._tr("a11y.language"), self._tr("a11y.language")
        )

        self.email_lbl = ctk.CTkLabel(
            self.header_frame,
            text=self._tr("app.licence_locked", email=self.bot.authorized_email),
            text_color=ui.text_color("success", self.appearance),
            font=ctk.CTkFont(size=12),
        )
        self.email_lbl.pack(anchor="w", padx=18, pady=(8, 2))

        # Tell the user straight away which browser will be driven, or that Chromium
        # is about to be bootstrapped, instead of failing with a cryptic engine error.
        initial_status = browser_status_message(
            detect_installed_browsers(), playwright_chromium_installed()
        )
        self.status_lbl = ctk.CTkLabel(
            self.header_frame,
            text=f"{self._tr('status.prefix')} {initial_status}",
            text_color=ui.text_color("info", self.appearance),
            font=ctk.CTkFont(size=13, weight="bold"),
            wraplength=560,
            justify="left",
        )
        self.status_lbl.pack(anchor="w", padx=18, pady=(0, 14))
        ui.describe_widget(self.status_lbl, self._tr("status.prefix"), initial_status)

        # A dedicated updater row: download progress must not overwrite the
        # batch progress bar, which shows how far the activity queue has got.
        self.update_panel = ctk.CTkFrame(self.header_frame, fg_color="transparent")
        self.update_note = ctk.CTkLabel(
            self.update_panel,
            text="",
            text_color=ui.text_color("info", self.appearance),
            font=ctk.CTkFont(size=11),
        )
        self.update_note.pack(anchor="w", padx=18)
        self.update_bar = ctk.CTkProgressBar(self.update_panel, height=6)
        self.update_bar.set(0.0)
        self.update_bar.pack(fill="x", padx=18, pady=(2, 8))
        self.update_panel.pack_forget()

        self.controls_frame = ctk.CTkFrame(
            self,
            corner_radius=16,
            border_width=1,
            fg_color=style["surface"],
            border_color=style["border"],
        )
        self.controls_frame.pack(fill="x", padx=20, pady=8)

        settings_head = ctk.CTkFrame(self.controls_frame, fg_color="transparent")
        settings_head.pack(fill="x", padx=18, pady=(12, 2))
        self._static(
            ctk.CTkLabel(
                settings_head, text="", font=ctk.CTkFont(size=13, weight="bold")
            ),
            "section.settings",
        ).pack(side="left")
        self.preset_menu = ctk.CTkOptionMenu(
            settings_head,
            values=self._preset_menu_values(),
            width=136,
            height=26,
            font=ctk.CTkFont(size=11, weight="bold"),
            dropdown_font=ctk.CTkFont(size=11),
            command=self.on_preset_change,
        )
        self.preset_menu.pack(side="right")
        self.preset_menu.set(
            self._preset_display(orbit_state.match_preset(self.settings))
        )
        ui.describe_widget(
            self.preset_menu,
            self._tr("a11y.preset"),
            self._tr("a11y.preset"),
        )

        slider_grid = ctk.CTkFrame(self.controls_frame, fg_color="transparent")
        slider_grid.pack(fill="x", padx=18, pady=(4, 8))
        slider_grid.grid_columnconfigure(0, weight=1, uniform="settings")
        slider_grid.grid_columnconfigure(1, weight=1, uniform="settings")

        def cell(row, column, label_key, value_widget_color):
            frame = ctk.CTkFrame(slider_grid, fg_color="transparent")
            frame.grid(row=row, column=column, sticky="ew", padx=6, pady=4)
            label_row = ctk.CTkFrame(frame, fg_color="transparent")
            label_row.pack(fill="x")
            label = self._static(
                ctk.CTkLabel(
                    label_row, text="", font=ctk.CTkFont(size=12, weight="bold")
                ),
                label_key,
            )
            label.pack(side="left")
            value = ctk.CTkLabel(
                label_row,
                text="",
                text_color=ui.text_color(value_widget_color, self.appearance),
                font=ctk.CTkFont(size=12, weight="bold"),
            )
            value.pack(side="right")
            return frame, value

        act_cell, self.act_val_lbl = cell(0, 0, "activities.label", "success")
        self.act_slider = ctk.CTkSlider(
            act_cell, from_=1, to=25, number_of_steps=24, command=self.on_settings_change
        )
        self.act_slider.set(self.settings["activities"])
        self.act_slider.pack(fill="x", pady=(2, 4))
        ui.describe_widget(
            self.act_slider, self._tr("a11y.activities"), self._tr("a11y.activities")
        )

        time_cell, self.time_val_lbl = cell(0, 1, "minutes.label", "info")
        self.time_slider = ctk.CTkSlider(
            time_cell, from_=5, to=60, number_of_steps=55, command=self.on_settings_change
        )
        self.time_slider.set(self.settings["minutes"])
        self.time_slider.pack(fill="x", pady=(2, 4))
        ui.describe_widget(
            self.time_slider, self._tr("a11y.minutes"), self._tr("a11y.minutes")
        )

        acc_cell, self.acc_val_lbl = cell(1, 0, "accuracy.label", "info")
        self.acc_slider = ctk.CTkSlider(
            acc_cell, from_=75, to=95, number_of_steps=20, command=self.on_settings_change
        )
        self.acc_slider.set(self.settings["accuracy"])
        self.acc_slider.pack(fill="x", pady=(2, 4))
        ui.describe_widget(
            self.acc_slider, self._tr("a11y.accuracy"), self._tr("a11y.accuracy")
        )

        switch_cell = ctk.CTkFrame(slider_grid, fg_color="transparent")
        switch_cell.grid(row=1, column=1, sticky="ew", padx=6, pady=4)
        self.auto_chain_switch = self._static(
            ctk.CTkSwitch(
                switch_cell,
                text="",
                font=ctk.CTkFont(size=12, weight="bold"),
                command=self.on_settings_change,
            ),
            "auto_chain",
        )
        if self.settings["auto_chain"]:
            self.auto_chain_switch.select()
        else:
            self.auto_chain_switch.deselect()
        self.auto_chain_switch.pack(anchor="w", pady=(18, 4))
        ui.describe_widget(
            self.auto_chain_switch,
            self._tr("a11y.auto_chain"),
            self._tr("a11y.auto_chain"),
        )

        est_row = ctk.CTkFrame(self.controls_frame, fg_color="transparent")
        est_row.pack(fill="x", padx=18, pady=(0, 12))
        self._static(
            ctk.CTkLabel(
                est_row, text="", text_color=ui.muted_text(self.appearance), font=ctk.CTkFont(size=11)
            ),
            "eta.label",
        ).pack(side="left")
        self.est_val_lbl = ctk.CTkLabel(
            est_row,
            text="",
            text_color=ui.text_color("info", self.appearance),
            font=ctk.CTkFont(size=13, weight="bold"),
        )
        self.est_val_lbl.pack(side="right")

        self.prog_frame = ctk.CTkFrame(
            self,
            corner_radius=16,
            border_width=1,
            fg_color=style["surface"],
            border_color=style["border"],
        )
        self.prog_frame.pack(fill="x", padx=20, pady=8)
        self.prog_lbl = ctk.CTkLabel(
            self.prog_frame, text="", font=ctk.CTkFont(size=12, weight="bold")
        )
        self.prog_lbl.pack(anchor="w", padx=18, pady=(10, 4))
        self.prog_bar = ctk.CTkProgressBar(self.prog_frame, height=8)
        self.prog_bar.set(0.0)
        self.prog_bar.pack(fill="x", padx=18, pady=(0, 12))
        ui.describe_widget(
            self.prog_bar, self._tr("a11y.progress"), self._tr("a11y.progress")
        )

        self.btn_frame = ctk.CTkFrame(self, fg_color="transparent")
        self.btn_frame.pack(fill="x", padx=20, pady=8)

        self.start_btn = self._static(
            self._button(
                self.btn_frame,
                role="success",
                text="",
                height=44,
                corner_radius=12,
                font=ctk.CTkFont(size=14, weight="bold"),
                command=self.start_bot,
            ),
            "start",
        )
        self.start_btn.pack(side="left", expand=True, fill="x", padx=(0, 8))
        self.stop_btn = self._static(
            self._button(
                self.btn_frame,
                role="danger",
                text="",
                height=44,
                corner_radius=12,
                font=ctk.CTkFont(size=14, weight="bold"),
                command=self.stop_bot,
            ),
            "pause",
        )
        self.stop_btn.pack(side="left", expand=True, fill="x", padx=(8, 8))
        self.stealth_btn = self._static(
            self._button(
                self.btn_frame,
                role="neutral",
                text="",
                height=44,
                corner_radius=12,
                font=ctk.CTkFont(size=14, weight="bold"),
                command=self.toggle_stealth,
            ),
            "stealth",
        )
        self.stealth_btn.pack(side="right", expand=True, fill="x", padx=(8, 0))
        ui.describe_widget(self.start_btn, self._tr("a11y.start"), self._tr("a11y.start"))
        ui.describe_widget(self.stop_btn, self._tr("a11y.pause"), self._tr("a11y.pause"))
        ui.describe_widget(
            self.stealth_btn, self._tr("a11y.stealth"), self._tr("a11y.stealth")
        )

        self.log_frame = ctk.CTkFrame(
            self,
            corner_radius=16,
            border_width=1,
            fg_color=style["surface"],
            border_color=style["border"],
        )
        self.log_frame.pack(fill="both", expand=True, padx=20, pady=(6, 18))
        log_toolbar = ctk.CTkFrame(self.log_frame, fg_color="transparent")
        log_toolbar.pack(fill="x", padx=14, pady=(8, 0))
        self._static(
            ctk.CTkLabel(
                log_toolbar, text="", font=ctk.CTkFont(size=11, weight="bold"), text_color=ui.muted_text(self.appearance)
            ),
            "section.log",
        ).pack(side="left")
        self.history_btn = self._static(
            self._button(
                log_toolbar,
                text="",
                width=92,
                height=24,
                font=ctk.CTkFont(size=11, weight="bold"),
                command=self.open_history,
            ),
            "history.button",
        )
        self.history_btn.pack(side="right")
        ui.describe_widget(
            self.history_btn, self._tr("a11y.history"), self._tr("a11y.history")
        )

        self.log_box = ctk.CTkTextbox(
            self.log_frame,
            height=max(70, self._log_box_height - 34),
            corner_radius=10,
            border_width=0,
            font=ctk.CTkFont(family=MONOSPACE_FONT_FAMILY, size=12),
        )
        self.log_box.pack(fill="both", expand=True, padx=10, pady=(4, 10))
        self.log_box.configure(state="disabled")
        ui.describe_widget(
            self.log_box, self._tr("a11y.log"), self._tr("a11y.log")
        )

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
            self.email_lbl.configure(
                text=self._tr("app.licence_locked", email=self.bot.authorized_email)
            )
            self.language_switch.set("FR" if i18n.get_language() == "fr" else "EN")
            self.preset_menu.configure(values=self._preset_menu_values())
            self._sync_preset()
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
        try:
            self.status_lbl.configure(
                text=f"{self._tr('status.prefix')} {status}",
                text_color=ui.text_color("info", self.appearance),
            )
            ui.refresh_description(self.status_lbl, status)
            if self.stealth_active:
                self.stealth_btn.configure(text="🔍 " + self._tr("expand"))
            self._reset_update_button()
        except (tk.TclError, AttributeError):
            pass

        prefs_open = bool(self._prefs_window and self._prefs_window.winfo_exists())
        setup_open = bool(self._setup_window and self._setup_window.winfo_exists())
        history_open = bool(self._history_window and self._history_window.winfo_exists())
        for attribute in ("_prefs_window", "_setup_window", "_history_window"):
            window = getattr(self, attribute, None)
            if window is not None:
                try:
                    window.destroy()
                except tk.TclError:
                    pass
                setattr(self, attribute, None)
        self._install_menu()
        self.on_settings_change()
        if prefs_open:
            self.open_preferences()
        if setup_open:
            self.open_setup_check()
        if history_open:
            self.open_history()

    # -- guided setup ----------------------------------------------------
    def open_setup_check(self):
        """Open the guided setup checklist; called once on a fresh install."""
        if self._closed:
            return
        existing = self._setup_window
        if existing is not None and existing.winfo_exists():
            existing.lift()
            existing.focus_force()
            return

        window = ctk.CTkToplevel(self)
        window.title(self._tr("setup.title"))
        window.geometry(
            ui.center_geometry(600, 470, window.winfo_screenwidth(), window.winfo_screenheight())
        )
        window.resizable(True, True)
        window.minsize(560, 440)
        window.transient(self)
        self._setup_window = window
        self._setup_rows = {}

        def close():
            self._setup_window = None
            window.destroy()

        window.protocol("WM_DELETE_WINDOW", close)
        container = ctk.CTkFrame(window, corner_radius=14)
        container.pack(fill="both", expand=True, padx=16, pady=16)
        ctk.CTkLabel(
            container,
            text=self._tr("setup.title"),
            font=ctk.CTkFont(size=18, weight="bold"),
        ).pack(anchor="w", padx=18, pady=(14, 2))
        ctk.CTkLabel(
            container,
            text=self._tr("setup.subtitle"),
            text_color=ui.muted_text(self.appearance),
            font=ctk.CTkFont(size=11),
        ).pack(anchor="w", padx=18, pady=(0, 8))
        self._setup_status_lbl = ctk.CTkLabel(
            container,
            text="",
            font=ctk.CTkFont(size=12, weight="bold"),
            wraplength=520,
            justify="left",
        )
        self._setup_status_lbl.pack(anchor="w", padx=18, pady=(0, 8))

        rows_frame = ctk.CTkFrame(container, fg_color="transparent")
        rows_frame.pack(fill="x", padx=12)
        for check_id in health.CHECK_IDS:
            row = ctk.CTkFrame(rows_frame, corner_radius=8, border_width=1)
            row.pack(fill="x", pady=3)
            name = ctk.CTkLabel(
                row,
                text=self._tr("setup.check." + check_id),
                font=ctk.CTkFont(size=12, weight="bold"),
                width=140,
                anchor="w",
            )
            name.pack(side="left", padx=(10, 6), pady=6)
            detail = ctk.CTkLabel(
                row,
                text="",
                text_color=ui.muted_text(self.appearance),
                font=ctk.CTkFont(size=10),
                anchor="w",
                wraplength=220,
                justify="left",
            )
            detail.pack(side="left", fill="x", expand=True)
            status = ctk.CTkLabel(row, text="", font=ctk.CTkFont(size=10, weight="bold"), width=68)
            status.pack(side="left", padx=4)
            repair = self._button(
                row,
                text=self._tr("setup.repair"),
                width=64,
                height=22,
                font=ctk.CTkFont(size=10, weight="bold"),
                command=lambda name=check_id: self._run_setup_repair(name),
            )
            repair.pack(side="right", padx=8)
            repair.pack_forget()
            self._setup_rows[check_id] = {
                "row": row,
                "detail": detail,
                "status": status,
                "repair": repair,
            }

        buttons = ctk.CTkFrame(container, fg_color="transparent")
        buttons.pack(fill="x", padx=18, pady=10)
        self._static(
            self._button(
                buttons,
                role="primary",
                text="",
                width=120,
                height=30,
                font=ctk.CTkFont(size=12, weight="bold"),
                command=self._run_setup_checks,
            ),
            "setup.run",
        ).pack(side="left")
        self._static(
            self._button(
                buttons,
                text="",
                width=120,
                height=30,
                font=ctk.CTkFont(size=12),
                command=lambda: self._run_setup_repair("clear_locks"),
            ),
            "setup.repair.clear_locks",
        ).pack(side="left", padx=(8, 0))
        self._static(
            self._button(
                buttons,
                text="",
                width=120,
                height=30,
                font=ctk.CTkFont(size=12),
                command=lambda: self._run_setup_repair("open_data_dir"),
            ),
            "setup.open_data",
        ).pack(side="left", padx=(8, 0))
        self._static(
            self._button(
                buttons,
                text="",
                width=76,
                height=30,
                font=ctk.CTkFont(size=12),
                command=close,
            ),
            "common.close",
        ).pack(side="right")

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
        if self._closed or self._setup_window is None:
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
                    row["repair"].configure(
                        text=self._tr("setup.repair." + check["repair"])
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
        self._run_setup_checks()

    # -- preferences -----------------------------------------------------
    def open_preferences(self):
        existing = self._prefs_window
        if existing is not None and existing.winfo_exists():
            existing.lift()
            existing.focus_force()
            return
        window = ctk.CTkToplevel(self)
        window.title(self._tr("prefs.title"))
        window.geometry(
            ui.center_geometry(500, 560, window.winfo_screenwidth(), window.winfo_screenheight())
        )
        window.resizable(True, True)
        window.minsize(460, 520)
        window.transient(self)
        self._prefs_window = window

        def close():
            self._prefs_window = None
            window.destroy()

        window.protocol("WM_DELETE_WINDOW", close)
        container = ctk.CTkFrame(window, corner_radius=14)
        container.pack(fill="both", expand=True, padx=16, pady=16)
        ctk.CTkLabel(
            container, text=self._tr("prefs.title"), font=ctk.CTkFont(size=18, weight="bold")
        ).pack(anchor="w", padx=18, pady=(14, 10))

        def option_row(key, values, current, command):
            row = ctk.CTkFrame(container, fg_color="transparent")
            row.pack(fill="x", padx=18, pady=6)
            ctk.CTkLabel(
                row, text=self._tr(key), font=ctk.CTkFont(size=12, weight="bold")
            ).pack(side="left")
            menu = ctk.CTkOptionMenu(
                row,
                values=values,
                width=170,
                height=26,
                font=ctk.CTkFont(size=11),
                command=command,
            )
            menu.set(current)
            menu.pack(side="right")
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

        channel_names = [self._tr("prefs.channel.stable"), self._tr("prefs.channel.beta")]
        option_row(
            "prefs.channel",
            channel_names,
            self._tr("prefs.channel." + self.settings["channel"]),
            self.on_channel_change,
        )

        source_head = ctk.CTkFrame(container, fg_color="transparent")
        source_head.pack(fill="x", padx=18, pady=(8, 0))
        ctk.CTkLabel(
            source_head,
            text=self._tr("prefs.update_source"),
            font=ctk.CTkFont(size=12, weight="bold"),
        ).pack(anchor="w")
        source_row = ctk.CTkFrame(container, fg_color="transparent")
        source_row.pack(fill="x", padx=18, pady=(2, 0))
        self._update_source_entry = ctk.CTkEntry(
            source_row,
            placeholder_text="https://…",
            height=28,
            font=ctk.CTkFont(size=11),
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
                width=76,
                height=28,
                font=ctk.CTkFont(size=11, weight="bold"),
                command=self.on_update_source_change,
            ),
            "prefs.update_source_apply",
        ).pack(side="right")
        ctk.CTkLabel(
            container,
            text=self._tr("prefs.update_source_hint"),
            text_color=ui.muted_text(self.appearance),
            font=ctk.CTkFont(size=10),
            wraplength=420,
            justify="left",
        ).pack(anchor="w", padx=18, pady=(2, 0))
        self._prefs_source_lbl = ctk.CTkLabel(
            container,
            text="",
            text_color=ui.text_color("success", self.appearance),
            font=ctk.CTkFont(size=10),
        )
        self._prefs_source_lbl.pack(anchor="w", padx=18)

        self._notifications_switch = ctk.CTkSwitch(
            container,
            text=self._tr("prefs.notifications"),
            font=ctk.CTkFont(size=12, weight="bold"),
            command=self.on_preferences_toggle,
        )
        if self.settings["notifications"]:
            self._notifications_switch.select()
        self._notifications_switch.pack(anchor="w", padx=18, pady=(10, 4))
        ui.describe_widget(
            self._notifications_switch,
            self._tr("prefs.notifications"),
            self._tr("prefs.notifications"),
        )

        self._reduce_motion_switch = ctk.CTkSwitch(
            container,
            text=self._tr("prefs.reduce_motion"),
            font=ctk.CTkFont(size=12, weight="bold"),
            command=self.on_preferences_toggle,
        )
        if self.settings["reduce_motion"]:
            self._reduce_motion_switch.select()
        self._reduce_motion_switch.pack(anchor="w", padx=18, pady=4)
        ui.describe_widget(
            self._reduce_motion_switch,
            self._tr("prefs.reduce_motion"),
            self._tr("prefs.reduce_motion"),
        )

        ctk.CTkLabel(
            container,
            text=self._tr("prefs.data_path", path=config.DATA_DIR),
            text_color=ui.muted_text(self.appearance),
            font=ctk.CTkFont(size=10),
            wraplength=430,
            justify="left",
        ).pack(anchor="w", padx=18, pady=(10, 2))
        ctk.CTkLabel(
            container,
            text=self._tr("prefs.auto_save"),
            text_color=ui.muted_text(self.appearance),
            font=ctk.CTkFont(size=10),
        ).pack(anchor="w", padx=18, pady=(0, 8))

        buttons = ctk.CTkFrame(container, fg_color="transparent")
        buttons.pack(fill="x", padx=18, pady=8)
        for key, command in (
            ("prefs.history", self.open_history),
            ("prefs.setup", self.open_setup_check),
            ("prefs.open_data", lambda: self._run_setup_repair("open_data_dir")),
        ):
            self._static(
                self._button(
                    buttons,
                    text="",
                    width=104,
                    height=28,
                    font=ctk.CTkFont(size=11, weight="bold"),
                    command=command,
                ),
                key,
            ).pack(side="left", padx=(0, 6))
        self._static(
            self._button(
                buttons,
                text="",
                width=72,
                height=28,
                font=ctk.CTkFont(size=11),
                command=close,
            ),
            "common.close",
        ).pack(side="right")

    def on_channel_change(self, display):
        channel = "beta" if display == self._tr("prefs.channel.beta") else "stable"
        self.settings["channel"] = channel
        self._save_settings_now()
        self.append_log(f"[UPDATE] Channel: {channel}.")

    def on_preferences_toggle(self):
        self.settings["notifications"] = bool(self._notifications_switch.get())
        self.settings["reduce_motion"] = bool(self._reduce_motion_switch.get())
        self._save_settings_now()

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
    def open_history(self):
        existing = self._history_window
        if existing is not None and existing.winfo_exists():
            existing.lift()
            existing.focus_force()
            self._refresh_history_window()
            return
        window = ctk.CTkToplevel(self)
        window.title(self._tr("history.title"))
        window.geometry(
            ui.center_geometry(620, 470, window.winfo_screenwidth(), window.winfo_screenheight())
        )
        window.resizable(True, True)
        window.minsize(520, 400)
        window.transient(self)
        self._history_window = window

        def close():
            self._history_window = None
            window.destroy()

        window.protocol("WM_DELETE_WINDOW", close)
        container = ctk.CTkFrame(window, corner_radius=14)
        container.pack(fill="both", expand=True, padx=16, pady=16)
        ctk.CTkLabel(
            container,
            text=self._tr("history.title"),
            font=ctk.CTkFont(size=18, weight="bold"),
        ).pack(anchor="w", padx=18, pady=(14, 2))
        self._history_summary_lbl = ctk.CTkLabel(
            container,
            text="",
            text_color=ui.muted_text(self.appearance),
            font=ctk.CTkFont(size=11),
        )
        self._history_summary_lbl.pack(anchor="w", padx=18, pady=(0, 8))
        self._history_box = ctk.CTkTextbox(
            container,
            corner_radius=10,
            font=ctk.CTkFont(family=MONOSPACE_FONT_FAMILY, size=11),
        )
        self._history_box.pack(fill="both", expand=True, padx=18, pady=(0, 8))
        self._history_box.configure(state="disabled")
        ui.describe_widget(
            self._history_box, self._tr("a11y.history"), self._tr("a11y.history")
        )
        buttons = ctk.CTkFrame(container, fg_color="transparent")
        buttons.pack(fill="x", padx=18, pady=(0, 12))
        self._static(
            self._button(
                buttons,
                role="primary",
                text="",
                height=28,
                font=ctk.CTkFont(size=11, weight="bold"),
                command=self.export_history,
            ),
            "history.export",
        ).pack(side="left")
        self._static(
            self._button(
                buttons,
                role="secondary_danger",
                text="",
                height=28,
                font=ctk.CTkFont(size=11),
                command=self.clear_history,
            ),
            "history.clear",
        ).pack(side="left", padx=(8, 0))
        self._static(
            self._button(
                buttons,
                text="",
                height=28,
                font=ctk.CTkFont(size=11),
                command=close,
            ),
            "common.close",
        ).pack(side="right")
        self._refresh_history_window()

    def _refresh_history_window(self):
        if self._history_window is None or not self._history_window.winfo_exists():
            return
        records = history.load_history(config.HISTORY_PATH)
        totals = history.summary(records)
        try:
            self._history_summary_lbl.configure(
                text=self._tr(
                    "history.summary",
                    batches=totals["batches"],
                    activities=totals["activities"],
                    minutes=totals["minutes"],
                )
            )
            if not records:
                text = self._tr("history.empty")
            else:
                lines = []
                for record in records:
                    moment = str(record["finished_at"])[:16].replace("T", " ")
                    lines.append(
                        self._tr(
                            "history.row",
                            date=moment,
                            completed=record["completed"],
                            target=record["target"],
                            minutes=record["minutes"],
                            accuracy=record["accuracy"],
                            status=self._tr("history.status." + record["status"]),
                        )
                    )
                text = "\n".join(lines)
            self._history_box.configure(state="normal")
            self._history_box.delete("1.0", "end")
            self._history_box.insert("1.0", text)
            self._history_box.configure(state="disabled")
        except (tk.TclError, AttributeError):
            pass

    def export_history(self):
        records = history.load_history(config.HISTORY_PATH)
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
        self._refresh_history_window()
        self.append_log(f"[HISTORY] {self._tr('history.cleared')}")

    # -- engine events, notifications and rollback -----------------------
    def on_engine_event(self, name, payload):
        """Called from the engine thread; move the work to the Tk thread."""

        def apply():
            if self._closed:
                return
            if name == "batch_complete":
                history.record_batch(
                    config.HISTORY_PATH,
                    target=payload.get("target", 0),
                    completed=payload.get("completed", 0),
                    minutes=payload.get("minutes", self.bot.time_per_activity_mins),
                    accuracy=payload.get("accuracy", self.bot.target_accuracy),
                    status="completed",
                )
                self._refresh_history_window()
                self._send_notification(
                    self._tr("notify.batch_title"),
                    self._tr(
                        "notify.batch_body",
                        completed=payload.get("completed", 0),
                        target=payload.get("target", 0),
                    ),
                )
            elif name == "engine_stopped":
                self._send_notification(
                    self._tr("notify.engine_title"), self._tr("notify.engine_body")
                )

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

    def toggle_stealth(self):
        self.stealth_active = not self.stealth_active
        if self.stealth_active:
            # Remember the real size before shrinking, so leaving stealth and
            # closing the app both restore the user's window.
            self._normal_geometry = self.geometry()
            self.controls_frame.pack_forget()
            self.prog_frame.pack_forget()
            self.log_frame.pack_forget()
            self.tools_row.pack_forget()
            self.update_panel.pack_forget()
            self.minsize(560, 220)
            self.geometry("580x230")
            self.attributes("-topmost", True)
            self.stealth_btn.configure(text="🔍 " + self._tr("expand"))
        else:
            self.tools_row.pack(fill="x", padx=18, pady=(10, 0), before=self.email_lbl)
            self.controls_frame.pack(fill="x", padx=20, pady=8, before=self.btn_frame)
            self.prog_frame.pack(fill="x", padx=20, pady=8, before=self.btn_frame)
            self.log_frame.pack(
                fill="both", expand=True, padx=20, pady=(6, 18), after=self.btn_frame
            )
            self.minsize(*self._minimum_size)
            self.geometry(self._normal_geometry)
            self.attributes("-topmost", False)
            self.stealth_btn.configure(text=self._tr("stealth"))

    # -- native menu, diagnostics and updates -----------------------------
    def _install_menu(self):
        """Attach the native menu bar (macOS app menu or Windows window menu)."""
        callbacks = {
            "about": self.show_about,
            "check-updates": self.check_for_updates,
            "restart-engine": self.restart_engine,
            "export-support": self.export_support_bundle,
            "preferences": self.open_preferences,
            "setup-check": self.open_setup_check,
            "history": self.open_history,
            "rollback": self.rollback_app,
            "start-bot": self.start_bot,
            "pause-bot": self.stop_bot,
            "quit": self.on_close,
            "close": self.on_close,
            "minimize": self.iconify,
            "zoom": self._toggle_zoom,
            "hide": self.iconify,
            "cut": lambda: dispatch_virtual_event(self, "<<Cut>>"),
            "copy": lambda: dispatch_virtual_event(self, "<<Copy>>"),
            "paste": lambda: dispatch_virtual_event(self, "<<Paste>>"),
            "select-all": lambda: dispatch_virtual_event(self, "<<SelectAll>>"),
            "undo": lambda: dispatch_virtual_event(self, "<<Undo>>"),
            "redo": lambda: dispatch_virtual_event(self, "<<Redo>>"),
        }
        try:
            self.option_add("*tearOff", False)
            bar, cascades = ui.build_menu(
                lambda **kwargs: tk.Menu(self, **kwargs),
                ui.menu_spec(APP_NAME, CURRENT_VERSION, is_mac=IS_MAC, language=i18n.get_language()),
                callbacks,
            )
            self.configure(menu=bar)
            self._menu_bar = bar
            self._menu_cascades = cascades
        except tk.TclError:
            self._menu_bar = None
            self._menu_cascades = []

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

    def _run_startup_update_check(self):
        if getattr(self, "_closed", False):
            return
        try:
            self.check_for_updates(silent=True)
        except Exception:
            pass

    def check_for_updates(self, silent=False):
        """Query the signed manifest without blocking the Tk thread.

        ``silent`` skips the pop-up dialogs so a startup check stays quiet.
        """
        self._silent_update_check = bool(silent)
        self._hide_update_progress()
        self._updating_version = ""
        if not silent:
            self.append_log(self._tr("update.checking"))
        self.set_badge("NET", "busy", "CHECK")
        try:
            self.update_btn.configure(state="disabled", text=self._tr("tools.checking"))
        except tk.TclError:
            pass

        def worker():
            try:
                manifest = check_for_update(
                    manifest_url=self._manifest_url(),
                    channel=self.settings["channel"],
                    is_windows=IS_WINDOWS,
                )
            except UpdateError as exc:
                schedule_ui(self, self._update_failed, str(exc))
                return
            schedule_ui(self, self._update_checked, manifest)

        threading.Thread(target=worker, daemon=True).start()

    def _reset_update_button(self):
        try:
            self.update_btn.configure(state="normal", text=self._tr("tools.updates"))
        except (tk.TclError, AttributeError):
            pass

    def _show_update_progress(self, text, ratio):
        try:
            self.update_note.configure(text=text)
            self.update_bar.set(max(0.0, min(1.0, float(ratio))))
            if not self.update_panel.winfo_manager():
                self.update_panel.pack(fill="x", padx=18, pady=(0, 10))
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

    def _update_failed(self, message):
        self._hide_update_progress()
        self.set_badge("NET", "error", "OFFLINE")
        self._reset_update_button()
        self.append_log(f"[UPDATE] {message}")
        if getattr(self, "_silent_update_check", False):
            return
        try:
            tk_messagebox.showwarning(
                self._tr("update.failed_title"),
                self._tr("update.failed_body", message=message),
            )
        except (tk.TclError, RuntimeError):
            pass

    def _update_checked(self, manifest):
        self._reset_update_button()
        self.set_badge("NET", "ok", "ONLINE")
        if not manifest:
            self._hide_update_progress()
            self.append_log(self._tr("update.log_up_to_date", version=CURRENT_VERSION))
            if not getattr(self, "_silent_update_check", False):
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
        confirm = getattr(tk_messagebox, "askyesno", None)
        if confirm is not None:
            detail = self._tr(
                "update.available_body",
                version=manifest["version"],
                current=CURRENT_VERSION,
            )
            if notes:
                detail = (
                    self._tr("update.notes", version=manifest["version"], notes=notes[:1200])
                    + "\n\n"
                    + detail
                )
            try:
                accepted = confirm(self._tr("update.available_title"), detail)
            except (tk.TclError, RuntimeError):
                accepted = False
            if not accepted:
                self._hide_update_progress()
                return
        self.set_badge("NET", "busy", "UPDATE")
        self.append_log(
            self._tr("update.log_downloading", version=manifest["version"])
        )
        # A 150 MB download must never block the Tk thread (beachball); the
        # detached helper still waits for this process to exit before swapping.
        threading.Thread(target=self._install_update, daemon=True).start()

    def _install_update(self):
        try:
            applied = run_update(
                self._manifest_url(),
                force=True,
                progress=self._update_progress,
                channel=self.settings["channel"],
                is_windows=IS_WINDOWS,
            )
        except UpdateError as exc:
            schedule_ui(self, self._update_failed, str(exc))
            return
        schedule_ui(self, self._update_ready, applied)

    def _update_ready(self, applied):
        self.set_badge("NET", "ok", "UPDATE")
        self._show_update_progress(
            self._tr("update.ready", version=applied["version"]), 1.0
        )
        self.append_log(self._tr("update.log_ready", version=applied["version"]))
        self._send_notification(
            self._tr("notify.update_title"),
            self._tr("notify.update_body", version=applied["version"]),
        )
        self.after(300, self.on_close)

    def _apply_appearance(self):
        """Re-colour the main window after a light/dark switch."""
        style = ui.card_style(self.appearance)
        for frame in (
            self.header_frame,
            self.controls_frame,
            self.prog_frame,
            self.log_frame,
        ):
            try:
                frame.configure(fg_color=style["surface"], border_color=style["border"])
            except tk.TclError:
                pass
        alive = []
        for button, role in self._themed_buttons:
            try:
                button.configure(**ui.button_style(role, self.appearance))
            except tk.TclError:
                continue
            alive.append((button, role))
        self._themed_buttons = alive
        for label, role in (
            (self.email_lbl, "success"),
            (self.status_lbl, "info"),
            (self.est_val_lbl, "info"),
            (self.update_note, "info"),
        ):
            try:
                label.configure(text_color=ui.text_color(role, self.appearance))
            except tk.TclError:
                pass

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
            for badge in self.badges.values():
                badge.set_appearance(appearance)
            self._apply_appearance()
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
        badge = self.badges.get(name) if hasattr(self, "badges") else None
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
        self.bot.auto_chain = auto_chain
        self.settings = orbit_state.normalise_settings(self._current_settings())
        self._sync_preset()

        if getattr(self, "_initialising_settings", True):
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
                self.start_btn.configure(text=self._tr("resume"))
                remaining = max(0, (acts - saved["completed"]) * mins * 60)
            else:
                self.prog_lbl.configure(
                    text=self._tr(
                        "progress.label",
                        label=self._tr("progress.status", completed=0, total=acts),
                    )
                )
                self.prog_bar.set(0.0)
                self.start_btn.configure(text=self._tr("start"))
                remaining = acts * mins * 60
            self.remaining_seconds = remaining
            self.est_val_lbl.configure(text=ui.format_duration(remaining))

    def _current_settings(self):
        return {
            "activities": int(round(self.act_slider.get())),
            "minutes": int(round(self.time_slider.get())),
            "accuracy": int(round(self.acc_slider.get())),
            "auto_chain": self.auto_chain_switch.get() == 1,
            "language": self.settings.get("language", "auto"),
            "channel": self.settings.get("channel", "stable"),
            "notifications": bool(self.settings.get("notifications", True)),
            "reduce_motion": bool(self.settings.get("reduce_motion", False)),
            "onboarded": bool(self.settings.get("onboarded", False)),
            "update_url": self.settings.get("update_url", ""),
        }

    def _manifest_url(self):
        """Release manifest for this platform, with the user's source first."""
        return default_manifest_url(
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
        self.set_badge("ENG", "ok", "RUN" if self.bot.running else "READY")
        resume = self.bot.consume_resume_intent()
        if resume:
            self.append_log("[RESUME] Browser reconnected. Continuing the batch...")
            self.update_status(self._tr("engine.reconnected"))
        if self._start_when_ready or resume:
            self._start_when_ready = False
            self.start_bot()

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

    def start_bot(self):
        if self.bot.running:
            return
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
            return
        self._start_when_ready = False
        self.bot.running = True
        self._batch_paused_recorded = False

        if not self.countdown_active:
            self.countdown_active = True
            self._tick_timer()

        self.set_badge("ENG", "ok", "RUN")
        self.update_status(self._tr("engine.running"))
        self.append_log(f"\n[STARTED] Queue: {self.bot.target_activities} activities")
        self._sync_action_buttons()

    def stop_bot(self):
        if not self.bot.running and not self._start_when_ready:
            return
        self._start_when_ready = False
        interrupted = bool(self.bot.running and self.bot.completed_activities > 0)
        self.bot.running = False
        self.countdown_active = False
        self.set_badge("ENG", "ok" if self.bot.browser_ready else "idle", "READY" if self.bot.browser_ready else "IDLE")
        self.update_status(self._tr("engine.paused"))
        self.append_log("[PAUSED] Bot paused by user.")
        if interrupted and not self._batch_paused_recorded:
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

    def restart_engine(self):
        """Reconnect the browser without making the user relaunch the app."""
        if self._closed:
            return
        was_running = self.bot.running
        self.bot.running = False
        self.countdown_active = False
        self._sync_action_buttons()
        self.append_log("[ENGINE] " + self._tr("engine.restarting"))
        self.update_status(self._tr("engine.restarting"))
        self.set_badge("ENG", "busy", "RESTART")
        try:
            self.restart_btn.configure(state="disabled")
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
            return
        # The loop is finished; reset it and start a new engine thread. If the
        # old thread is still unwinding, _start_background_thread retries.
        self.bot.reset_for_restart()
        # A manual restart must continue the batch even when the old loop died
        # before it could consume request_restart().
        self.bot.resume_after_reconnect = was_running
        self._start_background_thread()

    def _restart_if_idle(self):
        if self._closed or self.bot.engine_alive:
            return
        self.bot.reset_for_restart(preserve_resume=True)
        self._start_background_thread()

    def _reset_restart_button(self):
        try:
            self.restart_btn.configure(state="normal")
        except tk.TclError:
            pass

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
            if failed:
                color = ui.text_color("danger", self.appearance)
                self.set_badge("ENG", "error", "STOP")
            elif self.bot.running:
                color = ui.text_color("success", self.appearance)
                self.set_badge("ENG", "ok", "RUN")
            elif "restart" in lower or "redémar" in lower:
                color = ui.text_color("info", self.appearance)
                self.set_badge("ENG", "busy", "RESTART")
            elif self.bot.browser_ready:
                color = ui.text_color("success", self.appearance)
                self.set_badge("ENG", "ok", "READY")
            else:
                color = ui.text_color("info", self.appearance)
                self.set_badge("ENG", "idle", "IDLE")
            self.status_lbl.configure(
                text=f"{self._tr('status.prefix')} {text}", text_color=color
            )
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
            self.prog_lbl.configure(
                text=self._tr("progress.label", label=label_text)
            )
            if target >= 1.0:
                self.remaining_seconds = 0
                self.est_val_lbl.configure(text=ui.format_duration(0))
                self.start_btn.configure(text=self._tr("start"))

        schedule_ui(self, _upd)

    def _start_heartbeat(self):
        def ping():
            while not self.bot.shutdown_requested:
                if self.supabase:
                    try:
                        self.supabase.table("active_sessions").upsert({
                            "app_username": self.username,
                            "hwid": candidate_hwids()[0],
                            "current_status": "FARMING" if self.bot.running else "IDLE",
                            "last_heartbeat": datetime.now(timezone.utc).isoformat()
                        }).execute()
                        self.set_badge("NET", "ok", "ONLINE")
                    except Exception as exc:
                        self.set_badge("NET", "error", "OFFLINE")
                        config.emit(f"[!] Heartbeat failed: {exc}")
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
        try:
            # Never persist the tiny stealth geometry as the normal window size.
            geometry = self._normal_geometry if self.stealth_active else self.geometry()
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
            self.supabase.table("active_sessions").upsert({
                "app_username": self.username,
                "hwid": candidate_hwids()[0],
                "current_status": "OFFLINE",
                "last_heartbeat": datetime.now(timezone.utc).isoformat()
            }).execute()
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
        spec = ui.menu_spec(APP_NAME, config.CURRENT_VERSION, is_mac=True)
        titles = [section["title"] for section in spec]
        commands = {item.get("command") for section in spec for item in section["items"]}
        ok = titles[0] == APP_NAME and {"Edit", "Window"} <= set(titles)
        ok = ok and {
            "quit",
            "close",
            "copy",
            "paste",
            "export-support",
            "restart-engine",
        } <= commands
        return ok, f"menus={','.join(titles)}"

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
                channel=saved_settings.get("channel", "stable"),
                is_windows=IS_WINDOWS,
            )
        except UpdateError as exc:
            config.emit("[!] " + str(exc))
            return 1
        config.emit(i18n.t("update.ready", version=manifest["version"]))
        return 0

    secrets, error = load_secrets()
    if error:
        show_fatal_error(error)
        return 1

    login = LoginWindow(secrets["SUPABASE_URL"], secrets["SUPABASE_KEY"])
    login.mainloop()
    if not login.authenticated:
        return 0

    dashboard = GlobalExamDashboard(
        login.authorized_email, login.supabase, login.logged_username, login.db_connected
    )
    dashboard.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
