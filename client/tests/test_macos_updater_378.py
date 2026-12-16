"""macOS updater regression checks for the 3.7.8 helper script."""

import os
import plistlib
import subprocess

from client import launcher


def _make_app(base, version, marker):
    app = base / "OrbitAutoPilot.app"
    contents = app / "Contents"
    contents.mkdir(parents=True)
    (contents / "Info.plist").write_bytes(
        plistlib.dumps({"CFBundleShortVersionString": version})
    )
    binary = contents / "MacOS" / "OrbitAutoPilot"
    binary.parent.mkdir(parents=True)
    binary.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    binary.chmod(0o755)
    (app / "marker.txt").write_text(marker, encoding="utf-8")
    return app


def _shims(tmp_path, open_exit=0):
    shims = tmp_path / "bin"
    shims.mkdir(exist_ok=True)
    ditto = shims / "ditto"
    ditto.write_text(
        '#!/bin/sh\nrm -rf "$2"\ncp -R "$1" "$2"\n', encoding="utf-8"
    )
    ditto.chmod(0o755)
    open_shim = shims / "open"
    open_shim.write_text(f"#!/bin/sh\nexit {open_exit}\n", encoding="utf-8")
    open_shim.chmod(0o755)
    xattr = shims / "xattr"
    xattr.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    xattr.chmod(0o755)
    env = dict(os.environ)
    env["PATH"] = str(shims) + os.pathsep + env.get("PATH", "")
    return env


def _dead_pid():
    process = subprocess.Popen(["/bin/sh", "-c", "exit 0"])
    process.wait()
    return process.pid


def _run(tmp_path, version, marker, expected, *, relaunch, open_exit=0):
    installed = _make_app(tmp_path / "Applications", "3.7.7", "old")
    stage_base = tmp_path / "Staged"
    stage_base.mkdir()
    staged = _make_app(stage_base, version, marker)
    result = tmp_path / "result.json"
    workdir = tmp_path / "work"
    workdir.mkdir()
    script = launcher.build_helper_script(
        str(staged),
        str(installed),
        _dead_pid(),
        workdir=str(workdir),
        relaunch=relaunch,
        expected_version=expected,
        result_path=str(result),
    )
    helper = launcher.write_helper(script, workdir=str(workdir))
    completed = subprocess.run(
        ["/bin/sh", helper],
        env=_shims(tmp_path, open_exit=open_exit),
        capture_output=True,
        text=True,
        timeout=60,
    )
    return installed, workdir, result, completed


def test_helper_without_result_or_relaunch_is_valid_posix_and_installs(tmp_path):
    installed = _make_app(tmp_path / "Applications", "3.7.7", "old")
    staged = _make_app(tmp_path / "Staged", "3.7.8", "new")
    workdir = tmp_path / "work"
    script = launcher.build_helper_script(
        str(staged),
        str(installed),
        _dead_pid(),
        workdir=str(workdir),
        relaunch=False,
        expected_version="3.7.8",
    )
    helper = launcher.write_helper(script, workdir=str(workdir))
    syntax = subprocess.run(
        ["/bin/sh", "-n", helper], capture_output=True, text=True
    )
    assert syntax.returncode == 0, syntax.stderr
    completed = subprocess.run(
        ["/bin/sh", helper], env=_shims(tmp_path), capture_output=True, text=True
    )
    assert completed.returncode == 0, completed.stderr
    assert launcher.installed_version_at(str(installed)) == "3.7.8"
    assert (installed / "marker.txt").read_text() == "new"
    assert (installed.parent / "OrbitAutoPilot.app.previous" / "marker.txt").read_text() == "old"
    assert not [
        name
        for name in os.listdir(installed.parent)
        if name.startswith(".orbit-update.")
    ]


def test_helper_stages_beside_installed_app_before_swap(tmp_path):
    installed = _make_app(tmp_path / "Applications", "3.7.7", "old")
    staged = _make_app(tmp_path / "Staged", "3.7.8", "new")
    script = launcher.build_helper_script(
        str(staged),
        str(installed),
        _dead_pid(),
        relaunch=False,
        expected_version="3.7.8",
    )
    assert 'mktemp -d ' in script
    assert str(installed.parent) in script
    assert '/.orbit-update.XXXXXX' in script
    assert script.index("orbit_stage_app=") < script.index("mv \"$orbit_stage_app\"")


def test_helper_rejects_wrong_staged_version_and_keeps_old_app(tmp_path):
    installed, workdir, result, completed = _run(
        tmp_path, "3.7.6", "new", "3.7.8", relaunch=False
    )
    assert completed.returncode == 1
    assert launcher.installed_version_at(str(installed)) == "3.7.7"
    assert (installed / "marker.txt").read_text() == "old"
    saved = launcher.read_update_result(str(result))
    assert saved["status"] == "failed"
    assert saved["download_url"] == launcher.RELEASE_PAGE_URL
    assert not [
        name
        for name in os.listdir(installed.parent)
        if name.startswith(".orbit-update.")
    ]


def test_helper_open_failure_restores_previous_app_and_reports_failure(tmp_path):
    installed, workdir, result, completed = _run(
        tmp_path, "3.7.8", "new", "3.7.8", relaunch=True, open_exit=1
    )
    assert completed.returncode == 1
    assert launcher.installed_version_at(str(installed)) == "3.7.7"
    assert (installed / "marker.txt").read_text() == "old"
    saved = launcher.read_update_result(str(result))
    assert saved["status"] == "failed"
    assert "could not reopen" in saved["detail"]
    assert saved["download_url"] == launcher.RELEASE_PAGE_URL
    assert not [
        name
        for name in os.listdir(installed.parent)
        if name.startswith(".orbit-update.")
    ]


def test_helper_success_writes_result_and_previous_copy(tmp_path):
    installed, workdir, result, completed = _run(
        tmp_path, "3.7.8", "new", "3.7.8", relaunch=False
    )
    assert completed.returncode == 0, completed.stderr
    assert launcher.installed_version_at(str(installed)) == "3.7.8"
    assert (installed / "marker.txt").read_text() == "new"
    previous = installed.parent / (installed.name + ".previous")
    assert (previous / "marker.txt").read_text() == "old"
    saved = launcher.read_update_result(str(result))
    assert saved["status"] == "success"
    assert saved["version"] == "3.7.8"
