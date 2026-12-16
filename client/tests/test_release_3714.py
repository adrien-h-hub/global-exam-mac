"""Tests for 3.7.14: Windows update-to-start fix and startup error reporting."""

import os
import types
from pathlib import Path

from client import app, launcher

ROOT = Path(__file__).resolve().parents[2]


def test_windows_relaunch_environment_clears_pyinstaller_variables():
    source = {
        "PATH": "C:\\Windows",
        "_PYI_ARCHIVE_FILE": "C:\\old\\Global Exam Bot.exe",
        "_pyi_application_home_dir": "C:\\Temp\\_MEIold",
        "_PYI_PARENT_PROCESS_LEVEL": "1",
        "_MEIPASS2": "C:\\Temp\\_MEIolder",
        "OTHER": "keep",
    }
    cleaned = launcher.windows_relaunch_environment(source)
    assert cleaned["PATH"] == "C:\\Windows"
    assert cleaned["OTHER"] == "keep"
    assert cleaned["PYINSTALLER_RESET_ENVIRONMENT"] == "1"
    assert "_MEIPASS2" not in cleaned
    assert not any(key.upper().startswith("_PYI_") for key in cleaned)


def test_windows_helper_and_relocation_scripts_reset_the_environment_before_relaunch():
    helper = launcher.build_windows_helper_script(
        r"C:\tmp\staged\Global Exam Bot.exe",
        r"C:\Apps\Global Exam Bot.exe",
        4242,
        result_path=r"C:\tmp\result.json",
        expected_version="3.7.14",
    )
    relocation = launcher.build_windows_relocation_script(
        r"C:\Downloads\Global Exam Bot.exe",
        r"C:\Apps\Global Exam Bot.exe",
        4242,
    )
    rollback = launcher.build_windows_rollback_script(
        r"C:\Apps\Global Exam Bot.exe.previous",
        r"C:\Apps\Global Exam Bot.exe",
        4242,
    )
    for script in (helper, relocation, rollback):
        assert "$env:PYINSTALLER_RESET_ENVIRONMENT = '1'" in script
        assert "_PYI_ARCHIVE_FILE" in script
        assert "_PYI_APPLICATION_HOME_DIR" in script
        assert "_MEIPASS2" in script
        if "Start-Process" in script:
            assert script.index("$env:PYINSTALLER_RESET_ENVIRONMENT = '1'") < script.index(
                "Start-Process"
            )


def test_windows_helper_rolls_back_when_the_new_exe_exits_during_startup():
    script = launcher.build_windows_helper_script(
        r"C:\tmp\staged\Global Exam Bot.exe",
        r"C:\Apps\Global Exam Bot.exe",
        4242,
        result_path=r"C:\tmp\result.json",
        expected_version="3.7.14",
    )
    assert "$newProcess.WaitForExit(5000)" in script
    assert "ExitCode -ne 0" in script
    assert "the new version exited during startup" in script
    assert "Write-OrbitUpdateResult 'failed' $startupDetail" in script
    assert script.index("Write-OrbitUpdateResult 'success'") < script.index(
        "WaitForExit(5000)"
    )
    assert script.index("WaitForExit(5000)") < script.rindex("Remove-OrbitObsolete")


def test_apply_update_clears_inherited_pyinstaller_environment(monkeypatch, tmp_path):
    captured = {}

    def fake_spawn(argv, **kwargs):
        captured["argv"] = argv
        captured["kwargs"] = kwargs
        return types.SimpleNamespace(pid=42)

    monkeypatch.setenv("_PYI_ARCHIVE_FILE", r"C:\Apps\Global Exam Bot.exe")
    monkeypatch.setenv("_PYI_APPLICATION_HOME_DIR", r"C:\Temp\_MEIold")
    monkeypatch.setenv("_PYI_PARENT_PROCESS_LEVEL", "1")
    monkeypatch.setenv("_MEIPASS2", r"C:\Temp\_MEIolder")

    launcher.apply_update(
        str(tmp_path / "staged.exe"),
        str(tmp_path / "Global Exam Bot.exe"),
        parent_pid=123,
        workdir=str(tmp_path),
        spawn=fake_spawn,
        is_windows=True,
        expected_version="3.7.14",
        result_path=str(tmp_path / "result.json"),
    )

    env = captured["kwargs"]["env"]
    assert env["PYINSTALLER_RESET_ENVIRONMENT"] == "1"
    assert "_MEIPASS2" not in env
    assert not any(key.upper().startswith("_PYI_") for key in env)


def test_relocate_windows_install_clears_inherited_pyinstaller_environment(tmp_path):
    environ = {
        "LOCALAPPDATA": str(tmp_path),
        "PATH": os.environ.get("PATH", ""),
        "_PYI_ARCHIVE_FILE": r"C:\Apps\Global Exam Bot.exe",
        "_PYI_APPLICATION_HOME_DIR": r"C:\Temp\_MEIold",
        "_PYI_PARENT_PROCESS_LEVEL": "1",
    }
    source_dir = tmp_path / "Downloads" / "Global-Exam-Bot-3.7.14-windows-x64"
    source_dir.mkdir(parents=True)
    source = source_dir / launcher.APP_EXE_NAME
    source.write_bytes(b"new-manual-build")
    (source_dir / (launcher.APP_EXE_NAME + ".version")).write_text(
        "3.7.14\n", encoding="utf-8"
    )
    install_dir = Path(launcher.windows_install_dir(environ))
    install_dir.mkdir(parents=True, exist_ok=True)
    (install_dir / launcher.APP_EXE_NAME).write_bytes(b"old" * 1024)
    captured = []

    def fake_spawn(argv, **kwargs):
        captured.append((argv, kwargs))
        return types.SimpleNamespace(pid=123)

    relaunch = launcher.relocate_windows_install(
        executable=str(source),
        environ=environ,
        spawn=fake_spawn,
        workdir=str(tmp_path / "helper"),
        parent_pid=999999,
    )

    assert relaunch is True
    env = captured[0][1]["env"]
    assert env["PYINSTALLER_RESET_ENVIRONMENT"] == "1"
    assert not any(key.upper().startswith("_PYI_") for key in env)


def test_main_shows_a_readable_error_when_gui_startup_raises(monkeypatch):
    shown = []

    def fail_startup(saved_settings, argv):
        raise RuntimeError("splash failed")

    monkeypatch.setattr(app, "_run_gui", fail_startup)
    monkeypatch.setattr(app, "show_fatal_error", shown.append)

    assert app.main([]) == 1
    assert shown
    assert "RuntimeError: splash failed" in shown[0]
    assert app.RELEASE_PAGE_URL in shown[0]


def test_release_workflow_pins_a_bootloader_compatible_with_old_helpers():
    workflow = (ROOT / ".github/workflows/build-releases.yml").read_text(
        encoding="utf-8"
    )
    assert workflow.count("pyinstaller==6.9.0") == 2
    assert "pyinstaller>=6.10" not in workflow


def test_windows_real_update_verifies_inherited_pyinstaller_environment():
    script = (ROOT / "scripts/verify_windows_real_update.py").read_text(
        encoding="utf-8"
    )
    assert '"_PYI_ARCHIVE_FILE"' in script
    assert '"_PYI_APPLICATION_HOME_DIR"' in script
    assert '"_PYI_PARENT_PROCESS_LEVEL"' in script
    assert "inherited PyInstaller" in script
