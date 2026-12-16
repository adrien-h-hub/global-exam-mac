"""Guided setup checks must report machine facts and repair only safe things."""

import os
from types import SimpleNamespace

import pytest

from client.orbit import config, engine, health, session


ALL_OK = {check_id: True for check_id in health.CHECK_IDS}


class Result:
    def __init__(self, stdout="", stderr="", returncode=0):
        self.stdout = stdout
        self.stderr = stderr
        self.returncode = returncode


def test_check_ids_and_repairs_are_stable():
    assert health.CHECK_IDS == (
        "data_dir",
        "browser",
        "driver",
        "keychain",
        "disk",
        "signature",
    )
    assert health.REPAIRS == ("install_chromium", "clear_locks", "open_data_dir")


def test_report_has_ordered_checks_and_an_overall_status():
    report = health.check_report(probes=ALL_OK)
    assert [item["id"] for item in report["checks"]] == list(health.CHECK_IDS)
    assert report["status"] == "ok"
    assert report["repairable"] == 0
    for item in report["checks"]:
        assert set(item) == {"id", "status", "detail", "repair"}
        assert item["status"] == "ok"


def test_probe_dicts_and_booleans_are_normalised():
    probes = dict(ALL_OK, browser={"status": "warn", "detail": "Edge"}, driver=False)
    report = health.check_report(probes=probes)
    checks = {item["id"]: item for item in report["checks"]}
    assert checks["browser"] == {
        "id": "browser",
        "status": "warn",
        "detail": "Edge",
        "repair": "",
    }
    assert checks["driver"]["status"] == "fail"
    assert report["status"] == "fail"


def test_invalid_probe_status_becomes_unknown():
    report = health.check_report(probes=dict(ALL_OK, disk={"status": "purple"}))
    checks = {item["id"]: item for item in report["checks"]}
    assert checks["disk"]["status"] == "unknown"


def test_worst_status_prefers_fail_then_warn_then_unknown():
    report = health.check_report(
        probes=dict(
            ALL_OK,
            browser={"status": "warn"},
            driver={"status": "fail"},
            signature={"status": "unknown"},
        )
    )
    assert report["status"] == "fail"

    report = health.check_report(
        probes=dict(ALL_OK, browser={"status": "warn"}, signature={"status": "unknown"})
    )
    assert report["status"] == "warn"

    report = health.check_report(probes=dict(ALL_OK, signature={"status": "unknown"}))
    assert report["status"] == "unknown"


def test_browser_missing_offers_the_chromium_repair(monkeypatch):
    monkeypatch.setattr(engine, "detect_installed_browsers", lambda: [])
    monkeypatch.setattr(engine, "playwright_chromium_installed", lambda: False)
    probes = {key: True for key in health.CHECK_IDS if key != "browser"}
    report = health.check_report(probes=probes, is_mac=True)
    browser = {item["id"]: item for item in report["checks"]}["browser"]
    assert browser["status"] == "fail"
    assert browser["repair"] == "install_chromium"
    assert report["repairable"] == 1


def test_installed_browser_or_chromium_satisfies_the_browser_check(monkeypatch):
    monkeypatch.setattr(
        engine, "detect_installed_browsers", lambda: [SimpleNamespace(name="Google Chrome")]
    )
    assert health._browser_check(True)["status"] == "ok"
    assert "Google Chrome" in health._browser_check(True)["detail"]

    monkeypatch.setattr(engine, "detect_installed_browsers", lambda: [])
    monkeypatch.setattr(engine, "playwright_chromium_installed", lambda: True)
    assert health._browser_check(True)["status"] == "ok"
    assert health._browser_check(True)["detail"] == "Chromium"


def test_unwritable_data_dir_is_a_failure(monkeypatch):
    monkeypatch.setattr(config, "pick_writable_dir", lambda directories: None)
    probes = {key: True for key in health.CHECK_IDS if key != "data_dir"}
    report = health.check_report(probes=probes, is_mac=False)
    data_dir = {item["id"]: item for item in report["checks"]}["data_dir"]
    assert data_dir["status"] == "fail"
    assert config.DATA_DIR in data_dir["detail"]


def test_disk_check_warns_below_half_a_gigabyte(monkeypatch):
    monkeypatch.setattr(
        health.shutil, "disk_usage", lambda path: SimpleNamespace(free=100 * 1024 * 1024)
    )
    assert health._disk_check()["status"] == "warn"
    assert health._disk_check()["detail"].startswith("0.1 GB free")

    monkeypatch.setattr(
        health.shutil, "disk_usage", lambda path: SimpleNamespace(free=2 * 1024 ** 3)
    )
    assert health._disk_check()["status"] == "ok"

    def boom(path):
        raise OSError("disk vanished")

    monkeypatch.setattr(health.shutil, "disk_usage", boom)
    assert health._disk_check()["status"] == "fail"


def test_keychain_absence_is_only_a_warning(monkeypatch):
    monkeypatch.setattr(session, "keychain_probe", lambda is_mac=None: False)
    check = health._keychain_check(True)
    assert check["status"] == "warn"
    assert "fallback" in check["detail"]


@pytest.mark.parametrize(
    "output, status, detail",
    [
        ("Authority=Developer ID Application: ACME (TEAM)\n", "ok", "Developer ID"),
        ("Signature=adhoc\n", "warn", "ad-hoc signature"),
        ("", "warn", "unsigned"),
        ("something else", "warn", "unsigned"),
    ],
)
def test_parse_signature(output, status, detail):
    assert health.parse_signature(output) == (status, detail)


def test_signature_is_unknown_off_mac_and_when_codesign_is_missing():
    check = health._signature_check(False)
    assert check["status"] == "unknown"
    assert check["detail"] == "not macOS"

    def boom(argv, **kwargs):
        raise OSError("codesign missing")

    assert health._signature_check(True, runner=boom)["status"] == "unknown"


def test_signature_uses_the_injected_runner():
    calls = []

    def runner(argv, **kwargs):
        calls.append(argv)
        return Result(stderr="Signature=adhoc\n")

    check = health._signature_check(True, runner=runner)
    assert calls and calls[0][0] == "codesign"
    assert check["status"] == "warn"
    assert check["detail"] == "ad-hoc signature"


def test_signature_probe_skips_the_codesign_call(monkeypatch):
    def should_not_run(*args, **kwargs):
        raise AssertionError("probes must win over the real command")

    report = health.check_report(probes=ALL_OK, is_mac=True, runner=should_not_run)
    assert report["status"] == "ok"


def test_summarise_renders_counts():
    assert health.summarise(health.check_report(probes=ALL_OK)) == "6/6 checks ok"
    mixed = health.check_report(
        probes=dict(ALL_OK, browser={"status": "fail"}, disk={"status": "warn"})
    )
    assert health.summarise(mixed) == "4/6 checks ok, 1 warn, 1 fail"
    assert health.summarise({}) == "no checks"


def test_install_chromium_repair_rechecks_readiness(monkeypatch):
    logged = []
    monkeypatch.setattr(engine, "install_playwright_chromium", lambda log: log("installing"))
    monkeypatch.setattr(engine, "playwright_chromium_installed", lambda: True)
    ok, detail = health.run_repair("install_chromium", log=logged.append)
    assert ok is True
    assert detail == "Chromium installed"
    assert logged == ["[SETUP] Installing Chromium...", "installing"]

    monkeypatch.setattr(engine, "playwright_chromium_installed", lambda: False)
    assert health.run_repair("install_chromium") == (
        False,
        "Chromium install did not complete",
    )


def test_install_chromium_repair_reports_an_exception(monkeypatch):
    def boom(log):
        raise OSError("no network")

    monkeypatch.setattr(engine, "install_playwright_chromium", boom)
    ok, detail = health.run_repair("install_chromium")
    assert ok is False
    assert detail == "OSError"


def test_clear_locks_repair_creates_and_cleans_the_profile(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(config, "PROFILE_DIR", str(tmp_path / "profile"))
    seen = []
    monkeypatch.setattr(
        engine,
        "clear_singleton_locks",
        lambda path: seen.append(path) or ["SingletonLock"],
    )
    ok, detail = health.run_repair("clear_locks")
    assert ok is True
    assert detail == "removed=SingletonLock"
    assert os.path.isdir(engine.profile_directory(str(tmp_path / "profile")))
    assert len(seen) == 3
    assert os.path.isdir(tmp_path / "profiles" / "compte-1")
    assert os.path.isdir(tmp_path / "profiles" / "compte-2")

    monkeypatch.setattr(engine, "clear_singleton_locks", lambda path: [])
    assert health.run_repair("clear_locks") == (True, "removed=none")


def test_open_data_dir_repair_is_mac_only(monkeypatch):
    calls = []
    monkeypatch.setattr(config, "IS_MAC", True)
    monkeypatch.setattr(health.subprocess, "run", lambda argv, **kwargs: calls.append(argv))
    ok, detail = health.run_repair("open_data_dir")
    assert ok is True
    assert calls == [["open", config.DATA_DIR]]
    assert detail == config.DATA_DIR

    monkeypatch.setattr(config, "IS_MAC", False)
    assert health.run_repair("open_data_dir") == (False, "not macOS")


def test_unknown_repair_is_refused():
    assert health.run_repair("delete_everything") == (
        False,
        "unknown repair: delete_everything",
    )


def test_windows_signature_uses_authenticode(monkeypatch):
    from types import SimpleNamespace

    def runner(argv, **kwargs):
        return SimpleNamespace(stdout="Valid\n", stderr="", returncode=0)

    check = health._signature_check(False, runner=runner, is_windows=True)
    assert check["status"] == "ok"
    assert check["detail"] == "signed"
    assert health.parse_authenticode("NotSigned")[0] == "warn"
    assert health.parse_authenticode("")[0] == "warn"
