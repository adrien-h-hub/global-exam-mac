"""Self-test and safe repair helpers for the Mode multi page.

The checks are pure enough to test without a browser: browser detection,
socket probing and the debug endpoint reader are injectable.
"""

import json
import os
import socket
import urllib.request

from . import config, multi

LOCK_NAMES = ("SingletonLock", "SingletonCookie", "SingletonSocket", "lockfile")


def port_is_listening(port, host="127.0.0.1", timeout=0.35):
    """True when something accepts a TCP connection on ``host:port``."""
    try:
        port = int(port)
    except (TypeError, ValueError):
        return False
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def probe_debug_endpoint(port, timeout=1.0, opener=urllib.request.urlopen):
    """Read the Chromium /json/version endpoint; never raises."""
    url = f"http://127.0.0.1:{int(port)}/json/version"
    try:
        with opener(url, timeout=timeout) as response:
            raw = response.read(65536)
        data = json.loads(raw.decode("utf-8", errors="replace") if isinstance(raw, bytes) else str(raw))
    except Exception as exc:
        return {"ok": False, "detail": type(exc).__name__, "browser": ""}
    if not isinstance(data, dict):
        return {"ok": False, "detail": "invalid_json", "browser": ""}
    browser = str(data.get("Browser") or data.get("browser") or "").strip()
    websocket = str(data.get("webSocketDebuggerUrl") or "").strip()
    if not browser and not websocket:
        return {"ok": False, "detail": "not_chromium", "browser": ""}
    return {"ok": True, "detail": browser or "chromium", "browser": browser}


def _lock_names(profile_dir):
    found = []
    for name in LOCK_NAMES:
        try:
            if os.path.lexists(os.path.join(profile_dir, name)):
                found.append(name)
        except OSError:
            continue
    return found


def _check(
    check_id,
    kind,
    account,
    ok,
    label_key,
    params,
    detail,
    detail_key="",
    detail_params=None,
):
    return {
        "id": check_id,
        "kind": kind,
        "account": account,
        "ok": bool(ok),
        "label_key": label_key,
        "params": dict(params or {}),
        "detail": str(detail or ""),
        "detail_key": detail_key,
        "detail_params": dict(detail_params or {}),
    }


def run_multi_checks(
    base=None,
    installed=None,
    detect_browsers=None,
    port_checker=None,
    endpoint_getter=None,
):
    """Return ``{"ok": bool, "checks": [...]}`` for both accounts."""
    if detect_browsers is None:
        from .engine import detect_installed_browsers as detect_browsers
    if port_checker is None:
        port_checker = port_is_listening
    if endpoint_getter is None:
        endpoint_getter = lambda port: probe_debug_endpoint(port)  # noqa: E731

    if installed is None:
        try:
            installed = detect_browsers()
        except Exception:
            installed = []
    assigned = multi.choose_browsers(installed)
    base_dir = config.DATA_DIR if base is None else base
    checks = []

    # Browsers for both accounts.
    for account in multi.ACCOUNTS:
        candidate = assigned.get(account)
        name = multi.browser_name(candidate)
        ok = candidate is not None and bool(name)
        checks.append(
            _check(
                f"browser_{account}",
                "browser",
                account,
                ok,
                "multi.check.browser",
                {"account": account, "browser": name or "-"},
                name or "missing",
                "multi.check.detail.browser_ok" if ok else "multi.check.detail.browser_missing",
                {"account": account, "browser": name or "-"},
            )
        )

    # Profile folders for both accounts.
    profiles = {}
    for account in multi.ACCOUNTS:
        profile = multi.profile_dir(account, base=base_dir)
        profiles[account] = profile
        exists = os.path.isdir(profile)
        writable = exists and os.access(profile, os.W_OK)
        ok = exists and writable
        if ok:
            detail = "ok"
            detail_key = "multi.check.detail.profile_ok"
        elif exists:
            detail = "not writable"
            detail_key = "multi.check.detail.profile_not_writable"
        else:
            detail = "missing"
            detail_key = "multi.check.detail.profile_missing"
        checks.append(
            _check(
                f"profile_{account}",
                "profile",
                account,
                ok,
                "multi.check.profile",
                {"account": account},
                detail,
                detail_key,
            )
        )

    # Ports 9222 / 9223. A port in use is fine when that account's debug
    # endpoint answers; otherwise it is a conflict.
    endpoints = {}
    for account in multi.ACCOUNTS:
        port = multi.debug_port(account)
        try:
            endpoint = endpoint_getter(port)
        except Exception as exc:
            endpoint = {"ok": False, "detail": type(exc).__name__, "browser": ""}
        if not isinstance(endpoint, dict):
            endpoint = {"ok": bool(endpoint), "detail": "", "browser": ""}
        endpoints[account] = endpoint
        try:
            in_use = bool(port_checker(port))
        except Exception:
            in_use = False
        if not in_use:
            ok = True
            detail = "free"
            detail_key = "multi.check.detail.port_free"
        elif endpoint.get("ok"):
            ok = True
            detail = "debug endpoint"
            detail_key = "multi.check.detail.port_debug"
        else:
            ok = False
            detail = "conflict"
            detail_key = "multi.check.detail.port_conflict"
        checks.append(
            _check(
                f"port_{port}",
                "port",
                account,
                ok,
                "multi.check.port",
                {"port": port, "account": account},
                detail,
                detail_key,
                {"port": port, "account": account},
            )
        )

    # Stale locks in each profile.
    for account in multi.ACCOUNTS:
        locks = _lock_names(profiles[account])
        checks.append(
            _check(
                f"locks_{account}",
                "locks",
                account,
                not locks,
                "multi.check.locks",
                {"account": account},
                ", ".join(locks) or "none",
                "multi.check.detail.locks_stale" if locks else "multi.check.detail.locks_none",
                {"names": ", ".join(locks) or "-"},
            )
        )

    # Debug endpoint per account.
    for account in multi.ACCOUNTS:
        port = multi.debug_port(account)
        endpoint = endpoints.get(account) or {}
        ok = bool(endpoint.get("ok"))
        browser = str(endpoint.get("browser") or endpoint.get("detail") or "")
        checks.append(
            _check(
                f"endpoint_{account}",
                "endpoint",
                account,
                ok,
                "multi.check.endpoint",
                {"account": account, "port": port},
                browser if ok else "not responding",
                "multi.check.detail.endpoint_ok" if ok else "multi.check.detail.endpoint_down",
                {"account": account, "port": port},
            )
        )

    return {"ok": all(item["ok"] for item in checks), "checks": checks}


def format_report(checks):
    """Plain-text report for the Copier le rapport button."""
    lines = ["MULTI MODE SELF-TEST"]
    overall = all(item.get("ok") for item in checks or ())
    lines.append("Result: " + ("PASS" if overall else "FAIL"))
    for item in checks or ():
        mark = "PASS" if item.get("ok") else "FAIL"
        params = item.get("params") or {}
        label = str(item.get("label_key") or item.get("id") or "")
        if params:
            label += " " + " ".join(str(value) for value in params.values())
        detail = str(item.get("detail") or "").strip()
        lines.append(f"[{mark}] {item.get('id')}: {label}" + (f" — {detail}" if detail else ""))
    return "\n".join(lines)


def repair_multi(base=None, installed=None, detect_browsers=None):
    """Create missing profiles and clear stale Chromium locks for both accounts.

    Running browsers keep their own locks because ``clear_singleton_locks``
    skips locks owned by a live process on this host.
    """
    from . import engine

    base_dir = config.DATA_DIR if base is None else base
    actions = []
    for account in multi.ACCOUNTS:
        profile = multi.profile_dir(account, base=base_dir)
        if not os.path.isdir(profile):
            try:
                os.makedirs(profile, mode=0o700, exist_ok=True)
                actions.append(f"created profile {account}")
            except OSError as exc:
                actions.append(f"profile {account} failed: {exc}")
        try:
            os.chmod(profile, 0o700)
        except OSError:
            pass
        try:
            removed = engine.clear_singleton_locks(profile)
        except Exception as exc:
            removed = []
            actions.append(f"locks {account} failed: {type(exc).__name__}")
        if removed:
            actions.append(f"cleared locks {account}: {','.join(removed)}")
    return {"ok": True, "actions": actions}
