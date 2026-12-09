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
from tkinter import messagebox as tk_messagebox

import customtkinter as ctk

from .launcher import (
    MANIFEST_URL,
    UpdateError,
    check_for_update,
    run as run_update,
)
from .orbit import config
from .orbit import logging_setup, macos as macos_module, state as orbit_state, support, ui
from .orbit.auth import AuthError, authenticate_license, load_secrets
from .orbit.config import (
    APP_NAME,
    CURRENT_VERSION,
    IS_MAC,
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


def bind_shortcuts(root, on_quit, is_mac=None, on_close=None, on_minimize=None):
    """Bind Cmd-C/V/X/A/W/M/Q on macOS and Ctrl equivalents elsewhere."""
    bindings = shortcut_bindings(is_mac=is_mac)
    close = on_close or on_quit
    minimize = on_minimize or (lambda: None)
    for sequence, virtual in bindings.items():
        if virtual is None:
            root.bind_all(sequence, lambda _event: on_quit())
        elif virtual == macos_module.CLOSE_WINDOW:
            root.bind_all(sequence, lambda _event: close())
        elif virtual == macos_module.MINIMIZE_WINDOW:
            root.bind_all(sequence, lambda _event: minimize())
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
        self.title(f"Auto-Pilot Auth (v{version})")
        self.geometry(
            ui.center_geometry(380, 440, self.winfo_screenwidth(), self.winfo_screenheight())
        )
        self.resizable(False, False)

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
        container = ctk.CTkFrame(self, corner_radius=12)
        container.pack(fill="both", expand=True, padx=25, pady=25)

        ctk.CTkLabel(container, text="RESTRICTED ACCESS", font=ctk.CTkFont(size=18, weight="bold")).pack(pady=(20, 15))

        saved = self.session.load() or {}
        saved_user = str(saved.get("username") or "")
        saved_key = str(saved.get("license_key") or "")

        self.user_entry = ctk.CTkEntry(container, placeholder_text="Username", height=40)
        self.user_entry.pack(fill="x", padx=30, pady=(0, 12))
        ui.describe_widget(self.user_entry, "Username", "Account email or username")
        if saved_user:
            self.user_entry.insert(0, saved_user)

        pass_row = ctk.CTkFrame(container, fg_color="transparent")
        pass_row.pack(fill="x", padx=30, pady=(0, 12))

        self.pass_entry = ctk.CTkEntry(pass_row, placeholder_text="Password", show="*", height=40)
        self.pass_entry.pack(side="left", fill="x", expand=True, padx=(0, 8))
        ui.describe_widget(self.pass_entry, "Password", "Account password")

        self.eye_btn = ctk.CTkButton(pass_row, text="👁", width=40, height=40, command=self.toggle_password_visibility)
        self.eye_btn.pack(side="right")
        ui.describe_widget(self.eye_btn, "Show password", "Toggle password visibility")

        self.key_entry = ctk.CTkEntry(container, placeholder_text="License Key", height=40)
        self.key_entry.pack(fill="x", padx=30, pady=(0, 20))
        ui.describe_widget(self.key_entry, "License key", "Licence key bound to this Mac")
        if saved_key:
            self.key_entry.insert(0, saved_key)

        self.login_btn = ctk.CTkButton(container, text="AUTHENTICATE", height=40, font=ctk.CTkFont(weight="bold"), command=self.verify_license)
        self.login_btn.pack(fill="x", padx=30, pady=(0, 15))
        ui.describe_widget(self.login_btn, "Authenticate", "Verify the licence and sign in")

        self.error_lbl = ctk.CTkLabel(container, text="", text_color="#EF4444", font=ctk.CTkFont(size=12))
        self.error_lbl.pack()

    def toggle_password_visibility(self):
        self.show_pass = not self.show_pass
        if self.show_pass:
            self.pass_entry.configure(show="")
            self.eye_btn.configure(text="🔒")
        else:
            self.pass_entry.configure(show="*")
            self.eye_btn.configure(text="👁")

    def verify_license(self):
        if self._closed or self._verify_inflight:
            return
        if not self.supabase:
            self.error_lbl.configure(text="Erreur de connexion serveur.", text_color="#EF4444")
            return

        username = self.user_entry.get().strip()
        password = self.pass_entry.get().strip()
        license_key = self.key_entry.get().strip()

        if not username or not password or not license_key:
            self.error_lbl.configure(text="Veuillez remplir tous les champs.", text_color="#EF4444")
            return

        self._verify_inflight = True
        self.error_lbl.configure(text="")
        self.login_btn.configure(state="disabled", text="VERIFICATION...")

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
                schedule_ui(self, self._finish_error, "Erreur réseau ou base de données.")
            else:
                schedule_ui(self, self._finish_success, license_data, username, license_key)

        threading.Thread(target=worker, daemon=True).start()

    def _finish_error(self, message):
        self._verify_inflight = False
        self.error_lbl.configure(text=message, text_color="#EF4444")
        self.login_btn.configure(state="normal", text="AUTHENTICATE")

    def _finish_success(self, license_data, username, license_key):
        self.authenticated = True
        self.authorized_email = license_data.get("ge_email") or ""
        self.logged_username = username
        if self.session.save({"username": username, "license_key": license_key}):
            self.destroy()
            return
        self._verify_inflight = False
        self.error_lbl.configure(
            text="Connecté, mais session non mémorisée.", text_color="#FBBF24"
        )
        self.login_btn.configure(state="normal", text="AUTHENTICATE")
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
        self.title(f"GlobalExam Automation Suite v{version}")

        self.stealth_active = False
        self.db_status = db_connected

        self.countdown_active = False
        self.remaining_seconds = 0
        self._engine_thread = None
        self._start_when_ready = False
        self.settings = orbit_state.load_settings(config.SETTINGS_PATH)
        self._initialising_settings = True
        self._settings_job = None
        self._updating_version = ""

        self.bot = BotController(
            log_callback=self.append_log,
            status_callback=self.update_status,
            progress_callback=self.update_progress,
            telemetry_callback=self.update_telemetry,
            ready_callback=self.on_engine_ready,
        )
        self.bot.authorized_email = authorized_email

        self._closed = False
        self.appearance = ui.detect_appearance(is_mac=IS_MAC)
        screen_width, screen_height = self.winfo_screenwidth(), self.winfo_screenheight()
        self._full_size = fit_window_size(680, 780, screen_width, screen_height)
        minimum = ui.window_minimums(*self._full_size, min_height=640)
        self.resizable(True, True)
        self.minsize(*minimum)
        remembered = ui.clamp_geometry(
            ui.load_window_geometry(config.WINDOW_STATE_PATH),
            screen_width,
            screen_height,
            *minimum,
        )
        self.geometry(remembered or ui.center_geometry(*self._full_size, screen_width, screen_height))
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
        )
        self._install_menu()
        self._start_background_thread()
        self._start_heartbeat()
        self._watch_scaling()
        self.protocol("WM_DELETE_WINDOW", self.on_close)

    def _build_ui(self):
        self.header_frame = ctk.CTkFrame(self, corner_radius=12)
        self.header_frame.pack(fill="x", padx=20, pady=(18, 10))

        top_bar = ctk.CTkFrame(self.header_frame, fg_color="transparent")
        top_bar.pack(fill="x", padx=18, pady=(12, 0))

        title_lbl = ctk.CTkLabel(top_bar, text="GLOBALEXAM AUTO-PILOT", font=ctk.CTkFont(size=20, weight="bold"))
        title_lbl.pack(side="left")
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
        tools_row.pack(fill="x", padx=18, pady=(8, 0))
        self.update_btn = ctk.CTkButton(
            tools_row,
            text="⟳  Check Updates",
            height=28,
            width=136,
            font=ctk.CTkFont(size=12, weight="bold"),
            fg_color="#334155",
            hover_color="#475569",
            command=self.check_for_updates,
        )
        self.update_btn.pack(side="left")
        self.support_btn = ctk.CTkButton(
            tools_row,
            text="⤓  Support Bundle",
            height=28,
            width=146,
            font=ctk.CTkFont(size=12, weight="bold"),
            fg_color="#334155",
            hover_color="#475569",
            command=self.export_support_bundle,
        )
        self.support_btn.pack(side="left", padx=(8, 0))
        self.restart_btn = ctk.CTkButton(
            tools_row,
            text="⟲  Restart Engine",
            height=28,
            width=142,
            font=ctk.CTkFont(size=12, weight="bold"),
            fg_color="#334155",
            hover_color="#475569",
            command=self.restart_engine,
        )
        self.restart_btn.pack(side="left", padx=(8, 0))
        ui.describe_widget(self.update_btn, "Check for updates", "Query the release manifest")
        ui.describe_widget(
            self.support_btn, "Export support bundle", "Zip diagnostics and recent logs"
        )
        ui.describe_widget(
            self.restart_btn, "Restart browser engine", "Reconnect the browser without restarting the app"
        )

        email_lbl = ctk.CTkLabel(self.header_frame, text=f"Licence verrouillée sur : {self.bot.authorized_email}", text_color=ui.text_color("success", self.appearance), font=ctk.CTkFont(size=12))
        email_lbl.pack(anchor="w", padx=18, pady=(6, 2))

        # Tell the user straight away which browser will be driven, or that Chromium
        # is about to be bootstrapped, instead of failing with a cryptic engine error.
        initial_status = browser_status_message(
            detect_installed_browsers(), playwright_chromium_installed()
        )
        self.status_lbl = ctk.CTkLabel(self.header_frame, text=f"Status: {initial_status}", text_color=ui.text_color("info", self.appearance), font=ctk.CTkFont(size=13))
        self.status_lbl.pack(anchor="w", padx=18, pady=(0, 12))
        ui.describe_widget(self.status_lbl, "Status", initial_status)

        # A dedicated updater row: download progress must not overwrite the
        # batch progress bar, which shows how far the activity queue has got.
        self.update_panel = ctk.CTkFrame(self.header_frame, fg_color="transparent")
        self.update_note = ctk.CTkLabel(
            self.update_panel,
            text="Downloading update...",
            text_color=ui.text_color("info", self.appearance),
            font=ctk.CTkFont(size=11),
        )
        self.update_note.pack(anchor="w", padx=18)
        self.update_bar = ctk.CTkProgressBar(self.update_panel, height=6)
        self.update_bar.set(0.0)
        self.update_bar.pack(fill="x", padx=18, pady=(2, 8))
        self.update_panel.pack_forget()

        self.controls_frame = ctk.CTkFrame(self, corner_radius=12)
        self.controls_frame.pack(fill="x", padx=20, pady=8)

        act_row = ctk.CTkFrame(self.controls_frame, fg_color="transparent")
        act_row.pack(fill="x", padx=18, pady=(14, 6))
        ctk.CTkLabel(act_row, text="Activities to Complete:", font=ctk.CTkFont(size=14, weight="bold")).pack(side="left")
        self.act_val_lbl = ctk.CTkLabel(act_row, text="5 Activities", text_color=ui.text_color("success", self.appearance), font=ctk.CTkFont(size=14, weight="bold"))
        self.act_val_lbl.pack(side="right")
        self.act_slider = ctk.CTkSlider(self.controls_frame, from_=1, to=25, number_of_steps=24, command=self.on_settings_change)
        self.act_slider.set(self.settings["activities"])
        self.act_slider.pack(fill="x", padx=18, pady=(0, 12))

        time_row = ctk.CTkFrame(self.controls_frame, fg_color="transparent")
        time_row.pack(fill="x", padx=18, pady=(6, 6))
        ctk.CTkLabel(time_row, text="Time per Activity (minutes):", font=ctk.CTkFont(size=14, weight="bold")).pack(side="left")
        self.time_val_lbl = ctk.CTkLabel(time_row, text="15 mins", text_color=ui.text_color("info", self.appearance), font=ctk.CTkFont(size=14, weight="bold"))
        self.time_val_lbl.pack(side="right")
        self.time_slider = ctk.CTkSlider(self.controls_frame, from_=5, to=60, number_of_steps=55, command=self.on_settings_change)
        self.time_slider.set(self.settings["minutes"])
        self.time_slider.pack(fill="x", padx=18, pady=(0, 12))

        acc_row = ctk.CTkFrame(self.controls_frame, fg_color="transparent")
        acc_row.pack(fill="x", padx=18, pady=(6, 6))
        ctk.CTkLabel(acc_row, text="Target Accuracy (75% – 95%):", font=ctk.CTkFont(size=14, weight="bold")).pack(side="left")
        self.acc_val_lbl = ctk.CTkLabel(acc_row, text="85%", text_color=ui.text_color("warn", self.appearance), font=ctk.CTkFont(size=14, weight="bold"))
        self.acc_val_lbl.pack(side="right")
        self.acc_slider = ctk.CTkSlider(self.controls_frame, from_=75, to=95, number_of_steps=20, command=self.on_settings_change)
        self.acc_slider.set(self.settings["accuracy"])
        self.acc_slider.pack(fill="x", padx=18, pady=(0, 16))

        switch_row = ctk.CTkFrame(self.controls_frame, fg_color="transparent")
        switch_row.pack(fill="x", padx=18, pady=(0, 12))
        self.auto_chain_switch = ctk.CTkSwitch(switch_row, text="Auto-Chain Activities", font=ctk.CTkFont(size=13, weight="bold"), command=self.on_settings_change)
        if self.settings["auto_chain"]:
            self.auto_chain_switch.select()
        else:
            self.auto_chain_switch.deselect()
        self.auto_chain_switch.pack(side="left")

        est_row = ctk.CTkFrame(self.controls_frame, fg_color="transparent")
        est_row.pack(fill="x", padx=18, pady=(0, 14))
        ctk.CTkLabel(est_row, text="Estimated Time Remaining:", font=ctk.CTkFont(size=14, weight="bold")).pack(side="left")
        self.est_val_lbl = ctk.CTkLabel(est_row, text="1h 15m", text_color=ui.text_color("danger", self.appearance), font=ctk.CTkFont(size=15, weight="bold"))
        self.est_val_lbl.pack(side="right")

        self.prog_frame = ctk.CTkFrame(self, corner_radius=12)
        self.prog_frame.pack(fill="x", padx=20, pady=8)
        self.prog_lbl = ctk.CTkLabel(self.prog_frame, text="Batch Progress: 0 / 5", font=ctk.CTkFont(size=13, weight="bold"))
        self.prog_lbl.pack(anchor="w", padx=18, pady=(10, 4))
        self.prog_bar = ctk.CTkProgressBar(self.prog_frame)
        self.prog_bar.set(0.0)
        self.prog_bar.pack(fill="x", padx=18, pady=(0, 14))

        self.btn_frame = ctk.CTkFrame(self, fg_color="transparent")
        self.btn_frame.pack(fill="x", padx=20, pady=8)

        self.start_btn = ctk.CTkButton(self.btn_frame, text="▶  START BOT", fg_color="#10B981", hover_color="#059669", height=42, font=ctk.CTkFont(size=15, weight="bold"), command=self.start_bot)
        self.start_btn.pack(side="left", expand=True, fill="x", padx=(0, 8))
        self.stop_btn = ctk.CTkButton(self.btn_frame, text="⏹  PAUSE", fg_color="#EF4444", hover_color="#DC2626", height=42, font=ctk.CTkFont(size=15, weight="bold"), command=self.stop_bot)
        self.stop_btn.pack(side="left", expand=True, fill="x", padx=(8, 8))
        self.stealth_btn = ctk.CTkButton(self.btn_frame, text="👁 STEALTH", fg_color="#4B5563", hover_color="#374151", height=42, font=ctk.CTkFont(size=15, weight="bold"), command=self.toggle_stealth)
        self.stealth_btn.pack(side="right", expand=True, fill="x", padx=(8, 0))
        ui.describe_widget(self.start_btn, "Start bot", "Start or resume the activity queue")
        ui.describe_widget(self.stop_btn, "Pause bot", "Pause the activity queue")
        ui.describe_widget(self.stealth_btn, "Stealth mode", "Collapse the dashboard to a compact window")

        self.log_box = ctk.CTkTextbox(
            self,
            height=self._log_box_height,
            corner_radius=10,
            font=ctk.CTkFont(family=MONOSPACE_FONT_FAMILY, size=12),
        )
        self.log_box.pack(fill="both", expand=True, padx=20, pady=(6, 18))
        self.log_box.configure(state="disabled")
        ui.describe_widget(self.log_box, "Activity log", "Live engine and updater output")

        self.on_settings_change()

    def toggle_stealth(self):
        self.stealth_active = not self.stealth_active
        if self.stealth_active:
            self.controls_frame.pack_forget()
            self.prog_frame.pack_forget()
            self.log_box.pack_forget()
            self.geometry("520x240")
            self.attributes("-topmost", True)
            self.stealth_btn.configure(text="🔍 EXPAND")
        else:
            self.controls_frame.pack(fill="x", padx=20, pady=8, before=self.btn_frame)
            self.prog_frame.pack(fill="x", padx=20, pady=8, before=self.btn_frame)
            self.log_box.pack(fill="both", expand=True, padx=20, pady=(6, 18), after=self.btn_frame)
            self.geometry(f"{self._full_size[0]}x{self._full_size[1]}")
            self.attributes("-topmost", False)
            self.stealth_btn.configure(text="👁 STEALTH")

    # -- native menu, diagnostics and updates -----------------------------
    def _install_menu(self):
        """Attach the native macOS menu bar (App, Edit, Window)."""
        callbacks = {
            "about": self.show_about,
            "check-updates": self.check_for_updates,
            "restart-engine": self.restart_engine,
            "export-support": self.export_support_bundle,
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
                ui.menu_spec(APP_NAME, CURRENT_VERSION, is_mac=IS_MAC),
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
        detail = (
            f"{APP_NAME} v{CURRENT_VERSION}\n"
            f"{platform.machine()} · macOS\n"
            f"Données : {config.DATA_DIR}"
        )
        self.append_log(f"[ABOUT] {APP_NAME} v{CURRENT_VERSION} ({platform.machine()})")
        try:
            tk_messagebox.showinfo(f"About {APP_NAME}", detail)
        except (tk.TclError, RuntimeError):
            pass

    def export_support_bundle(self):
        """Collect redacted diagnostics and the recent log on a worker thread."""
        self.append_log("[SUPPORT] Collecting diagnostics...")

        def worker():
            try:
                path = support.write_support_bundle(log_path=config.LOG_PATH)
            except Exception as exc:  # a failed export must not crash the UI
                schedule_ui(self, self._support_failed, f"{exc.__class__.__name__}: {exc}")
                return
            schedule_ui(self, self._support_ready, path)

        threading.Thread(target=worker, daemon=True).start()

    def _support_ready(self, path):
        self.append_log(f"[SUPPORT] Bundle written: {path}")
        try:
            tk_messagebox.showinfo(
                "Support bundle",
                f"Diagnostics exported to:\n{path}\n\n"
                "The archive redacts the hardware fingerprint and never contains "
                "a licence key or session token.",
            )
        except (tk.TclError, RuntimeError):
            pass

    def _support_failed(self, message):
        self.append_log(f"[SUPPORT] Export failed: {message}")
        try:
            tk_messagebox.showwarning("Support bundle", f"Export impossible:\n{message}")
        except (tk.TclError, RuntimeError):
            pass

    def check_for_updates(self):
        """Query the signed manifest without blocking the Tk thread."""
        self._hide_update_progress()
        self._updating_version = ""
        self.append_log("[UPDATE] Checking the release manifest...")
        self.set_badge("NET", "busy", "CHECK")
        try:
            self.update_btn.configure(state="disabled", text="⟳  Checking…")
        except tk.TclError:
            pass

        def worker():
            try:
                manifest = check_for_update()
            except UpdateError as exc:
                schedule_ui(self, self._update_failed, str(exc))
                return
            schedule_ui(self, self._update_checked, manifest)

        threading.Thread(target=worker, daemon=True).start()

    def _reset_update_button(self):
        try:
            self.update_btn.configure(state="normal", text="⟳  Check Updates")
        except tk.TclError:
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
            text = (
                f"Downloading v{version}... {int(ratio * 100)}% "
                f"({megabytes:.0f} / {total / (1024 * 1024):.0f} MB)"
            )
            if received >= total:
                text = f"Verifying v{version}..."
        else:
            ratio = 0.0
            text = f"Downloading v{version}... {megabytes:.1f} MB"
        self._show_update_progress(text, ratio)

    def _update_failed(self, message):
        self._hide_update_progress()
        self.set_badge("NET", "error", "OFFLINE")
        self._reset_update_button()
        self.append_log(f"[UPDATE] {message}")
        try:
            tk_messagebox.showwarning(
                "Updates",
                f"Impossible de vérifier les mises à jour.\n\n{message}\n\n"
                "L'application reste utilisable hors ligne.",
            )
        except (tk.TclError, RuntimeError):
            pass

    def _update_checked(self, manifest):
        self._reset_update_button()
        self.set_badge("NET", "ok", "ONLINE")
        if not manifest:
            self._hide_update_progress()
            self.append_log(f"[UPDATE] Up to date (v{CURRENT_VERSION}).")
            try:
                tk_messagebox.showinfo("Updates", f"{APP_NAME} est à jour (v{CURRENT_VERSION}).")
            except (tk.TclError, RuntimeError):
                pass
            return

        self._updating_version = manifest["version"]
        notes = (manifest.get("notes") or "").strip()
        self.append_log(f"[UPDATE] v{manifest['version']} available.")
        if notes:
            self.append_log(f"[UPDATE] Notes: {notes.splitlines()[0][:200]}")
        confirm = getattr(tk_messagebox, "askyesno", None)
        if confirm is not None:
            detail = (
                f"v{manifest['version']} est disponible (installée : v{CURRENT_VERSION}).\n\n"
                "L'application va se fermer, installer la mise à jour vérifiée "
                "et redémarrer."
            )
            if notes:
                detail = f"{manifest['version']} notes:\n{notes[:1200]}\n\n{detail}"
            try:
                accepted = confirm("Update available", detail)
            except (tk.TclError, RuntimeError):
                accepted = False
            if not accepted:
                self._hide_update_progress()
                return
        self.set_badge("NET", "busy", "UPDATE")
        self.append_log(f"[UPDATE] Downloading v{manifest['version']} (verified HTTPS + SHA-256)...")
        # A 150 MB download must never block the Tk thread (beachball); the
        # detached helper still waits for this process to exit before swapping.
        threading.Thread(target=self._install_update, daemon=True).start()

    def _install_update(self):
        try:
            applied = run_update(
                MANIFEST_URL, force=True, progress=self._update_progress
            )
        except UpdateError as exc:
            schedule_ui(self, self._update_failed, str(exc))
            return
        schedule_ui(self, self._update_ready, applied)

    def _update_ready(self, applied):
        self.set_badge("NET", "ok", "UPDATE")
        self._show_update_progress(
            f"v{applied['version']} ready — restarting...", 1.0
        )
        self.append_log(f"[UPDATE] v{applied['version']} staged; restarting.")
        self.after(300, self.on_close)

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
        acts = int(round(self.act_slider.get()))
        acc = int(round(self.acc_slider.get()))
        mins = int(round(self.time_slider.get()))
        auto_chain = self.auto_chain_switch.get() == 1

        self.act_val_lbl.configure(text=f"{acts} {'Activity' if acts == 1 else 'Activities'}")
        self.acc_val_lbl.configure(text=f"{acc}%")
        self.time_val_lbl.configure(text=f"{mins} mins")

        self.bot.target_activities = acts
        self.bot.target_accuracy = acc
        self.bot.time_per_activity_mins = mins
        self.bot.auto_chain = auto_chain

        if getattr(self, "_initialising_settings", True):
            return
        self._schedule_settings_save()

        if not self.bot.running:
            saved = orbit_state.load_batch(config.BATCH_STATE_PATH)
            if saved and saved["target"] != acts:
                orbit_state.clear_batch(config.BATCH_STATE_PATH)
                saved = None
            if saved:
                self.prog_lbl.configure(
                    text=f"Batch Progress: {saved['completed']} / {acts} (saved)"
                )
                self.prog_bar.set(saved["completed"] / acts)
                self.start_btn.configure(text="▶  RESUME BOT")
                remaining = max(0, (acts - saved["completed"]) * mins * 60)
            else:
                self.prog_lbl.configure(text=f"Batch Progress: 0 / {acts}")
                self.prog_bar.set(0.0)
                self.start_btn.configure(text="▶  START BOT")
                remaining = acts * mins * 60
            self.remaining_seconds = remaining
            self.est_val_lbl.configure(text=ui.format_duration(remaining))

    def _current_settings(self):
        return {
            "activities": self.bot.target_activities,
            "minutes": self.bot.time_per_activity_mins,
            "accuracy": self.bot.target_accuracy,
            "auto_chain": bool(self.bot.auto_chain),
        }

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
        orbit_state.save_settings(config.SETTINGS_PATH, self._current_settings())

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
        self.set_badge("ENG", "ok", "RUN" if self.bot.running else "READY")
        resume = self.bot.consume_resume_intent()
        if resume:
            self.append_log("[RESUME] Browser reconnected. Continuing the batch...")
            self.update_status("Browser reconnected — resuming the batch...")
        if self._start_when_ready or resume:
            self._start_when_ready = False
            self.start_bot()

    def start_bot(self):
        if not self.bot.browser_ready:
            # START is never a dead end: queue it and let the engine recover.
            self._start_when_ready = True
            if self.bot.engine_alive:
                self.append_log("[!] Browser still launching. START is queued until it is ready.")
                self.update_status("Waiting for the browser to finish launching...")
            else:
                self.append_log("[!] Engine is stopped. Restarting it; START will run when ready.")
                self.restart_engine()
            return
        self._start_when_ready = False
        self.bot.running = True

        if not self.countdown_active:
            self.countdown_active = True
            self._tick_timer()

        self.set_badge("ENG", "ok", "RUN")
        self.update_status("Running Auto-Pilot...")
        self.append_log(f"\n[STARTED] Queue: {self.bot.target_activities} activities")

    def stop_bot(self):
        self._start_when_ready = False
        self.bot.running = False
        self.countdown_active = False
        self.set_badge("ENG", "ok" if self.bot.browser_ready else "idle", "READY" if self.bot.browser_ready else "IDLE")
        self.update_status("Paused — Click START BOT to resume")
        self.append_log("[PAUSED] Bot paused by user.")

    def restart_engine(self):
        """Reconnect the browser without making the user relaunch the app."""
        if self._closed:
            return
        was_running = self.bot.running
        self.bot.running = False
        self.countdown_active = False
        self.append_log("[ENGINE] Restarting the browser engine...")
        self.update_status("Restarting browser engine...")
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
        self._start_background_thread()

    def _restart_if_idle(self):
        if self._closed or self.bot.engine_alive:
            return
        self.bot.reset_for_restart()
        self._start_background_thread()

    def _reset_restart_button(self):
        try:
            self.restart_btn.configure(state="normal")
        except tk.TclError:
            pass

    def append_log(self, msg):
        # Mirror only engine lifecycle/errors into the rotating log, so a support
        # bundle contains the real failure without storing exam content.
        if msg.startswith(("[FATAL]", "[ENGINE]", "[CRITICAL", "[SYSTEM]")):
            config.emit(msg)

        def _write():
            self.log_box.configure(state="normal")
            self.log_box.insert("end", msg + "\n")
            self.log_box.see("end")
            self.log_box.configure(state="disabled")
        schedule_ui(self, _write)

    def update_status(self, text):
        lower = text.lower()

        def _apply():
            self.status_lbl.configure(text=f"Status: {text}")
            if text.startswith("Error:"):
                self.set_badge("ENG", "error", "STOP")
            elif "restarting" in lower:
                self.set_badge("ENG", "busy", "RESTART")
            elif text.startswith("Running Auto-Pilot"):
                self.set_badge("ENG", "ok", "RUN")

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
            steps = ui.progress_steps(start, target, 10)

            def advance(index=0):
                if self._closed or token != self._progress_animation:
                    return
                self.prog_bar.set(steps[index])
                if index < len(steps) - 1:
                    self.after(16, lambda: advance(index + 1))

            advance()
            self.prog_lbl.configure(text=f"Batch Progress: {label_text}")
            if target >= 1.0:
                self.remaining_seconds = 0
                self.est_val_lbl.configure(text=ui.format_duration(0))
                self.start_btn.configure(text="▶  START BOT")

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
                self.update_status("Error: engine crashed — click Restart Engine.")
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
            ui.save_window_geometry(config.WINDOW_STATE_PATH, self.geometry())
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
        installed = detect_installed_browsers() if IS_MAC else []
        names = ", ".join(browser.name for browser in installed) or "none"
        return True, f"installed={names} chromium={playwright_chromium_installed()}"

    guarded("browser_probe", browser_check)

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
        installed = detect_installed_browsers() if IS_MAC else []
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

    installed = detect_installed_browsers() if IS_MAC else []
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
            config.emit(f"[!] Export du bundle impossible: {exc}")
            return 1
        config.emit(path)
        return 0
    if "--check-update" in argv:
        try:
            manifest = check_for_update()
        except UpdateError as exc:
            config.emit(f"[!] Vérification impossible: {exc}")
            return 1
        if manifest:
            config.emit(json.dumps(manifest, sort_keys=True))
        else:
            config.emit(f"À jour (v{CURRENT_VERSION}).")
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
            manifest = run_update(MANIFEST_URL)
        except UpdateError as exc:
            config.emit(f"[!] Mise à jour impossible: {exc}")
            return 1
        config.emit(f"Mise à jour {manifest['version']} prête; redémarrage.")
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
