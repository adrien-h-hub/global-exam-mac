"""CustomTkinter UI and application entry point."""

import asyncio
import os
import platform
import sys
import threading
import time
import tkinter as tk
from datetime import datetime, timezone
from tkinter import messagebox as tk_messagebox

import customtkinter as ctk

from .launcher import MANIFEST_URL, UpdateError, run as run_update
from .orbit import config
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

ctk.set_appearance_mode("Dark")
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


def bind_shortcuts(root, on_quit, is_mac=None):
    """Bind Cmd-C/V/X/A/Q on macOS and Ctrl equivalents elsewhere."""
    bindings = shortcut_bindings(is_mac=is_mac)
    for sequence, virtual in bindings.items():
        if virtual is None:
            root.bind_all(sequence, lambda _event: on_quit())
        else:
            root.bind_all(
                sequence,
                lambda _event, name=virtual: dispatch_virtual_event(root, name),
            )
    return bindings


# =====================================================================
# SUPABASE LOGIN GATEWAY
# =====================================================================
class LoginWindow(ctk.CTk):
    def __init__(self, supabase_url, supabase_key, hwids=None, session=None, version=CURRENT_VERSION):
        super().__init__()
        self.title(f"Auto-Pilot Auth (v{version})")
        self.geometry("380x440")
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
        bind_shortcuts(self, self.on_close)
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
        if saved_user:
            self.user_entry.insert(0, saved_user)

        pass_row = ctk.CTkFrame(container, fg_color="transparent")
        pass_row.pack(fill="x", padx=30, pady=(0, 12))

        self.pass_entry = ctk.CTkEntry(pass_row, placeholder_text="Password", show="*", height=40)
        self.pass_entry.pack(side="left", fill="x", expand=True, padx=(0, 8))

        self.eye_btn = ctk.CTkButton(pass_row, text="👁", width=40, height=40, command=self.toggle_password_visibility)
        self.eye_btn.pack(side="right")

        self.key_entry = ctk.CTkEntry(container, placeholder_text="License Key", height=40)
        self.key_entry.pack(fill="x", padx=30, pady=(0, 20))
        if saved_key:
            self.key_entry.insert(0, saved_key)

        self.login_btn = ctk.CTkButton(container, text="AUTHENTICATE", height=40, font=ctk.CTkFont(weight="bold"), command=self.verify_license)
        self.login_btn.pack(fill="x", padx=30, pady=(0, 15))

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
        self._closed = True
        self.destroy()

    def on_close(self):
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
        self.resizable(False, False)

        self.stealth_active = False
        self.db_status = db_connected

        self.countdown_active = False
        self.remaining_seconds = 0

        self.bot = BotController(
            log_callback=self.append_log,
            status_callback=self.update_status,
            progress_callback=self.update_progress,
            telemetry_callback=self.update_telemetry
        )
        self.bot.authorized_email = authorized_email

        self._closed = False
        self._full_size = fit_window_size(
            680, 780, self.winfo_screenwidth(), self.winfo_screenheight()
        )
        self.geometry(f"{self._full_size[0]}x{self._full_size[1]}")
        # Keep the log readable without pushing the buttons off a 13" MacBook screen.
        self._log_box_height = min(190, max(90, self._full_size[1] - 580))

        apply_scaling(tk, self)
        self._build_ui()
        bind_shortcuts(self, self.on_close)
        self._start_background_thread()
        self._start_heartbeat()
        self.protocol("WM_DELETE_WINDOW", self.on_close)

    def _build_ui(self):
        self.header_frame = ctk.CTkFrame(self, corner_radius=12)
        self.header_frame.pack(fill="x", padx=20, pady=(18, 10))

        top_bar = ctk.CTkFrame(self.header_frame, fg_color="transparent")
        top_bar.pack(fill="x", padx=18, pady=(12, 0))

        title_lbl = ctk.CTkLabel(top_bar, text="GLOBALEXAM AUTO-PILOT", font=ctk.CTkFont(size=20, weight="bold"))
        title_lbl.pack(side="left")

        self.tel_db = ctk.CTkLabel(top_bar, text="DB: 🟢" if self.db_status else "DB: 🔴", font=ctk.CTkFont(size=12))
        self.tel_db.pack(side="right", padx=5)
        self.tel_lic = ctk.CTkLabel(top_bar, text="LIC: 🟢", font=ctk.CTkFont(size=12))
        self.tel_lic.pack(side="right", padx=5)
        self.tel_eng = ctk.CTkLabel(top_bar, text="ENG: 🔴", font=ctk.CTkFont(size=12))
        self.tel_eng.pack(side="right", padx=5)

        email_lbl = ctk.CTkLabel(self.header_frame, text=f"Licence verrouillée sur : {self.bot.authorized_email}", text_color="#34D399", font=ctk.CTkFont(size=12))
        email_lbl.pack(anchor="w", padx=18, pady=(0, 2))

        # Tell the user straight away which browser will be driven, or that Chromium
        # is about to be bootstrapped, instead of failing with a cryptic engine error.
        initial_status = browser_status_message(
            detect_installed_browsers(), playwright_chromium_installed()
        )
        self.status_lbl = ctk.CTkLabel(self.header_frame, text=f"Status: {initial_status}", text_color="#60A5FA", font=ctk.CTkFont(size=13))
        self.status_lbl.pack(anchor="w", padx=18, pady=(0, 12))

        self.controls_frame = ctk.CTkFrame(self, corner_radius=12)
        self.controls_frame.pack(fill="x", padx=20, pady=8)

        act_row = ctk.CTkFrame(self.controls_frame, fg_color="transparent")
        act_row.pack(fill="x", padx=18, pady=(14, 6))
        ctk.CTkLabel(act_row, text="Activities to Complete:", font=ctk.CTkFont(size=14, weight="bold")).pack(side="left")
        self.act_val_lbl = ctk.CTkLabel(act_row, text="5 Activities", text_color="#34D399", font=ctk.CTkFont(size=14, weight="bold"))
        self.act_val_lbl.pack(side="right")
        self.act_slider = ctk.CTkSlider(self.controls_frame, from_=1, to=25, number_of_steps=24, command=self.on_settings_change)
        self.act_slider.set(5)
        self.act_slider.pack(fill="x", padx=18, pady=(0, 12))

        time_row = ctk.CTkFrame(self.controls_frame, fg_color="transparent")
        time_row.pack(fill="x", padx=18, pady=(6, 6))
        ctk.CTkLabel(time_row, text="Time per Activity (minutes):", font=ctk.CTkFont(size=14, weight="bold")).pack(side="left")
        self.time_val_lbl = ctk.CTkLabel(time_row, text="15 mins", text_color="#60A5FA", font=ctk.CTkFont(size=14, weight="bold"))
        self.time_val_lbl.pack(side="right")
        self.time_slider = ctk.CTkSlider(self.controls_frame, from_=5, to=60, number_of_steps=55, command=self.on_settings_change)
        self.time_slider.set(15)
        self.time_slider.pack(fill="x", padx=18, pady=(0, 12))

        acc_row = ctk.CTkFrame(self.controls_frame, fg_color="transparent")
        acc_row.pack(fill="x", padx=18, pady=(6, 6))
        ctk.CTkLabel(acc_row, text="Target Accuracy (75% – 95%):", font=ctk.CTkFont(size=14, weight="bold")).pack(side="left")
        self.acc_val_lbl = ctk.CTkLabel(acc_row, text="85%", text_color="#FBBF24", font=ctk.CTkFont(size=14, weight="bold"))
        self.acc_val_lbl.pack(side="right")
        self.acc_slider = ctk.CTkSlider(self.controls_frame, from_=75, to=95, number_of_steps=20, command=self.on_settings_change)
        self.acc_slider.set(85)
        self.acc_slider.pack(fill="x", padx=18, pady=(0, 16))

        switch_row = ctk.CTkFrame(self.controls_frame, fg_color="transparent")
        switch_row.pack(fill="x", padx=18, pady=(0, 12))
        self.auto_chain_switch = ctk.CTkSwitch(switch_row, text="Auto-Chain Activities", font=ctk.CTkFont(size=13, weight="bold"), command=self.on_settings_change)
        self.auto_chain_switch.select()
        self.auto_chain_switch.pack(side="left")

        est_row = ctk.CTkFrame(self.controls_frame, fg_color="transparent")
        est_row.pack(fill="x", padx=18, pady=(0, 14))
        ctk.CTkLabel(est_row, text="Estimated Time Remaining:", font=ctk.CTkFont(size=14, weight="bold")).pack(side="left")
        self.est_val_lbl = ctk.CTkLabel(est_row, text="1h 15m", text_color="#F87171", font=ctk.CTkFont(size=15, weight="bold"))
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

        self.log_box = ctk.CTkTextbox(
            self,
            height=self._log_box_height,
            corner_radius=10,
            font=ctk.CTkFont(family=MONOSPACE_FONT_FAMILY, size=12),
        )
        self.log_box.pack(fill="both", expand=True, padx=20, pady=(6, 18))
        self.log_box.configure(state="disabled")

        self.on_settings_change()

    def toggle_stealth(self):
        self.stealth_active = not self.stealth_active
        if self.stealth_active:
            self.controls_frame.pack_forget()
            self.prog_frame.pack_forget()
            self.log_box.pack_forget()
            self.geometry("500x200")
            self.attributes("-topmost", True)
            self.stealth_btn.configure(text="🔍 EXPAND")
        else:
            self.controls_frame.pack(fill="x", padx=20, pady=8, before=self.btn_frame)
            self.prog_frame.pack(fill="x", padx=20, pady=8, before=self.btn_frame)
            self.log_box.pack(fill="both", expand=True, padx=20, pady=(6, 18), after=self.btn_frame)
            self.geometry(f"{self._full_size[0]}x{self._full_size[1]}")
            self.attributes("-topmost", False)
            self.stealth_btn.configure(text="👁 STEALTH")

    def update_telemetry(self, sensor, active):
        if sensor == "ENG":
            schedule_ui(self, lambda: self.tel_eng.configure(text="ENG: 🟢" if active else "ENG: 🔴"))

    def on_settings_change(self, val=None):
        acts = int(round(self.act_slider.get()))
        acc = int(round(self.acc_slider.get()))
        mins = int(round(self.time_slider.get()))

        self.act_val_lbl.configure(text=f"{acts} {'Activity' if acts == 1 else 'Activities'}")
        self.acc_val_lbl.configure(text=f"{acc}%")
        self.time_val_lbl.configure(text=f"{mins} mins")

        if not self.bot.running:
            self.prog_lbl.configure(text=f"Batch Progress: 0 / {acts}")
            total_mins = acts * mins
            self.remaining_seconds = total_mins * 60
            hours = total_mins // 60
            leftover_mins = total_mins % 60
            self.est_val_lbl.configure(text=f"{hours}h {leftover_mins}m 0s" if hours > 0 else f"{leftover_mins}m 0s")

        self.bot.target_activities = acts
        self.bot.target_accuracy = acc
        self.bot.time_per_activity_mins = mins
        self.bot.auto_chain = self.auto_chain_switch.get() == 1

    def _tick_timer(self):
        if self._closed or not self.countdown_active or not self.bot.running:
            return

        if self.remaining_seconds > 0:
            self.remaining_seconds -= 1
            hours = self.remaining_seconds // 3600
            leftover_mins = (self.remaining_seconds % 3600) // 60
            secs = self.remaining_seconds % 60

            if hours > 0:
                time_str = f"{hours}h {leftover_mins}m {secs}s"
            elif leftover_mins > 0:
                time_str = f"{leftover_mins}m {secs}s"
            else:
                time_str = f"{secs}s"

            self.est_val_lbl.configure(text=time_str)
            self.after(1000, self._tick_timer)
        else:
            self.est_val_lbl.configure(text="0m 0s")

    def start_bot(self):
        if not self.bot.browser_ready:
            self.append_log("[!] Wait for the browser to finish launching first.")
            return
        self.bot.running = True

        if not self.countdown_active:
            self.countdown_active = True
            self._tick_timer()

        self.update_status("Running Auto-Pilot...")
        self.append_log(f"\n[STARTED] Queue: {self.bot.target_activities} activities")

    def stop_bot(self):
        self.bot.running = False
        self.countdown_active = False
        self.update_status("Paused — Click START BOT to resume")
        self.append_log("[PAUSED] Bot paused by user.")

    def append_log(self, msg):
        def _write():
            self.log_box.configure(state="normal")
            self.log_box.insert("end", msg + "\n")
            self.log_box.see("end")
            self.log_box.configure(state="disabled")
        schedule_ui(self, _write)

    def update_status(self, text):
        schedule_ui(self, lambda: self.status_lbl.configure(text=f"Status: {text}"))

    def update_progress(self, ratio, label_text):
        def _upd():
            self.prog_bar.set(max(0.0, min(1.0, ratio)))
            self.prog_lbl.configure(text=f"Batch Progress: {label_text}")
            if ratio >= 1.0:
                self.remaining_seconds = 0
                self.est_val_lbl.configure(text="0m 0s")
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
                    except Exception as exc:
                        config.emit(f"[!] Heartbeat failed: {exc}")
                time.sleep(60)

        t = threading.Thread(target=ping, daemon=True)
        t.start()

    def _start_background_thread(self):
        def _runner():
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            self.bot.loop = loop
            try:
                loop.run_until_complete(self.bot.main_loop())
            except Exception as e:
                self.append_log(f"\n[CRITICAL ENGINE ERROR] {e}")
                self.update_status("Engine crashed — Restart App")
        t = threading.Thread(target=_runner, daemon=True)
        t.start()

    def on_close(self):
        self._closed = True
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
