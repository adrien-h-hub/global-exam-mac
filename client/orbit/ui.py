"""Tk-free UI helpers for the native macOS dashboard.

Everything in this module is pure or dependency-injected so badge colours, the
native menu layout, progress easing, DPI rescaling and remembered window
geometry can be tested without a display. ``client.app`` performs the actual
widget construction with these values.
"""

import json
import os
import re
import subprocess

APPEARANCES = ("dark", "light")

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


def badge_palette(state, appearance="dark"):
    """Colour set for a status pill; unknown states degrade to ``idle``."""
    palette = BADGE_STATES[normalise_appearance(appearance)]
    return dict(palette[normalise_state(state)])


def detect_appearance(runner=subprocess.run, is_mac=None, environ=None):
    """Follow the system appearance, with ``ORBIT_APPEARANCE`` as an override.

    macOS stores the choice in the global domain: ``AppleInterfaceStyle`` exists
    (and reads ``Dark``) only in dark mode. A missing key is light mode, not an
    error. Non-macOS keeps the app's dark theme.
    """
    environ = os.environ if environ is None else environ
    override = str(environ.get("ORBIT_APPEARANCE") or "").strip().lower()
    if override in APPEARANCES:
        return override
    if is_mac is None:
        is_mac = os.uname().sysname == "Darwin" if hasattr(os, "uname") else False
    if not is_mac:
        return "dark"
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
    """Persist a window geometry; returns ``True`` when it was written."""
    if not path or not parse_geometry(geometry):
        return False
    try:
        directory = os.path.dirname(path)
        if directory:
            os.makedirs(directory, exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            json.dump({"geometry": geometry}, handle)
    except OSError:
        return False
    return True


def preferred_font_family(families, is_mac=True):
    """First macOS system UI font available to Tk, else ``None``.

    Tk does not expose San Francisco under a stable family on every release, so
    the caller falls back to Tk's own default when nothing matches.
    """
    if not is_mac:
        return None
    available = {str(name).strip().lower(): str(name) for name in families or ()}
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


def menu_spec(app_name, version="", is_mac=True):
    """Native menu bar definition for macOS.

    Kept as data so the layout (and the keyboard accelerators) can be asserted
    without constructing Tk menus. Command identifiers map to callbacks in
    ``client.app``.
    """
    if not is_mac:
        return [
            {
                "title": "File",
                "items": [
                    {"label": "Export Support Bundle…", "command": "export-support"},
                    {"separator": True},
                    {"label": "Quit", "command": "quit", "accelerator": "Ctrl+Q"},
                ],
            }
        ]
    title = f"About {app_name} {version}".strip()
    return [
        {
            "title": app_name,
            "items": [
                {"label": title, "command": "about"},
                {"separator": True},
                {"label": "Check for Updates…", "command": "check-updates", "accelerator": "⌘U"},
                {"label": "Restart Browser Engine", "command": "restart-engine"},
                {
                    "label": "Export Support Bundle…",
                    "command": "export-support",
                    "accelerator": "⇧⌘D",
                },
                {"separator": True},
                {"label": f"Hide {app_name}", "command": "hide", "accelerator": "⌘H"},
                {"label": f"Quit {app_name}", "command": "quit", "accelerator": "⌘Q"},
            ],
        },
        {
            "title": "Edit",
            "items": [
                {"label": "Undo", "command": "undo", "accelerator": "⌘Z"},
                {"label": "Redo", "command": "redo", "accelerator": "⇧⌘Z"},
                {"separator": True},
                {"label": "Cut", "command": "cut", "accelerator": "⌘X"},
                {"label": "Copy", "command": "copy", "accelerator": "⌘C"},
                {"label": "Paste", "command": "paste", "accelerator": "⌘V"},
                {"label": "Select All", "command": "select-all", "accelerator": "⌘A"},
            ],
        },
        {
            "title": "Window",
            "items": [
                {"label": "Minimize", "command": "minimize", "accelerator": "⌘M"},
                {"label": "Zoom", "command": "zoom"},
                {"separator": True},
                {"label": "Close Window", "command": "close", "accelerator": "⌘W"},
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
