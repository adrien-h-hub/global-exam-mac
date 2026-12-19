"""Tests for 3.7.24: Windows Start Menu shortcut, Installed apps entry and uninstall."""

import importlib.util
import zipfile
from pathlib import Path
from types import SimpleNamespace

from client import app, launcher

ROOT = Path(__file__).resolve().parents[2]


def _load_installer():
    spec = importlib.util.spec_from_file_location("orbit_installer_3724", ROOT / "launcher.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


installer = _load_installer()
TARGET = r"C:\Users\A\AppData\Local\Global Exam Bot\Global Exam Bot.exe"
TARGET_DIR = r"C:\Users\A\AppData\Local\Global Exam Bot"


def _assert_shortcut_and_uninstall_entry(script):
    assert "Microsoft\\Windows\\Start Menu\\Programs" in script
    assert "Global Exam Bot.lnk" in script
    assert "WScript.Shell" in script
    assert "$orbitShortcut.TargetPath = $orbitTarget" in script
    assert "$orbitShortcut.WorkingDirectory = $orbitTargetDir" in script
    assert "$orbitShortcut.Description = 'Global Exam Bot'" in script
    assert "HKCU:\\Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\GlobalExamBot" in script
    assert "-Name 'DisplayName' -Value 'Global Exam Bot'" in script
    assert "-Name 'InstallLocation' -Value $orbitTargetDir" in script
    assert "--uninstall" in script


def test_installer_script_creates_start_menu_shortcut_and_uninstall_entry():
    script = installer.build_windows_shell_integration_script(TARGET, "3.7.24")
    _assert_shortcut_and_uninstall_entry(script)
    assert TARGET in script
    assert TARGET_DIR in script
    assert "$orbitVersion = '3.7.24'" in script
    assert "-Name 'DisplayVersion' -Value $orbitVersion" in script
    assert "New-ItemProperty -Path $orbitUninstallKey -Name 'NoModify' -Value 1 -PropertyType DWord" in script
    assert "-Type DWord" not in script.replace("-PropertyType DWord", "")
    assert "$orbitShortcutPath = Join-Path $orbitPrograms 'Global Exam Bot.lnk'" in script


def test_updater_helper_and_relocation_recreate_shortcut_and_uninstall_entry():
    helper = launcher.build_windows_helper_script(
        r"C:\tmp\staged\Global Exam Bot.exe",
        TARGET,
        4242,
        expected_version="3.7.24",
    )
    relocation = launcher.build_windows_relocation_script(
        r"C:\Users\A\Downloads\Global Exam Bot.exe",
        TARGET,
        4242,
    )
    for script in (helper, relocation):
        assert "function Repair-OrbitLaunchLinks" in script
        _assert_shortcut_and_uninstall_entry(script)
        assert "Repair-OrbitLaunchLinks" in script
    # The shortcut exists before the new exe starts and old folders are removed.
    assert script.index("Remove-OrbitObsolete") < script.index("Repair-OrbitLaunchLinks")
    assert relocation.index("Repair-OrbitLaunchLinks") < relocation.index("Start-Process")
    assert helper.index("Repair-OrbitLaunchLinks") < helper.index("$newProcess")
    # The Start Menu block is outside the old-links loop, so it runs with no old links.
    repair = helper.split("function Repair-OrbitLaunchLinks", 1)[1]
    repair = repair.split("function ", 1)[0]
    assert "if ($orbitDirs.Count -gt 0)" in repair
    assert "return }" not in repair


def test_installer_ensure_shell_integration_runs_powershell_on_windows(tmp_path):
    exe = tmp_path / installer.EXE_NAME
    exe.write_bytes(b"x" * 2048)
    seen = {}

    def fake_runner(argv, **kwargs):
        seen["argv"] = argv
        seen["script"] = Path(argv[-1]).read_text(encoding="utf-8-sig")
        return SimpleNamespace(returncode=0)

    assert installer.ensure_windows_shell_integration(
        str(exe), "3.7.24", runner=fake_runner, system="Windows"
    )
    assert seen["argv"][0] == "powershell"
    assert "-WindowStyle" in seen["argv"] and "Hidden" in seen["argv"]
    _assert_shortcut_and_uninstall_entry(seen["script"])
    assert str(exe) in seen["script"]


def test_installer_ensure_shell_integration_is_skipped_elsewhere(tmp_path):
    exe = tmp_path / installer.EXE_NAME
    exe.write_bytes(b"x" * 2048)

    def fail_runner(*args, **kwargs):
        raise AssertionError("must not run outside Windows")

    assert installer.ensure_windows_shell_integration(
        str(exe), runner=fail_runner, system="Linux"
    ) is False
    assert installer.ensure_windows_shell_integration(
        str(tmp_path / "missing.exe"), runner=fail_runner, system="Windows"
    ) is False


def test_install_windows_creates_or_refreshes_shortcut_after_install(tmp_path, monkeypatch):
    monkeypatch.setattr(installer, "windows_install_dir", lambda environ=None: str(tmp_path))
    calls = []

    def fake_download(url, destination, on_progress=None, opener=None):
        with zipfile.ZipFile(destination, "w") as bundle:
            bundle.writestr(installer.EXE_NAME, b"y" * 2048)
        return destination

    monkeypatch.setattr(installer, "download", fake_download)
    monkeypatch.setattr(installer, "sha256_of", lambda path: "a" * 64)
    monkeypatch.setattr(
        installer,
        "ensure_windows_shell_integration",
        lambda exe, version="": calls.append((exe, version)) or True,
    )
    release = {
        "version": "9.9.9",
        "windows_url": "https://example.test/Global-Exam-Bot-9.9.9-windows-x64.zip",
        "windows_sha256": "a" * 64,
    }
    exe, installed = installer.install_windows(
        folder=str(tmp_path), release=release
    )
    assert installed is True
    assert calls == [(exe, "9.9.9")]

    # Running the installer again on the current copy refreshes the shortcut too.
    calls.clear()
    exe_again, installed_again = installer.install_windows(
        folder=str(tmp_path), release=release
    )
    assert exe_again == exe
    assert installed_again is False
    assert calls == [(exe, "9.9.9")]


def test_updater_canonical_start_repairs_links_on_windows_only(tmp_path, monkeypatch):
    environ = {"LOCALAPPDATA": str(tmp_path)}
    target = Path(launcher.windows_install_dir(environ)) / launcher.APP_EXE_NAME
    target.parent.mkdir(parents=True)
    target.write_bytes(b"x" * 2048)
    Path(str(target) + ".version").write_text("3.7.24\n", encoding="utf-8")
    spawned = []
    workdir = tmp_path / "helper"

    monkeypatch.setattr(launcher, "is_windows_platform", lambda: True)
    assert launcher.relocate_windows_install(
        executable=str(target),
        environ=environ,
        spawn=lambda argv, **kwargs: spawned.append(argv),
        workdir=str(workdir),
    ) is False
    assert spawned and spawned[0][0] == "powershell"
    script = Path(spawned[0][-1]).read_text(encoding="utf-8-sig")
    _assert_shortcut_and_uninstall_entry(script)
    assert "Repair-OrbitLaunchLinks" in script


def test_windows_uninstall_script_and_uninstall_flag(tmp_path):
    workdir = tmp_path / "orbit-uninstall"
    script = launcher.build_windows_uninstall_script(
        TARGET, 4242, workdir=str(workdir)
    )
    assert "Wait-OrbitFileUnlocked" not in script
    assert "Get-Process -Id 4242" in script
    assert "Microsoft\\Windows\\Start Menu\\Programs" in script
    assert "'Global Exam Bot.lnk'" in script
    assert "Remove-Item -LiteralPath $orbitShortcutPath -Force" in script
    assert "HKCU:\\Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\GlobalExamBot" in script
    assert "Remove-Item -LiteralPath $orbitUninstallKey -Recurse -Force" in script
    assert "Remove-Item -LiteralPath $orbitTargetDir -Recurse -Force" in script
    assert str(workdir) in script

    spawned = []

    def fake_spawn(argv, **kwargs):
        spawned.append(argv)
        return SimpleNamespace(pid=1)

    assert launcher.uninstall_windows(
        executable=TARGET,
        spawn=fake_spawn,
        parent_pid=4242,
        workdir=str(workdir),
        is_windows=True,
    ) is True
    assert spawned and spawned[0][0] == "powershell"
    assert Path(spawned[0][-1]).name == "apply-update.ps1"
    assert launcher.uninstall_windows(
        executable=TARGET, spawn=fake_spawn, is_windows=False
    ) is False

    monkeypatch_calls = []
    original = app.uninstall_windows
    try:
        app.IS_WINDOWS = True
        app.uninstall_windows = lambda: monkeypatch_calls.append(True) or True
        assert app.main(["--uninstall"]) == 0
        app.uninstall_windows = lambda: False
        assert app.main(["--uninstall"]) == 1
    finally:
        app.uninstall_windows = original
        from client.orbit import config

        app.IS_WINDOWS = config.IS_WINDOWS
    assert monkeypatch_calls == [True]


def test_release_3724_docs_and_kept_features():
    version = (ROOT / "client" / "VERSION").read_text(encoding="utf-8").strip()
    assert version == "3.7.26"
    notes = (ROOT / "RELEASE_NOTES.md").read_text(encoding="utf-8")
    assert "## 3.7.24" in notes
    section = notes.split("## 3.7.24", 1)[1].split("\n## ", 1)[0]
    assert "### Français" in section
    assert "### English" in section
    assert "Global-Exam-Bot-3.7.24-windows-x64.zip" in section
    assert "Global-Exam-Bot-3.7.24-macOS.dmg" in section
    assert "Global Exam Bot.lnk" in section
    assert "Global Exam Bot.exe" in section
    assert "3.7.23" in section
    security = (ROOT / "SECURITY.md").read_text(encoding="utf-8")
    assert "Current release: 3.7.26" in security
    for name in ("README.md", "README.fr.md", "CONTRACTS.md", "requirements.txt"):
        text = (ROOT / name).read_text(encoding="utf-8")
        assert "3.7.26" in text
        assert "3.7.23" not in text
    migrations = list((ROOT / "supabase" / "migrations").glob("*.sql"))
    assert not any("3724" in item.name for item in migrations)
