"""Paths, version and shared constants.

Everything the client needs to locate its own resources, its writable data
directory and its version string lives here so that the frozen (PyInstaller)
layout and a source checkout behave identically.
"""

import ntpath
import os
import platform
import sys
import tempfile

APP_NAME = "OrbitAutoPilot"
# Public file names. The owner finds his downloads by the product name, so the
# release assets and the bundle/exe inside them say "Global Exam Bot". The
# internal identity (data folders, logs, keychain, window title) stays APP_NAME.
DISPLAY_NAME = "Global Exam Bot"
APP_BUNDLE_NAME = "Global Exam Bot"
APP_EXE_NAME = "Global Exam Bot.exe"
# Installs made before the rename keep working and keep updating in place.
LEGACY_APP_BUNDLE_NAME = "OrbitAutoPilot"
LEGACY_APP_EXE_NAME = "OrbitAutoPilot.exe"
BUNDLE_IDENTIFIER = "com.orbitautopilot.app"
PLATFORM_SYSTEM = platform.system()
IS_MAC = PLATFORM_SYSTEM == "Darwin"
IS_WINDOWS = PLATFORM_SYSTEM == "Windows"


_log_sink = None


def set_log_sink(sink):
    """Install (or remove with ``None``) a sink that receives every emit line.

    ``logging_setup`` uses this to tee diagnostics into a rotating file while
    keeping ``emit`` usable from a console build and from tests.
    """
    global _log_sink
    _log_sink = sink


def emit(line=""):
    """Write a diagnostic line when a console is attached (a --windowed .app has none)."""
    stream = getattr(sys, "stdout", None)
    if stream is not None:
        try:
            stream.write(line + "\n")
            stream.flush()
        except (OSError, ValueError):
            pass
    sink = _log_sink
    if sink is not None:
        try:
            sink(line)
        except Exception:  # a broken log must never break the UI
            pass


def resolve_app_dir():
    """Directory of the executable when frozen, of the client package when run from source."""
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.realpath(sys.executable))
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


APP_DIR = resolve_app_dir()


def resolve_resource_path(*relatives):
    """Locate a read-only resource bundled with the app.

    PyInstaller 6 splits a macOS .app into Contents/Frameworks (sys._MEIPASS) and
    Contents/Resources (where --add-data files land), so both are checked before
    falling back to the executable/script directory used when running from source.
    """
    search_dirs = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        search_dirs.append(meipass)
        search_dirs.append(os.path.join(os.path.dirname(meipass), "Resources"))
    search_dirs.append(APP_DIR)
    search_dirs.append(os.path.join(os.path.dirname(APP_DIR), "Resources"))

    for relative in relatives:
        for directory in search_dirs:
            candidate = os.path.join(directory, relative)
            if os.path.isfile(candidate):
                return candidate
    return None


def read_version(default="0.0.0"):
    """Read client/VERSION, which the build ships inside the bundle."""
    path = resolve_resource_path(os.path.join("client", "VERSION"), "VERSION")
    if path:
        try:
            with open(path, "r", encoding="utf-8") as handle:
                value = handle.read().strip()
        except OSError:
            value = ""
        if value:
            return value
    return default


CURRENT_VERSION = read_version()


def candidate_data_dirs(environ=None, home=None, is_mac=None, is_windows=None):
    """Writable locations for the session and the browser profile, best first.

    Windows uses the per-user roaming profile so the app never asks for
    administrator rights when it is installed under Program Files.
    """
    environ = os.environ if environ is None else environ
    home = os.path.expanduser("~") if home is None else str(home)
    is_mac = IS_MAC if is_mac is None else bool(is_mac)
    is_windows = IS_WINDOWS if is_windows is None else bool(is_windows)
    if is_windows:
        roaming = environ.get("APPDATA") or ntpath.join(home, "AppData", "Roaming")
        local = environ.get("LOCALAPPDATA") or ntpath.join(home, "AppData", "Local")
        return [
            ntpath.join(roaming, APP_NAME),
            ntpath.join(local, APP_NAME),
            os.path.join(tempfile.gettempdir(), APP_NAME),
        ]
    if is_mac:
        return [
            os.path.join(home, "Library", "Application Support", APP_NAME),
            os.path.join(home, "Library", "Preferences", APP_NAME),
            os.path.join(home, ".orbitautopilot"),
            os.path.join(tempfile.gettempdir(), APP_NAME),
        ]
    xdg = environ.get("XDG_DATA_HOME") or os.path.join(home, ".local", "share")
    return [
        os.path.join(xdg, APP_NAME),
        os.path.join(home, ".orbitautopilot"),
        os.path.join(tempfile.gettempdir(), APP_NAME),
    ]


def pick_writable_dir(candidates):
    """First candidate that can really be created and written to.

    A macOS app can run translocated from a read-only DMG mount, so a path
    existing is not enough: the directory has to accept a write.
    """
    for path in candidates:
        if not path:
            continue
        try:
            os.makedirs(path, mode=0o700, exist_ok=True)
            handle = tempfile.NamedTemporaryFile(
                "w", encoding="utf-8", dir=path, prefix=".orbit-write-", delete=False
            )
            try:
                with handle:
                    handle.write("ok")
            finally:
                try:
                    os.remove(handle.name)
                except OSError:
                    pass
        except OSError:
            continue
        return path
    return None


def restrict_permissions(path, mode):
    """Best-effort owner-only hardening for paths holding credentials or cookies."""
    if os.name != "posix" or not path:
        return
    try:
        os.chmod(path, mode)
    except OSError:
        pass


def initialise_data_dir():
    chosen = pick_writable_dir(candidate_data_dirs())
    if chosen is None:
        chosen = tempfile.mkdtemp(prefix=f"{APP_NAME}-")
    restrict_permissions(chosen, 0o700)
    return chosen


DATA_DIR = initialise_data_dir()
SESSION_PATH = os.path.join(DATA_DIR, "session.bin")
GLOBALEXAM_SESSION_PATH = os.path.join(DATA_DIR, "globalexam.bin")
PROFILE_DIR = os.path.join(DATA_DIR, "bot_browser_profile")
WINDOW_STATE_PATH = os.path.join(DATA_DIR, "window.json")
SETTINGS_PATH = os.path.join(DATA_DIR, "settings.json")
BATCH_STATE_PATH = os.path.join(DATA_DIR, "batch.json")
PLANNER_STATE_PATH = os.path.join(DATA_DIR, "planner.json")
HISTORY_PATH = os.path.join(DATA_DIR, "history.jsonl")
# Last saved-account GlobalExam check result shown in the Cadran Settings tab.
LIVE_CHECK_RESULT_PATH = os.path.join(DATA_DIR, "live_check.json")
LEGACY_HISTORY_PATH = os.path.join(DATA_DIR, "history.json")
# Written when the engine stops on an unexpected error, so a later support
# bundle still contains the failure after the window or the app is restarted.
ENGINE_ERROR_PATH = os.path.join(DATA_DIR, "engine_error.json")
# Last good licence check, used only for the 12-hour offline grace.
LICENCE_CACHE_PATH = os.path.join(DATA_DIR, "licence_cache.json")
# Pending/result marker written around a self-update and read after restart.
UPDATE_RESULT_PATH = os.path.join(DATA_DIR, "update_result.json")
# Held while one OrbitAutoPilot copy (or its 24-7 supervisor) runs.
INSTANCE_LOCK_PATH = os.path.join(DATA_DIR, "instance.lock")
# Written by a notification click so the running app opens the guard card.
GUARD_FOCUS_PATH = os.path.join(DATA_DIR, "guard_focus.request")


def log_directory():
    """Where the rotating log lives: the data dir, or /tmp for a source run."""
    if getattr(sys, "frozen", False):
        return DATA_DIR
    return os.path.join(tempfile.gettempdir(), APP_NAME)


LOG_PATH = os.path.join(log_directory(), "orbitautopilot.log")
