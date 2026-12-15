"""Small desktop notification helper: ``osascript`` on macOS, PowerShell on Windows.

The dashboard sends notifications from a worker thread. Every failure is
swallowed here so a missing or broken notification can never stop a batch or
close the UI. Tests inject a fake ``runner``; nothing in this module touches a
real notification until the app calls it.
"""

import platform
import re
import subprocess

from . import proc

DEFAULT_TITLE = "OrbitAutoPilot"
MAX_TEXT = 300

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


def windows_notification_command(title, message, subtitle=""):
    """Return a PowerShell argv that shows a Windows 10/11 toast.

    The script uses the built-in Windows Runtime API, so no extra package is
    required. The PowerShell AppUserModelID is already registered on Windows and
    lets a desktop app show a toast without an installer shortcut.
    """
    heading = _powershell_literal(title or DEFAULT_TITLE)
    body = _powershell_literal(message)
    caption = _powershell_literal(subtitle) if subtitle else "''"
    script = (
        "$ErrorActionPreference = 'Stop'; "
        "[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, "
        "ContentType = WindowsRuntime] > $null; "
        "$template = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent("
        "[Windows.UI.Notifications.ToastTemplateType]::ToastText02); "
        "$texts = $template.GetElementsByTagName('text'); "
        f"$texts.Item(0).AppendChild($template.CreateTextNode({heading})) > $null; "
        f"$texts.Item(1).AppendChild($template.CreateTextNode({body})) > $null; "
        "$toast = [Windows.UI.Notifications.ToastNotification]::new($template); "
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
