"""Paths, version and shared constants.

Everything the client needs to locate its own resources, its writable data
directory and its version string lives here so that the frozen (PyInstaller)
layout and a source checkout behave identically.
"""

import os
import platform
import sys
import tempfile

APP_NAME = "OrbitAutoPilot"
BUNDLE_IDENTIFIER = "com.orbitautopilot.app"
IS_MAC = platform.system() == "Darwin"
# "Consolas" only ships with Windows: Tk silently substitutes a proportional font on macOS.
MONOSPACE_FONT_FAMILY = "Menlo" if IS_MAC else "Consolas"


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


def candidate_data_dirs():
    """Writable locations for the session and the browser profile, best first."""
    if not IS_MAC:
        return [APP_DIR]
    home = os.path.expanduser("~")
    return [
        os.path.join(home, "Library", "Application Support", APP_NAME),
        os.path.join(home, "Library", "Preferences", APP_NAME),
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
            probe_path = os.path.join(path, ".write_probe")
            with open(probe_path, "w", encoding="utf-8") as probe:
                probe.write("ok")
            os.remove(probe_path)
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
    if not IS_MAC:
        return APP_DIR
    chosen = pick_writable_dir(candidate_data_dirs())
    if chosen is None:
        chosen = tempfile.mkdtemp(prefix=f"{APP_NAME}-")
    restrict_permissions(chosen, 0o700)
    return chosen


DATA_DIR = initialise_data_dir()
SESSION_PATH = os.path.join(DATA_DIR, "session.bin")
PROFILE_DIR = os.path.join(DATA_DIR, "bot_browser_profile")
WINDOW_STATE_PATH = os.path.join(DATA_DIR, "window.json")
SETTINGS_PATH = os.path.join(DATA_DIR, "settings.json")
BATCH_STATE_PATH = os.path.join(DATA_DIR, "batch.json")


def log_directory():
    """Where the rotating log lives: the data dir, or /tmp for a source run."""
    if getattr(sys, "frozen", False):
        return DATA_DIR
    return os.path.join(tempfile.gettempdir(), APP_NAME)


LOG_PATH = os.path.join(log_directory(), "orbitautopilot.log")
