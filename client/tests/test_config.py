import os
import stat

from client.orbit import config


def test_version_is_read_from_the_version_file():
    path = os.path.join(os.path.dirname(os.path.dirname(__file__)), "VERSION")
    with open(path, "r", encoding="utf-8") as handle:
        expected = handle.read().strip()
    assert config.CURRENT_VERSION == expected
    assert config.CURRENT_VERSION != "0.0.0"


def test_resolve_resource_path_finds_version_file():
    path = config.resolve_resource_path(os.path.join("client", "VERSION"), "VERSION")
    assert path and os.path.isfile(path)


def test_resolve_resource_path_returns_none_when_missing():
    assert config.resolve_resource_path("definitely/not/here.txt") is None


def test_read_version_defaults_when_unreadable(monkeypatch):
    monkeypatch.setattr(config, "resolve_resource_path", lambda *paths: None)
    assert config.read_version() == "0.0.0"
    assert config.read_version(default="9.9.9") == "9.9.9"


def test_pick_writable_dir_selects_first_usable(tmp_path):
    blocker = tmp_path / "blocker"
    blocker.write_text("x")
    unusable = str(blocker / "nested")
    usable = tmp_path / "usable"
    assert config.pick_writable_dir([unusable, str(usable)]) == str(usable)
    assert usable.is_dir()


def test_pick_writable_dir_rejects_paths_that_cannot_be_created(tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("x")
    # A regular file cannot be used as a directory, and the probe must not throw.
    assert config.pick_writable_dir([str(blocker)]) is None


def test_restrict_permissions_ignores_errors(tmp_path):
    config.restrict_permissions(str(tmp_path / "does-not-exist"), 0o600)
    target = tmp_path / "secret.txt"
    target.write_text("value")
    config.restrict_permissions(str(target), 0o600)
    assert stat.S_IMODE(target.stat().st_mode) == 0o600


def test_emit_writes_a_line(capsys):
    config.emit("hello")
    assert capsys.readouterr().out == "hello\n"


def test_emit_tolerates_a_closed_stdout(monkeypatch):
    class Broken:
        def write(self, text):
            raise OSError("stream closed")

        def flush(self):
            raise OSError("stream closed")

    monkeypatch.setattr(config.sys, "stdout", Broken())
    config.emit("still fine")


def test_emit_tees_into_the_log_sink(capsys):
    lines = []
    config.set_log_sink(lines.append)
    try:
        config.emit("tee me")
    finally:
        config.set_log_sink(None)
    assert lines == ["tee me"]
    assert capsys.readouterr().out == "tee me\n"


def test_candidate_data_dirs_are_application_support_first():
    dirs = config.candidate_data_dirs()
    assert dirs
    if config.IS_MAC:
        assert "Application Support" in dirs[0]
        assert len(dirs) >= 3


def test_session_and_profile_live_in_the_data_dir():
    assert config.SESSION_PATH.startswith(config.DATA_DIR)
    assert os.path.basename(config.SESSION_PATH) == "session.bin"
    assert config.PROFILE_DIR.startswith(config.DATA_DIR)


def test_windows_data_dirs_stay_in_the_user_profile():
    dirs = config.candidate_data_dirs(
        environ={"APPDATA": r"C:\Users\me\AppData\Roaming", "LOCALAPPDATA": r"C:\Users\me\AppData\Local"},
        home=r"C:\Users\me",
        is_mac=False,
        is_windows=True,
    )
    import ntpath

    assert dirs[0] == ntpath.join(r"C:\Users\me\AppData\Roaming", "OrbitAutoPilot")
    assert dirs[1] == ntpath.join(r"C:\Users\me\AppData\Local", "OrbitAutoPilot")


def test_linux_source_runs_use_xdg_data_home():
    dirs = config.candidate_data_dirs(
        environ={"XDG_DATA_HOME": "/home/me/.data"}, home="/home/me", is_mac=False, is_windows=False
    )
    assert dirs[0] == "/home/me/.data/OrbitAutoPilot"
