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


def test_guard_notification_command_has_open_button_and_action():
    command = notify.guard_notification_command(
        "Session expired",
        "The account is signed out.",
        ["C:\\Program Files\\Global Exam Bot.exe", "--focus-guard"],
        open_label="Ouvrir",
        later_label="Plus tard",
    )
    assert command[:2] == ["osascript", "-e"]
    script = command[2]
    assert "buttons {\"Plus tard\", \"Ouvrir\"}" in script
    assert 'default button "Ouvrir"' in script
    assert "do shell script" in script
    assert "--focus-guard" in script


def test_windows_guard_toast_uses_protocol_activation():
    command = notify.windows_guard_notification_command("Page stuck", "Retry")
    script = command[-1]
    assert "ToastNotificationManager" in script
    assert "SetAttribute('activationType', 'protocol')" in script
    assert notify.GUARD_LAUNCH_URI in script


def test_windows_protocol_registration_uses_per_user_command():
    calls = []

    class FakeKey:
        pass

    class FakeWinreg:
        HKEY_CURRENT_USER = object()
        REG_SZ = 1

        @staticmethod
        def CreateKey(root, path):
            calls.append(("create", path))
            return FakeKey()

        @staticmethod
        def SetValueEx(key, name, reserved, kind, value):
            calls.append(("set", name, value))

        @staticmethod
        def CloseKey(key):
            calls.append(("close",))

    ok = notify.ensure_windows_protocol(
        ["C:\\Program Files\\Global Exam Bot.exe", "--focus-guard"],
        winreg_module=FakeWinreg,
    )
    assert ok is True
    assert ("create", "Software\\Classes\\orbitautopilot") in calls
    assert any(
        call[0] == "set" and call[1] == "URL Protocol" for call in calls
    )
    assert any(
        call[0] == "set"
        and "Global Exam Bot.exe" in call[2]
        and "--focus-guard" in call[2]
        and "%1" in call[2]
        for call in calls
    )


def test_focus_command_uses_pythonw_or_frozen_exe():
    frozen = notify.focus_command(
        executable=r"C:\\Apps\\Global Exam Bot.exe", frozen=True
    )
    assert frozen == [r"C:\\Apps\\Global Exam Bot.exe", "--focus-guard"]
    source = notify.focus_command(
        executable="/venv/bin/python",
        script="/repo/main.py",
        frozen=False,
    )
    assert source == ["/venv/bin/python", "/repo/main.py", "--focus-guard"]


def test_focus_request_round_trip(tmp_path):
    path = str(tmp_path / "guard_focus.request")
    assert notify.consume_focus_request(path) is False
    assert notify.write_focus_request(path) is True
    assert notify.consume_focus_request(path) is True
    assert notify.consume_focus_request(path) is False


def test_send_guard_notification_uses_action_command(tmp_path):
    calls = []

    def runner(command, **kwargs):
        calls.append((command, kwargs))
        return Completed(0)

    ok = notify.send_guard_notification(
        "Page stuck",
        "Retry",
        action_command=["C:\\Apps\\Global Exam Bot.exe", "--focus-guard"],
        runner=runner,
        is_mac=True,
        is_windows=False,
        open_label="Open",
        later_label="Later",
    )
    assert ok is True
    assert calls[0][0][0] == "osascript"
    assert "--focus-guard" in calls[0][0][2]
    assert calls[0][1]["timeout"] == 300


def test_notification_text_catalog():
    title, message = notify.notification_text("batch_complete", target=25, completed=25)
    assert title == "Batch complete"
    assert "25/25" in message
    assert notify.notification_text("engine_stopped")[0] == "Engine stopped"
    assert "3.5.0" in notify.notification_text("update_ready", version="3.5.0")[1]
    assert notify.notification_text("nope") is None
