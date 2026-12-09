import json
import os
import stat
import zipfile
from datetime import datetime

from client.orbit import support

HWID = "mac-c859de92ff110746"


def test_redact_hwid_never_contains_the_full_value():
    redacted = support.redact_hwid(HWID)
    assert redacted == "mac-…0746"
    assert HWID not in redacted
    assert support.redact_hwid("") == ""
    assert support.redact_hwid(None) == ""
    assert support.redact_hwid("abc") == "…"


def test_redact_home_replaces_the_user_directory(tmp_path):
    path = str(tmp_path / "Library" / "Application Support" / "OrbitAutoPilot")
    assert support.redact_home(path, home=str(tmp_path)).startswith("~")
    assert support.redact_home(path, home="/elsewhere") == path


def test_gather_diagnostics_is_redacted_and_complete():
    report = support.gather_diagnostics(
        is_mac=False,
        probes={
            "browsers": ["Google Chrome", "Brave Browser"],
            "chromium": True,
            "keychain": True,
            "hwid": HWID,
            "hwid_source": "ioreg",
            "session_file": True,
            "appearance": "light",
        },
        version="3.4.8",
        data_dir="/tmp/orbit-data",
        log_path="/tmp/orbit-data/orbitautopilot.log",
        now=datetime(2026, 12, 8, 12, 0, 0),
    )
    assert report["app"]["version"] == "3.4.8"
    assert report["app"]["appearance"] == "light"
    assert report["browsers"]["installed"] == ["Google Chrome", "Brave Browser"]
    assert report["browsers"]["chromium_installed"] is True
    assert report["security"]["keychain_available"] is True
    assert report["security"]["hwid_redacted"] == "mac-…0746"
    assert report["security"]["secrets_redacted"] is True
    assert report["security"]["session_file_present"] is True
    assert report["paths"]["data_dir"] == "/tmp/orbit-data"
    assert "generated_at" in report

    serialised = json.dumps(report)
    assert HWID not in serialised
    assert "license_key" not in serialised
    assert "password" not in serialised


def test_gather_diagnostics_uses_sw_vers_on_mac():
    calls = []

    class Result:
        def __init__(self, stdout="26.1\n"):
            self.stdout = stdout
            self.stderr = ""
            self.returncode = 0

    def runner(argv, **kwargs):
        calls.append(argv)
        if argv[0] == "sw_vers":
            return Result("26.1\n")
        return Result("", returncode=1)

    report = support.gather_diagnostics(
        is_mac=True,
        runner=runner,
        probes={
            "browsers": [],
            "chromium": False,
            "keychain": False,
            "hwid": HWID,
            "session_file": False,
            "appearance": "dark",
        },
        data_dir="/tmp/data",
        log_path="/tmp/data/log",
    )
    assert report["system"]["macos_version"] == "26.1"
    assert ["sw_vers", "-productVersion"] in calls


def test_gather_diagnostics_defaults_never_raise():
    report = support.gather_diagnostics(is_mac=False)
    assert report["app"]["name"] == "OrbitAutoPilot"
    assert isinstance(report["browsers"]["installed"], list)
    assert report["security"]["secrets_redacted"] is True


def test_format_diagnostics_flattens_sections():
    text = support.format_diagnostics(
        {
            "app": {"version": "3.4.8", "frozen": False},
            "security": {"keychain_available": True, "hwid_redacted": "mac-…0746"},
            "browsers": {"installed": ["Google Chrome"], "chromium_installed": False},
        }
    )
    assert "app.version: 3.4.8" in text
    assert "app.frozen: false" in text
    assert "security.keychain_available: true" in text
    assert "browsers.installed: Google Chrome" in text


def test_recent_log_lines_returns_the_tail(tmp_path):
    path = tmp_path / "app.log"
    path.write_text("\n".join(f"line {index}" for index in range(50)) + "\n")
    assert support.recent_log_lines(str(path), limit=3) == ["line 47", "line 48", "line 49"]
    assert support.recent_log_lines(str(path), limit=0) == [
        f"line {index}" for index in range(50)
    ]
    assert support.recent_log_lines(str(tmp_path / "missing.log")) == []
    assert support.recent_log_lines("") == []


def test_default_bundle_dir_prefers_desktop_then_downloads(tmp_path):
    desktop = tmp_path / "Desktop"
    desktop.mkdir()
    assert support.default_bundle_dir(home=str(tmp_path)) == str(desktop)

    desktop.rmdir()
    downloads = tmp_path / "Downloads"
    downloads.mkdir()
    assert support.default_bundle_dir(home=str(tmp_path)) == str(downloads)


def test_default_bundle_dir_falls_back_to_temp(tmp_path):
    assert support.default_bundle_dir(home=str(tmp_path)) == support.tempfile.gettempdir()


def test_write_support_bundle_contains_diagnostics_and_log(tmp_path):
    log = tmp_path / "orbitautopilot.log"
    log.write_text("2026-12-08 INFO engine ready\n2026-12-08 INFO browser launched\n")
    report = support.gather_diagnostics(
        is_mac=False,
        probes={
            "browsers": [],
            "chromium": False,
            "keychain": False,
            "hwid": HWID,
            "session_file": False,
            "appearance": "dark",
        },
        data_dir=str(tmp_path),
        log_path=str(log),
    )
    archive = support.write_support_bundle(
        str(tmp_path),
        report=report,
        log_path=str(log),
        timestamp=datetime(2026, 12, 8, 12, 0, 0),
    )
    assert archive.endswith("OrbitAutoPilot-support-20261208-120000.zip")
    with zipfile.ZipFile(archive) as bundle:
        names = set(bundle.namelist())
        stored = json.loads(bundle.read("diagnostics.json").decode("utf-8"))
        text = bundle.read("diagnostics.txt").decode("utf-8")
        log_text = bundle.read("orbitautopilot.log").decode("utf-8")
    assert {"diagnostics.json", "diagnostics.txt", "orbitautopilot.log"} <= names
    assert stored["security"]["hwid_redacted"] == "mac-…0746"
    assert "app.version" in text
    assert "browser launched" in log_text
    assert HWID not in json.dumps(stored)


def test_write_support_bundle_omits_an_empty_log(tmp_path):
    report = support.gather_diagnostics(is_mac=False, data_dir=str(tmp_path), log_path=str(tmp_path / "none.log"))
    archive = support.write_support_bundle(
        str(tmp_path), report=report, log_path=str(tmp_path / "none.log"), timestamp=datetime(2026, 1, 2, 3, 4, 5)
    )
    with zipfile.ZipFile(archive) as bundle:
        assert "orbitautopilot.log" not in bundle.namelist()


def test_write_support_bundle_is_owner_only(tmp_path):
    report = support.gather_diagnostics(is_mac=False, data_dir=str(tmp_path), log_path=str(tmp_path / "none.log"))
    archive = support.write_support_bundle(
        str(tmp_path), report=report, log_path=str(tmp_path / "none.log")
    )
    assert stat.S_IMODE(os.stat(archive).st_mode) == 0o600


def test_write_support_bundle_never_overwrites(tmp_path):
    report = support.gather_diagnostics(is_mac=False, data_dir=str(tmp_path), log_path=str(tmp_path / "none.log"))
    stamp = datetime(2026, 5, 6, 7, 8, 9)
    first = support.write_support_bundle(str(tmp_path), report=report, log_path=str(tmp_path / "none.log"), timestamp=stamp)
    second = support.write_support_bundle(str(tmp_path), report=report, log_path=str(tmp_path / "none.log"), timestamp=stamp)
    assert first != second
    assert second.endswith("-2.zip")


def test_engine_selector_health_is_reported_without_exam_content():
    report = support.gather_diagnostics(
        is_mac=False,
        probes={
            "browsers": [],
            "chromium": False,
            "keychain": False,
            "hwid": HWID,
            "session_file": False,
            "appearance": "dark",
            "selector_health": {"app": 2, "buttons": 1, "answers": 0},
            "last_engine_error": "x" * 400,
        },
        data_dir="/tmp/data",
        log_path="/tmp/data/log",
    )
    assert report["engine"]["selector_health"] == {
        "app": 2,
        "buttons": 1,
        "answers": 0,
    }
    assert report["engine"]["missing_selectors"] == ["answers"]
    assert len(report["engine"]["last_error"]) == 300


def test_support_reads_the_persisted_traceback_and_selector_health(monkeypatch, tmp_path):
    from client.orbit import engine

    path = tmp_path / "engine_error.json"
    try:
        raise RuntimeError("boom")
    except RuntimeError as exc:
        engine.write_engine_error(
            exc,
            path=str(path),
            context={"selector_report": {"app": 2, "answers": 0}},
        )
    monkeypatch.setattr(engine, "ENGINE_ERROR_PATH", str(path))
    report = support.gather_diagnostics(
        is_mac=False,
        probes={
            "browsers": [],
            "chromium": False,
            "keychain": False,
            "hwid": HWID,
            "session_file": False,
            "appearance": "dark",
        },
        data_dir=str(tmp_path),
        log_path=str(tmp_path / "none.log"),
    )
    assert report["engine"]["last_error"] == "boom"
    assert report["engine"]["last_error_type"] == "RuntimeError"
    assert "Traceback" in report["engine"]["last_error_traceback"]
    assert report["engine"]["selector_health"] == {"app": 2, "answers": 0}
    assert report["engine"]["missing_selectors"] == ["answers"]


def test_engine_probes_accept_bad_values_without_raising():
    report = support.gather_diagnostics(
        is_mac=False,
        probes={
            "browsers": [],
            "chromium": False,
            "keychain": False,
            "hwid": HWID,
            "session_file": False,
            "appearance": "dark",
            "selector_health": ["not", "a", "dict"],
        },
        data_dir="/tmp/data",
        log_path="/tmp/data/log",
    )
    assert report["engine"]["selector_health"] == {}
    assert report["engine"]["missing_selectors"] == []


def test_write_support_bundle_forwards_live_probes(monkeypatch, tmp_path):
    seen = {}

    def fake_gather(*args, **kwargs):
        seen.update(kwargs)
        return {
            "app": {"name": "OrbitAutoPilot", "version": "3.5.0"},
            "security": {"hwid_redacted": "mac-…0746", "secrets_redacted": True},
        }

    monkeypatch.setattr(support, "gather_diagnostics", fake_gather)
    probes = {"selector_health": {"app": 1}, "last_engine_error": "boom"}
    archive = support.write_support_bundle(
        str(tmp_path),
        probes=probes,
        log_path=str(tmp_path / "none.log"),
        timestamp=datetime(2026, 1, 2, 3, 4, 5),
    )
    assert seen["probes"] == probes
    assert os.path.isfile(archive)
