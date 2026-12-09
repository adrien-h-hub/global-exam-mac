"""Native macOS polish helpers: keyboard shortcuts and Retina sizing.

Pure functions only, so the behaviour is testable without a display.
"""

import platform

QUIT_SEQUENCE_MAC = "<Command-q>"
CLOSE_SEQUENCE_MAC = "<Command-w>"
MINIMIZE_SEQUENCE_MAC = "<Command-m>"

# Sentinel actions returned by shortcut_bindings(): they are not Tk virtual
# events, so bind_shortcuts() routes them to window callbacks instead of
# event_generate().
CLOSE_WINDOW = "__close_window__"
MINIMIZE_WINDOW = "__minimize_window__"
START_WINDOW = "__start_bot__"
PAUSE_WINDOW = "__pause_bot__"

# Virtual events are what Tk's Text/Entry classes already understand, so routing
# Command-key bindings to them keeps native copy/paste semantics.
MAC_SHORTCUTS = {
    "<Command-c>": "<<Copy>>",
    "<Command-v>": "<<Paste>>",
    "<Command-x>": "<<Cut>>",
    "<Command-a>": "<<SelectAll>>",
    CLOSE_SEQUENCE_MAC: CLOSE_WINDOW,
    MINIMIZE_SEQUENCE_MAC: MINIMIZE_WINDOW,
    "<Command-r>": "__start_bot__",
    "<Command-Shift-p>": "__pause_bot__",
}

OTHER_SHORTCUTS = {
    "<Control-c>": "<<Copy>>",
    "<Control-v>": "<<Paste>>",
    "<Control-x>": "<<Cut>>",
    "<Control-a>": "<<SelectAll>>",
    "<Control-r>": "__start_bot__",
    "<Control-Shift-p>": "__pause_bot__",
    "<Control-q>": None,
}


def shortcut_bindings(is_mac=None):
    """Map binding sequence -> virtual event; ``None`` marks the quit binding."""
    if is_mac is None:
        is_mac = platform.system() == "Darwin"
    if is_mac:
        bindings = dict(MAC_SHORTCUTS)
        bindings[QUIT_SEQUENCE_MAC] = None
        return bindings
    return dict(OTHER_SHORTCUTS)


def desired_tk_scaling(pixels_per_inch, is_mac=None):
    """Tk scaling points per pixel: 2.0 on a Retina panel, 1.0 elsewhere.

    Tk reports ~72 dpi on a non-Retina Mac and ~144 on a Retina one; CustomTkinter
    derives widget scaling from this value, so reporting the true factor keeps
    fonts crisp instead of upscaling a 1x canvas.
    """
    if is_mac is None:
        is_mac = platform.system() == "Darwin"
    if not is_mac:
        return 1.0
    try:
        dpi = float(pixels_per_inch)
    except (TypeError, ValueError):
        return 1.0
    if dpi >= 144:
        return 2.0
    return 1.0


def fit_window_size(width, height, screen_width, screen_height, top_margin=28, bottom_margin=90):
    """Keep the window inside the usable screen area (1280x800 MacBook displays)."""
    max_width = max(320, int(screen_width) - 40)
    max_height = max(420, int(screen_height) - top_margin - bottom_margin)
    return min(int(width), max_width), min(int(height), max_height)


def dpi_changed(previous, current, threshold=24.0):
    """Whether moving to another display changed the DPI enough to rescale."""
    try:
        if previous is None:
            return True
        return abs(float(current) - float(previous)) >= float(threshold)
    except (TypeError, ValueError):
        return False


def refresh_scaling(tk_module, root, previous_dpi=None, is_mac=None, threshold=24.0):
    """Re-apply Tk scaling when the window lands on a display with another DPI.

    macOS keeps one Tk scaling setting per application, so a window dragged from
    a Retina laptop panel to a 1x external monitor needs the value pinned again.
    Returns the current pixels-per-inch so the caller can poll cheaply.
    """
    is_mac = platform.system() == "Darwin" if is_mac is None else is_mac
    if not is_mac:
        return previous_dpi
    try:
        current = float(root.winfo_fpixels("1i"))
    except (AttributeError, tk_module.TclError, TypeError, ValueError):
        return previous_dpi
    if not dpi_changed(previous_dpi, current, threshold=threshold):
        return current
    apply_scaling(tk_module, root, is_mac=True)
    return current


def apply_scaling(tk_module, root, is_mac=None):
    """Pin Tk scaling to 2.0 on a Retina panel and leave it untouched elsewhere.

    Tk's own default (~1.33) is what every non-Retina widget already renders with,
    so overriding it there would shrink text; only the Retina case needs pinning
    and the applied factor is returned (1.0 means "left as Tk configured it").
    """
    is_mac = platform.system() == "Darwin" if is_mac is None else is_mac
    if not is_mac:
        return 1.0
    try:
        pixels_per_inch = float(root.winfo_fpixels("1i"))
    except (AttributeError, tk_module.TclError):
        return 1.0
    factor = desired_tk_scaling(pixels_per_inch, is_mac=True)
    if factor <= 1.0:
        return 1.0
    try:
        root.tk.call("tk", "scaling", factor)
    except tk_module.TclError:
        return 1.0
    return factor
