"""Preflight checks before every batch and the 12-hour offline licence grace window.

The module is Tk-free and dependency-injected so the rules can be tested without
a browser, a display or the licence server. The dashboard translates the
machine-readable ``reason`` values and shows the short technical detail in the
activity log.
"""

import asyncio
import hashlib
import hmac
import json
import math
import os
import tempfile
import threading
import time
from urllib.parse import urlparse

from . import auth, config, plans

OFFLINE_GRACE_SECONDS = 12 * 60 * 60
OFFLINE_FUTURE_SKEW_SECONDS = 60.0
PREFLIGHT_IDS = ("licence", "browser", "globalexam")
STATUSES = ("ok", "warn", "fail", "unknown")

LICENCE_NETWORK_TIMEOUT = 4.0
BROWSER_LAUNCH_TIMEOUT = 5.0
PAGE_PROBE_TIMEOUT = 4.0

# Lightweight page probe used before a batch. It checks the real page without
# opening or keeping a second browser: the live engine page is reused.
_GLOBALEXAM_PROBE_SCRIPT = r"""
async () => {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 2500);
    let reachable = false;
    try {
        await fetch(location.origin + '/', {
            method: 'HEAD',
            cache: 'no-store',
            credentials: 'same-origin',
            signal: controller.signal,
        });
        reachable = true;
    } catch (error) {
        reachable = false;
    } finally {
        clearTimeout(timer);
    }
    const visible = (el) => {
        if (!el) return false;
        const rect = el.getBoundingClientRect();
        const style = window.getComputedStyle(el);
        return rect.width >= 4 && rect.height >= 4
            && style.display !== 'none'
            && style.visibility !== 'hidden';
    };
    const hasLoginForm = Array.from(
        document.querySelectorAll('input[type="password"]')
    ).some(visible);
    const path = String(location.pathname || '');
    return {
        url: String(location.href || ''),
        host: String(location.hostname || ''),
        path: path,
        reachable: reachable,
        has_login_form: hasLoginForm,
        has_activity: /\/activity\//.test(path) && !/\/result/.test(path),
        ready_state: String(document.readyState || ''),
        title: String(document.title || ''),
    };
}
"""


def _check(check_id, status, reason, detail="", **extra):
    payload = {
        "id": check_id,
        "status": status if status in STATUSES else "unknown",
        "reason": str(reason or ""),
        "detail": str(detail or ""),
    }
    payload.update(extra)
    return payload


def _first_line(error):
    text = str(error or "").strip()
    return (text.splitlines()[0] if text else error.__class__.__name__)[:160]


def _call_with_timeout(call, timeout):
    """Bound a blocking probe; a daemon worker can be left behind safely."""
    if timeout is None or float(timeout) <= 0:
        return call()
    box = {}

    def runner():
        try:
            box["value"] = call()
        except BaseException as exc:  # re-raised in the caller
            box["error"] = exc

    worker = threading.Thread(target=runner, daemon=True)
    worker.start()
    worker.join(float(timeout))
    if worker.is_alive():
        raise TimeoutError("timed out")
    if "error" in box:
        raise box["error"]
    return box.get("value")


def _atomic_write_json(path, payload):
    directory = os.path.dirname(os.path.abspath(path)) or "."
    temporary = None
    try:
        os.makedirs(directory, mode=0o700, exist_ok=True)
        handle = tempfile.NamedTemporaryFile(
            "w", encoding="utf-8", dir=directory, prefix=".orbit-licence-", delete=False
        )
        temporary = handle.name
        with handle:
            json.dump(payload, handle, indent=2, sort_keys=True)
            handle.flush()
            os.fsync(handle.fileno())
        try:
            os.chmod(temporary, 0o600)
        except OSError:
            pass
        os.replace(temporary, path)
    except (OSError, TypeError, ValueError):
        if temporary:
            try:
                os.remove(temporary)
            except OSError:
                pass
        return False
    return True


def _cache_path(cache_path=None):
    return config.LICENCE_CACHE_PATH if cache_path is None else cache_path


def _reject_json_constant(value):
    raise ValueError("non-finite JSON number: " + str(value))


def _licence_fingerprint(licence_key):
    text = str(licence_key or "").strip()
    if not text:
        return ""
    return hashlib.sha256(("orbit-licence-key:" + text).encode("utf-8")).hexdigest()


def _validate_cached_licence(licence, licence_key):
    """Validate and sanitise a cached licence payload, or return ``None``."""
    if not isinstance(licence, dict) or not str(licence_key or "").strip():
        return None
    stored_key = licence.get("license_key")
    if stored_key is not None:
        if not isinstance(stored_key, str) or stored_key.strip() != str(licence_key).strip():
            return None
    status = licence.get("status")
    if not isinstance(status, str) or status.strip().lower() != "active":
        return None
    if licence.get("banned") is True:
        return None
    plan = plans.normalise_plan(licence.get("plan"))
    if plan is None:
        return None
    if plans.parse_date(licence.get("start_date")) is None:
        return None
    end_raw = licence.get("end_date") or licence.get("expires_at")
    if plans.parse_date(end_raw) is None:
        return None
    clean = {}
    text_fields = (
        "license_key",
        "status",
        "plan",
        "start_date",
        "end_date",
        "expires_at",
        "ge_email",
        "app_username",
        "hwid",
        "renew_url",
        "renew_message",
    )
    for field in text_fields:
        value = licence.get(field)
        if value is None:
            continue
        if not isinstance(value, str) or len(value) > 2000:
            return None
        clean[field] = value.strip()
    for field in ("is_owner", "banned"):
        value = licence.get(field)
        if value is None:
            continue
        if not isinstance(value, bool):
            return None
        clean[field] = value
    if "days_left" in licence and licence.get("days_left") is not None:
        value = licence.get("days_left")
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return None
        if not math.isfinite(float(value)) or float(value) < 0:
            return None
        clean["days_left"] = value
    # Re-check the sanitised payload with the central licence rule.
    if plans.licence_status(clean) != "active":
        return None
    return clean


def load_licence_cache(path=None, licence_key=None):
    """Read the last good licence result, or ``None`` when absent/invalid."""
    expected_key = str(licence_key or "").strip()
    if not expected_key:
        return None
    try:
        with open(_cache_path(path), "r", encoding="utf-8") as handle:
            data = json.load(handle, parse_constant=_reject_json_constant)
    except (OSError, ValueError, TypeError, OverflowError):
        return None
    if not isinstance(data, dict):
        return None
    stored_hash = data.get("licence_key_hash")
    expected_hash = _licence_fingerprint(expected_key)
    if not isinstance(stored_hash, str) or not stored_hash:
        return None
    if not hmac.compare_digest(stored_hash, expected_hash):
        return None
    licence = _validate_cached_licence(data.get("licence"), expected_key)
    if licence is None:
        return None
    try:
        checked_at = float(data.get("checked_at"))
    except (TypeError, ValueError, OverflowError):
        return None
    if not math.isfinite(checked_at) or checked_at <= 0:
        return None
    return {"checked_at": checked_at, "licence": licence}


def clear_licence_cache(path=None):
    """Remove the cached licence result; a missing file is already clean."""
    try:
        os.remove(_cache_path(path))
    except OSError:
        return False
    return True


def save_licence_cache(licence, checked_at=None, path=None, licence_key=""):
    """Cache only a valid licence result; blocked and expired are never saved."""
    data = dict(licence) if isinstance(licence, dict) else {}
    key = str(licence_key or data.get("license_key") or "").strip()
    clean = _validate_cached_licence(data, key)
    if clean is None:
        clear_licence_cache(path)
        return False
    try:
        stamp = time.time() if checked_at is None else float(checked_at)
    except (TypeError, ValueError, OverflowError):
        return False
    if not math.isfinite(stamp) or stamp <= 0:
        return False
    return _atomic_write_json(
        _cache_path(path),
        {
            "format": 2,
            "checked_at": stamp,
            "licence_key_hash": _licence_fingerprint(key),
            "licence": clean,
        },
    )


def offline_grace(checked_at, now=None):
    """Age and remaining time of a saved licence check for the 12-hour grace."""
    try:
        checked = float(checked_at)
        current = time.time() if now is None else float(now)
    except (TypeError, ValueError, OverflowError):
        return {"allowed": False, "age_seconds": None, "remaining_seconds": 0.0}
    if not math.isfinite(checked) or not math.isfinite(current) or checked <= 0:
        return {"allowed": False, "age_seconds": None, "remaining_seconds": 0.0}
    delta = current - checked
    if delta < -OFFLINE_FUTURE_SKEW_SECONDS:
        return {"allowed": False, "age_seconds": 0.0, "remaining_seconds": 0.0}
    age = max(0.0, delta)
    remaining = max(0.0, OFFLINE_GRACE_SECONDS - age)
    return {
        "allowed": age <= OFFLINE_GRACE_SECONDS,
        "age_seconds": age,
        "remaining_seconds": remaining,
    }


def _offline_licence(cache_path, now, detail="", licence_key=""):
    cached = load_licence_cache(cache_path, licence_key=licence_key)
    if cached is None:
        if os.path.exists(_cache_path(cache_path)):
            clear_licence_cache(cache_path)
        return _check("licence", "fail", "offline_no_cache", detail or "unreachable")
    licence = cached["licence"]
    local_status = plans.licence_status(licence)
    if local_status != "active":
        # A blocked or expired payload must never be used from the cache.
        clear_licence_cache(cache_path)
        return _check("licence", "fail", local_status, detail or "cached")
    grace = offline_grace(cached["checked_at"], now)
    if not grace["allowed"]:
        clear_licence_cache(cache_path)
        return _check(
            "licence",
            "fail",
            "offline_grace_expired",
            detail or "12h",
            offline=True,
            checked_at=cached["checked_at"],
            age_seconds=grace["age_seconds"],
        )
    return _check(
        "licence",
        "warn",
        "offline_grace",
        detail or "unreachable",
        offline=True,
        checked_at=cached["checked_at"],
        age_seconds=grace["age_seconds"],
        remaining_seconds=grace["remaining_seconds"],
        licence=licence,
    )


def check_licence(
    client,
    username,
    license_key,
    hwid,
    cache_path=None,
    now=None,
    checker=None,
    timeout=LICENCE_NETWORK_TIMEOUT,
):
    """Re-check the licence with the server, with a 12-hour offline grace.

    A valid result is cached. A blocked, expired or invalid result removes the
    cache and refuses the batch. When the server is unreachable, the last valid
    result is accepted only for 12 hours.
    """
    checker = auth.check_saved_licence_details if checker is None else checker
    path = _cache_path(cache_path)
    current = time.time() if now is None else float(now)
    if (
        client is None
        or not str(username or "").strip()
        or not str(license_key or "").strip()
        or not str(hwid or "").strip()
    ):
        return _check("licence", "fail", "invalid", "missing session")

    try:
        result = _call_with_timeout(
            lambda: checker(client, username, license_key, hwid), timeout
        )
        status, license_data = result if isinstance(result, tuple) else (result, None)
    except Exception as exc:
        return _offline_licence(
            path, current, _first_line(exc), licence_key=license_key
        )

    status = str(status or "").strip().lower()
    data = dict(license_data) if isinstance(license_data, dict) else {}
    if status == "valid":
        local_status = plans.licence_status(data)
        if local_status in ("blocked", "expired"):
            clear_licence_cache(path)
            return _check(
                "licence", "fail", local_status, "server payload", offline=False
            )
        save_licence_cache(
            data, checked_at=current, path=path, licence_key=license_key
        )
        return _check("licence", "ok", "valid", offline=False, licence=data)
    if status in (
        "blocked",
        "expired",
        "invalid",
        "pending",
        "refused",
        "too_many_running",
        "device_not_registered",
    ):
        clear_licence_cache(path)
        return _check(
            "licence", "fail", status, str(data.get("error") or status), offline=False
        )
    return _offline_licence(
        path,
        current,
        str(data.get("error") or "unavailable"),
        licence_key=license_key,
    )


async def _launch_probe_async(installed, chromium_ready, timeout):
    from playwright.async_api import async_playwright

    attempts = []
    for candidate in installed or []:
        try:
            options = candidate.launch_options()
        except Exception:
            continue
        attempts.append((getattr(candidate, "name", str(candidate)), dict(options or {})))
    if chromium_ready:
        attempts.append(("Chromium", {}))
    last_error = "no browser candidate"
    async with async_playwright() as playwright:
        for label, options in attempts:
            browser = None
            try:
                browser = await playwright.chromium.launch(
                    headless=True,
                    timeout=int(float(timeout) * 1000),
                    **options,
                )
                return True, label
            except Exception as exc:
                last_error = _first_line(exc)
            finally:
                if browser is not None:
                    try:
                        await asyncio.wait_for(browser.close(), timeout=2.0)
                    except Exception:
                        pass
    return False, last_error


def probe_browser_launch(installed, chromium_ready, timeout=BROWSER_LAUNCH_TIMEOUT):
    """Launch a short headless browser and always close it again."""
    async def bounded():
        return await asyncio.wait_for(
            _launch_probe_async(installed, chromium_ready, timeout),
            timeout=float(timeout) + 1.0,
        )

    try:
        return asyncio.run(bounded())
    except asyncio.TimeoutError:
        return False, "timeout"
    except Exception as exc:
        return False, _first_line(exc)


def check_browser(
    driver=None,
    detect=None,
    chromium=None,
    launch_probe=None,
    assume_launchable=False,
    driver_exists=os.path.isfile,
    timeout=BROWSER_LAUNCH_TIMEOUT,
):
    """Check that Playwright is present and a browser can really launch."""
    if driver is None or detect is None or chromium is None:
        from . import engine

        if driver is None:
            driver = engine.playwright_driver_command
        if detect is None:
            detect = engine.detect_installed_browsers
        if chromium is None:
            chromium = engine.playwright_chromium_installed

    try:
        argv = driver()
    except Exception as exc:
        return _check("browser", "fail", "driver_missing", _first_line(exc))
    if not argv:
        return _check("browser", "fail", "driver_missing", "no driver command")
    try:
        driver_path = str(argv[0])
    except (IndexError, TypeError):
        driver_path = ""
    if not driver_path or not driver_exists(driver_path):
        return _check("browser", "fail", "driver_missing", driver_path or "no driver path")

    try:
        installed = list(detect() or [])
    except Exception:
        installed = []
    try:
        chromium_ready = bool(chromium())
    except Exception:
        chromium_ready = False
    if not installed and not chromium_ready:
        return _check("browser", "fail", "no_browser", "none found")

    names = ", ".join(getattr(item, "name", str(item)) for item in installed)
    if not names and chromium_ready:
        names = "Chromium"
    if assume_launchable:
        return _check("browser", "ok", "ready", names)

    probe = launch_probe or probe_browser_launch
    try:
        result = probe(installed, chromium_ready)
    except Exception as exc:
        return _check("browser", "fail", "launch_failed", _first_line(exc))
    if isinstance(result, tuple):
        ok = bool(result[0]) if result else False
        detail = str(result[1] or "") if len(result) > 1 else ""
    else:
        ok = bool(result)
        detail = ""
    if ok:
        return _check("browser", "ok", "ready", detail or names)
    reason = "launch_timeout" if detail == "timeout" else "launch_failed"
    return _check("browser", "fail", reason, detail or "launch failed")


async def probe_globalexam_page(page, timeout=PAGE_PROBE_TIMEOUT):
    """Read the reachability and sign-in state of the live engine page."""
    if page is None:
        return {"not_ready": True, "url": "", "reachable": False}
    try:
        result = await asyncio.wait_for(
            page.evaluate(_GLOBALEXAM_PROBE_SCRIPT), timeout=float(timeout)
        )
    except asyncio.TimeoutError:
        return {"url": "", "reachable": False, "timeout": True}
    if not isinstance(result, dict):
        return {"url": "", "reachable": False}
    return result


def _is_globalexam_host(host):
    value = str(host or "").strip().lower()
    return value == "global-exam.com" or value.endswith(".global-exam.com")


def evaluate_page_state(state, require_activity=True):
    """Turn a page probe into a signed-in / reachable result."""
    data = state if isinstance(state, dict) else {}
    if data.get("not_ready"):
        return _check("globalexam", "fail", "not_ready", "no live page")
    if data.get("timeout"):
        return _check("globalexam", "fail", "unreachable", "timeout")
    url = str(data.get("url") or "")
    parsed = urlparse(url)
    host = str(data.get("host") or parsed.hostname or "").strip().lower()
    path = str(data.get("path") or parsed.path or "")
    if not url or not _is_globalexam_host(host):
        return _check("globalexam", "fail", "unreachable", url[:160])
    if data.get("reachable") is False:
        return _check("globalexam", "fail", "unreachable", "network")
    lowered_path = path.lower()
    login_page = (
        host.startswith("auth.")
        or "/login" in lowered_path
        or "/signin" in lowered_path
        or "/sign-in" in lowered_path
        or bool(data.get("has_login_form"))
    )
    if login_page:
        return _check("globalexam", "fail", "not_signed_in", url[:160])
    activity = bool(data.get("has_activity")) or (
        "/activity/" in path and "/result" not in path
    )
    if not activity and require_activity:
        return _check("globalexam", "fail", "activity_missing", url[:160])
    if not activity and not require_activity:
        # The automatic flow signs in on the home page first, then opens the
        # activity list itself.  A signed-in home page is valid preflight.
        return _check("globalexam", "ok", "signed_in", url[:160])
    return _check("globalexam", "ok", "signed_in", url[:160])


def check_globalexam(probe=None, require_activity=True):
    """Check the GlobalExam page is reachable, signed in and on an activity."""
    if probe is None:
        return _check("globalexam", "fail", "not_ready", "no page probe")
    try:
        state = probe()
    except Exception as exc:
        return _check("globalexam", "fail", "unreachable", _first_line(exc))
    return evaluate_page_state(state, require_activity=require_activity)


def resolve_report(checks):
    """Combine the ordered checks into one pass/fail preflight result."""
    items = [dict(item) for item in (checks or []) if isinstance(item, dict)]
    by_id = {item.get("id"): item for item in items}
    failed = [
        str(item.get("id"))
        for item in items
        if item.get("status") not in ("ok", "warn")
    ]
    missing = [check_id for check_id in PREFLIGHT_IDS if check_id not in by_id]
    licence = by_id.get("licence") or {}
    return {
        "ok": not failed and not missing,
        "checks": items,
        "failed": failed + missing,
        "offline": bool(licence.get("offline") and licence.get("status") == "warn"),
        "licence": licence.get("licence") if isinstance(licence.get("licence"), dict) else None,
    }
