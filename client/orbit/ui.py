"""Tk-free UI helpers for the native dashboard (macOS and Windows).

Everything in this module is pure or dependency-injected so badge colours, the
native menu layout, progress easing, DPI rescaling and remembered window
geometry can be tested without a display. ``client.app`` performs the actual
widget construction with these values.
"""

import json
import os
import platform
import re
import subprocess
import tempfile

from . import i18n

APPEARANCES = ("dark", "light")

# Night Orbit type stack. The TTFs live in client/assets/fonts and are
# registered process-locally at startup; these are the fallbacks if the host
# refuses the registration.
BUNDLED_FONT_FILES = (
    "BricolageGrotesque-Regular.ttf",
    "BricolageGrotesque-Bold.ttf",
    "AtkinsonHyperlegible-Regular.ttf",
    "AtkinsonHyperlegible-Bold.ttf",
    "JetBrainsMono-Regular.ttf",
    "JetBrainsMono-Bold.ttf",
)
_FONT_CANDIDATES = {
    "display": (
        "Bricolage Grotesque",
        "Helvetica Neue",
        "Segoe UI",
        "Arial",
        "DejaVu Sans",
    ),
    "body": (
        "Atkinson Hyperlegible",
        "SF Pro Text",
        "Segoe UI Variable Text",
        "Segoe UI",
        "Helvetica Neue",
        "Arial",
        "DejaVu Sans",
    ),
    "mono": (
        "JetBrains Mono",
        "Menlo",
        "Consolas",
        "Courier New",
        "DejaVu Sans Mono",
    ),
}
_FONT_FAMILIES = {role: candidates[0] for role, candidates in _FONT_CANDIDATES.items()}

# Night Orbit corner radii. Rounded cards and pill controls are part of the
# identity, so screens share one scale instead of picking values locally.
CARD_RADIUS = 16
DIALOG_RADIUS = 18
BUTTON_RADIUS = 10
INPUT_RADIUS = 10
NAV_RADIUS = 9
LOG_RADIUS = 14

# Shared surface tokens so every card, toolbar and empty state has the same
# depth and border in both appearances. CustomTkinter still owns the controls;
# these values only describe the containers around them.
# Night Orbit palette. Dark is the mission-control console; light keeps the
# same navy/amber/sky hierarchy on a bright daybreak sheet.
CARD_COLORS = {
    "dark": {"surface": "#112130", "border": "#273D4F", "muted": "#0E1C29"},
    "light": {"surface": "#FFFFFF", "border": "#C9DAE6", "muted": "#E2EEF6"},
}
START_SEQUENCE = "<Command-r>"
PAUSE_SEQUENCE = "<Command-Shift-p>"
START_WINDOW = "__start_bot__"
PAUSE_WINDOW = "__pause_bot__"

# Text colours for inline labels (status line, email, ETA). The dark palette is
# tuned for the default CustomTkinter dark chrome; the light palette keeps the
# same semantic roles readable on a light Cocoa window.
TEXT_COLORS = {
    "dark": {
        "success": "#5AD6A1",
        "info": "#66C7EF",
        "warn": "#F7B955",
        "danger": "#FF8A7A",
        "muted": "#9FB3C7",
    },
    "light": {
        "success": "#0F8A62",
        "info": "#0E7FAF",
        "warn": "#A15F00",
        "danger": "#C84535",
        "muted": "#4E6579",
    },
}

# Button roles keep the primary action, destructive action and neutral tools
# consistent in both appearances. Text colours are chosen for 4.5:1 contrast.
BUTTON_COLORS = {
    "dark": {
        "primary": {"fg_color": "#F7B955", "hover_color": "#FFC978", "text_color": "#2A1B02"},
        "success": {"fg_color": "#5AD6A1", "hover_color": "#77E3B3", "text_color": "#062117"},
        "danger": {"fg_color": "#B7463B", "hover_color": "#A63E34", "text_color": "#FFF6F4"},
        "neutral": {"fg_color": "#EFF6FB", "hover_color": "#D6E4F0", "text_color": "#0B1824"},
        "secondary": {"fg_color": "#162B3D", "hover_color": "#1D384E", "text_color": "#EFF6FB"},
        "secondary_danger": {"fg_color": "#321C22", "hover_color": "#43262E", "text_color": "#FFB4AA"},
        "accent": {"fg_color": "#F7B955", "hover_color": "#FFC978", "text_color": "#2A1B02"},
        "outline": {
            "fg_color": "transparent",
            "hover_color": "#15283A",
            "text_color": "#EFF6FB",
            "border_color": "#3B5D75",
            "border_width": 1,
        },
        "ghost": {"fg_color": "transparent", "hover_color": "#15283A", "text_color": "#9FB3C7"},
        "nav": {"fg_color": "transparent", "hover_color": "#15283A", "text_color": "#9FB3C7"},
        "nav_active": {"fg_color": "#2B2A22", "hover_color": "#2B2A22", "text_color": "#EFF6FB"},
        "on_ink": {"fg_color": "#EFF6FB", "hover_color": "#D6E4F0", "text_color": "#0B1824"},
        "on_ink_outline": {
            "fg_color": "transparent",
            "hover_color": "#1D384E",
            "text_color": "#EFF6FB",
            "border_color": "#3B5D75",
            "border_width": 1,
        },
        "on_ink_ghost": {"fg_color": "transparent", "hover_color": "#1D384E", "text_color": "#9FB3C7"},
    },
    "light": {
        "primary": {"fg_color": "#E39A2B", "hover_color": "#F0AC42", "text_color": "#2A1B02"},
        "success": {"fg_color": "#0B7A57", "hover_color": "#096A4B", "text_color": "#FFFFFF"},
        "danger": {"fg_color": "#C84535", "hover_color": "#B33A2B", "text_color": "#FFFFFF"},
        "neutral": {"fg_color": "#0B1B29", "hover_color": "#1D3040", "text_color": "#EFF6FB"},
        "secondary": {"fg_color": "#FFFFFF", "hover_color": "#E2EEF6", "text_color": "#0B1B29"},
        "secondary_danger": {"fg_color": "#FBE4E0", "hover_color": "#F4CCC5", "text_color": "#9B2E22"},
        "accent": {"fg_color": "#E39A2B", "hover_color": "#F0AC42", "text_color": "#2A1B02"},
        "outline": {
            "fg_color": "transparent",
            "hover_color": "#E2EEF6",
            "text_color": "#0B1B29",
            "border_color": "#9BB6CA",
            "border_width": 1,
        },
        "ghost": {"fg_color": "transparent", "hover_color": "#E2EEF6", "text_color": "#4E6579"},
        "nav": {"fg_color": "transparent", "hover_color": "#DCEAF4", "text_color": "#4E6579"},
        "nav_active": {"fg_color": "#F5E7C6", "hover_color": "#F5E7C6", "text_color": "#201500"},
        "on_ink": {"fg_color": "#0B1B29", "hover_color": "#1D3040", "text_color": "#EFF6FB"},
        "on_ink_outline": {
            "fg_color": "transparent",
            "hover_color": "#1D384E",
            "text_color": "#EFF6FB",
            "border_color": "#3B5D75",
            "border_width": 1,
        },
        "on_ink_ghost": {"fg_color": "transparent", "hover_color": "#1D384E", "text_color": "#9FB3C7"},
    },
}

# Dashboard surface tokens. Light is the Flight Deck paper sheet; dark keeps
# the same ink/orange hierarchy with a dark paper base.
DASHBOARD_COLORS = {
    "light": {
        "bg": "#F2F7FB",
        "rail": "#E7F0F7",
        "surface": "#FFFFFF",
        "surface_2": "#E2EEF6",
        "panel": "#FFFFFF",
        "paper": "#F2F7FB",
        "ink": "#0B1824",
        "text": "#0B1B29",
        "muted": "#4E6579",
        "faint": "#5B7287",
        "line": "#C9DAE6",
        "line_soft": "#DFEAF2",
        "border_strong": "#9BB6CA",
        "track": "#D9E5EE",
        "accent": "#E39A2B",
        "accent_press": "#F0AC42",
        "accent_text": "#2A1B02",
        "ok": "#0F8A62",
        "warn": "#A15F00",
        "danger": "#C84535",
        "soft": "#E2EEF6",
        "blue": "#0E7FAF",
        "sky": "#0E7FAF",
        "on_ink": "#EFF6FB",
        "on_ink_muted": "#9FB3C7",
        "panel_danger": "#C84535",
        "panel_accent": "#0E7FAF",
        "log_bg": "#0B1824",
        "log_text": "#C4D4E3",
        "scrollbar": "#31516B",
        "nav_active": "#F5E7C6",
    },
    "dark": {
        "bg": "#08111A",
        "rail": "#0C1823",
        "surface": "#112130",
        "surface_2": "#0E1C29",
        "panel": "#112130",
        "paper": "#08111A",
        "ink": "#08111A",
        "text": "#EFF6FB",
        "muted": "#9FB3C7",
        "faint": "#7E95AC",
        "line": "#273D4F",
        "line_soft": "#1B2F3F",
        "border_strong": "#2E4C63",
        "track": "#152A3B",
        "accent": "#F7B955",
        "accent_press": "#FFC978",
        "accent_text": "#2A1B02",
        "ok": "#5AD6A1",
        "warn": "#F7B955",
        "danger": "#FF8A7A",
        "soft": "#15283A",
        "blue": "#66C7EF",
        "sky": "#66C7EF",
        "on_ink": "#EFF6FB",
        "on_ink_muted": "#9FB3C7",
        "panel_danger": "#FF8A7A",
        "panel_accent": "#66C7EF",
        "log_bg": "#0E1C29",
        "log_text": "#B6C7D8",
        "scrollbar": "#31516B",
        "nav_active": "#2B2A22",
    },
}

# Pill-shaped status badges. Each state carries the dot, text, background and
# border colours so the whole badge can be restyled from one lookup.
BADGE_STATES = {
    "dark": {
        "ok": {"dot": "#5AD6A1", "text": "#B8F2DA", "background": "#102C28", "border": "#1E554A"},
        "warn": {"dot": "#F7B955", "text": "#FFD89A", "background": "#3A2B12", "border": "#6B4D1F"},
        "error": {"dot": "#FF8A7A", "text": "#FFC1B8", "background": "#3C1D22", "border": "#6D343C"},
        "idle": {"dot": "#7E95AC", "text": "#C2D2E0", "background": "#162A3A", "border": "#294357"},
        "busy": {"dot": "#66C7EF", "text": "#BCEBFF", "background": "#102F40", "border": "#20536A"},
    },
    "light": {
        "ok": {"dot": "#0F8A62", "text": "#0B6B4D", "background": "#E1F3EC", "border": "#9CD2BE"},
        "warn": {"dot": "#A15F00", "text": "#7F4A00", "background": "#FBEFD9", "border": "#E4C38A"},
        "error": {"dot": "#C84535", "text": "#9B2E22", "background": "#FBE4E0", "border": "#E1A69C"},
        "idle": {"dot": "#60798E", "text": "#3E5468", "background": "#E8F0F6", "border": "#C1D3E0"},
        "busy": {"dot": "#0E7FAF", "text": "#0A648B", "background": "#E0F1FA", "border": "#9FCBE0"},
    },
}

_STATE_ALIASES = {
    "ok": "ok",
    "healthy": "ok",
    "online": "ok",
    "connected": "ok",
    "ready": "ok",
    "success": "ok",
    "warn": "warn",
    "warning": "warn",
    "degraded": "warn",
    "pending": "warn",
    "busy": "busy",
    "working": "busy",
    "running": "busy",
    "error": "error",
    "failed": "error",
    "offline": "error",
    "disconnected": "error",
    "idle": "idle",
    "unknown": "idle",
}

_GEOMETRY_RE = re.compile(r"^(\d+)x(\d+)([+-]\d+)([+-]\d+)$")

_FONT_CANDIDATES_MAC = ("SF Pro Text", "SF Pro Display", "SF Pro", "Helvetica Neue", "Helvetica")
_FONT_CANDIDATES_WINDOWS = ("Segoe UI Variable Text", "Segoe UI", "Tahoma")


def normalise_state(state):
    """Map a loose status word onto one of the badge states."""
    return _STATE_ALIASES.get(str(state or "").strip().lower(), "idle")


def normalise_appearance(appearance):
    """Only ``dark`` and ``light`` are valid; anything else falls back to dark."""
    value = str(appearance or "").strip().lower()
    return value if value in APPEARANCES else "dark"


def text_color(role, appearance="dark"):
    """Semantic text colour for the current appearance."""
    palette = TEXT_COLORS[normalise_appearance(appearance)]
    return palette.get(role, palette["muted"])


def card_style(appearance="dark"):
    """Container colours for a card in the active appearance."""
    return dict(CARD_COLORS[normalise_appearance(appearance)])


def dashboard_style(appearance="dark"):
    """Surface, text and state colours for the main dashboard window."""
    return dict(DASHBOARD_COLORS[normalise_appearance(appearance)])


def muted_text(appearance="dark"):
    """Low-emphasis label colour for hints and metadata."""
    return text_color("muted", appearance)


def badge_palette(state, appearance="dark"):
    """Colour set for a status pill; unknown states degrade to ``idle``."""
    palette = BADGE_STATES[normalise_appearance(appearance)]
    return dict(palette[normalise_state(state)])


def button_style(role="secondary", appearance="dark"):
    """CustomTkinter colours for a button role; unknown roles use secondary."""
    palette = BUTTON_COLORS[normalise_appearance(appearance)]
    return dict(palette.get(str(role or "").strip().lower(), palette["secondary"]))


def action_states(running, queued=False):
    """Enable exactly one of Start/Pause for the current queue state."""
    busy = bool(running or queued)
    return {"start": "disabled" if busy else "normal", "pause": "normal" if busy else "disabled"}


def resolve_appearance(
    setting="system", runner=subprocess.run, is_mac=None, environ=None, is_windows=None
):
    """User choice wins; ``system`` follows the desktop like before."""
    value = str(setting or "").strip().lower()
    if value in APPEARANCES:
        return value
    return detect_appearance(
        runner=runner, is_mac=is_mac, environ=environ, is_windows=is_windows
    )


def detect_appearance(runner=subprocess.run, is_mac=None, environ=None, is_windows=None):
    """Follow the system appearance, with ``ORBIT_APPEARANCE`` as an override.

    macOS stores the choice in the global domain: ``AppleInterfaceStyle`` exists
    (and reads ``Dark``) only in dark mode. Windows stores ``AppsUseLightTheme``
    under the personalisation key. A missing value keeps the dark theme.
    """
    environ = os.environ if environ is None else environ
    override = str(environ.get("ORBIT_APPEARANCE") or "").strip().lower()
    if override in APPEARANCES:
        return override
    system = platform.system()
    is_mac = system == "Darwin" if is_mac is None else is_mac
    is_windows = system == "Windows" if is_windows is None else is_windows
    if not is_mac and not is_windows:
        return "dark"
    if is_windows:
        try:
            completed = runner(
                [
                    "reg",
                    "query",
                    r"HKCU\Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
                    "/v",
                    "AppsUseLightTheme",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            return "dark"
        output = (getattr(completed, "stdout", "") or "").lower()
        match = re.search(r"reg_dword\s+0x([0-9a-f]+)", output)
        return "light" if match and int(match.group(1), 16) else "dark"
    try:
        completed = runner(
            ["defaults", "read", "-g", "AppleInterfaceStyle"],
            capture_output=True,
            text=True,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return "dark"
    output = (getattr(completed, "stdout", "") or "").strip().lower()
    return "dark" if output == "dark" else "light"


def enable_windows_dpi_awareness():
    """Ask Windows for crisp per-monitor text before Tk creates a window.

    CustomTkinter draws at the Tk scale; without this call Windows bitmap-stretches
    the whole window on a 125% or 150% display. It is best-effort and never raises.
    """
    if platform.system() != "Windows":
        return False
    try:
        import ctypes

        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except (AttributeError, OSError):
            ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        return False
    return True


def ease_out_cubic(value):
    """0..1 easing curve used by the progress animation."""
    try:
        t = float(value)
    except (TypeError, ValueError):
        return 0.0
    t = max(0.0, min(1.0, t))
    return 1.0 - (1.0 - t) ** 3


def progress_steps(start, target, steps=12):
    """Eased intermediate values from ``start`` to ``target`` (inclusive)."""
    try:
        begin = float(start)
        end = float(target)
    except (TypeError, ValueError):
        return [0.0]
    try:
        count = int(steps)
    except (TypeError, ValueError):
        count = 0
    if count <= 0 or begin == end:
        return [end]
    return [begin + (end - begin) * ease_out_cubic(index / count) for index in range(count + 1)]


def format_duration(seconds):
    """Compact human duration: ``1h 15m 0s``, ``15m 0s`` or ``9s``."""
    try:
        total = max(0, int(seconds))
    except (TypeError, ValueError):
        total = 0
    hours, remainder = divmod(total, 3600)
    minutes, secs = divmod(remainder, 60)
    if hours:
        return f"{hours}h {minutes}m {secs}s"
    if minutes:
        return f"{minutes}m {secs}s"
    return f"{secs}s"


def window_minimums(width, height, min_width=640, min_height=600):
    """Minimum track size for a resizable window that still fits its content."""
    return min(int(width), int(min_width)), min(int(height), int(min_height))


def center_geometry(width, height, screen_width, screen_height):
    """Centre a window horizontally and place it in the upper third vertically.

    macOS windows traditionally sit slightly above the vertical centre so the
    title bar clears the menu bar and the dock.
    """
    width, height = max(1, int(width)), max(1, int(height))
    x = max(0, (int(screen_width) - width) // 2)
    y = max(28, (int(screen_height) - height) // 3)
    return f"{width}x{height}+{x}+{y}"


def dpi_changed(previous, current, threshold=24.0):
    """Whether a display change is large enough to re-apply Tk scaling.

    Tk reports about 72 dpi on a 1x external display and 144 on a Retina panel;
    tiny fluctuations while a window is dragged must not rescale the UI.
    """
    try:
        if previous is None:
            return True
        return abs(float(current) - float(previous)) >= float(threshold)
    except (TypeError, ValueError):
        return False


def parse_geometry(geometry):
    """Parse ``WxH+X+Y`` into a dict, or ``None`` when malformed."""
    match = _GEOMETRY_RE.match(str(geometry or "").strip())
    if not match:
        return None
    width, height, x, y = (int(part) for part in match.groups())
    return {"width": width, "height": height, "x": x, "y": y}


def clamp_geometry(geometry, screen_width, screen_height, min_width=640, min_height=600):
    """Keep a remembered size on-screen after a monitor or resolution change."""
    parsed = parse_geometry(geometry)
    if parsed is None:
        return None
    width = max(int(min_width), min(parsed["width"], max(int(screen_width) - 40, int(min_width))))
    height = max(
        int(min_height), min(parsed["height"], max(int(screen_height) - 118, int(min_height)))
    )
    x = min(max(0, parsed["x"]), max(0, int(screen_width) - width))
    y = min(max(28, parsed["y"]), max(28, int(screen_height) - height - 90))
    return f"{width}x{height}+{x}+{y}"


def load_window_geometry(path):
    """Remembered geometry from a small JSON sidecar, or ``None``."""
    if not path:
        return None
    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return None
    geometry = data.get("geometry") if isinstance(data, dict) else None
    return geometry if parse_geometry(geometry) else None


def save_window_geometry(path, geometry):
    """Persist a window geometry atomically with owner-only permissions."""
    if not path or not parse_geometry(geometry):
        return False
    directory = os.path.dirname(os.path.abspath(path)) or "."
    temporary = None
    try:
        os.makedirs(directory, mode=0o700, exist_ok=True)
        handle = tempfile.NamedTemporaryFile(
            "w", encoding="utf-8", dir=directory, prefix=".orbit-window-", delete=False
        )
        temporary = handle.name
        with handle:
            json.dump({"geometry": geometry}, handle)
            handle.flush()
            os.fsync(handle.fileno())
        try:
            os.chmod(temporary, 0o600)
        except OSError:
            pass
        os.replace(temporary, path)
    except OSError:
        if temporary:
            try:
                os.remove(temporary)
            except OSError:
                pass
        return False
    return True


def bundled_font_paths(resolver=None):
    """Absolute paths of the bundled Flight Deck font files that exist."""
    if resolver is None:
        from . import config

        resolver = config.resolve_resource_path
    paths = []
    for name in BUNDLED_FONT_FILES:
        path = resolver(
            os.path.join("client", "assets", "fonts", name),
            os.path.join("assets", "fonts", name),
        )
        if path:
            paths.append(path)
    return paths


def _register_mac_font(path):
    import ctypes

    cf = ctypes.cdll.LoadLibrary(
        "/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation"
    )
    ct = ctypes.cdll.LoadLibrary(
        "/System/Library/Frameworks/CoreText.framework/CoreText"
    )
    cf.CFURLCreateFromFileSystemRepresentation.argtypes = [
        ctypes.c_void_p,
        ctypes.c_char_p,
        ctypes.c_long,
        ctypes.c_bool,
    ]
    cf.CFURLCreateFromFileSystemRepresentation.restype = ctypes.c_void_p
    cf.CFRelease.argtypes = [ctypes.c_void_p]
    ct.CTFontManagerRegisterFontsForURL.argtypes = [
        ctypes.c_void_p,
        ctypes.c_uint32,
        ctypes.POINTER(ctypes.c_void_p),
    ]
    ct.CTFontManagerRegisterFontsForURL.restype = ctypes.c_bool
    data = os.fsencode(path)
    url = cf.CFURLCreateFromFileSystemRepresentation(None, data, len(data), False)
    if not url:
        return False
    try:
        # Scope 1 is kCTFontManagerScopeProcess: no install, no admin rights.
        return bool(ct.CTFontManagerRegisterFontsForURL(url, 1, None))
    finally:
        cf.CFRelease(url)


def _register_windows_font(path):
    import ctypes

    gdi32 = ctypes.windll.gdi32
    gdi32.AddFontResourceExW.argtypes = [ctypes.c_wchar_p, ctypes.c_uint, ctypes.c_void_p]
    gdi32.AddFontResourceExW.restype = ctypes.c_int
    # FR_PRIVATE makes the face visible to this process only.
    return bool(gdi32.AddFontResourceExW(str(path), 0x10, None))


def register_bundled_fonts(paths=None, is_mac=None, is_windows=None):
    """Register the bundled TTFs for this process; returns the accepted paths."""
    if is_mac is None:
        from . import config

        is_mac = config.IS_MAC
    if is_windows is None:
        from . import config

        is_windows = config.IS_WINDOWS
    if paths is None:
        candidates = bundled_font_paths()
    elif isinstance(paths, (str, bytes, os.PathLike)):
        candidates = [paths]
    else:
        candidates = list(paths)
    accepted = []
    for path in candidates:
        try:
            if is_mac:
                ok = _register_mac_font(os.fspath(path))
            elif is_windows:
                ok = _register_windows_font(os.fspath(path))
            else:
                ok = False
        except Exception:
            ok = False
        if ok:
            accepted.append(os.fspath(path))
    return accepted


def configure_font_families(available=None, is_mac=None, is_windows=None):
    """Pick the first available family in each Flight Deck type role."""
    global _FONT_FAMILIES
    if available is None:
        try:
            import tkinter.font

            available = tkinter.font.families()
        except Exception:
            available = ()
    if is_mac is None:
        from . import config

        is_mac = config.IS_MAC
    if is_windows is None:
        from . import config

        is_windows = config.IS_WINDOWS
    lookup = {str(name).strip().lower(): str(name) for name in available or ()}
    selected = dict(_FONT_FAMILIES)
    for role, candidates in _FONT_CANDIDATES.items():
        found = next(
            (lookup[candidate.lower()] for candidate in candidates if candidate.lower() in lookup),
            None,
        )
        if found:
            selected[role] = found
        elif is_mac:
            selected[role] = "Helvetica Neue" if role != "mono" else "Menlo"
        elif is_windows:
            selected[role] = "Segoe UI" if role != "mono" else "Consolas"
        else:
            selected[role] = candidates[-1]
    _FONT_FAMILIES = selected
    return dict(selected)


def font_family(role="body"):
    """Family for ``display``, ``body`` or ``mono`` in the active stack."""
    return _FONT_FAMILIES.get(str(role), _FONT_FAMILIES["body"])


def preferred_font_family(families, is_mac=True, is_windows=False):
    """First system UI font available to Tk, else ``None``.

    Tk does not expose San Francisco or Segoe UI Variable under a stable family
    on every release, so the caller falls back to Tk's own default.
    """
    available = {str(name).strip().lower(): str(name) for name in families or ()}
    if is_windows:
        for candidate in _FONT_CANDIDATES_WINDOWS:
            if candidate.lower() in available:
                return available[candidate.lower()]
        return None
    if not is_mac:
        return None
    for candidate in _FONT_CANDIDATES_MAC:
        if candidate.lower() in available:
            return available[candidate.lower()]
    return None


def describe_widget(widget, name, description=None):
    """Attach an accessible name/description and make the widget tab-focusable.

    Tk has no ARIA-style API, but VoiceOver reads the widget path and the
    ``takefocus`` bit. Storing the strings also lets tests and diagnostics verify
    every actionable control is labelled.
    """
    try:
        widget.configure(takefocus=True)
    except Exception:
        pass
    try:
        widget._a11y_name = name
        widget._a11y_description = description or name
    except Exception:
        pass
    return widget


def refresh_description(widget, description):
    """Update the accessible description without losing focus support."""
    try:
        widget._a11y_description = str(description or "")
    except Exception:
        pass
    return widget


def menu_spec(app_name, version="", is_mac=True, language="en"):
    """Native menu bar definition, localised and testable as data.

    Command identifiers map to callbacks in ``client.app``. ``language``
    defaults to English so callers that do not care keep the old contract.
    """

    def tr(key, **kwargs):
        return i18n.translate(language, key, **kwargs)

    if not is_mac:
        # Windows shows this menu bar inside the window. Keep the same commands
        # as macOS, with Ctrl accelerators instead of Command glyphs.
        return [
            {
                "title": tr("menu.file"),
                "items": [
                    {"label": tr("menu.setup"), "command": "setup-check"},
                    {"label": tr("menu.history"), "command": "history"},
                    {"label": tr("menu.preferences"), "command": "preferences"},
                    {"separator": True},
                    {"label": tr("menu.support"), "command": "export-support"},
                    {"separator": True},
                    {"label": tr("menu.quit_plain"), "command": "quit", "accelerator": "Ctrl+Q"},
                ],
            },
            {
                "title": tr("menu.automation"),
                "items": [
                    {"label": tr("menu.start"), "command": "start-bot", "accelerator": "Ctrl+R"},
                    {"label": tr("menu.pause"), "command": "pause-bot", "accelerator": "Ctrl+Shift+P"},
                ],
            },
            {
                "title": tr("tools.updates").rstrip("…"),
                "items": [
                    {"label": tr("menu.check_updates"), "command": "check-updates"},
                    {"label": tr("menu.restart"), "command": "restart-engine"},
                    {"label": tr("rollback.menu"), "command": "rollback"},
                    {"separator": True},
                    {"label": tr("menu.about", app=app_name, version=version).strip(), "command": "about"},
                ],
            },
        ]
    return [
        {
            "title": app_name,
            "items": [
                {"label": tr("menu.about", app=app_name, version=version).strip(), "command": "about"},
                {"separator": True},
                {"label": tr("menu.preferences"), "command": "preferences", "accelerator": "⌘,"},
                {"label": tr("menu.check_updates"), "command": "check-updates", "accelerator": "⌘U"},
                {"label": tr("menu.setup"), "command": "setup-check", "accelerator": "⇧⌘K"},
                {"label": tr("menu.history"), "command": "history", "accelerator": "⌘Y"},
                {"label": tr("menu.restart"), "command": "restart-engine"},
                {
                    "label": tr("menu.support"),
                    "command": "export-support",
                    "accelerator": "⇧⌘D",
                },
                {"label": tr("rollback.menu"), "command": "rollback"},
                {"separator": True},
                {"label": tr("menu.hide", app=app_name), "command": "hide", "accelerator": "⌘H"},
                {"label": tr("menu.quit", app=app_name), "command": "quit", "accelerator": "⌘Q"},
            ],
        },
        {
            "title": tr("menu.automation"),
            "items": [
                {"label": tr("menu.start"), "command": "start-bot", "accelerator": "⌘R"},
                {"label": tr("menu.pause"), "command": "pause-bot", "accelerator": "⇧⌘P"},
            ],
        },
        {
            "title": tr("menu.edit"),
            "items": [
                {"label": tr("menu.undo"), "command": "undo", "accelerator": "⌘Z"},
                {"label": tr("menu.redo"), "command": "redo", "accelerator": "⇧⌘Z"},
                {"separator": True},
                {"label": tr("menu.cut"), "command": "cut", "accelerator": "⌘X"},
                {"label": tr("menu.copy"), "command": "copy", "accelerator": "⌘C"},
                {"label": tr("menu.paste"), "command": "paste", "accelerator": "⌘V"},
                {"label": tr("menu.select_all"), "command": "select-all", "accelerator": "⌘A"},
            ],
        },
        {
            "title": tr("menu.window"),
            "items": [
                {"label": tr("menu.minimize"), "command": "minimize", "accelerator": "⌘M"},
                {"label": tr("menu.zoom"), "command": "zoom"},
                {"separator": True},
                {"label": tr("menu.close"), "command": "close", "accelerator": "⌘W"},
            ],
        },
    ]


def build_menu(menu_factory, spec, callbacks, tearoff=False):
    """Instantiate ``menu_factory`` into a menu bar; returns ``(bar, cascades)``.

    ``callbacks`` maps command identifiers from :func:`menu_spec` to callables.
    Missing identifiers become no-ops so a menu never fails to build.
    """
    bar = menu_factory(tearoff=tearoff)
    cascades = []
    for section in spec:
        menu = menu_factory(tearoff=tearoff)
        for item in section.get("items", []):
            if item.get("separator"):
                menu.add_separator()
                continue
            command = callbacks.get(item.get("command")) or (lambda: None)
            menu.add_command(
                label=item.get("label", ""),
                command=command,
                accelerator=item.get("accelerator", ""),
            )
        bar.add_cascade(label=section.get("title", ""), menu=menu)
        cascades.append(menu)
    return bar, cascades
