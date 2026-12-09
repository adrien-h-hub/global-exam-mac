import subprocess

import pytest

from client.orbit import notify


class Completed:
    def __init__(self, returncode=0):
        self.returncode = returncode
        self.stdout = ""
        self.stderr = ""


def test_escape_none_and_empty_text():
    assert notify.escape_applescript(None) == ""
    assert notify.escape_applescript("") == ""
    assert notify.escape_applescript("  spaced  ") == "spaced"


def test_escape_quotes_and_backslashes():
    assert notify.escape_applescript('say "hi"') == 'say \\"hi\\"'
    assert notify.escape_applescript("C:\\Temp") == "C:\\\\Temp"
    # Backslashes are escaped before quotes, so the quote keeps its single escape.
    assert notify.escape_applescript('\\"') == '\\\\\\"'


def test_escape_removes_control_characters_but_keeps_tabs_and_newlines():
    value = notify.escape_applescript("a\x00b\x07c\td\ne\x7f")
    assert value == "abc\td\ne"


def test_escape_caps_the_length_without_a_dangling_escape():
    assert len(notify.escape_applescript("a" * 500)) == notify.MAX_TEXT
    truncated = notify.escape_applescript("\\" * 400)
    assert len(truncated) <= notify.MAX_TEXT
    assert (len(truncated) - len(truncated.rstrip("\\"))) % 2 == 0


def test_notification_command_has_no_subtitle_by_default():
    command = notify.notification_command("OrbitAutoPilot", "Batch complete")
    assert command[:2] == ["osascript", "-e"]
    assert command[2] == (
        'display notification "Batch complete" with title "OrbitAutoPilot"'
    )


def test_notification_command_adds_a_subtitle_and_default_title():
    command = notify.notification_command("", 'Ready "now"', subtitle="v3.5.0")
    script = command[2]
    assert 'with title "OrbitAutoPilot"' in script
    assert 'subtitle "v3.5.0"' in script
    assert 'Ready \\"now\\"' in script


def test_send_notification_is_a_noop_off_mac():
    calls = []

    def runner(*args, **kwargs):
        calls.append((args, kwargs))
        return Completed()

    assert (
        notify.send_notification(
            "t", "m", runner=runner, is_mac=False, is_windows=False
        )
        is False
    )
    assert calls == []


def test_windows_notification_command_uses_powershell_and_escapes_quotes():
    command = notify.windows_notification_command("Orbit", "It's ready", "v3.5.0")
    assert command[:5] == ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass"]
    script = command[-1]
    assert "ToastNotificationManager" in script
    assert "It''s ready" in script
    assert "Microsoft.Windows.PowerShell" in script


def test_send_notification_uses_windows_command_off_mac():
    calls = []

    def runner(command, **kwargs):
        calls.append(command)
        return Completed(0)

    assert (
        notify.send_notification(
            "Title", "Body", runner=runner, is_mac=False, is_windows=True
        )
        is True
    )
    assert calls[0][0] == "powershell"


def test_send_notification_is_a_noop_when_disabled():
    calls = []
    assert (
        notify.send_notification(
            "t", "m", runner=lambda *a, **k: calls.append(True), is_mac=True, enabled=False
        )
        is False
    )
    assert calls == []


def test_send_notification_reports_success_and_passes_options():
    calls = []

    def runner(command, **kwargs):
        calls.append((command, kwargs))
        return Completed(0)

    assert notify.send_notification("Title", "Body", runner=runner, is_mac=True) is True
    assert calls[0][0] == notify.notification_command("Title", "Body")
    assert calls[0][1] == {
        "capture_output": True,
        "text": True,
        "check": False,
        "timeout": 5,
    }


def test_send_notification_reports_a_nonzero_exit():
    runner = lambda *a, **k: Completed(1)
    assert notify.send_notification("t", "m", runner=runner, is_mac=True) is False


@pytest.mark.parametrize("error", [OSError("osascript missing"), subprocess.TimeoutExpired("osascript", 5)])
def test_send_notification_swallows_runner_errors(error):
    def runner(*args, **kwargs):
        raise error

    assert notify.send_notification("t", "m", runner=runner, is_mac=True) is False


def test_send_notification_swallows_an_unexpected_fake_error():
    def runner(*args, **kwargs):
        raise RuntimeError("no GUI session")

    assert notify.send_notification("t", "m", runner=runner, is_mac=True) is False


def test_notification_text_catalog():
    title, message = notify.notification_text("batch_complete", target=25, completed=25)
    assert title == "Batch complete"
    assert "25/25" in message
    assert notify.notification_text("engine_stopped")[0] == "Engine stopped"
    assert "3.5.0" in notify.notification_text("update_ready", version="3.5.0")[1]
    assert notify.notification_text("nope") is None
