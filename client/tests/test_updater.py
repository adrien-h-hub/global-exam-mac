import hashlib
import os
import stat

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
    assert launcher.version_key("v3.4.8") == (3, 4, 8)
    assert launcher.version_key(None) == (0,)
    assert launcher.is_newer("3.5.0", "3.4.8")
    assert not launcher.is_newer("3.4.8", "3.4.8")
    assert not launcher.is_newer("3.4.1", "3.4.8")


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
    assert 'ditto "/tmp/staged/OrbitAutoPilot.app" "/Applications/OrbitAutoPilot.app"' in script
    assert "xattr -dr com.apple.quarantine" in script
    assert 'open "/Applications/OrbitAutoPilot.app"' in script
    assert 'rm -rf "/tmp/orbit-update-abc"' in script
    # The swap must happen after the running app has exited.
    assert script.index("kill -0") < script.index("rm -rf")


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
    assert launcher.installed_app_path("/Applications") == "/Applications/OrbitAutoPilot.app"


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
    assert "Mise à jour impossible" in capsys.readouterr().out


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

    with pytest.raises(launcher.UpdateError, match="hors ligne"):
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
