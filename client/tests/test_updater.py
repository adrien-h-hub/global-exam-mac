import hashlib
import os
import stat
import zipfile

import pytest

from client import launcher

DIGEST = "a" * 64
MANIFEST = {
    "version": "3.5.0",
    "macos_url": "https://github.com/o/r/releases/download/v3.5.0/OrbitAutoPilot-3.5.0-universal2.dmg",
    "sha256": DIGEST,
}


def test_parse_manifest_accepts_a_valid_manifest():
    parsed = launcher.parse_manifest(dict(MANIFEST))
    assert parsed["version"] == "3.5.0"
    assert parsed["sha256"] == DIGEST
    assert parsed["macos_url"].startswith("https://")


def test_parse_manifest_accepts_json_text_and_bytes():
    import json

    text = json.dumps(MANIFEST)
    assert launcher.parse_manifest(text)["version"] == "3.5.0"
    assert launcher.parse_manifest(text.encode())["version"] == "3.5.0"


@pytest.mark.parametrize(
    "mutation, message",
    [
        ({"version": ""}, "version"),
        ({"version": "latest"}, "version"),
        ({"macos_url": "http://insecure/x.dmg"}, "macos_url"),
        ({"macos_url": ""}, "macos_url"),
        ({"sha256": "abc"}, "sha256"),
        ({"sha256": ""}, "sha256"),
    ],
)
def test_parse_manifest_rejects_bad_fields(mutation, message):
    broken = dict(MANIFEST)
    broken.update(mutation)
    with pytest.raises(launcher.UpdateError, match=message):
        launcher.parse_manifest(broken)


def test_parse_manifest_rejects_broken_json_and_non_objects():
    with pytest.raises(launcher.UpdateError, match="JSON"):
        launcher.parse_manifest("{nope")
    with pytest.raises(launcher.UpdateError, match="objet"):
        launcher.parse_manifest(["not", "a", "dict"])


def test_parse_manifest_normalises_the_digest():
    manifest = dict(MANIFEST, sha256=DIGEST.upper())
    assert launcher.parse_manifest(manifest)["sha256"] == DIGEST


def test_version_ordering():
    assert launcher.version_key("3.4.10") > launcher.version_key("3.4.9")
    assert launcher.version_key("v3.4.8") == ((3, 4, 8), 1)
    assert launcher.version_key(None) == ((0,), 1)
    assert launcher.is_newer("3.5.0", "3.4.8")
    assert not launcher.is_newer("3.4.8", "3.4.8")
    assert not launcher.is_newer("3.4.1", "3.4.8")
    assert launcher.is_newer("3.6.0-beta.1", "3.5.0")
    assert not launcher.is_newer("3.6.0-beta.1", "3.6.0")
    assert launcher.is_newer("3.6.0", "3.6.0-beta.1")
    assert launcher.is_newer("3.6.0-rc.1", "3.6.0-beta.2")


def test_sha256_of_matches_hashlib(tmp_path):
    path = tmp_path / "artifact.dmg"
    path.write_bytes(b"orbit" * 1000)
    assert launcher.sha256_of(path) == hashlib.sha256(path.read_bytes()).hexdigest()


def test_verify_checksum_accepts_a_match(tmp_path):
    path = tmp_path / "artifact.dmg"
    path.write_bytes(b"payload")
    digest = hashlib.sha256(b"payload").hexdigest()
    assert launcher.verify_checksum(path, digest) is True


def test_verify_checksum_rejects_a_mismatch(tmp_path):
    path = tmp_path / "artifact.dmg"
    path.write_bytes(b"payload")
    with pytest.raises(launcher.UpdateError, match="condensat"):
        launcher.verify_checksum(path, "b" * 64)


def test_helper_script_replaces_the_bundle_after_exit():
    script = launcher.build_helper_script(
        "/tmp/staged/OrbitAutoPilot.app",
        "/Applications/OrbitAutoPilot.app",
        4242,
        workdir="/tmp/orbit-update-abc",
    )
    assert script.startswith("#!/bin/sh\n")
    assert "kill -0 4242" in script
    assert 'rm -rf "/Applications/OrbitAutoPilot.app"' in script
    assert 'ditto "/tmp/staged/OrbitAutoPilot.app" "$orbit_stage_app"' in script
    assert 'orbit_stage_app="$orbit_stage_dir"/"OrbitAutoPilot.app"' in script
    assert "xattr -dr com.apple.quarantine" in script
    assert 'open "/Applications/OrbitAutoPilot.app"' in script
    assert 'rm -rf "/tmp/orbit-update-abc"' in script
    # The swap must happen after the running app has exited.
    assert script.index("kill -0") < script.index('orbit_stage_dir="$(mktemp')


def test_helper_script_escapes_shell_special_characters():
    script = launcher.build_helper_script(
        '/tmp/a"$(rm -rf /)`x`.app', "/tmp/b.app", 1
    )
    assert '\\"' in script
    assert "\\$(" in script
    assert "\\`" in script
    # The command substitution is present only after a backslash.
    assert "\\$(rm -rf /)" in script
    assert '"$(rm' not in script


def test_helper_script_can_skip_the_quarantine_reset():
    script = launcher.build_helper_script("/tmp/a.app", "/tmp/b.app", 1, quarantine=False)
    assert "xattr" not in script


def test_helper_script_can_skip_the_relaunch_for_headless_verification():
    script = launcher.build_helper_script("/tmp/a.app", "/tmp/b.app", 1, relaunch=False)
    assert "open " not in script
    default = launcher.build_helper_script("/tmp/a.app", "/tmp/b.app", 1)
    assert 'open "/tmp/b.app"' in default


def test_write_helper_is_owner_executable(tmp_path):
    path = launcher.write_helper("#!/bin/sh\necho hi\n", workdir=str(tmp_path))
    assert os.path.isfile(path)
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o700
    assert open(path, encoding="utf-8").read() == "#!/bin/sh\necho hi\n"


def test_write_helper_creates_a_missing_workdir(tmp_path):
    nested = tmp_path / "does" / "not" / "exist"
    path = launcher.write_helper("#!/bin/sh\n", workdir=str(nested))
    assert os.path.dirname(path) == str(nested)
    assert os.path.isfile(path)


def test_apply_update_spawns_a_detached_helper(tmp_path):
    staged = tmp_path / "staged" / "OrbitAutoPilot.app"
    staged.mkdir(parents=True)
    spawned = []

    class FakeProcess:
        pid = 1234

    def spawn(argv, **kwargs):
        spawned.append((argv, kwargs))
        return FakeProcess()

    workdir = str(tmp_path / "work")
    os.makedirs(workdir)
    script_path, _process = launcher.apply_update(
        str(staged), "/tmp/OrbitAutoPilot.app", parent_pid=99, workdir=workdir, spawn=spawn
    )
    assert spawned and spawned[0][0][0] == "/bin/sh"
    assert spawned[0][0][1] == script_path
    assert spawned[0][1]["start_new_session"] is True
    assert "kill -0 99" in open(script_path, encoding="utf-8").read()


def test_stage_archive_extracts_a_zip(tmp_path, completed):
    archive = tmp_path / "update.zip"
    archive.write_bytes(b"zip")

    def runner(argv, **kwargs):
        if "-x" in argv:
            app = os.path.join(argv[-1], "OrbitAutoPilot.app")
            os.makedirs(os.path.join(app, "Contents"), exist_ok=True)
        return completed()

    workdir = tmp_path / "work"
    staged = launcher.stage_archive(str(archive), str(workdir), runner=runner)
    assert staged.endswith("OrbitAutoPilot.app")
    assert os.path.isdir(staged)


def test_stage_archive_extracts_a_dmg(tmp_path, completed):
    archive = tmp_path / "update.dmg"
    archive.write_bytes(b"dmg")
    attached = []

    def runner(argv, **kwargs):
        if len(argv) > 1 and argv[1] == "attach":
            mount = argv[argv.index("-mountpoint") + 1]
            os.makedirs(os.path.join(mount, "OrbitAutoPilot.app"), exist_ok=True)
            attached.append(mount)
        elif argv[0] == "ditto":
            os.makedirs(argv[2], exist_ok=True)
        return completed()

    staged = launcher.stage_archive(str(archive), str(tmp_path / "work"), runner=runner)
    assert staged.endswith("OrbitAutoPilot.app")
    assert os.path.isdir(staged)
    assert attached


def test_stage_archive_reports_a_failed_mount(tmp_path, completed):
    archive = tmp_path / "update.dmg"
    archive.write_bytes(b"dmg")

    def runner(argv, **kwargs):
        return completed(returncode=1, stderr="not recognized")

    with pytest.raises(launcher.UpdateError, match="montage"):
        launcher.stage_archive(str(archive), str(tmp_path / "work"), runner=runner)


def test_stage_archive_reports_an_empty_archive(tmp_path, completed):
    archive = tmp_path / "update.zip"
    archive.write_bytes(b"zip")
    with pytest.raises(launcher.UpdateError, match="aucune application"):
        launcher.stage_archive(str(archive), str(tmp_path / "work"), runner=lambda *a, **k: completed())


def test_fetch_manifest_wraps_network_errors(monkeypatch):
    def opener(url, timeout=None):
        raise OSError("offline")

    with pytest.raises(launcher.UpdateError, match="inaccessible"):
        launcher.fetch_manifest("https://example.com/manifest.json", opener=opener)


def test_fetch_manifest_rejects_plain_http_without_opening():
    def opener(*args, **kwargs):
        raise AssertionError("insecure manifest URL must not be fetched")

    with pytest.raises(launcher.UpdateError, match="https"):
        launcher.fetch_manifest("http://example.com/manifest.json", opener=opener)


def test_fetch_manifest_parses_the_response():
    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            import json

            return json.dumps(MANIFEST).encode()

    assert launcher.fetch_manifest("https://x", opener=lambda url, timeout=None: Response())[
        "version"
    ] == "3.5.0"


def test_choose_install_dir_prefers_applications():
    assert launcher.choose_install_dir(
        candidates=["/Applications", "/home/u/Applications"],
        isdir=lambda path: True,
        iswritable=lambda path, mode: path == "/Applications",
    ) == "/Applications"


def test_choose_install_dir_falls_back_to_the_user_folder():
    assert launcher.choose_install_dir(
        candidates=["/Applications", "/home/u/Applications"],
        isdir=lambda path: True,
        iswritable=lambda path, mode: path == "/home/u/Applications",
    ) == "/home/u/Applications"


def test_choose_install_dir_returns_none_when_nothing_is_writable():
    assert launcher.choose_install_dir(
        candidates=["/Applications"], isdir=lambda path: True, iswritable=lambda path, mode: False
    ) is None


def test_install_dir_candidates_include_the_user_folder():
    dirs = launcher.install_dir_candidates(home="/home/u")
    assert dirs == ["/Applications", "/home/u/Applications"]


def test_installed_app_path_uses_the_bundle_name():
    assert launcher.installed_app_path("/Applications") == "/Applications/Global Exam Bot.app"


def test_installed_app_path_keeps_an_old_named_install(tmp_path):
    (tmp_path / "OrbitAutoPilot.app").mkdir()
    assert launcher.installed_app_path(str(tmp_path)) == str(tmp_path / "OrbitAutoPilot.app")


def test_installed_app_path_prefers_the_new_bundle_name(tmp_path):
    (tmp_path / "OrbitAutoPilot.app").mkdir()
    (tmp_path / "Global Exam Bot.app").mkdir()
    assert launcher.installed_app_path(str(tmp_path)) == str(tmp_path / "Global Exam Bot.app")


def test_stage_archive_finds_the_new_windows_exe(tmp_path):
    archive = tmp_path / "Global-Exam-Bot-3.7.0-windows-x64.zip"
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr("Global Exam Bot.exe", "binary")
    staged = launcher.stage_archive(str(archive), str(tmp_path / "stage"), is_windows=True)
    assert staged.endswith("Global Exam Bot.exe")


def test_run_refuses_an_older_release(monkeypatch):
    monkeypatch.setattr(launcher, "fetch_manifest", lambda *a, **k: launcher.parse_manifest(MANIFEST))
    monkeypatch.setattr(launcher, "current_version", lambda: "9.0.0")
    with pytest.raises(launcher.UpdateError, match="aucune mise à jour"):
        launcher.run("https://example.com/manifest.json")


def test_run_downloads_verifies_stages_and_spawns(monkeypatch, tmp_path):
    calls = []
    manifest = launcher.parse_manifest(
        dict(MANIFEST, sha256=hashlib.sha256(b"payload").hexdigest())
    )
    monkeypatch.setattr(launcher, "fetch_manifest", lambda *a, **k: manifest)

    def download(url, destination, **kwargs):
        calls.append(("download", url, destination))
        open(destination, "wb").write(b"payload")
        return destination

    def stage_archive(path, workdir, runner=None):
        calls.append(("stage", path))
        return "/tmp/staged/OrbitAutoPilot.app"

    def apply_update(staged, target, workdir=None, **kwargs):
        calls.append(("apply", staged, target))
        return "/tmp/helper.sh", None

    monkeypatch.setattr(launcher, "download", download)
    monkeypatch.setattr(launcher, "stage_archive", stage_archive)
    monkeypatch.setattr(launcher, "apply_update", apply_update)
    monkeypatch.setattr(launcher, "current_version", lambda: "3.4.8")

    result = launcher.run(
        "https://example.com/manifest.json",
        target_app="/Applications/OrbitAutoPilot.app",
        workdir=str(tmp_path),
        progress=lambda received, total: None,
    )
    assert result["version"] == "3.5.0"
    assert [call[0] for call in calls] == ["download", "stage", "apply"]
    assert calls[-1][2] == "/Applications/OrbitAutoPilot.app"


def test_run_aborts_when_the_checksum_does_not_match(monkeypatch, tmp_path):
    manifest = launcher.parse_manifest(MANIFEST)
    monkeypatch.setattr(launcher, "fetch_manifest", lambda *a, **k: manifest)
    monkeypatch.setattr(launcher, "current_version", lambda: "3.4.8")

    def download(url, destination, **kwargs):
        open(destination, "wb").write(b"tampered")
        return destination

    staged = []
    monkeypatch.setattr(launcher, "download", download)
    monkeypatch.setattr(launcher, "stage_archive", lambda *a, **k: staged.append(True))
    with pytest.raises(launcher.UpdateError, match="condensat"):
        launcher.run("https://example.com/manifest.json", workdir=str(tmp_path))
    assert staged == []


def test_main_reports_an_error(monkeypatch, capsys):
    def boom(*args, **kwargs):
        raise launcher.UpdateError("offline")

    monkeypatch.setattr(launcher, "run", boom)
    assert launcher.main([]) == 1
    output = capsys.readouterr().out.lower()
    assert "update failed" in output or "mise à jour impossible" in output


def test_fetch_manifest_retries_transient_errors():
    import io
    import json
    import urllib.error

    attempts = []

    def opener(url, timeout=None):
        attempts.append(url)
        if len(attempts) < 3:
            raise urllib.error.URLError(TimeoutError("slow"))
        return io.BytesIO(json.dumps(MANIFEST).encode())

    delays = []
    manifest = launcher.fetch_manifest("https://x", opener=opener, sleep=delays.append)
    assert manifest["version"] == "3.5.0"
    assert len(attempts) == 3
    assert delays == [0.5, 1.0]


def test_fetch_manifest_reports_exhausted_retries():
    import urllib.error

    calls = []

    def opener(url, timeout=None):
        calls.append(True)
        raise urllib.error.URLError(TimeoutError("offline"))

    with pytest.raises(launcher.UpdateError, match="manifest inaccessible"):
        launcher.fetch_manifest(
            "https://x", opener=opener, attempts=2, sleep=lambda _: None
        )
    assert len(calls) == 2


def test_fetch_manifest_does_not_retry_a_permanent_http_error():
    import urllib.error

    calls = []

    def opener(url, timeout=None):
        calls.append(True)
        raise urllib.error.HTTPError(url, 404, "missing", {}, None)

    with pytest.raises(launcher.UpdateError):
        launcher.fetch_manifest("https://x", opener=opener, sleep=lambda _: None)
    assert calls == [True]


def test_download_reports_byte_progress(tmp_path):
    class Response:
        headers = {"Content-Length": "10"}

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def __init__(self):
            self.chunks = [b"12345", b"67890"]

        def read(self, size):
            return self.chunks.pop(0) if self.chunks else b""

    updates = []
    destination = tmp_path / "artifact.dmg"
    launcher.download(
        "https://x/artifact.dmg",
        str(destination),
        opener=lambda url, timeout=None: Response(),
        progress=lambda received, total: updates.append((received, total)),
    )
    assert destination.read_bytes() == b"1234567890"
    assert updates[0] == (0, 10)
    assert updates[-1] == (10, 10)
    assert updates == sorted(updates)


def test_download_progress_tolerates_unknown_content_length(tmp_path):
    import io

    updates = []
    destination = tmp_path / "artifact.dmg"
    launcher.download(
        "https://x/artifact.dmg",
        str(destination),
        opener=lambda url, timeout=None: io.BytesIO(b"payload"),
        progress=lambda received, total: updates.append((received, total)),
    )
    assert updates[-1] == (7, 7)


def test_download_restarts_after_a_transient_failure(tmp_path):
    import io
    import urllib.error

    state = {"calls": 0}

    def opener(url, timeout=None):
        state["calls"] += 1
        if state["calls"] == 1:
            raise urllib.error.URLError(TimeoutError("reset"))
        return io.BytesIO(b"payload")

    destination = tmp_path / "artifact.dmg"
    launcher.download(
        "https://x/artifact.dmg", str(destination), opener=opener, sleep=lambda _: None
    )
    assert destination.read_bytes() == b"payload"
    assert state["calls"] == 2


def test_check_for_update_returns_only_newer_manifests(monkeypatch):
    monkeypatch.setattr(
        launcher, "fetch_manifest", lambda *a, **k: launcher.parse_manifest(MANIFEST)
    )
    assert launcher.check_for_update(current="3.4.8")["version"] == "3.5.0"
    assert launcher.check_for_update(current="3.5.0") is None
    assert launcher.check_for_update(current="9.0.0") is None


def test_check_for_update_propagates_failures(monkeypatch):
    def boom(*args, **kwargs):
        raise launcher.UpdateError("offline")

    monkeypatch.setattr(launcher, "fetch_manifest", boom)
    with pytest.raises(launcher.UpdateError, match="offline"):
        launcher.check_for_update()


BETA = {
    "version": "3.6.0-beta.1",
    "macos_url": "https://github.com/o/r/releases/download/v3.6.0-beta.1/beta.dmg",
    "sha256": "b" * 64,
    "notes": "Beta build",
}


def test_manifest_accepts_beta_signing_flags_and_channel_selection():
    parsed = launcher.parse_manifest(
        dict(MANIFEST, beta=BETA, signed=True, notarized=True)
    )
    assert parsed["beta"]["version"] == "3.6.0-beta.1"
    assert parsed["signed"] is True
    assert parsed["notarized"] is True
    assert launcher.select_release(parsed, "beta")["version"] == "3.6.0-beta.1"
    assert launcher.select_release(parsed, "stable")["version"] == "3.5.0"
    assert launcher.select_release(parsed, "nightly")["version"] == "3.5.0"
    assert launcher.normalise_channel("BETA") == "beta"
    assert launcher.normalise_channel("nightly") == "stable"


def test_manifest_ignores_an_invalid_optional_beta_release():
    broken_version = launcher.parse_manifest(dict(MANIFEST, beta=dict(BETA, version="beta")))
    assert broken_version["beta"] is None
    assert broken_version["version"] == "3.5.0"
    broken_url = launcher.parse_manifest(dict(MANIFEST, beta=dict(BETA, macos_url="http://x")))
    assert broken_url["beta"] is None
    assert launcher.parse_manifest(dict(MANIFEST, beta=None))["beta"] is None


def test_running_app_path_prefers_the_current_bundle(monkeypatch):
    monkeypatch.setattr(launcher.sys, "frozen", True, raising=False)
    monkeypatch.setattr(
        launcher.sys,
        "executable",
        "/Users/me/Applications/OrbitAutoPilot.app/Contents/MacOS/OrbitAutoPilot",
    )
    assert launcher.installed_app_path() == "/Users/me/Applications/OrbitAutoPilot.app"


def test_beta_channel_checks_and_installs_the_beta_release(monkeypatch):
    parsed = launcher.parse_manifest(dict(MANIFEST, beta=BETA))
    monkeypatch.setattr(launcher, "fetch_manifest", lambda *a, **k: parsed)
    assert launcher.check_for_update(current="3.5.0", channel="beta")["version"] == (
        "3.6.0-beta.1"
    )
    assert launcher.check_for_update(current="3.5.0") is None


def test_helper_script_keeps_a_rollback_copy():
    target = "/Applications/OrbitAutoPilot.app"
    script = launcher.build_helper_script("/tmp/staged/OrbitAutoPilot.app", target, 1)
    assert f'rm -rf "{target}.previous"' in script
    assert f'ditto "{target}" "{target}.previous"' in script
    assert script.index("kill -0") < script.index(f'if ! rm -rf "{target}.previous"')
    assert "orbit_cleanup_obsolete" in script
    no_backup = launcher.build_helper_script(
        "/tmp/a.app", "/tmp/b.app", 1, backup=False
    )
    assert f'ditto "{target}" "{target}.previous"' not in no_backup


def test_rollback_paths_and_scripts():
    target = "/Applications/OrbitAutoPilot.app"
    assert launcher.previous_app_path(target) == target + ".previous"
    assert launcher.has_rollback(target, exists=lambda path: True) is True
    assert launcher.has_rollback(target, exists=lambda path: False) is False

    script = launcher.build_rollback_script(
        target + ".previous", target, 4242
    )
    assert script.startswith("#!/bin/sh\n")
    assert "kill -0 4242" in script
    assert f'ditto "{target}.previous" "{target}"' in script
    assert "xattr -dr com.apple.quarantine" in script
    assert f'open "{target}"' in script
    assert "open " not in launcher.build_rollback_script(
        target + ".previous", target, 1, relaunch=False
    )


def test_rollback_refuses_without_a_saved_version():
    with pytest.raises(launcher.UpdateError, match="aucune version"):
        launcher.rollback(
            target_app="/Applications/OrbitAutoPilot.app",
            exists=lambda path: False,
        )


def test_rollback_spawns_a_detached_helper(tmp_path):
    target = "/Applications/OrbitAutoPilot.app"
    spawned = []

    class Process:
        pid = 99

    path, _process = launcher.rollback(
        target_app=target,
        workdir=str(tmp_path),
        exists=lambda candidate: candidate == target + ".previous",
        spawn=lambda argv, **kwargs: spawned.append((argv, kwargs)) or Process(),
    )
    assert spawned[0][0] == ["/bin/sh", path]
    assert spawned[0][1]["start_new_session"] is True
    assert os.path.isfile(path)
    assert 'ditto "/Applications/OrbitAutoPilot.app.previous"' in open(path, encoding="utf-8").read()


WINDOWS_MANIFEST = {
    "version": "3.5.0",
    "windows_url": "https://github.com/o/r/releases/download/v3.5.0/OrbitAutoPilot-3.5.0-windows-x64.zip",
    "sha256": DIGEST,
}


def test_parse_manifest_accepts_a_windows_only_release():
    parsed = launcher.parse_manifest(dict(WINDOWS_MANIFEST))
    assert parsed["windows_url"].endswith(".zip")
    assert parsed["windows_sha256"] == DIGEST
    assert parsed["macos_url"] == ""


def test_parse_manifest_rejects_an_insecure_windows_url():
    with pytest.raises(launcher.UpdateError, match="windows_url"):
        launcher.parse_manifest(dict(WINDOWS_MANIFEST, windows_url="http://x/update.zip"))


def test_artifact_for_selects_the_current_platform():
    both = launcher.parse_manifest(
        dict(MANIFEST, windows_url="https://x/a.zip", windows_sha256="b" * 64)
    )
    assert launcher.artifact_for(both, is_windows=False) == (both["macos_url"], DIGEST)
    assert launcher.artifact_for(both, is_windows=True) == ("https://x/a.zip", "b" * 64)
    with pytest.raises(launcher.UpdateError, match="windows_url"):
        launcher.artifact_for(launcher.parse_manifest(dict(MANIFEST)), is_windows=True)


def test_check_for_update_refuses_a_release_without_a_windows_artifact(monkeypatch):
    parsed = launcher.parse_manifest(dict(MANIFEST))
    monkeypatch.setattr(launcher, "fetch_manifest", lambda *a, **k: parsed)
    with pytest.raises(launcher.UpdateError, match="windows_url"):
        launcher.check_for_update(current="3.4.8", is_windows=True)


def test_windows_helper_script_waits_and_keeps_a_rollback_copy(tmp_path):
    script = launcher.build_windows_helper_script(
        r"C:\tmp\OrbitAutoPilot.exe",
        r"C:\Apps\OrbitAutoPilot.exe",
        4242,
        workdir=r"C:\tmp\orbit-update",
    )
    assert "Get-Process -Id 4242" in script
    assert "Wait-OrbitFileUnlocked" in script
    assert "[System.IO.FileShare]::None" in script
    assert "Copy-Item -LiteralPath 'C:\\Apps\\OrbitAutoPilot.exe'" in script
    assert "OrbitAutoPilot.exe.previous" in script
    assert "Start-Process -FilePath 'C:\\Apps\\OrbitAutoPilot.exe'" in script
    assert "for ($attempt = 0; $attempt -lt 60" in script
    assert "if (-not $copied)" in script
    assert "start_new_session" not in script
    assert script.index("Get-Process") < script.index("Copy-Item")
    assert script.index("Wait-OrbitFileUnlocked -Path") < script.index("Copy-Item")
    headless = launcher.build_windows_helper_script("a.exe", "b.exe", 1, relaunch=False)
    assert "Start-Process" not in headless


def test_windows_helper_waits_without_a_parent_timeout():
    script = launcher.build_windows_helper_script(
        r"C:\tmp\Global Exam Bot.exe",
        r"C:\Apps\Global Exam Bot.exe",
        4242,
        result_path=r"C:\tmp\result.json",
    )
    assert "AddSeconds(180)" not in script
    assert "parentDeadline" not in script
    assert "the app did not close" not in script
    assert (
        "while (Get-Process -Id 4242 -ErrorAction SilentlyContinue) "
        "{ Start-Sleep -Milliseconds 250 }" in script
    )
    assert script.index("Get-Process -Id 4242") < script.index("Copy-Item")


def test_windows_rollback_waits_for_the_file_lock_and_retries():
    script = launcher.build_windows_rollback_script(
        r"C:\Apps\OrbitAutoPilot.exe.previous", r"C:\Apps\OrbitAutoPilot.exe", 7
    )
    assert "Get-Process -Id 7" in script
    assert "Wait-OrbitFileUnlocked -Path 'C:\\Apps\\OrbitAutoPilot.exe'" in script
    assert "Copy-Item -LiteralPath 'C:\\Apps\\OrbitAutoPilot.exe.previous'" in script
    assert "Start-Process -FilePath 'C:\\Apps\\OrbitAutoPilot.exe'" in script
    assert "Copy-Item -LiteralPath 'C:\\Apps\\OrbitAutoPilot.exe.previous.version'" in script
    assert "Destination 'C:\\Apps\\OrbitAutoPilot.exe.version'" in script
    assert "start_new_session" not in script
    headless = launcher.build_windows_rollback_script("a.exe", "b.exe", 1, relaunch=False)
    assert "Start-Process" not in headless


def test_helper_trap_writes_failure_and_reopens_when_backup_fails(tmp_path):
    import plistlib
    import subprocess

    def make_app(base, version, marker):
        app = tmp_path / base / "OrbitAutoPilot.app"
        contents = app / "Contents"
        contents.mkdir(parents=True)
        (contents / "Info.plist").write_bytes(
            plistlib.dumps({"CFBundleShortVersionString": version})
        )
        (app / "marker.txt").write_text(marker, encoding="utf-8")
        return app

    shims = tmp_path / "bin"
    shims.mkdir()
    ditto = shims / "ditto"
    ditto.write_text(
        '#!/bin/sh\ncase "$2" in *.previous) exit 1;; esac\nrm -rf "$2"\ncp -R "$1" "$2"\n',
        encoding="utf-8",
    )
    ditto.chmod(0o755)
    opened = tmp_path / "opened"
    open_shim = shims / "open"
    open_shim.write_text(
        f'#!/bin/sh\necho "$1" >> "{opened}"\nexit 0\n', encoding="utf-8"
    )
    open_shim.chmod(0o755)
    xattr = shims / "xattr"
    xattr.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    xattr.chmod(0o755)
    env = dict(os.environ)
    env["PATH"] = str(shims) + os.pathsep + env.get("PATH", "")

    dead = subprocess.Popen(["/bin/true"])
    dead.wait()
    installed = make_app("installed", "3.4.8", "old")
    staged = make_app("staged", "3.4.9", "new")
    result = tmp_path / "result.json"
    workdir = tmp_path / "work"
    workdir.mkdir()
    script = launcher.build_helper_script(
        str(staged),
        str(installed),
        dead.pid,
        workdir=str(workdir),
        relaunch=True,
        expected_version="3.4.9",
        result_path=str(result),
    )
    assert "trap orbit_exit_trap EXIT" in script
    helper = launcher.write_helper(script, workdir=str(workdir))
    completed = subprocess.run(["/bin/sh", helper], env=env, capture_output=True, text=True)
    assert completed.returncode != 0
    assert launcher.read_update_result(str(result))["status"] == "failed"
    assert (installed / "marker.txt").read_text() == "old"
    assert str(installed) in opened.read_text()


def test_helper_checks_final_open_and_reports_failure(tmp_path):
    import plistlib
    import subprocess

    def make_app(base, version, marker):
        app = tmp_path / base / "OrbitAutoPilot.app"
        contents = app / "Contents"
        contents.mkdir(parents=True)
        (contents / "Info.plist").write_bytes(
            plistlib.dumps({"CFBundleShortVersionString": version})
        )
        (app / "marker.txt").write_text(marker, encoding="utf-8")
        return app

    shims = tmp_path / "bin"
    shims.mkdir()
    ditto = shims / "ditto"
    ditto.write_text('#!/bin/sh\nrm -rf "$2"\ncp -R "$1" "$2"\n', encoding="utf-8")
    ditto.chmod(0o755)
    open_shim = shims / "open"
    open_shim.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
    open_shim.chmod(0o755)
    xattr = shims / "xattr"
    xattr.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    xattr.chmod(0o755)
    env = dict(os.environ)
    env["PATH"] = str(shims) + os.pathsep + env.get("PATH", "")

    dead = subprocess.Popen(["/bin/true"])
    dead.wait()
    installed = make_app("installed", "3.4.8", "old")
    staged = make_app("staged", "3.4.9", "new")
    result = tmp_path / "result.json"
    workdir = tmp_path / "work"
    workdir.mkdir()
    script = launcher.build_helper_script(
        str(staged),
        str(installed),
        dead.pid,
        workdir=str(workdir),
        relaunch=True,
        expected_version="3.4.9",
        result_path=str(result),
    )
    helper = launcher.write_helper(script, workdir=str(workdir))
    completed = subprocess.run(["/bin/sh", helper], env=env, capture_output=True, text=True)
    assert completed.returncode == 1
    assert (installed / "marker.txt").read_text() == "old"
    loaded = launcher.read_update_result(str(result))
    assert loaded["status"] == "failed"
    assert "could not reopen" in loaded["detail"]


def test_stage_windows_zip_extracts_the_exe(tmp_path):
    import zipfile

    archive = tmp_path / "update.zip"
    with zipfile.ZipFile(archive, "w") as handle:
        handle.writestr("OrbitAutoPilot.exe", "binary")
    staged = launcher.stage_archive(str(archive), str(tmp_path / "work"), is_windows=True)
    assert staged.endswith("OrbitAutoPilot.exe")
    assert os.path.isfile(staged)


def test_apply_update_uses_powershell_on_windows(tmp_path):
    spawned = []

    class Process:
        pid = 1

    path, _process = launcher.apply_update(
        "staged.exe",
        "target.exe",
        parent_pid=99,
        workdir=str(tmp_path),
        spawn=lambda argv, **kwargs: spawned.append((argv, kwargs)) or Process(),
        is_windows=True,
    )
    assert spawned[0][0][0] == "powershell"
    assert spawned[0][0][-1] == path
    assert os.path.isfile(path)


def test_min_windows_is_enforced(monkeypatch):
    parsed = launcher.parse_manifest(dict(WINDOWS_MANIFEST, min_windows="10"))
    monkeypatch.setattr(launcher, "fetch_manifest", lambda *a, **k: parsed)
    with pytest.raises(launcher.UpdateError, match="Windows 10"):
        launcher.check_for_update(
            current="3.4.8", is_windows=True, windows_version="8.1"
        )
    release = launcher.check_for_update(
        current="3.4.8", is_windows=True, windows_version="10"
    )
    assert release["version"] == "3.5.0"


def test_default_manifest_url_uses_the_windows_source(monkeypatch):
    monkeypatch.delenv("ORBIT_MANIFEST_URL", raising=False)
    monkeypatch.setenv("ORBIT_WINDOWS_MANIFEST_URL", "https://gist.example/manifest.json")
    assert launcher.default_manifest_url(is_windows=True) == "https://gist.example/manifest.json"
    assert launcher.default_manifest_url(is_windows=False) == (
        "https://github.com/adrien-h-hub/global-exam-mac/releases/latest/download/manifest.json"
    )
    assert (
        launcher.default_manifest_url(is_windows=True, override="https://example.com/m.json")
        == "https://example.com/m.json"
    )


def test_windows_manifest_url_defaults_to_the_release_manifest(monkeypatch):
    monkeypatch.delenv("ORBIT_WINDOWS_MANIFEST_URL", raising=False)
    monkeypatch.delenv("ORBIT_MANIFEST_URL", raising=False)
    assert launcher.default_manifest_url(is_windows=True) == launcher.DEFAULT_MANIFEST_URL
    monkeypatch.setenv("ORBIT_MANIFEST_URL", "https://mirror.example/manifest.json")
    assert launcher.default_manifest_url(is_windows=True) == "https://mirror.example/manifest.json"
    monkeypatch.setenv("ORBIT_WINDOWS_MANIFEST_URL", "https://gist.example/manifest.json")
    assert launcher.default_manifest_url(is_windows=True) == "https://gist.example/manifest.json"
    assert (
        launcher.default_manifest_url(is_windows=True, override="https://prefs.example/m.json")
        == "https://prefs.example/m.json"
    )


def _windows_zip_bytes(exe=b"new-build", version="3.6.0"):
    import io
    import zipfile

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("OrbitAutoPilot.exe", exe)
        archive.writestr("OrbitAutoPilot.exe.version", version + "\n")
    return buffer.getvalue()


def test_run_windows_zip_downloads_verifies_extracts_and_spawns_helper(monkeypatch, tmp_path):
    payload = _windows_zip_bytes()
    parsed = launcher.parse_manifest(
        {
            "version": "3.6.0",
            "windows_url": (
                "https://github.com/o/r/releases/download/v3.6.0/"
                "OrbitAutoPilot-3.6.0-windows-x64.zip"
            ),
            "windows_sha256": hashlib.sha256(payload).hexdigest(),
        }
    )
    monkeypatch.setattr(launcher, "fetch_manifest", lambda *a, **k: parsed)
    monkeypatch.setattr(launcher, "current_version", lambda: "3.5.9")

    downloaded = []

    def fake_download(url, destination, **kwargs):
        downloaded.append((url, destination))
        open(destination, "wb").write(payload)
        return destination

    monkeypatch.setattr(launcher, "download", fake_download)
    target = tmp_path / "install" / "OrbitAutoPilot.exe"
    target.parent.mkdir()
    target.write_bytes(b"old-build")
    workdir = tmp_path / "work"
    spawned = []

    def fake_spawn(argv, **kwargs):
        spawned.append((argv, kwargs))
        return object()

    release = launcher.run(
        "https://example.test/manifest.json",
        target_app=str(target),
        workdir=str(workdir),
        spawn=fake_spawn,
        is_windows=True,
        parent_pid=4242,
        channel="stable",
    )
    assert release["version"] == "3.6.0"
    assert downloaded[0][0].endswith("-windows-x64.zip")
    assert os.path.basename(downloaded[0][1]) == "OrbitAutoPilot-3.6.0-windows-x64.zip"
    assert spawned and spawned[0][0][0] == "powershell"
    helper_path = spawned[0][0][-1]
    assert helper_path.endswith("apply-update.ps1")
    helper = open(helper_path, encoding="utf-8-sig").read()
    assert "Get-Process -Id 4242" in helper
    assert "Wait-OrbitFileUnlocked" in helper
    assert f"Copy-Item -LiteralPath '{os.path.join(str(workdir), 'OrbitAutoPilot.exe')}'" in helper
    assert f"Start-Process -FilePath '{target}'" in helper
    assert f"{target}.previous" in helper
    # The helper waits for the app to close and the exe lock to clear before copying.
    assert helper.index("Get-Process") < helper.index("Copy-Item")
    assert helper.index("Wait-OrbitFileUnlocked") < helper.index("Copy-Item")
    # Fake helper did not run, so the old exe is still in place and the app keeps working.
    assert target.read_bytes() == b"old-build"


def test_run_windows_exe_artifact_is_staged_for_the_helper(monkeypatch, tmp_path):
    payload = b"new-exe-build"
    parsed = launcher.parse_manifest(
        {
            "version": "3.6.0",
            "windows_url": "https://example.test/OrbitAutoPilot.exe",
            "windows_sha256": hashlib.sha256(payload).hexdigest(),
        }
    )
    monkeypatch.setattr(launcher, "fetch_manifest", lambda *a, **k: parsed)
    monkeypatch.setattr(launcher, "current_version", lambda: "3.5.9")
    def download_with_sidecar(url, destination, **kwargs):
        open(destination, "wb").write(payload)
        open(destination + ".version", "w", encoding="utf-8").write("3.6.0\n")
        return destination

    monkeypatch.setattr(launcher, "download", download_with_sidecar)
    target = tmp_path / "OrbitAutoPilot.exe"
    target.write_bytes(b"old")
    workdir = tmp_path / "work"
    spawned = []
    release = launcher.run(
        "https://example.test/manifest.json",
        target_app=str(target),
        workdir=str(workdir),
        spawn=lambda argv, **kwargs: spawned.append(argv) or object(),
        is_windows=True,
        parent_pid=77,
    )
    assert release["version"] == "3.6.0"
    staged = os.path.join(str(workdir), "OrbitAutoPilot.exe")
    assert open(staged, "rb").read() == payload
    helper = open(spawned[0][-1], encoding="utf-8-sig").read()
    assert f"Copy-Item -LiteralPath '{staged}'" in helper
    assert f"Copy-Item -LiteralPath '{target}'" in helper


def test_run_windows_hash_mismatch_stops_before_install(monkeypatch, tmp_path):
    payload = _windows_zip_bytes()
    parsed = launcher.parse_manifest(
        {
            "version": "3.6.0",
            "windows_url": "https://example.test/OrbitAutoPilot-3.6.0-windows-x64.zip",
            "windows_sha256": "b" * 64,
        }
    )
    monkeypatch.setattr(launcher, "fetch_manifest", lambda *a, **k: parsed)
    monkeypatch.setattr(launcher, "current_version", lambda: "3.5.9")
    monkeypatch.setattr(
        launcher,
        "download",
        lambda url, destination, **kwargs: open(destination, "wb").write(payload)
        and destination,
    )
    spawned = []
    target = tmp_path / "OrbitAutoPilot.exe"
    target.write_bytes(b"old")
    with pytest.raises(launcher.UpdateError, match="condensat") as error:
        launcher.run(
            "https://example.test/manifest.json",
            target_app=str(target),
            workdir=str(tmp_path / "work"),
            spawn=lambda argv, **kwargs: spawned.append(argv),
            is_windows=True,
        )
    assert error.value.kind == "download"
    assert spawned == []
    assert target.read_bytes() == b"old"


def test_candidate_manifest_urls_compare_github_and_raw_gist():
    urls = launcher.candidate_manifest_urls(is_windows=True)
    assert launcher.DEFAULT_MANIFEST_URL in urls
    assert launcher.GIST_MANIFEST_URL in urls
    assert launcher.candidate_manifest_urls(
        is_windows=True, override="https://prefs.example/m.json"
    ) == ["https://prefs.example/m.json"]


def test_fetch_manifest_asks_caches_to_revalidate():
    seen = {}

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            import json

            return json.dumps(MANIFEST).encode()

    def opener(request, timeout=None):
        seen["url"] = request.full_url
        seen["headers"] = {key.lower(): value for key, value in request.header_items()}
        return Response()

    launcher.fetch_manifest("https://example.test/manifest.json", opener=opener)
    assert seen["url"] == "https://example.test/manifest.json"
    assert "no-cache" in seen["headers"]["cache-control"]
    assert seen["headers"]["pragma"] == "no-cache"


def test_resolve_manifest_picks_the_newest_valid_source(monkeypatch):
    old = dict(MANIFEST, version="3.5.0")
    new = dict(
        MANIFEST,
        version="3.6.0",
        windows_url="https://example.test/Orbit-3.6.0.zip",
        windows_sha256="b" * 64,
    )

    def fake_fetch(url, **kwargs):
        payload = old if "gist" in url else new
        return launcher.parse_manifest(payload)

    monkeypatch.setattr(launcher, "fetch_manifest", fake_fetch)
    manifest = launcher.resolve_manifest(
        manifest_urls=[
            "https://gist.example/manifest.json",
            "https://github.example/manifest.json",
        ],
        is_windows=True,
    )
    assert manifest["version"] == "3.6.0"


def test_resolve_manifest_skips_a_stale_source_without_the_platform_artifact(monkeypatch):
    mac_only = dict(MANIFEST, version="3.7.0")
    windows = dict(
        MANIFEST,
        version="3.6.0",
        macos_url="",
        sha256="",
        windows_url="https://example.test/Orbit-3.6.0.zip",
        windows_sha256="b" * 64,
    )

    def fake_fetch(url, **kwargs):
        return launcher.parse_manifest(mac_only if "mac" in url else windows)

    monkeypatch.setattr(launcher, "fetch_manifest", fake_fetch)
    manifest = launcher.resolve_manifest(
        manifest_urls=["https://mac.example/m.json", "https://win.example/m.json"],
        is_windows=True,
    )
    assert manifest["version"] == "3.6.0"


def test_resolve_manifest_uses_the_latest_release_tag_when_a_manifest_lags(monkeypatch):
    old = dict(MANIFEST, version="3.6.0")
    new = dict(
        MANIFEST,
        version="3.7.0",
        macos_url="https://example.test/OrbitAutoPilot-3.7.0.dmg",
    )
    calls = []

    def fake_fetch(url, **kwargs):
        calls.append(url)
        return launcher.parse_manifest(new if "v3.7.0" in url else old)

    monkeypatch.setattr(launcher, "fetch_manifest", fake_fetch)
    monkeypatch.setattr(launcher, "_FETCH_MANIFEST_IMPL", fake_fetch)
    monkeypatch.setattr(launcher, "fetch_latest_release_tag", lambda **kwargs: "v3.7.0")

    manifest = launcher.resolve_manifest(manifest_urls=["https://stale.example/manifest.json"])
    assert manifest["version"] == "3.7.0"
    assert any("releases/download/v3.7.0/manifest.json" in url for url in calls)


def test_fetch_latest_release_tag_reads_the_github_api():
    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            import json

            return json.dumps({"tag_name": "v3.7.0"}).encode()

    def opener(request, timeout=None):
        assert request.full_url == launcher.RELEASES_API_URL
        return Response()

    assert launcher.fetch_latest_release_tag(opener=opener) == "v3.7.0"


def test_verify_staged_version_reads_the_macos_info_plist(tmp_path):
    import plistlib

    app = tmp_path / "OrbitAutoPilot.app"
    contents = app / "Contents"
    contents.mkdir(parents=True)
    with open(contents / "Info.plist", "wb") as handle:
        plistlib.dump({"CFBundleShortVersionString": "3.6.0"}, handle)
    assert launcher.verify_staged_version(str(app), "3.6.0") is True
    with pytest.raises(launcher.UpdateError, match="version attendue") as error:
        launcher.verify_staged_version(str(app), "3.7.0")
    assert error.value.kind == "install"
    # A path that does not exist (unit-test stub) has no metadata to check.
    assert launcher.verify_staged_version(str(tmp_path / "missing.app"), "3.7.0") is True


def test_verify_staged_version_reads_the_windows_sidecar(tmp_path):
    exe = tmp_path / "OrbitAutoPilot.exe"
    exe.write_bytes(b"new-build")
    with pytest.raises(launcher.UpdateError, match="fichier de version"):
        launcher.verify_staged_version(str(exe), "3.6.0", is_windows=True)
    (tmp_path / "OrbitAutoPilot.exe.version").write_text("3.6.0\n", encoding="utf-8")
    assert launcher.verify_staged_version(str(exe), "3.6.0", is_windows=True) is True
    with pytest.raises(launcher.UpdateError, match="version attendue"):
        launcher.verify_staged_version(str(exe), "3.7.0", is_windows=True)


def test_helper_script_checks_the_installed_version_and_writes_a_result(tmp_path):
    result_path = str(tmp_path / "update_result.json")
    script = launcher.build_helper_script(
        "/tmp/staged/OrbitAutoPilot.app",
        "/Applications/OrbitAutoPilot.app",
        4242,
        workdir="/tmp/orbit-update-abc",
        expected_version="3.6.0",
        result_path=result_path,
    )
    assert 'installed_version' in script
    assert 'CFBundleShortVersionString' in script
    assert "orbit_staged_version" in script
    assert "orbit_installed_version" in script
    assert "'3.6.0'" in script
    assert '"status":"success"' in script
    assert '"status":"failed"' in script
    assert result_path in script
    assert script.index("ditto") < script.index("orbit_staged_version")
    assert script.index("orbit_installed_version") < script.rindex('rm -rf "$orbit_stage_dir"')


def test_windows_helper_verifies_the_swap_and_writes_a_result(tmp_path):
    result_path = str(tmp_path / "update_result.json")
    script = launcher.build_windows_helper_script(
        r"C:\tmp\OrbitAutoPilot.exe",
        r"C:\Apps\OrbitAutoPilot.exe",
        4242,
        workdir=r"C:\tmp\orbit-update",
        expected_version="3.6.0",
        result_path=result_path,
    )
    assert "Get-FileHash" in script
    assert "$verified = ($expectedHash -eq $actualHash)" in script
    assert "OrbitAutoPilot.exe.version" in script
    assert "Write-OrbitUpdateResult 'success'" in script
    assert "Write-OrbitUpdateResult 'failed'" in script
    assert "if (-not $verified)" in script
    assert script.index("Copy-Item") < script.index("Get-FileHash")
    assert script.index("if (-not $verified)") < script.index("Write-OrbitUpdateResult 'success'")


def test_helper_script_verifies_after_swap_and_restores_on_mismatch(tmp_path):
    import plistlib
    import subprocess

    def make_app(base, version, marker):
        app = tmp_path / base / "OrbitAutoPilot.app"
        contents = app / "Contents"
        contents.mkdir(parents=True)
        (contents / "Info.plist").write_bytes(
            plistlib.dumps({"CFBundleShortVersionString": version})
        )
        (app / "marker.txt").write_text(marker, encoding="utf-8")
        return app

    shims = tmp_path / "bin"
    shims.mkdir()
    ditto = shims / "ditto"
    ditto.write_text('#!/bin/sh\nrm -rf "$2"\ncp -R "$1" "$2"\n', encoding="utf-8")
    ditto.chmod(0o755)
    for name in ("xattr", "open"):
        shim = shims / name
        shim.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        shim.chmod(0o755)
    env = dict(os.environ)
    env["PATH"] = str(shims) + os.pathsep + env.get("PATH", "")

    dead = subprocess.Popen(["/bin/true"])
    dead.wait()
    installed = make_app("installed", "3.4.8", "old")
    staged = make_app("staged", "3.4.9", "new")
    result = tmp_path / "result.json"
    workdir = tmp_path / "work"
    workdir.mkdir()
    script = launcher.build_helper_script(
        str(staged),
        str(installed),
        dead.pid,
        workdir=str(workdir),
        relaunch=False,
        expected_version="3.4.9",
        result_path=str(result),
    )
    helper = launcher.write_helper(script, workdir=str(workdir))
    completed = subprocess.run(["/bin/sh", helper], env=env, capture_output=True, text=True)
    assert completed.returncode == 0, completed.stderr
    assert (installed / "marker.txt").read_text() == "new"
    assert launcher.read_update_result(str(result))["status"] == "success"
    assert not (tmp_path / "installed" / "OrbitAutoPilot.app.previous").exists()

    # The helper copies a wrong version, detects it after the swap, restores
    # the previous build and records a failure instead of claiming success.
    wrong = make_app("wrong", "3.4.8", "wrong-new")
    result2 = tmp_path / "result2.json"
    workdir2 = tmp_path / "work2"
    workdir2.mkdir()
    script2 = launcher.build_helper_script(
        str(wrong),
        str(installed),
        dead.pid,
        workdir=str(workdir2),
        relaunch=False,
        expected_version="3.4.9",
        result_path=str(result2),
    )
    helper2 = launcher.write_helper(script2, workdir=str(workdir2))
    failed = subprocess.run(["/bin/sh", helper2], env=env, capture_output=True, text=True)
    assert failed.returncode == 1
    assert (installed / "marker.txt").read_text() == "new"
    assert (installed / "Contents" / "Info.plist").is_file()
    assert launcher.read_update_result(str(result2))["status"] == "failed"


def test_update_result_roundtrip_and_evaluation(tmp_path):
    path = tmp_path / "update_result.json"
    assert launcher.write_update_result(str(path), "pending", "3.6.0", target="C:\\Apps\\a.exe") is True
    loaded = launcher.read_update_result(str(path))
    assert loaded["status"] == "pending"
    assert loaded["version"] == "3.6.0"
    success = launcher.evaluate_update_result(loaded, "3.6.0")
    assert success["ok"] is True
    failed = launcher.evaluate_update_result(loaded, "3.5.9")
    assert failed["ok"] is False
    assert failed["reason"] == "not_applied"
    assert failed["download_url"] == launcher.RELEASE_PAGE_URL
    assert launcher.evaluate_update_result(dict(loaded, status="success"), "3.5.9")["reason"] == "still_old"
    assert launcher.evaluate_update_result(dict(loaded, status="failed"), "3.5.9")["reason"] == "failed"
    assert launcher.evaluate_update_result(dict(loaded, version="bad"), "3.5.9") is None
    assert launcher.clear_update_result(str(path)) is True
    assert launcher.read_update_result(str(path)) is None


def test_run_writes_a_pending_result_and_reports_the_target(monkeypatch, tmp_path):
    manifest = launcher.parse_manifest(
        dict(
            WINDOWS_MANIFEST,
            windows_sha256=hashlib.sha256(b"payload").hexdigest(),
        )
    )
    monkeypatch.setattr(launcher, "fetch_manifest", lambda *a, **k: manifest)
    monkeypatch.setattr(launcher, "current_version", lambda: "3.4.8")
    monkeypatch.setattr(
        launcher,
        "download",
        lambda url, destination, **kwargs: open(destination, "wb").write(b"payload") and destination,
    )
    staged_exe = tmp_path / "staged.exe"
    staged_exe.write_bytes(b"staged")
    (tmp_path / "staged.exe.version").write_text("3.5.0\n", encoding="utf-8")
    monkeypatch.setattr(launcher, "stage_archive", lambda *a, **k: str(staged_exe))
    monkeypatch.setattr(
        launcher,
        "apply_update",
        lambda staged, target, **kwargs: ("/tmp/helper.sh", None),
    )
    result_path = tmp_path / "result.json"
    target = tmp_path / "install" / "OrbitAutoPilot.exe"
    applied = launcher.run(
        "https://example.test/manifest.json",
        target_app=str(target),
        workdir=str(tmp_path / "work"),
        is_windows=True,
        result_path=str(result_path),
    )
    assert applied["target"] == str(target)
    assert applied["helper"] == "/tmp/helper.sh"
    assert applied["download_url"] == launcher.RELEASE_PAGE_URL
    pending = launcher.read_update_result(str(result_path))
    assert pending["status"] == "pending"
    assert pending["version"] == "3.5.0"
    assert pending["target"] == str(target)


def test_run_windows_helper_start_failure_is_an_install_error(monkeypatch, tmp_path):
    payload = _windows_zip_bytes()
    parsed = launcher.parse_manifest(
        {
            "version": "3.6.0",
            "windows_url": "https://example.test/OrbitAutoPilot-3.6.0-windows-x64.zip",
            "windows_sha256": hashlib.sha256(payload).hexdigest(),
        }
    )
    monkeypatch.setattr(launcher, "fetch_manifest", lambda *a, **k: parsed)
    monkeypatch.setattr(launcher, "current_version", lambda: "3.5.9")
    monkeypatch.setattr(
        launcher,
        "download",
        lambda url, destination, **kwargs: open(destination, "wb").write(payload)
        and destination,
    )

    def no_powershell(argv, **kwargs):
        raise OSError("powershell not found")

    target = tmp_path / "OrbitAutoPilot.exe"
    target.write_bytes(b"old")
    with pytest.raises(launcher.UpdateError, match="lancer le programme d'installation") as error:
        launcher.run(
            "https://example.test/manifest.json",
            target_app=str(target),
            workdir=str(tmp_path / "work"),
            spawn=no_powershell,
            is_windows=True,
        )
    assert error.value.kind == "install"
    assert target.read_bytes() == b"old"
