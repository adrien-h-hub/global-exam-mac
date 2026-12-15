"""Start helper processes without a console window on Windows.

Every subprocess started by the app or a launcher goes through
:func:`hidden_kwargs`. On Windows the flags ask for no console window and the
startup info hides any window; on macOS and Linux the helper returns an empty
dict so the normal detached process rules apply.
"""

import subprocess
import sys

CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
CREATE_NEW_PROCESS_GROUP = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
STARTF_USESHOWWINDOW = getattr(subprocess, "STARTF_USESHOWWINDOW", 0x00000001)
SW_HIDE = getattr(subprocess, "SW_HIDE", 0)


class _StartupInfo:
    """Fallback for test hosts where subprocess.STARTUPINFO is not available."""

    dwFlags = 0
    wShowWindow = 0


def hidden_kwargs(is_windows=None, detached=False):
    """Return Popen/run keyword arguments that keep a child window hidden."""
    if is_windows is None:
        is_windows = sys.platform.startswith("win")
    if not is_windows:
        return {}
    try:
        startupinfo = subprocess.STARTUPINFO()
    except AttributeError:
        startupinfo = _StartupInfo()
    startupinfo.dwFlags |= STARTF_USESHOWWINDOW
    startupinfo.wShowWindow = SW_HIDE
    flags = CREATE_NO_WINDOW
    if detached:
        flags |= CREATE_NEW_PROCESS_GROUP
    return {"creationflags": flags, "startupinfo": startupinfo}


def detached_kwargs(is_windows=None):
    """Hidden kwargs for a helper that must survive the parent process."""
    return hidden_kwargs(is_windows=is_windows, detached=True)
