"""Small desktop notification helper: ``osascript`` on macOS, PowerShell on Windows.

The dashboard sends notifications from a worker thread. Every failure is
swallowed here so a missing or broken notification can never stop a batch or
close the UI. Tests inject a fake ``runner``; nothing in this module touches a
real notification until the app calls it.
"""

import os
import platform
import re
import shlex
import subprocess
import sys
import tempfile

from . import proc

DEFAULT_TITLE = "OrbitAutoPilot"
MAX_TEXT = 300
FOCUS_SCHEME = "orbitautopilot"
GUARD_LAUNCH_URI = FOCUS_SCHEME + ":guard"

# AppleScript string literals tolerate tab and newline but not other control
# characters; drop those instead of handing osascript an invalid script.
_CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def escape_applescript(text):
    """Escape text for a quoted AppleScript string.

    Control characters are removed, backslashes and double quotes are escaped,
    and the result is capped at :data:`MAX_TEXT` characters. A truncation that
    would leave a dangling escape is trimmed so the script stays valid.
    """
    if text is None:
        return ""
    value = _CONTROL_RE.sub("", str(text))
    value = value.replace("\\", "\\\\").replace('"', '\\"').strip()
    value = value[:MAX_TEXT]
    trailing = len(value) - len(value.rstrip("\\"))
    if trailing % 2:
        value = value[:-1]
    return value


def notification_command(title, message, subtitle=""):
    """Return the ``osascript`` argv for a native notification."""
    heading = escape_applescript(title) or DEFAULT_TITLE
    body = escape_applescript(message)
    script = f'display notification "{body}" with title "{heading}"'
    caption = escape_applescript(subtitle)
    if caption:
        script += f' subtitle "{caption}"'
    return ["osascript", "-e", script]


def _powershell_literal(text):
    """One-quoted PowerShell string with the control characters removed."""
    value = _CONTROL_RE.sub("", str(text or ""))[:MAX_TEXT]
    return "'" + value.replace("'", "''") + "'"


def _windows_toast_command(title, message, subtitle="", launch=None):
    heading = _powershell_literal(title or DEFAULT_TITLE)
    body = _powershell_literal(message)
    caption = _powershell_literal(subtitle) if subtitle else "''"
    activation = ""
    if launch:
        activation = (
            "$template.DocumentElement.SetAttribute('activationType', 'protocol'); "
            f"$template.DocumentElement.SetAttribute('launch', {_powershell_literal(launch)}); "
        )
    script = (
        "$ErrorActionPreference = 'Stop'; "
        "[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, "
        "ContentType = WindowsRuntime] > $null; "
        "$template = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent("
        "[Windows.UI.Notifications.ToastTemplateType]::ToastText02); "
        "$texts = $template.GetElementsByTagName('text'); "
        f"$texts.Item(0).AppendChild($template.CreateTextNode({heading})) > $null; "
        f"$texts.Item(1).AppendChild($template.CreateTextNode({body})) > $null; "
        + activation
        + "$toast = [Windows.UI.Notifications.ToastNotification]::new($template); "
        "[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier("
        "'Microsoft.Windows.PowerShell').Show($toast)"
    )
    if subtitle:
        # ToastText02 has no subtitle slot; append it to the body instead.
        script = script.replace(
            f"$texts.Item(1).AppendChild($template.CreateTextNode({body}))",
            f"$texts.Item(1).AppendChild($template.CreateTextNode({body} + ' - ' + {caption}))",
        )
    return [
        "powershell",
        "-NoProfile",
        "-NonInteractive",
        "-ExecutionPolicy",
        "Bypass",
        "-Command",
        script,
    ]


def windows_notification_command(title, message, subtitle=""):
    """Return a PowerShell argv that shows a Windows 10/11 toast.

    The script uses the built-in Windows Runtime API, so no extra package is
    required. The PowerShell AppUserModelID is already registered on Windows and
    lets a desktop app show a toast without an installer shortcut.
    """
    return _windows_toast_command(title, message, subtitle)


def windows_guard_notification_command(title, message, launch=GUARD_LAUNCH_URI):
    """Return a toast command that opens the guard card when clicked."""
    return _windows_toast_command(title, message, launch=launch)


def guard_notification_command(
    title,
    message,
    action_command,
    open_label="Open",
    later_label="Later",
):
    """Return an ``osascript`` argv with an Open button for the guard card."""
    heading = escape_applescript(title) or DEFAULT_TITLE
    body = escape_applescript(message)
    open_text = escape_applescript(open_label) or "Open"
    later_text = escape_applescript(later_label) or "Later"
    action = " ".join(shlex.quote(str(part)) for part in (action_command or ()))
    if action:
        action_line = f'\nif button returned of result is "{open_text}" then\n  do shell script "{escape_applescript(action)}"\nend if'
    else:
        action_line = ""
    script = (
        f'display dialog "{body}" with title "{heading}" '
        f'buttons {{"{later_text}", "{open_text}"}} '
        f'default button "{open_text}" cancel button "{later_text}" with icon caution'
        + action_line
    )
    return ["osascript", "-e", script]


def focus_command(executable=None, script=None, pythonw=None, frozen=None):
    """Command that asks the running app to open the guard card."""
    if frozen is None:
        frozen = bool(getattr(sys, "frozen", False))
    exe = str(executable or sys.executable or "")
    if frozen:
        return [exe, "--focus-guard"]
    if pythonw is None:
        candidate = ""
        if os.name == "nt" and exe:
            candidate = os.path.join(os.path.dirname(exe), "pythonw.exe")
            if not os.path.isfile(candidate):
                candidate = ""
        pythonw = candidate
    if pythonw:
        exe = str(pythonw)
    script = str(script if script is not None else (sys.argv[0] if sys.argv else ""))
    if script:
        script = os.path.abspath(script)
    return [exe, script, "--focus-guard"] if script else [exe, "--focus-guard"]


def protocol_command_line(action_command):
    """Command line registered for the ``orbitautopilot:`` URL protocol."""
    return subprocess.list2cmdline([str(part) for part in (action_command or ())] + ["%1"])


def ensure_windows_protocol(action_command, winreg_module=None):
    """Register the per-user URL protocol used by clickable guard toasts."""
    if not action_command:
        return False
    try:
        if winreg_module is None:
            import winreg as winreg_module
        root = winreg_module.HKEY_CURRENT_USER
        key_path = f"Software\\Classes\\{FOCUS_SCHEME}"
        key = winreg_module.CreateKey(root, key_path)
        try:
            winreg_module.SetValueEx(
                key, "", 0, winreg_module.REG_SZ, "URL:OrbitAutoPilot Guard"
            )
            winreg_module.SetValueEx(
                key, "URL Protocol", 0, winreg_module.REG_SZ, ""
            )
        finally:
            winreg_module.CloseKey(key)
        command_key = winreg_module.CreateKey(root, key_path + r"\\shell\\open\\command")
        try:
            winreg_module.SetValueEx(
                command_key,
                "",
                0,
                winreg_module.REG_SZ,
                protocol_command_line(action_command),
            )
        finally:
            winreg_module.CloseKey(command_key)
        return True
    except Exception:
        return False


def write_focus_request(path):
    """Write a small file that asks the running app to show the guard card."""
    if not path:
        return False
    directory = os.path.dirname(os.path.abspath(path)) or "."
    temp_path = None
    try:
        os.makedirs(directory, mode=0o700, exist_ok=True)
        fd, temp_path = tempfile.mkstemp(dir=directory, prefix=".orbit-focus-")
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write("guard")
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temp_path, 0o600)
        os.replace(temp_path, path)
        return True
    except OSError:
        if temp_path:
            try:
                os.unlink(temp_path)
            except OSError:
                pass
        return False


def consume_focus_request(path):
    """Return True and remove the request file when one is waiting."""
    if not path:
        return False
    try:
        os.unlink(path)
        return True
    except FileNotFoundError:
        return False
    except OSError:
        return False


def send_notification(
    title,
    message,
    subtitle="",
    runner=subprocess.run,
    is_mac=None,
    is_windows=None,
    enabled=True,
    timeout=5,
):
    """Show a notification on macOS or Windows; return ``True`` on success.

    Other platforms and a disabled preference are no-ops. Errors from
    ``osascript``, PowerShell or an injected runner are reported as ``False``
    because a notification is never important enough to surface a failure.
    """
    if not enabled:
        return False
    if is_mac is None:
        is_mac = platform.system() == "Darwin"
    if is_windows is None:
        is_windows = platform.system() == "Windows"
    if not is_mac and not is_windows:
        return False

    command = (
        notification_command(title, message, subtitle)
        if is_mac
        else windows_notification_command(title, message, subtitle)
    )
    try:
        completed = runner(
            command,
            capture_output=True,
            text=True,
            check=False,
            timeout=timeout,
            **proc.hidden_kwargs(is_windows=is_windows),
        )
    except Exception:
        return False
    return getattr(completed, "returncode", 1) == 0


def send_guard_notification(
    title,
    message,
    action_command=None,
    runner=subprocess.run,
    is_mac=None,
    is_windows=None,
    enabled=True,
    timeout=300,
    open_label=None,
    later_label=None,
):
    """Show a watchdog alert whose click opens the guard card in the app."""
    if not enabled:
        return False
    if is_mac is None:
        is_mac = platform.system() == "Darwin"
    if is_windows is None:
        is_windows = platform.system() == "Windows"
    if not is_mac and not is_windows:
        return False
    command = action_command or focus_command()
    if is_mac:
        from . import i18n

        argv = guard_notification_command(
            title,
            message,
            command,
            open_label=open_label or i18n.t("notify.guard.open"),
            later_label=later_label or i18n.t("notify.guard.later"),
        )
    else:
        ensure_windows_protocol(command)
        argv = windows_guard_notification_command(title, message)
    try:
        completed = runner(
            argv,
            capture_output=True,
            text=True,
            check=False,
            timeout=timeout,
            **proc.hidden_kwargs(is_windows=is_windows),
        )
    except Exception:
        return False
    return getattr(completed, "returncode", 1) == 0


def notification_text(kind, **kwargs):
    """English title/message pair for a known event, or ``None``.

    The app can localise the same event itself; this catalog keeps the helper
    useful on its own and gives the tests a stable contract.
    """
    if kind == "batch_complete":
        target = kwargs.get("target", 0)
        completed = kwargs.get("completed", target)
        return (
            "Batch complete",
            f"All {completed}/{target} activities are done.",
        )
    if kind == "engine_stopped":
        return (
            "Engine stopped",
            "Open OrbitAutoPilot and click Restart Engine.",
        )
    if kind == "update_ready":
        version = kwargs.get("version", "")
        suffix = f" {version}" if version else ""
        return (
            "Update ready",
            f"OrbitAutoPilot{suffix} will restart now.",
        )
    return None
