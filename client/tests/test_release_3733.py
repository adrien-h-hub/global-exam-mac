"""Tests for 3.7.33: the Mac app updates itself like the Windows build.

The macOS app already reads the GitHub release manifest, offers the same
"Update now" / "Later" popup and installs the DMG with a detached helper. This
release closes the remaining gaps with Windows:

* an app opened from the DMG, Downloads or a translocated path installs itself
  in /Applications (or ~/Applications) and restarts from there, like the
  Windows relocation;
* the Mac helper verifies that the relaunched app stays alive and restores the
  previous bundle when the new build exits during startup, like the Windows
  helper;
* Windows update code and the update popup stay unchanged.
"""

import os
import plistlib
import subprocess
from pathlib import Path

from client import launcher
from client.orbit import i18n

ROOT = Path(__file__).resolve().parents[2]


def make_app(base, version, marker, name="Global Exam Bot.app"):
    app = Path(base) / name
    contents = app / "Contents"
    (contents / "MacOS").mkdir(parents=True, exist_ok=True)
    (contents / "Info.plist").write_bytes(
        plistlib.dumps({"CFBundleShortVersionString": version})
    )
    binary = contents / "MacOS" / "Global Exam Bot"
    binary.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    binary.chmod(0o755)
    (app / "marker.txt").write_text(marker, encoding="utf-8")
    return app


def macos_shims(tmp_path, *, running=True):
    """Executable ditto/xattr/open/ps shims; state stays in real files."""
    shims = tmp_path / "bin"
    shims.mkdir(exist_ok=True)
    ditto = shims / "ditto"
    ditto.write_text('#!/bin/sh\nrm -rf "$2"\ncp -R "$1" "$2"\n', encoding="utf-8")
    ditto.chmod(0o755)
    xattr = shims / "xattr"
    xattr.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    xattr.chmod(0o755)
    opened = tmp_path / "opened.txt"
    open_shim = shims / "open"
    open_shim.write_text(
        f'#!/bin/sh\necho "$1" >> "{opened}"\nexit 0\n', encoding="utf-8"
    )
    open_shim.chmod(0o755)
    if running:
        ps_body = (
            "#!/bin/sh\n"
            f'if [ -f "{opened}" ]; then while IFS= read -r app; do '
            'echo "$app/Contents/MacOS/Global Exam Bot"; done < "'
            f'{opened}"; fi\n'
            "exit 0\n"
        )
    else:
        ps_body = "#!/bin/sh\nexit 0\n"
    ps = shims / "ps"
    ps.write_text(ps_body, encoding="utf-8")
    ps.chmod(0o755)
    env = dict(os.environ)
    env["PATH"] = str(shims) + os.pathsep + env.get("PATH", "")
    return env, opened


def shim_runner(tmp_path):
    """Run ditto/xattr through the macOS shims on any test host."""
    env, opened = macos_shims(tmp_path)
    return (lambda argv, **kwargs: subprocess.run(argv, **kwargs, env=env)), opened


def dead_pid():
    process = subprocess.Popen(["/bin/true"])
    process.wait()
    return process.pid


# -- startup relocation ----------------------------------------------------
def test_macos_app_opened_from_downloads_installs_itself_in_applications(tmp_path):
    runner, _opened = shim_runner(tmp_path)
    home = tmp_path
    applications = tmp_path / "Applications"
    applications.mkdir(parents=True)
    source = make_app(tmp_path / "Downloads", "3.7.33", "downloaded")
    spawned = []

    target = launcher.relocate_macos_install(
        running_app=str(source),
        home=str(home),
        runner=runner,
        spawn=lambda argv, **kwargs: spawned.append((argv, kwargs)),
    )

    installed = applications / "Global Exam Bot.app"
    assert target == str(installed)
    assert installed.is_dir()
    assert (installed / "marker.txt").read_text() == "downloaded"
    assert launcher.installed_version_at(str(installed)) == "3.7.33"
    assert not (applications / "Global Exam Bot.app.new").exists()
    assert not (applications / "Global Exam Bot.app.previous").exists()
    assert spawned and spawned[0][0] == ["open", "-n", str(installed)]
    assert spawned[0][1]["start_new_session"] is True
    assert spawned[0][1]["stdout"] is subprocess.DEVNULL
    assert spawned[0][1]["stderr"] is subprocess.DEVNULL


def test_macos_relocation_replaces_old_applications_copy_and_removes_old_bundles(
    tmp_path,
):
    runner, _opened = shim_runner(tmp_path)
    home = tmp_path
    applications = tmp_path / "Applications"
    applications.mkdir(parents=True)
    old = make_app(applications, "3.7.32", "old")
    legacy = make_app(applications, "3.7.31", "legacy", name="OrbitAutoPilot.app")
    source = make_app(tmp_path / "Downloads", "3.7.33", "new")
    spawned = []

    target = launcher.relocate_macos_install(
        running_app=str(source),
        home=str(home),
        runner=runner,
        spawn=lambda argv, **kwargs: spawned.append(argv),
    )

    installed = applications / "Global Exam Bot.app"
    assert target == str(installed)
    assert (installed / "marker.txt").read_text() == "new"
    assert launcher.installed_version_at(str(installed)) == "3.7.33"
    assert old.is_dir()
    assert not legacy.exists()
    assert spawned == [["open", "-n", str(installed)]]


def test_macos_relocation_keeps_a_newer_applications_copy_and_opens_it(tmp_path):
    runner, _opened = shim_runner(tmp_path)
    home = tmp_path
    applications = tmp_path / "Applications"
    applications.mkdir(parents=True)
    installed = make_app(applications, "3.8.0", "newer")
    source = make_app(tmp_path / "Downloads", "3.7.33", "older")
    spawned = []

    target = launcher.relocate_macos_install(
        running_app=str(source),
        home=str(home),
        runner=runner,
        spawn=lambda argv, **kwargs: spawned.append(argv),
    )

    assert target == str(installed)
    assert (installed / "marker.txt").read_text() == "newer"
    assert spawned == [["open", "-n", str(installed)]]


def test_macos_relocation_skips_an_app_already_in_a_permanent_applications_folder(
    tmp_path,
):
    runner, _opened = shim_runner(tmp_path)
    home = tmp_path / "home"
    per_user = home / "Applications"
    per_user.mkdir(parents=True)
    user_app = make_app(per_user, "3.7.33", "user")
    spawned = []

    assert launcher.macos_canonical_install_dirs(home=str(home)) == [
        "/Applications",
        str(per_user),
    ]
    assert (
        launcher.relocate_macos_install(
            running_app=str(user_app),
            home=str(home),
            runner=runner,
            spawn=lambda argv, **kwargs: spawned.append(argv),
        )
        is None
    )
    assert spawned == []
    assert (user_app / "marker.txt").read_text() == "user"


def test_macos_relocation_uses_user_applications_when_system_folder_is_missing(tmp_path):
    runner, _opened = shim_runner(tmp_path)
    home = tmp_path
    source = make_app(tmp_path / "Downloads", "3.7.33", "downloaded")
    spawned = []

    target = launcher.relocate_macos_install(
        running_app=str(source),
        home=str(home),
        runner=runner,
        spawn=lambda argv, **kwargs: spawned.append(argv),
    )

    per_user_app = home / "Applications" / "Global Exam Bot.app"
    assert target == str(per_user_app)
    assert (per_user_app / "marker.txt").read_text() == "downloaded"
    assert spawned == [["open", "-n", str(per_user_app)]]


def test_macos_relocation_keeps_the_old_app_when_the_copy_fails(tmp_path):
    home = tmp_path
    applications = tmp_path / "Applications"
    applications.mkdir(parents=True)
    installed = make_app(applications, "3.7.32", "old")
    source = make_app(tmp_path / "Downloads", "3.7.33", "new")
    spawned = []

    def failing_runner(argv, **kwargs):
        return subprocess.CompletedProcess(argv, 1, "", "ditto failed")

    assert (
        launcher.relocate_macos_install(
            running_app=str(source),
            home=str(home),
            runner=failing_runner,
            spawn=lambda argv, **kwargs: spawned.append(argv),
        )
        is None
    )
    assert (installed / "marker.txt").read_text() == "old"
    assert launcher.installed_version_at(str(installed)) == "3.7.32"
    assert not (applications / "Global Exam Bot.app.new").exists()
    assert spawned == []


def test_app_startup_relocates_macos_builds_before_the_window_opens():
    source = (ROOT / "client" / "app.py").read_text(encoding="utf-8")
    assert "relocate_macos_install" in source
    assert "if relocate_macos_install(running_app=running_app_path()):" in source
    assert source.index(
        "relocate_macos_install(running_app=running_app_path())"
    ) < source.index("lock = keepalive.SingleInstanceLock()")


# -- update helper relaunch check -----------------------------------------
def run_helper(tmp_path, *, running, version="3.7.33"):
    applications = tmp_path / "Applications"
    source = make_app(tmp_path / "Downloads", "3.7.33", "new")
    installed = make_app(applications, "3.7.32", "old")
    result = tmp_path / "result.json"
    workdir = tmp_path / "work"
    workdir.mkdir()
    env, opened = macos_shims(tmp_path, running=running)
    script = launcher.build_helper_script(
        str(source),
        str(installed),
        dead_pid(),
        workdir=str(workdir),
        relaunch=True,
        expected_version=version,
        result_path=str(result),
    )
    helper = launcher.write_helper(script, workdir=str(workdir))
    completed = subprocess.run(
        ["/bin/sh", helper], env=env, capture_output=True, text=True, timeout=120
    )
    return installed, result, completed, opened, script


def test_macos_helper_reports_success_when_the_new_app_stays_running(tmp_path):
    installed, result, completed, opened, script = run_helper(tmp_path, running=True)
    assert completed.returncode == 0, completed.stderr
    assert launcher.installed_version_at(str(installed)) == "3.7.33"
    assert (installed / "marker.txt").read_text() == "new"
    saved = launcher.read_update_result(str(result))
    assert saved["status"] == "success"
    assert saved["version"] == "3.7.33"
    assert str(installed) in opened.read_text()
    assert "ps -axo command=" in script
    assert "grep -F" in script
    assert "/Contents/MacOS/" in script


def test_macos_helper_restores_previous_app_when_the_new_app_exits_at_startup(
    tmp_path,
):
    installed, result, completed, opened, script = run_helper(tmp_path, running=False)
    assert completed.returncode == 1
    assert launcher.installed_version_at(str(installed)) == "3.7.32"
    assert (installed / "marker.txt").read_text() == "old"
    saved = launcher.read_update_result(str(result))
    assert saved["status"] == "failed"
    assert "exited during startup" in saved["detail"]
    assert saved["download_url"] == launcher.RELEASE_PAGE_URL
    assert not (installed.parent / "Global Exam Bot.app.previous").exists()
    assert not [
        name
        for name in os.listdir(installed.parent)
        if name.startswith(".orbit-update.")
    ]
    # The helper opened the new build, then reopened the restored old build.
    opened_lines = opened.read_text().splitlines()
    assert len(opened_lines) == 2
    assert "exited during startup" in script


# -- parity and kept behaviour --------------------------------------------
def test_macos_update_uses_the_release_manifest_and_the_same_popup():
    manifest_url = launcher.default_manifest_url(is_windows=False, override="")
    assert manifest_url == (
        "https://github.com/adrien-h-hub/global-exam-mac/"
        "releases/latest/download/manifest.json"
    )
    assert launcher.candidate_manifest_urls(is_windows=False)[0] == manifest_url
    # Stable releases with both artifacts offer the DMG on macOS.
    release = launcher.parse_manifest(
        {
            "version": "3.8.0",
            "macos_url": "https://example.test/Global-Exam-Bot-3.8.0-macOS.dmg",
            "sha256": "a" * 64,
            "windows_url": "https://example.test/Global-Exam-Bot-3.8.0-windows-x64.zip",
            "windows_sha256": "b" * 64,
        }
    )
    url, digest = launcher.artifact_for(release, is_windows=False)
    assert url.endswith("Global-Exam-Bot-3.8.0-macOS.dmg")
    assert digest == "a" * 64
    # The popup never installs silently: it offers these two choices.
    assert i18n.translate("fr", "update.prompt.now") == "Mettre à jour maintenant"
    assert i18n.translate("fr", "update.prompt.later") == "Plus tard"
    assert i18n.translate("en", "update.prompt.now") == "Update now"
    assert i18n.translate("en", "update.prompt.later") == "Later"


def test_windows_update_helpers_stay_in_place():
    source = (ROOT / "client" / "launcher.py").read_text(encoding="utf-8")
    assert "def build_windows_helper_script(" in source
    assert "def relocate_windows_install(" in source
    assert "def build_windows_uninstall_script(" in source
    assert "function Wait-OrbitFileUnlocked {" in source
    assert "Repair-OrbitLaunchLinks" in source
    script = launcher.build_windows_helper_script(
        r"C:\tmp\Global Exam Bot.exe",
        r"C:\Apps\Global Exam Bot.exe",
        4242,
        workdir=r"C:\tmp\orbit-update",
    )
    assert "Repair-OrbitLaunchLinks" in script
    assert "Remove-OrbitObsolete" in script
    assert "ps -axo command=" not in script


def test_release_3733_docs_and_kept_features():
    version = (ROOT / "client" / "VERSION").read_text(encoding="utf-8").strip()
    assert version == "3.7.39"
    notes = (ROOT / "RELEASE_NOTES.md").read_text(encoding="utf-8")
    assert "## 3.7.33" in notes
    section = notes.split("## 3.7.33", 1)[1].split("\n## ", 1)[0]
    assert "### Français" in section
    assert "### English" in section
    assert "Global-Exam-Bot-3.7.33-windows-x64.zip" in section
    assert "Global-Exam-Bot-3.7.33-macOS.dmg" in section
    assert "3.7.32" in section
    assert "/Applications" in section
    assert "## 3.7.32" in notes
    security = (ROOT / "SECURITY.md").read_text(encoding="utf-8")
    assert "Current release: 3.7.39" in security
    for name in ("README.md", "README.fr.md", "CONTRACTS.md", "requirements.txt"):
        text = (ROOT / name).read_text(encoding="utf-8")
        assert "3.7.39" in text
    migrations = list((ROOT / "supabase" / "migrations").glob("*.sql"))
    assert not any("3733" in item.name for item in migrations)
    # 3.7.32 skip-as-wrong, 3.7.31 no-self-stop, 3.7.30 matching stay in place.
    engine_source = (ROOT / "client" / "orbit" / "engine.py").read_text(
        encoding="utf-8"
    )
    assert "def note_wrong_answer" in engine_source
    assert "async def _log_batch_stop" in engine_source
    assert "async def solve_matching_answers" in engine_source
