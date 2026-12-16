"""Regression tests for review items 1-4 (updater, setup and release hygiene)."""

import importlib.util
import io
import json
import zipfile
from pathlib import Path

import pytest

from client import launcher
from scripts import build_windows, gist_installer

ROOT = Path(__file__).resolve().parents[2]


def load_root_launcher():
    spec = importlib.util.spec_from_file_location(
        "orbit_root_launcher_376", ROOT / "launcher.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_macos_helper_writes_result_on_backup_failure_and_checks_open():
    script = launcher.build_helper_script(
        "/tmp/staged/App.app",
        "/Applications/App.app",
        4242,
        result_path="/tmp/result.json",
    )
    assert "trap orbit_exit_trap EXIT" in script
    assert "the helper stopped before finishing" in script
    assert "if open " in script
    assert "the new version is installed but could not reopen" in script


def test_windows_helper_and_rollback_copy_the_version_sidecar():
    helper = launcher.build_windows_helper_script(
        r"C:\tmp\Global Exam Bot.exe",
        r"C:\Apps\Global Exam Bot.exe",
        7,
        expected_version="3.7.6",
    )
    assert "Global Exam Bot.exe.version" in helper
    assert "Global Exam Bot.exe.previous.version" in helper
    assert helper.count("Global Exam Bot.exe.previous.version") >= 3
    rollback = launcher.build_windows_rollback_script(
        r"C:\Apps\Global Exam Bot.exe.previous",
        r"C:\Apps\Global Exam Bot.exe",
        7,
    )
    assert "Copy-Item -LiteralPath 'C:\\Apps\\Global Exam Bot.exe.previous.version'" in rollback
    assert "Destination 'C:\\Apps\\Global Exam Bot.exe.version'" in rollback


def test_build_windows_writes_sidecar_and_workflow_zips_it():
    sidecar = build_windows.write_version_sidecar(
        ROOT / "build-test" / "Global Exam Bot.exe", "3.7.6"
    )
    try:
        assert sidecar.name == "Global Exam Bot.exe.version"
        assert sidecar.read_text(encoding="ascii") == "3.7.6\n"
    finally:
        if sidecar.exists():
            sidecar.unlink()
        sidecar.parent.rmdir()
    workflow = (ROOT / ".github" / "workflows" / "build-releases.yml").read_text(
        encoding="utf-8"
    )
    assert 'dist/Global Exam Bot.exe.version' in workflow
    assert "Compress-Archive -Path \"dist/Global Exam Bot.exe\"" in workflow


def test_workflow_permissions_lint_and_macos_runner():
    workflow = (ROOT / ".github" / "workflows" / "build-releases.yml").read_text(
        encoding="utf-8"
    )
    assert "\npermissions:\n  contents: write" not in workflow
    assert workflow.count("contents: write") == 2
    assert "ruff check client scripts main.py launcher.py --select E9,F --no-cache" in workflow
    assert "runs-on: macos-15-intel\n    timeout-minutes: 30" not in workflow
    assert "runs-on: macos-26\n    timeout-minutes: 30" in workflow


def test_root_launcher_version_comes_from_client_version_file():
    root = load_root_launcher()
    expected = (ROOT / "client" / "VERSION").read_text(encoding="utf-8").strip()
    assert root.APP_VERSION == expected
    source = (ROOT / "launcher.py").read_text(encoding="utf-8")
    assert "APP_VERSION = _read_app_version()" in source
    assert 'APP_VERSION = "3.' not in source


def test_root_launcher_rejects_missing_platform_artifact_instead_of_pinned(tmp_path, monkeypatch):
    root = load_root_launcher()
    root.download = lambda *args, **kwargs: pytest.fail("must not download pinned build")
    mac_only = {
        "version": "9.9.9",
        "macos_url": "https://example.test/app.dmg",
        "sha256": "a" * 64,
        "windows_url": "",
        "windows_sha256": "",
    }
    with pytest.raises(root.InstallError, match="not available"):
        root.install_windows(folder=str(tmp_path), release=mac_only)
    win_no_digest = {
        "version": "9.9.9",
        "macos_url": "",
        "sha256": "a" * 64,
        "windows_url": "https://example.test/app.zip",
        "windows_sha256": "",
    }
    with pytest.raises(root.InstallError, match="not available"):
        root.install_windows(folder=str(tmp_path), release=win_no_digest)
    win_only = {
        "version": "9.9.9",
        "macos_url": "",
        "sha256": "",
        "windows_url": "https://example.test/app.zip",
        "windows_sha256": "b" * 64,
    }
    monkeypatch.setattr(root, "macos_app_path", lambda: None)
    with pytest.raises(root.InstallError, match="not available"):
        root.install_macos(
            target_dir=str(tmp_path), opener=pytest.fail, release=win_only
        )


def test_root_launcher_parse_does_not_use_macos_digest_for_windows():
    root = load_root_launcher()
    release = root.parse_release_manifest(
        json.dumps(
            {
                "version": "9.9.9",
                "macos_url": "https://example.test/app.dmg",
                "sha256": "a" * 64,
                "windows_url": "https://example.test/app.zip",
            }
        )
    )
    assert release["windows_sha256"] == ""


def test_root_launcher_download_has_timeout_and_atomic_replace_permission_error(
    tmp_path, monkeypatch
):
    root = load_root_launcher()
    seen = {}

    class Response(io.BytesIO):
        headers = {}

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    def opener(request, timeout=None):
        seen["timeout"] = timeout
        return Response(b"x")

    root.download("https://example.test/a.zip", str(tmp_path / "a"), opener=opener)
    assert seen["timeout"] == root.DOWNLOAD_TIMEOUT
    assert root.DOWNLOAD_TIMEOUT > 0

    archive = tmp_path / "app.zip"
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr("Global Exam Bot.exe", b"binary")
    monkeypatch.setattr(root, "windows_install_dir", lambda environ=None: str(tmp_path))
    monkeypatch.setattr(root, "windows_exe", lambda folder=None: None)

    def fake_download(url, dest, *args, **kwargs):
        Path(dest).write_bytes(archive.read_bytes())
        return dest

    monkeypatch.setattr(root, "download", fake_download)
    monkeypatch.setattr(root, "sha256_of", lambda path: "b" * 64)

    def refuse_replace(source, target):
        raise PermissionError("file is in use")

    monkeypatch.setattr(root.os, "replace", refuse_replace)
    release = {
        "version": "9.9.9",
        "windows_url": "https://example.test/app.zip",
        "windows_sha256": "b" * 64,
    }
    with pytest.raises(root.InstallError, match="Setup again"):
        root.install_windows(folder=str(tmp_path), release=release)
    assert not (tmp_path / (root.EXE_NAME + ".new")).exists()


def test_gist_installer_does_not_fallback_to_wrong_windows_digest():
    manifest = {
        "version": "9.9.9",
        "macos_url": "https://example.test/app.dmg",
        "sha256": "a" * 64,
        "windows_url": "https://example.test/app.zip",
    }
    with pytest.raises(RuntimeError, match="not available for this platform yet"):
        gist_installer._validate_release(manifest, "windows")
    with pytest.raises(RuntimeError, match="not available for this platform yet"):
        gist_installer._validate_release(
            {
                "version": "9.9.9",
                "macos_url": "",
                "sha256": "a" * 64,
            },
            "macos",
        )


def test_gist_installer_download_sets_a_timeout(monkeypatch, tmp_path):
    seen = {}

    def opener(request, timeout=None):
        seen["timeout"] = timeout
        return io.BytesIO(b"payload")

    destination = tmp_path / "archive.zip"
    gist_installer.download("https://example.test/a.zip", str(destination), opener=opener)
    assert destination.read_bytes() == b"payload"
    assert seen["timeout"] == 180
