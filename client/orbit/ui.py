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

# Shared surface tokens so every card, toolbar and empty state has the same
# depth and border in both appearances. CustomTkinter still owns the controls;
# these values only describe the containers around them.
CARD_COLORS = {
    "dark": {"surface": "#111827", "border": "#1F2937", "muted": "#1E293B"},
    "light": {"surface": "#FFFFFF", "border": "#E2E8F0", "muted": "#F1F5F9"},
}
BADGE_DOT = "●"

START_SEQUENCE = "<Command-r>"
PAUSE_SEQUENCE = "<Command-Shift-p>"
START_WINDOW = "__start_bot__"
PAUSE_WINDOW = "__pause_bot__"

# Text colours for inline labels (status line, email, ETA). The dark palette is
# tuned for the default CustomTkinter dark chrome; the light palette keeps the
# same semantic roles readable on a light Cocoa window.
TEXT_COLORS = {
    "dark": {
        "success": "#34D399",
        "info": "#60A5FA",
        "warn": "#FBBF24",
        "danger": "#F87171",
        "muted": "#94A3B8",
    },
    "light": {
        "success": "#047857",
        "info": "#1D4ED8",
        "warn": "#B45309",
        "danger": "#B91C1C",
        "muted": "#475569",
    },
}

# Button roles keep the primary action, destructive action and neutral tools
# consistent in both appearances. Text colours are chosen for 4.5:1 contrast.
BUTTON_COLORS = {
    "dark": {
        "primary": {"fg_color": "#2563EB", "hover_color": "#1D4ED8", "text_color": "#FFFFFF"},
        "success": {"fg_color": "#10B981", "hover_color": "#34D399", "text_color": "#052E16"},
        "danger": {"fg_color": "#B91C1C", "hover_color": "#991B1B", "text_color": "#FFFFFF"},
        "neutral": {"fg_color": "#4B5563", "hover_color": "#374151", "text_color": "#F9FAFB"},
        "secondary": {"fg_color": "#334155", "hover_color": "#475569", "text_color": "#F8FAFC"},
        "secondary_danger": {"fg_color": "#7F1D1D", "hover_color": "#991B1B", "text_color": "#FEE2E2"},
        "accent": {"fg_color": "#4C9AFF", "hover_color": "#2F80ED", "text_color": "#08131F"},
        "outline": {
            "fg_color": "transparent",
            "hover_color": "#16212C",
            "text_color": "#CBD5E1",
            "border_color": "#334254",
            "border_width": 1,
        },
        "ghost": {"fg_color": "transparent", "hover_color": "#16212C", "text_color": "#94A3B8"},
    },
    "light": {
        "primary": {"fg_color": "#1D4ED8", "hover_color": "#1E40AF", "text_color": "#FFFFFF"},
        "success": {"fg_color": "#047857", "hover_color": "#065F46", "text_color": "#FFFFFF"},
        "danger": {"fg_color": "#B91C1C", "hover_color": "#991B1B", "text_color": "#FFFFFF"},
        "neutral": {"fg_color": "#E5E7EB", "hover_color": "#D1D5DB", "text_color": "#111827"},
        "secondary": {"fg_color": "#E2E8F0", "hover_color": "#CBD5E1", "text_color": "#0F172A"},
        "secondary_danger": {"fg_color": "#FEE2E2", "hover_color": "#FECACA", "text_color": "#7F1D1D"},
        "accent": {"fg_color": "#1570EF", "hover_color": "#175CD3", "text_color": "#FFFFFF"},
        "outline": {
            "fg_color": "transparent",
            "hover_color": "#F5F7FA",
            "text_color": "#344054",
            "border_color": "#D0D5DD",
            "border_width": 1,
        },
        "ghost": {"fg_color": "transparent", "hover_color": "#F5F7FA", "text_color": "#667085"},
    },
}

# Dashboard surface tokens. The window is one calm surface; cards sit on it with
# a hairline border, one blue accent and semantic green/amber/red for state only.
DASHBOARD_COLORS = {
    "light": {
        "bg": "#FFFFFF",
        "surface": "#FFFFFF",
        "text": "#101828",
        "muted": "#667085",
        "faint": "#98A2B3",
        "line": "#EAECF0",
        "track": "#EEF1F5",
        "accent": "#1570EF",
        "accent_press": "#175CD3",
        "accent_text": "#FFFFFF",
        "ok": "#12B76A",
        "warn": "#F79009",
        "danger": "#B42318",
        "soft": "#F9FAFB",
    },
    "dark": {
        "bg": "#0F1720",
        "surface": "#0F1720",
        "text": "#E7EDF3",
        "muted": "#94A3B8",
        "faint": "#64748B",
        "line": "#1E2A36",
        "track": "#1B2733",
        "accent": "#4C9AFF",
        "accent_press": "#2F80ED",
        "accent_text": "#08131F",
        "ok": "#3DD68C",
        "warn": "#F5B544",
        "danger": "#F97066",
        "soft": "#131D27",
    },
}

# Pill-shaped status badges. Each state carries the dot, text, background and
# border colours so the whole badge can be restyled from one lookup.
BADGE_STATES = {
    "dark": {
        "ok": {"dot": "#34D399", "text": "#6EE7B7", "background": "#064E3B", "border": "#065F46"},
        "warn": {"dot": "#FBBF24", "text": "#FCD34D", "background": "#4A2E05", "border": "#78350F"},
        "error": {"dot": "#F87171", "text": "#FCA5A5", "background": "#4C1D1D", "border": "#7F1D1D"},
        "idle": {"dot": "#94A3B8", "text": "#CBD5E1", "background": "#1E293B", "border": "#334155"},
        "busy": {"dot": "#60A5FA", "text": "#93C5FD", "background": "#172554", "border": "#1E3A8A"},
    },
    "light": {
        "ok": {"dot": "#059669", "text": "#065F46", "background": "#ECFDF5", "border": "#A7F3D0"},
        "warn": {"dot": "#D97706", "text": "#92400E", "background": "#FFFBEB", "border": "#FDE68A"},
        "error": {"dot": "#DC2626", "text": "#991B1B", "background": "#FEF2F2", "border": "#FECACA"},
        "idle": {"dot": "#64748B", "text": "#334155", "background": "#F1F5F9", "border": "#CBD5E1"},
        "busy": {"dot": "#2563EB", "text": "#1E40AF", "background": "#EFF6FF", "border": "#BFDBFE"},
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
