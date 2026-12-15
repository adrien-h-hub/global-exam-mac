"""Tests for the standalone launcher/installer at the repository root.

The window itself needs a display, so these tests cover the parts that do the
work: sizes, progress, download, digest check, extraction and install paths.
"""

import importlib.util
import io
import re
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def load_launcher():
    spec = importlib.util.spec_from_file_location("orbit_launcher_binary", ROOT / "launcher.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


launcher = load_launcher()


class FakeResponse:
    """Stand-in for urlopen: a known body and Content-Length."""

    def __init__(self, body, total=True):
        self.body = io.BytesIO(body)
        self.headers = {"Content-Length": str(len(body)) if total else ""}

    def read(self, size=-1):
        return self.body.read(size)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def test_human_size_reports_megabytes():
    assert launcher.human_size(72 * 1024 * 1024) == "72.0 MB"
    assert launcher.human_size(512) == "512 B"
    assert launcher.human_size(0) == ""


def test_percent_is_kept_between_zero_and_hundred():
    assert launcher.percent(5, 10) == 50.0
    assert launcher.percent(0, 0) == 0.0
    assert launcher.percent(20, 10) == 100.0


def test_report_range_maps_the_callback_into_the_step_window():
    seen = []
    launcher.report_range(lambda value, detail: seen.append(value), 6, 80)(50, 100)
    assert seen == [43.0]


def test_download_writes_the_file_and_reports_progress(tmp_path):
    seen = []
    target = tmp_path / "build.bin"
    launcher.download(
        "https://example.test/build.bin",
        str(target),
        lambda done, total: seen.append((done, total)),
        opener=lambda request: FakeResponse(b"x" * 4096),
    )
    assert target.stat().st_size == 4096
    assert seen == [(4096, 4096)]


def make_zip(path, payload=b"y" * 64):
    with zipfile.ZipFile(path, "w") as bundle:
        bundle.writestr(launcher.EXE_NAME, payload)
    return path


def test_extract_exe_writes_the_exe_from_the_zip(tmp_path):
    archive = make_zip(tmp_path / "app.zip")
    seen = []
    exe = launcher.extract_exe(
        str(archive), str(tmp_path), lambda done, total: seen.append((done, total))
    )
    assert Path(exe).read_bytes() == b"y" * 64
    assert seen == [(64, 64)]


def test_extract_exe_rejects_a_zip_without_the_exe(tmp_path):
    archive = tmp_path / "other.zip"
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr("readme.txt", "hello")
    with pytest.raises(launcher.InstallError):
        launcher.extract_exe(str(archive), str(tmp_path))


def test_windows_exe_finds_an_installed_copy(tmp_path):
    exe = tmp_path / launcher.EXE_NAME
    exe.write_bytes(b"z" * 2048)
    assert launcher.windows_exe(str(tmp_path)) == str(exe)


def test_windows_exe_ignores_a_tiny_file(tmp_path):
    (tmp_path / launcher.EXE_NAME).write_bytes(b"z" * 10)
    assert launcher.windows_exe(str(tmp_path)) is None


def test_install_windows_opens_an_installed_copy_without_downloading(tmp_path):
    exe = tmp_path / launcher.EXE_NAME
    exe.write_bytes(b"z" * 2048)
    opened = []
    path, installed = launcher.install_windows(
        folder=str(tmp_path), opener=lambda request: opened.append(request)
    )
    assert path == str(exe)
    assert installed is False
    assert opened == []


def test_install_windows_deletes_a_damaged_download(tmp_path, monkeypatch):
    monkeypatch.setattr(launcher, "windows_install_dir", lambda environ=None: str(tmp_path))
    monkeypatch.setattr(
        launcher,
        "download",
        lambda url, destination, on_progress=None, opener=None: Path(destination).write_bytes(b"bad"),
    )
    with pytest.raises(launcher.InstallError):
        launcher.install_windows()
    assert not (
        tmp_path / (launcher.DOWNLOAD_PREFIX + "-" + launcher.FALLBACK_VERSION + ".zip")
    ).exists()


def test_macos_target_dir_falls_back_to_the_home_folder(monkeypatch, tmp_path):
    monkeypatch.setattr(launcher.os.path, "expanduser", lambda path: str(tmp_path) + path[1:])
    target = launcher.macos_target_dir(iswritable=lambda path, mode: False)
    assert target == str(tmp_path / "Applications")
    assert Path(target).is_dir()


def test_macos_target_dir_uses_applications_when_it_is_writable():
    assert launcher.macos_target_dir(iswritable=lambda path, mode: True) == "/Applications"


def test_detect_language_reads_the_system_locale():
    assert launcher.detect_language("fr_FR.UTF-8") == "fr"
    assert launcher.detect_language("en_US.UTF-8") == "en"
    assert launcher.detect_language("") == "en"
    assert set(launcher.STRINGS) == {"en", "fr"}


def test_attach_parent_console_does_nothing_off_windows(monkeypatch):
    monkeypatch.setattr(launcher.platform, "system", lambda: "Linux")
    assert launcher.attach_parent_console() is False


def test_every_stage_has_a_status_and_a_detail_line():
    for language, strings in launcher.STRINGS.items():
        for stage in ("download", "check", "install", "copy", "start"):
            assert strings["stage_" + stage], (language, stage)
            assert strings["detail_" + stage], (language, stage)


def test_the_installer_strings_exist_in_both_languages():
    for language, strings in launcher.STRINGS.items():
        assert strings["title"] and strings["failed"], language
        assert launcher.VERSION in strings["version"], language


def test_appearance_follows_the_system_and_the_override():
    assert launcher.detect_appearance("Windows", {}, lambda system: "dark") == "dark"
    assert launcher.detect_appearance("Windows", {}, lambda system: None) == "light"
    assert launcher.detect_appearance("Darwin", {}, lambda system: "light") == "light"
    assert (
        launcher.detect_appearance("Windows", {"ORBIT_LAUNCHER_APPEARANCE": "Dark"}, lambda s: "light")
        == "dark"
    )
    assert launcher.detect_appearance("Windows", {"ORBIT_LAUNCHER_APPEARANCE": "blue"}, lambda s: "dark") == "dark"


def test_platform_label_names_the_two_supported_systems():
    assert launcher.platform_label("Windows") == "Windows"
    assert launcher.platform_label("Darwin") == "macOS"


def test_parse_release_manifest_reads_a_published_build():
    import json

    release = launcher.parse_release_manifest(
        json.dumps(
            {
                "version": "3.6.0",
                "macos_url": "https://example.test/Orbit-3.6.0.dmg",
                "sha256": "a" * 64,
                "windows_url": "https://example.test/Orbit-3.6.0.zip",
                "windows_sha256": "b" * 64,
            }
        )
    )
    assert release["version"] == "3.6.0"
    assert release["macos_url"].endswith(".dmg")
    assert release["windows_sha256"] == "b" * 64


def test_parse_release_manifest_refuses_an_insecure_url():
    import json

    with pytest.raises(launcher.InstallError):
        launcher.parse_release_manifest(
            json.dumps(
                {
                    "version": "3.6.0",
                    "macos_url": "http://example.test/Orbit-3.6.0.dmg",
                    "sha256": "a" * 64,
                }
            )
        )


def test_resolve_release_skips_a_release_without_a_manifest():
    import json

    seen = []
    manifest = json.dumps(
        {
            "version": "3.6.0",
            "macos_url": "https://example.test/Orbit-3.6.0.dmg",
            "sha256": "a" * 64,
            "windows_url": "https://example.test/Orbit-3.6.0.zip",
            "windows_sha256": "b" * 64,
        }
    ).encode()
    releases = [
        {
            "tag_name": "launcher-mac-windows-v3.5",
            "draft": False,
            "prerelease": False,
            "assets": [{"name": "OrbitAutoPilotLauncher.exe"}],
        },
        {
            "tag_name": "v3.6.0",
            "draft": False,
            "prerelease": False,
            "assets": [
                {
                    "name": "manifest.json",
                    "browser_download_url": "https://example.test/manifest.json",
                }
            ],
        },
    ]

    def opener(request):
        seen.append(request.full_url)
        return FakeResponse(manifest if request.full_url.endswith("manifest.json") else json.dumps(releases).encode())

    release = launcher.resolve_release(opener=opener)
    assert release["version"] == "3.6.0"
    assert seen == [launcher.RELEASES_API, "https://example.test/manifest.json"]


def test_version_is_newer_compares_numeric_parts():
    assert launcher.version_is_newer("3.5.7", "3.5.6")
    assert launcher.version_is_newer("3.5.7", "")
    assert launcher.version_is_newer("3.10.0", "3.9.9")
    assert not launcher.version_is_newer("3.5.6", "3.5.6")
    assert not launcher.version_is_newer("3.5.6", "3.5.7")


def test_windows_version_sidecar_is_read_and_written(tmp_path):
    exe = tmp_path / launcher.EXE_NAME
    exe.write_bytes(b"z" * 2048)
    assert launcher.windows_installed_version(str(exe)) == ""
    launcher.write_version_sidecar(str(exe), "3.5.7")
    assert launcher.windows_installed_version(str(exe)) == "3.5.7"


def test_install_windows_upgrades_an_old_installed_copy(tmp_path, monkeypatch):
    exe = tmp_path / launcher.EXE_NAME
    exe.write_bytes(b"z" * 2048)
    launcher.write_version_sidecar(str(exe), "3.4.8")
    downloaded = []

    def fake_download(url, destination, on_progress=None, opener=None):
        downloaded.append(url)
        return str(make_zip(Path(destination)))

    monkeypatch.setattr(launcher, "download", fake_download)
    monkeypatch.setattr(launcher, "sha256_of", lambda path: "a" * 64)
    release = {
        "version": "3.5.7",
        "windows_url": "https://example.test/Orbit-3.5.7.zip",
        "windows_sha256": "a" * 64,
    }
    path, installed = launcher.install_windows(folder=str(tmp_path), release=release)
    assert path == str(exe)
    assert installed is True
    assert downloaded == [release["windows_url"]]
    assert launcher.windows_installed_version(str(exe)) == "3.5.7"


def test_install_windows_keeps_a_current_installed_copy(tmp_path, monkeypatch):
    exe = tmp_path / launcher.EXE_NAME
    exe.write_bytes(b"z" * 2048)
    launcher.write_version_sidecar(str(exe), "3.5.7")
    monkeypatch.setattr(
        launcher,
        "download",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("must not download")),
    )
    release = {
        "version": "3.5.7",
        "windows_url": "https://example.test/Orbit-3.5.7.zip",
        "windows_sha256": "a" * 64,
    }
    path, installed = launcher.install_windows(folder=str(tmp_path), release=release)
    assert path == str(exe)
    assert installed is False


def test_macos_installed_version_reads_info_plist(tmp_path):
    import plistlib

    app = tmp_path / launcher.MAC_APP_NAME
    contents = app / "Contents"
    contents.mkdir(parents=True)
    with open(contents / "Info.plist", "wb") as handle:
        plistlib.dump({"CFBundleShortVersionString": "3.5.7"}, handle)
    assert launcher.macos_installed_version(str(app)) == "3.5.7"
    assert launcher.macos_installed_version(str(tmp_path / "missing.app")) == ""


def test_pinned_fallbacks_are_sha256_checked():
    for digest in (launcher.ZIP_SHA256, launcher.MAC_SHA256):
        assert re.fullmatch(r"[0-9a-f]{64}", digest), digest


def test_macos_version_support_starts_at_big_sur():
    assert launcher.macos_version("14.6.1") == (14, 6)
    assert launcher.macos_version("unknown") == (0, 0)
    assert launcher.macos_supported("11.0") is True
    assert launcher.macos_supported("10.15.7") is False
    assert launcher.macos_supported("10.13") is False
    # An unreadable version must not block the installer on a real Mac.
    assert launcher.macos_supported("") is True


def test_install_windows_uses_the_release_manifest(tmp_path, monkeypatch):
    monkeypatch.setattr(launcher, "windows_install_dir", lambda environ=None: str(tmp_path))
    seen = {}

    def fake_download(url, destination, on_progress=None, opener=None):
        seen["url"] = url
        seen["destination"] = destination
        return str(make_zip(Path(destination)))

    monkeypatch.setattr(launcher, "download", fake_download)
    monkeypatch.setattr(launcher, "sha256_of", lambda path: "a" * 64)
    release = {
        "version": "9.9.9",
        "windows_url": "https://example.test/Orbit-9.9.9.zip",
        "windows_sha256": "a" * 64,
    }
    exe, installed = launcher.install_windows(release=release)
    assert seen["url"] == release["windows_url"]
    assert Path(seen["destination"]).name == "Global-Exam-Bot-9.9.9.zip"
    assert installed is True
    assert Path(exe).is_file()


def test_install_windows_reports_the_three_stages(tmp_path, monkeypatch):
    monkeypatch.setattr(launcher, "windows_install_dir", lambda environ=None: str(tmp_path))
    monkeypatch.setattr(
        launcher,
        "download",
        lambda url, destination, on_progress=None, opener=None: make_zip(Path(destination)),
    )
    monkeypatch.setattr(launcher, "sha256_of", lambda path: launcher.ZIP_SHA256)
    stages = []
    exe, installed = launcher.install_windows(on_stage=stages.append)
    assert stages == ["download", "check", "install"]
    assert installed is True
    assert Path(exe).is_file()
    assert not (
        tmp_path / (launcher.DOWNLOAD_PREFIX + "-" + launcher.FALLBACK_VERSION + ".zip")
    ).exists()
