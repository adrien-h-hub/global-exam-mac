"""Tests for 3.7.12: installs overwrite/remove old copies and keep user data."""

import importlib.util
import os
import plistlib
import shutil
import subprocess
import types
import zipfile
from pathlib import Path

from client import launcher
from scripts import gist_installer

ROOT = Path(__file__).resolve().parents[2]


def load_root_launcher():
    spec = importlib.util.spec_from_file_location(
        "orbit_root_launcher_3712", ROOT / "launcher.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def make_exe(path, payload=b"x" * 2048):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(payload)
    return path


def make_app(base, name, version, marker):
    app = Path(base) / name
    contents = app / "Contents"
    contents.mkdir(parents=True)
    (contents / "Info.plist").write_bytes(
        plistlib.dumps({"CFBundleShortVersionString": version})
    )
    binary = contents / "MacOS" / name.replace(".app", "")
    binary.parent.mkdir(parents=True)
    binary.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    binary.chmod(0o755)
    (app / "marker.txt").write_text(marker, encoding="utf-8")
    return app


def make_zip(destination, member, payload):
    with zipfile.ZipFile(destination, "w") as archive:
        archive.writestr(member, payload)
    return destination


def macos_shims(tmp_path):
    shims = tmp_path / "bin"
    shims.mkdir(exist_ok=True)
    ditto = shims / "ditto"
    ditto.write_text('#!/bin/sh\nrm -rf "$2"\ncp -R "$1" "$2"\n', encoding="utf-8")
    ditto.chmod(0o755)
    for name in ("xattr", "open"):
        shim = shims / name
        shim.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        shim.chmod(0o755)
    env = dict(os.environ)
    env["PATH"] = str(shims) + os.pathsep + env.get("PATH", "")
    return env


def dead_pid():
    process = subprocess.Popen(["/bin/true"])
    process.wait()
    return process.pid


def test_windows_cleanup_removes_old_program_files_and_folders_but_keeps_data(tmp_path):
    environ = {"LOCALAPPDATA": str(tmp_path)}
    canonical = Path(launcher.windows_install_dir(environ))
    target = canonical / launcher.APP_EXE_NAME
    make_exe(target, b"new")
    (canonical / (launcher.APP_EXE_NAME + ".version")).write_text(
        "3.7.12\n", encoding="utf-8"
    )
    make_exe(canonical / launcher.LEGACY_APP_EXE_NAME, b"old")
    (canonical / (launcher.APP_EXE_NAME + ".previous")).write_bytes(b"old")
    (canonical / ".version").write_text("3.7.11\n", encoding="utf-8")
    (canonical / ".orbit-update.old").mkdir()
    old_release = canonical / "Global-Exam-Bot-3.7.11-windows-x64"
    old_release.mkdir()
    make_exe(old_release / launcher.APP_EXE_NAME, b"old")
    (canonical / "notes.txt").write_text("keep me", encoding="utf-8")

    legacy = tmp_path / "OrbitAutoPilot"
    make_exe(legacy / launcher.LEGACY_APP_EXE_NAME, b"old")
    (legacy / (launcher.LEGACY_APP_EXE_NAME + ".version")).write_text(
        "3.7.11\n", encoding="utf-8"
    )
    (legacy / "settings.json").write_text('{"lang":"en"}', encoding="utf-8")
    (legacy / "history.jsonl").write_text("line\n", encoding="utf-8")
    programs_old = tmp_path / "Programs" / "OrbitAutoPilot"
    make_exe(programs_old / launcher.LEGACY_APP_EXE_NAME, b"old")
    (programs_old / ".version").write_text("3.4.8\n", encoding="utf-8")
    programs_new = tmp_path / "Programs" / "Global Exam Bot"
    make_exe(programs_new / launcher.APP_EXE_NAME, b"old")
    (programs_new / "Global-Exam-Bot-3.7.10-windows-x64").mkdir()

    launcher.cleanup_windows_installs(
        keep=[target, str(target) + ".version"], environ=environ
    )

    assert target.read_bytes() == b"new"
    assert (canonical / "notes.txt").read_text(encoding="utf-8") == "keep me"
    assert not (canonical / launcher.LEGACY_APP_EXE_NAME).exists()
    assert not (canonical / (launcher.APP_EXE_NAME + ".previous")).exists()
    assert not (canonical / ".version").exists()
    assert not old_release.exists()
    assert not (canonical / ".orbit-update.old").exists()
    assert not (legacy / launcher.LEGACY_APP_EXE_NAME).exists()
    assert not (legacy / (launcher.LEGACY_APP_EXE_NAME + ".version")).exists()
    assert (legacy / "settings.json").is_file()
    assert (legacy / "history.jsonl").is_file()
    assert not programs_old.exists()
    assert not programs_new.exists()


def test_windows_manual_install_relocates_and_removes_old_copy(tmp_path):
    environ = {"LOCALAPPDATA": str(tmp_path)}
    old_dir = tmp_path / "OrbitAutoPilot"
    make_exe(old_dir / launcher.LEGACY_APP_EXE_NAME, b"old" * 1024)
    (old_dir / (launcher.LEGACY_APP_EXE_NAME + ".version")).write_text(
        "3.7.11\n", encoding="utf-8"
    )
    downloaded = tmp_path / "Downloads" / "Global-Exam-Bot-3.7.12-windows-x64"
    source = make_exe(
        downloaded / launcher.APP_EXE_NAME, b"new-manual-build"
    )
    (downloaded / (launcher.APP_EXE_NAME + ".version")).write_text(
        "3.7.12\n", encoding="utf-8"
    )
    spawned = []
    probe = types.SimpleNamespace(pid=123)
    workdir = tmp_path / "helper"

    relaunch = launcher.relocate_windows_install(
        executable=str(source),
        environ=environ,
        spawn=lambda argv, **kwargs: spawned.append((argv, kwargs)) or probe,
        workdir=str(workdir),
        parent_pid=999999,
    )

    assert relaunch is True
    target = Path(launcher.windows_install_dir(environ)) / launcher.APP_EXE_NAME
    assert target.read_bytes() == b"new-manual-build"
    assert (Path(str(target) + ".version")).read_text(encoding="utf-8").strip() == "3.7.12"
    assert not (old_dir / launcher.LEGACY_APP_EXE_NAME).exists()
    assert not old_dir.exists()
    assert source.exists()  # the helper deletes the running copy after exit
    assert spawned and spawned[0][0][0] == "powershell"
    helper = Path(spawned[0][0][-1])
    script = helper.read_text(encoding="utf-8-sig")
    assert "Remove-OrbitObsolete" in script
    assert f"Wait-OrbitFileUnlocked -Path '{source}'" in script
    assert f"Start-Process -FilePath '{target}'" in script
    assert str(old_dir) in script
    assert str(downloaded) in script


def test_windows_canonical_start_cleans_old_folders_without_relaunch(tmp_path):
    environ = {"LOCALAPPDATA": str(tmp_path)}
    canonical = Path(launcher.windows_install_dir(environ))
    target = make_exe(canonical / launcher.APP_EXE_NAME, b"current")
    (canonical / (launcher.APP_EXE_NAME + ".version")).write_text(
        "3.7.12\n", encoding="utf-8"
    )
    make_exe(canonical / launcher.LEGACY_APP_EXE_NAME, b"old")
    legacy = tmp_path / "OrbitAutoPilot"
    make_exe(legacy / launcher.LEGACY_APP_EXE_NAME, b"old")
    (legacy / (launcher.LEGACY_APP_EXE_NAME + ".version")).write_text(
        "3.7.11\n", encoding="utf-8"
    )
    spawned = []

    relaunch = launcher.relocate_windows_install(
        executable=str(target),
        environ=environ,
        spawn=lambda argv, **kwargs: spawned.append(argv),
    )

    assert relaunch is False
    assert spawned == []
    assert target.is_file()
    assert not (canonical / launcher.LEGACY_APP_EXE_NAME).exists()
    assert not legacy.exists()


def test_windows_update_helper_removes_previous_aliases_and_legacy_roots(tmp_path):
    old_exe = r"C:\Users\me\AppData\Local\OrbitAutoPilot\OrbitAutoPilot.exe"
    target = r"C:\Users\me\AppData\Local\Global Exam Bot\Global Exam Bot.exe"
    script = launcher.build_windows_helper_script(
        r"C:\tmp\staged\Global Exam Bot.exe",
        target,
        4242,
        expected_version="3.7.12",
        result_path=str(tmp_path / "result.json"),
        old_exe=old_exe,
        cleanup_roots=[
            r"C:\Users\me\AppData\Local\Global Exam Bot",
            r"C:\Users\me\AppData\Local\OrbitAutoPilot",
        ],
    )
    assert "Remove-OrbitObsolete" in script
    assert script.count("Remove-OrbitObsolete") >= 5
    assert f"Wait-OrbitFileUnlocked -Path '{old_exe}'" in script
    assert "Global Exam Bot.exe.previous" in script
    assert "OrbitAutoPilot.exe" in script
    assert "New-Item -ItemType Directory" in script
    assert script.index("Remove-OrbitObsolete") < script.index(
        "Start-Process -FilePath 'C:\\Users\\me\\AppData\\Local\\Global Exam Bot\\Global Exam Bot.exe'"
    )


def test_macos_cleanup_removes_old_bundles_duplicates_and_staging(tmp_path):
    applications = tmp_path / "Applications"
    home = tmp_path / "home"
    per_user = home / "Applications"
    running = make_app(per_user, "Global Exam Bot.app", "3.7.12", "running")
    old_system = make_app(applications, "OrbitAutoPilot.app", "3.4.8", "old")
    duplicate = make_app(applications, "Global Exam Bot.app", "3.7.11", "duplicate")
    previous = Path(str(running) + ".previous")
    previous.mkdir()
    (previous / "marker.txt").write_text("old", encoding="utf-8")
    staging = applications / ".orbit-update.abc"
    staging.mkdir()
    new_leftover = applications / "Global Exam Bot.app.new"
    new_leftover.mkdir()
    unrelated = make_app(applications, "Other.app", "1.0", "keep")

    launcher.cleanup_macos_installs(
        running_app=str(running),
        applications=[str(applications), str(per_user)],
    )

    assert running.is_dir()
    assert not old_system.exists()
    assert not duplicate.exists()
    assert not previous.exists()
    assert not staging.exists()
    assert not new_leftover.exists()
    assert unrelated.is_dir()


def test_macos_helper_replaces_bundle_and_removes_old_copy_and_legacy_app(tmp_path):
    applications = tmp_path / "Applications"
    target = make_app(applications, "Global Exam Bot.app", "3.7.11", "old")
    legacy = make_app(applications, "OrbitAutoPilot.app", "3.4.8", "old-legacy")
    previous = Path(str(target) + ".previous")
    previous.mkdir()
    (previous / "marker.txt").write_text("older", encoding="utf-8")
    staged = make_app(tmp_path / "Staged", "Global Exam Bot.app", "3.7.12", "new")
    result = tmp_path / "result.json"
    workdir = tmp_path / "work"
    workdir.mkdir()
    script = launcher.build_helper_script(
        str(staged),
        str(target),
        dead_pid(),
        workdir=str(workdir),
        relaunch=False,
        expected_version="3.7.12",
        result_path=str(result),
    )
    helper = launcher.write_helper(script, workdir=str(workdir))
    completed = subprocess.run(
        ["/bin/sh", helper],
        env=macos_shims(tmp_path),
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert completed.returncode == 0, completed.stderr
    assert launcher.installed_version_at(str(target)) == "3.7.12"
    assert (target / "marker.txt").read_text(encoding="utf-8") == "new"
    assert not legacy.exists()
    assert not previous.exists()
    assert launcher.read_update_result(str(result))["status"] == "success"
    assert sorted(os.listdir(applications)) == ["Global Exam Bot.app"]


def test_root_launcher_windows_install_cleans_legacy_folder(tmp_path, monkeypatch):
    module = load_root_launcher()
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    legacy = tmp_path / "OrbitAutoPilot"
    make_exe(legacy / module.LEGACY_EXE_NAME, b"old" * 1024)
    (legacy / (module.LEGACY_EXE_NAME + ".version")).write_text(
        "3.7.11\n", encoding="utf-8"
    )
    payload = b"new" * 1024

    def fake_download(url, destination, on_progress=None, opener=None):
        return make_zip(destination, module.EXE_NAME, payload)

    monkeypatch.setattr(module, "download", fake_download)
    monkeypatch.setattr(module, "sha256_of", lambda path: "a" * 64)
    release = {
        "version": "3.7.12",
        "windows_url": "https://example.test/Global-Exam-Bot-3.7.12.zip",
        "windows_sha256": "a" * 64,
    }
    path, installed = module.install_windows(release=release)

    assert installed is True
    assert path == str(tmp_path / "Global Exam Bot" / module.EXE_NAME)
    assert Path(path).read_bytes() == payload
    assert Path(path + ".version").read_text(encoding="utf-8").strip() == "3.7.12"
    assert not legacy.exists()


def test_gist_installer_windows_update_cleans_old_folders_and_files(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    legacy = tmp_path / "OrbitAutoPilot"
    make_exe(legacy / gist_installer.LEGACY_EXE, b"old" * 1024)
    (legacy / (gist_installer.LEGACY_EXE + ".version")).write_text(
        "3.7.11\n", encoding="utf-8"
    )
    (legacy / "settings.json").write_text("{}", encoding="utf-8")
    here = tmp_path / "Downloads"
    make_exe(here / gist_installer.EXE, b"old-download" * 200)
    (here / (gist_installer.EXE + ".previous")).write_bytes(b"old")
    payload = b"new-build" * 300

    def fake_download(url, destination, opener=None):
        return make_zip(destination, gist_installer.EXE, payload)

    monkeypatch.setattr(gist_installer, "download", fake_download)
    monkeypatch.setattr(gist_installer, "sha256_of", lambda path: "a" * 64)
    manifest = {
        "version": "3.7.12",
        "windows_url": "https://example.test/Global-Exam-Bot-3.7.12.zip",
        "windows_sha256": "a" * 64,
    }
    path, installed = gist_installer.install_windows(manifest, str(here))

    target = tmp_path / "Global Exam Bot" / gist_installer.EXE
    assert installed is True
    assert path == str(target)
    assert target.read_bytes() == payload
    assert Path(str(target) + ".version").read_text(encoding="utf-8").strip() == "3.7.12"
    assert not (legacy / gist_installer.LEGACY_EXE).exists()
    assert (legacy / "settings.json").is_file()
    assert not (here / gist_installer.EXE).exists()
    assert not (here / (gist_installer.EXE + ".previous")).exists()


def test_gist_installer_macos_copy_removes_old_bundle_and_backups(tmp_path, monkeypatch):
    source = make_app(tmp_path / "mounted", "Global Exam Bot.app", "3.7.12", "new")
    applications = tmp_path / "Applications"
    target = make_app(applications, "Global Exam Bot.app", "3.7.11", "old")
    legacy = make_app(applications, "OrbitAutoPilot.app", "3.4.8", "old")
    previous = Path(str(target) + ".previous")
    previous.mkdir()
    (previous / "marker.txt").write_text("older", encoding="utf-8")
    staging = Path(str(target) + ".new")
    staging.mkdir()
    (staging / "marker.txt").write_text("stale", encoding="utf-8")

    def fake_run(argv, *args, **kwargs):
        if argv and argv[0] == "ditto":
            shutil.copytree(argv[1], argv[2], dirs_exist_ok=True)
        return types.SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(gist_installer.subprocess, "run", fake_run)
    gist_installer._macos_copy(str(source), str(target))

    assert (target / "marker.txt").read_text(encoding="utf-8") == "new"
    assert not legacy.exists()
    assert not previous.exists()
    assert not staging.exists()
    assert sorted(os.listdir(applications)) == ["Global Exam Bot.app"]
