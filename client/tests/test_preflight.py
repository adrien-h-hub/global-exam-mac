"""Preflight checks and the 12-hour offline licence grace window."""

import asyncio
import json
import time
from types import SimpleNamespace

import pytest

from client.orbit import i18n, preflight

VALID = {
    "license_key": "key",
    "plan": "month",
    "start_date": "2026-12-01",
    "end_date": "2999-12-31",
    "status": "active",
}
HOUR = 3600


def _checker(status, data):
    def check(client, username, license_key, hwid):
        return status, data

    return check


def test_valid_licence_passes_and_is_cached(tmp_path):
    path = tmp_path / "licence_cache.json"
    calls = []

    def checker(client, username, license_key, hwid):
        calls.append((client, username, license_key, hwid))
        return "valid", VALID

    check = preflight.check_licence(
        "client",
        "user",
        "key",
        "hwid",
        cache_path=str(path),
        now=1000.0,
        checker=checker,
    )

    assert check["status"] == "ok"
    assert check["reason"] == "valid"
    assert check["offline"] is False
    assert check["licence"] == VALID
    assert calls == [("client", "user", "key", "hwid")]
    cache = preflight.load_licence_cache(path, licence_key="key")
    assert cache["checked_at"] == 1000.0
    assert cache["licence"] == VALID


@pytest.mark.parametrize("status", ["blocked", "expired", "invalid"])
def test_refused_licence_clears_a_previous_good_cache(tmp_path, status):
    path = tmp_path / "licence_cache.json"
    assert preflight.save_licence_cache(VALID, checked_at=1000.0, path=str(path), licence_key="key")
    assert preflight.load_licence_cache(path, licence_key="key") is not None

    check = preflight.check_licence(
        "client",
        "user",
        "key",
        "hwid",
        cache_path=str(path),
        now=1100.0,
        checker=_checker(status, {"error": status}),
    )

    assert check["status"] == "fail"
    assert check["reason"] == status
    assert preflight.load_licence_cache(path, licence_key="key") is None


def test_blocked_or_expired_payloads_are_never_saved(tmp_path):
    path = tmp_path / "licence_cache.json"
    assert preflight.save_licence_cache(VALID, checked_at=1000.0, path=str(path), licence_key="key")
    assert not preflight.save_licence_cache(
        {"status": "blocked", "end_date": "2999-12-31"},
        path=str(path),
        licence_key="key",
    )
    assert preflight.load_licence_cache(path, licence_key="key") is None

    assert preflight.save_licence_cache(VALID, checked_at=1000.0, path=str(path), licence_key="key")
    check = preflight.check_licence(
        "client",
        "user",
        "key",
        "hwid",
        cache_path=str(path),
        now=1100.0,
        checker=_checker("valid", {"status": "expired", "end_date": "2999-12-31"}),
    )
    assert check["status"] == "fail"
    assert check["reason"] == "expired"
    assert preflight.load_licence_cache(path, licence_key="key") is None


def test_offline_grace_allows_the_last_good_check_for_twelve_hours(tmp_path):
    path = tmp_path / "licence_cache.json"
    assert preflight.save_licence_cache(VALID, checked_at=1000.0, path=str(path), licence_key="key")

    check = preflight.check_licence(
        "client",
        "user",
        "key",
        "hwid",
        cache_path=str(path),
        now=1000.0 + 5 * HOUR,
        checker=_checker("unavailable", {"error": "network"}),
    )

    assert check["status"] == "warn"
    assert check["reason"] == "offline_grace"
    assert check["offline"] is True
    assert check["age_seconds"] == 5 * HOUR
    assert check["remaining_seconds"] == 7 * HOUR
    assert check["licence"] == VALID
    # The cached timestamp is not refreshed while offline.
    assert preflight.load_licence_cache(path, licence_key="key")["checked_at"] == 1000.0

    still_allowed = preflight.check_licence(
        "client",
        "user",
        "key",
        "hwid",
        cache_path=str(path),
        now=1000.0 + 12 * HOUR,
        checker=_checker("unavailable", None),
    )
    assert still_allowed["status"] == "warn"


def test_offline_grace_stops_after_twelve_hours(tmp_path):
    path = tmp_path / "licence_cache.json"
    assert preflight.save_licence_cache(VALID, checked_at=1000.0, path=str(path), licence_key="key")

    check = preflight.check_licence(
        "client",
        "user",
        "key",
        "hwid",
        cache_path=str(path),
        now=1000.0 + 12 * HOUR + 1,
        checker=_checker("unavailable", None),
    )

    assert check["status"] == "fail"
    assert check["reason"] == "offline_grace_expired"
    assert check["offline"] is True
    assert check["age_seconds"] == 12 * HOUR + 1
    assert preflight.load_licence_cache(path, licence_key="key") is None


def test_offline_checker_exception_uses_grace_or_fails_without_cache(tmp_path):
    path = tmp_path / "licence_cache.json"
    without_cache = preflight.check_licence(
        "client",
        "user",
        "key",
        "hwid",
        cache_path=str(path),
        now=1000.0,
        checker=lambda *args: (_ for _ in ()).throw(ConnectionError("offline")),
    )
    assert without_cache["status"] == "fail"
    assert without_cache["reason"] == "offline_no_cache"

    assert preflight.save_licence_cache(VALID, checked_at=1000.0, path=str(path), licence_key="key")
    with_grace = preflight.check_licence(
        "client",
        "user",
        "key",
        "hwid",
        cache_path=str(path),
        now=1000.0 + HOUR,
        checker=lambda *args: (_ for _ in ()).throw(ConnectionError("offline")),
    )
    assert with_grace["status"] == "warn"
    assert with_grace["reason"] == "offline_grace"


def test_a_slow_licence_server_falls_back_to_the_grace_window(tmp_path):
    path = tmp_path / "licence_cache.json"
    assert preflight.save_licence_cache(VALID, checked_at=1000.0, path=str(path), licence_key="key")

    def slow(*args):
        time.sleep(0.2)
        return "valid", VALID

    check = preflight.check_licence(
        "client",
        "user",
        "key",
        "hwid",
        cache_path=str(path),
        now=1000.0 + HOUR,
        checker=slow,
        timeout=0.02,
    )
    assert check["status"] == "warn"
    assert check["reason"] == "offline_grace"


def test_offline_grace_rejects_crafted_blocked_or_expired_cache(tmp_path):
    path = tmp_path / "licence_cache.json"
    for status in ("blocked", "expired"):
        path.write_text(
            json.dumps({"checked_at": 1000.0, "licence": {"status": status}}),
            encoding="utf-8",
        )
        check = preflight.check_licence(
            "client",
            "user",
            "key",
            "hwid",
            cache_path=str(path),
            now=1000.0 + HOUR,
            checker=_checker("unavailable", None),
        )
        assert check["status"] == "fail"
        assert check["reason"] == "offline_no_cache"
        assert not path.exists()


def test_cache_is_bound_to_the_licence_key_hash(tmp_path):
    path = tmp_path / "licence_cache.json"
    assert preflight.save_licence_cache(
        VALID, checked_at=1000.0, path=str(path), licence_key="key"
    )
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload.get("licence_key_hash")
    assert "key" not in json.dumps(payload.get("licence_key_hash"))
    assert preflight.load_licence_cache(path, licence_key="key") is not None
    assert preflight.load_licence_cache(path, licence_key="other") is None
    check = preflight.check_licence(
        "client",
        "user",
        "other",
        "hwid",
        cache_path=str(path),
        now=1000.0 + HOUR,
        checker=_checker("unavailable", None),
    )
    assert check["status"] == "fail"
    assert check["reason"] == "offline_no_cache"
    assert not path.exists()


def test_cache_rejects_future_and_non_finite_timestamps(tmp_path):
    path = tmp_path / "licence_cache.json"
    assert preflight.save_licence_cache(
        VALID, checked_at=1000.0, path=str(path), licence_key="key"
    )
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["checked_at"] = 1000.0 + 24 * HOUR
    path.write_text(json.dumps(payload), encoding="utf-8")
    check = preflight.check_licence(
        "client",
        "user",
        "key",
        "hwid",
        cache_path=str(path),
        now=1000.0 + HOUR,
        checker=_checker("unavailable", None),
    )
    assert check["status"] == "fail"
    assert check["reason"] == "offline_grace_expired"
    assert not path.exists()

    assert preflight.offline_grace(1000.0 + 61, now=1000.0)["allowed"] is False
    for bad in (float("nan"), float("inf"), float("-inf")):
        assert preflight.offline_grace(bad, now=1000.0)["allowed"] is False
        assert preflight.save_licence_cache(
            VALID, checked_at=bad, path=str(path), licence_key="key"
        ) is False
    assert preflight.save_licence_cache(
        VALID, checked_at=1000.0, path=str(path), licence_key="key"
    )
    raw = path.read_text(encoding="utf-8")
    path.write_text(raw.replace("1000.0", "NaN"), encoding="utf-8")
    assert preflight.load_licence_cache(path, licence_key="key") is None


def test_cache_rejects_missing_or_malformed_licence_fields(tmp_path):
    path = tmp_path / "licence_cache.json"
    assert preflight.save_licence_cache(
        VALID, checked_at=1000.0, path=str(path), licence_key="key"
    )
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["licence"] = {"status": "active", "license_key": "key"}
    path.write_text(json.dumps(payload), encoding="utf-8")
    assert preflight.load_licence_cache(path, licence_key="key") is None
    check = preflight.check_licence(
        "client",
        "user",
        "key",
        "hwid",
        cache_path=str(path),
        now=1000.0 + HOUR,
        checker=_checker("unavailable", None),
    )
    assert check["status"] == "fail"
    assert check["reason"] == "offline_no_cache"


def test_offline_grace_helper_handles_bad_timestamps():
    assert preflight.offline_grace(1000.0, now=1000.0 + 12 * HOUR)["allowed"] is True
    assert preflight.offline_grace(1000.0, now=1000.0 + 12 * HOUR + 1)["allowed"] is False
    assert preflight.offline_grace(None)["allowed"] is False
    assert preflight.offline_grace("bad")["age_seconds"] is None


def test_browser_check_driver_missing_and_no_browser():
    missing_driver = preflight.check_browser(
        driver=lambda: None, detect=lambda: [], chromium=lambda: False
    )
    assert missing_driver["status"] == "fail"
    assert missing_driver["reason"] == "driver_missing"

    no_browser = preflight.check_browser(
        driver=lambda: ["/bin/python"],
        driver_exists=lambda path: True,
        detect=lambda: [],
        chromium=lambda: False,
    )
    assert no_browser["status"] == "fail"
    assert no_browser["reason"] == "no_browser"


def test_browser_check_requires_a_real_launch_and_reports_failure():
    candidate = SimpleNamespace(name="Google Chrome", launch_options=lambda: {"channel": "chrome"})
    seen = []

    def working(installed, chromium_ready):
        seen.append((installed, chromium_ready))
        return True, "Google Chrome"

    check = preflight.check_browser(
        driver=lambda: ["/bin/python"],
        driver_exists=lambda path: True,
        detect=lambda: [candidate],
        chromium=lambda: False,
        launch_probe=working,
    )
    assert check["status"] == "ok"
    assert check["reason"] == "ready"
    assert check["detail"] == "Google Chrome"
    assert len(seen) == 1

    failed = preflight.check_browser(
        driver=lambda: ["/bin/python"],
        driver_exists=lambda path: True,
        detect=lambda: [candidate],
        chromium=lambda: False,
        launch_probe=lambda installed, ready: (False, "boom"),
    )
    assert failed["status"] == "fail"
    assert failed["reason"] == "launch_failed"
    assert failed["detail"] == "boom"

    timed_out = preflight.check_browser(
        driver=lambda: ["/bin/python"],
        driver_exists=lambda path: True,
        detect=lambda: [],
        chromium=lambda: True,
        launch_probe=lambda installed, ready: (False, "timeout"),
    )
    assert timed_out["status"] == "fail"
    assert timed_out["reason"] == "launch_timeout"

    raised = preflight.check_browser(
        driver=lambda: ["/bin/python"],
        driver_exists=lambda path: True,
        detect=lambda: [],
        chromium=lambda: True,
        launch_probe=lambda installed, ready: (_ for _ in ()).throw(RuntimeError("crash")),
    )
    assert raised["status"] == "fail"
    assert raised["reason"] == "launch_failed"
    assert raised["detail"] == "crash"


def test_browser_check_can_trust_an_already_running_browser():
    def must_not_launch(installed, ready):
        raise AssertionError("a running browser is already launchable")

    check = preflight.check_browser(
        driver=lambda: ["/bin/python"],
        driver_exists=lambda path: True,
        detect=lambda: [],
        chromium=lambda: True,
        assume_launchable=True,
        launch_probe=must_not_launch,
    )
    assert check["status"] == "ok"
    assert check["reason"] == "ready"


def test_globalexam_requires_a_reachable_globalexam_page():
    other_site = preflight.check_globalexam(
        lambda: {"url": "https://example.com/", "reachable": True}
    )
    assert other_site["status"] == "fail"
    assert other_site["reason"] == "unreachable"

    offline = preflight.check_globalexam(
        lambda: {
            "url": "https://app.global-exam.com/activity/1/content/2",
            "host": "app.global-exam.com",
            "path": "/activity/1/content/2",
            "reachable": False,
        }
    )
    assert offline["status"] == "fail"
    assert offline["reason"] == "unreachable"


def test_globalexam_login_page_or_password_form_is_not_signed_in():
    states = (
        {
            "url": "https://auth.global-exam.com/login",
            "host": "auth.global-exam.com",
            "path": "/login",
            "reachable": True,
        },
        {
            "url": "https://app.global-exam.com/login",
            "host": "app.global-exam.com",
            "path": "/login",
            "reachable": True,
        },
        {
            "url": "https://app.global-exam.com/activity/1/content/2",
            "host": "app.global-exam.com",
            "path": "/activity/1/content/2",
            "reachable": True,
            "has_login_form": True,
        },
    )
    for state in states:
        check = preflight.check_globalexam(lambda state=state: state)
        assert check["status"] == "fail"
        assert check["reason"] == "not_signed_in"


def test_globalexam_signed_in_activity_page_passes():
    check = preflight.check_globalexam(
        lambda: {
            "url": "https://app.global-exam.com/activity/1/content/2",
            "host": "app.global-exam.com",
            "path": "/activity/1/content/2",
            "reachable": True,
            "has_login_form": False,
            "has_activity": True,
        }
    )
    assert check["status"] == "ok"
    assert check["reason"] == "signed_in"


def test_globalexam_signed_in_without_an_activity_page_fails():
    dashboard = preflight.check_globalexam(
        lambda: {
            "url": "https://app.global-exam.com/dashboard",
            "host": "app.global-exam.com",
            "path": "/dashboard",
            "reachable": True,
        }
    )
    assert dashboard["status"] == "fail"
    assert dashboard["reason"] == "activity_missing"

    result_page = preflight.check_globalexam(
        lambda: {
            "url": "https://app.global-exam.com/activity/1/result",
            "host": "app.global-exam.com",
            "path": "/activity/1/result",
            "reachable": True,
        }
    )
    assert result_page["status"] == "fail"
    assert result_page["reason"] == "activity_missing"


def test_globalexam_not_ready_and_probe_errors_fail_clearly():
    assert preflight.check_globalexam(lambda: {"not_ready": True})["reason"] == "not_ready"
    assert preflight.check_globalexam(None)["reason"] == "not_ready"

    def broken():
        raise RuntimeError("page closed")

    broken_check = preflight.check_globalexam(broken)
    assert broken_check["status"] == "fail"
    assert broken_check["reason"] == "unreachable"
    assert "page closed" in broken_check["detail"]


def test_live_page_probe_reuses_the_existing_page():
    class FakePage:
        def __init__(self):
            self.scripts = []

        async def evaluate(self, script):
            self.scripts.append(script)
            return {
                "url": "https://app.global-exam.com/activity/1/content/2",
                "host": "app.global-exam.com",
                "path": "/activity/1/content/2",
                "reachable": True,
                "has_login_form": False,
                "has_activity": True,
            }

    page = FakePage()
    state = asyncio.run(preflight.probe_globalexam_page(page))
    assert len(page.scripts) == 1
    assert state["has_activity"] is True
    assert preflight.evaluate_page_state(state)["status"] == "ok"


def test_report_is_ok_with_offline_warning_and_fails_on_any_failed_check():
    checks = [
        {"id": "licence", "status": "warn", "reason": "offline_grace", "offline": True, "licence": VALID},
        {"id": "browser", "status": "ok", "reason": "ready"},
        {"id": "globalexam", "status": "ok", "reason": "signed_in"},
    ]
    report = preflight.resolve_report(checks)
    assert report["ok"] is True
    assert report["offline"] is True
    assert report["failed"] == []
    assert report["licence"] == VALID

    failed = preflight.resolve_report(
        [
            {"id": "licence", "status": "fail", "reason": "blocked"},
            {"id": "browser", "status": "ok", "reason": "ready"},
            {"id": "globalexam", "status": "ok", "reason": "signed_in"},
        ]
    )
    assert failed["ok"] is False
    assert failed["failed"] == ["licence"]

    incomplete = preflight.resolve_report([{"id": "licence", "status": "ok"}])
    assert incomplete["ok"] is False
    assert "browser" in incomplete["failed"]
    assert "globalexam" in incomplete["failed"]


def test_preflight_copy_exists_in_english_and_french():
    assert i18n.missing_keys("en") == set()
    assert i18n.missing_keys("fr") == set()
    assert (
        i18n.translate("en", "preflight.detail.licence.offline_grace", ago="5m 0s")
        == "Offline, licence checked 5m 0s ago."
    )
    assert (
        i18n.translate("fr", "preflight.detail.licence.offline_grace", ago="5m 0s")
        == "Hors ligne, licence vérifiée il y a 5m 0s."
    )
    assert i18n.translate("en", "preflight.retry") == "Retry checks"
    assert i18n.translate("fr", "preflight.retry") == "Relancer les vérifications"
    assert "blocked" in i18n.translate("en", "preflight.detail.licence.blocked")
    assert "bloquée" in i18n.translate("fr", "preflight.detail.licence.blocked")
    assert "expired" in i18n.translate("en", "preflight.detail.licence.expired")
    assert "expiré" in i18n.translate("fr", "preflight.detail.licence.expired")
