"""Guided setup checks and safe self-repairs for the dashboard.

Every check is a small function with lazy project imports, so this module can be
tested without Tk, a browser, macOS or a network. The UI translates the check
ids; this layer only reports machine facts and short, secret-free details.
"""

import os
import shutil
import subprocess
import sys

from . import proc

CHECK_IDS = ("data_dir", "browser", "driver", "keychain", "disk", "signature")
REPAIRS = ("install_chromium", "clear_locks", "open_data_dir")

STATUSES = ("ok", "warn", "fail", "unknown")
# ``unknown`` is worse than a pass but must not hide a real warning or failure.
STATUS_RANK = {"ok": 0, "unknown": 1, "warn": 2, "fail": 3}
MIN_FREE_BYTES = 500 * 1024 * 1024


def _check(check_id, status, detail="", repair=""):
    return {
        "id": check_id,
        "status": status if status in STATUSES else "unknown",
        "detail": str(detail or ""),
        "repair": repair or "",
    }


def parse_signature(text):
    """Classify ``codesign -dv`` output as Developer ID, ad-hoc or unsigned."""
    lowered = str(text or "").lower()
    if "authority=developer id application" in lowered or "developer id application" in lowered:
        return "ok", "Developer ID"
    if "signature=adhoc" in lowered or "signature = adhoc" in lowered:
        return "warn", "ad-hoc signature"
    return "warn", "unsigned"


def parse_authenticode(text):
    """Classify Windows ``Get-AuthenticodeSignature`` output."""
    lowered = str(text or "").strip().lower()
    if lowered.startswith("valid"):
        return "ok", "signed"
    if "notsigned" in lowered or "not signed" in lowered or not lowered:
        return "warn", "unsigned build — Windows SmartScreen may warn on first launch"
    return "warn", "signature status: {}".format(lowered[:40])


def _signature_check(is_mac, runner=None, is_windows=False):
    from . import config

    if is_windows is None:
        is_windows = config.IS_WINDOWS
    if is_windows:
        try:
            completed = (runner or subprocess.run)(
                [
                    "powershell",
                    "-NoProfile",
                    "-NonInteractive",
                    "-Command",
                    "(Get-AuthenticodeSignature -LiteralPath '{}').Status".format(
                        str(sys.executable).replace("'", "''")
                    ),
                ],
                capture_output=True,
                text=True,
                check=False,
                timeout=8,
                **proc.hidden_kwargs(is_windows=True),
            )
        except (OSError, subprocess.SubprocessError):
            return _check("signature", "unknown", "PowerShell unavailable")
        status, detail = parse_authenticode(
            getattr(completed, "stdout", "") or getattr(completed, "stderr", "")
        )
        return _check("signature", status, detail)
    if not is_mac:
        return _check("signature", "unknown", "not macOS")
    try:
        completed = (runner or subprocess.run)(
            ["codesign", "-dv", "--verbose=2", sys.executable],
            capture_output=True,
            text=True,
            check=False,
            timeout=5,
            **proc.hidden_kwargs(is_windows=False),
        )
    except (OSError, subprocess.SubprocessError):
        return _check("signature", "unknown", "codesign unavailable")
    output = "{}\n{}".format(
        getattr(completed, "stderr", "") or "", getattr(completed, "stdout", "") or ""
    )
    status, detail = parse_signature(output)
    if detail == "unsigned":
        detail = "unsigned build — macOS may block the first launch"
    return _check("signature", status, detail)


def _data_dir_check():
    from . import config

    try:
        chosen = config.pick_writable_dir([config.DATA_DIR])
    except Exception as exc:
        return _check("data_dir", "fail", type(exc).__name__)
    if chosen == config.DATA_DIR:
        return _check("data_dir", "ok", "writable")
    return _check("data_dir", "fail", "not writable: {}".format(config.DATA_DIR))


def _browser_check(is_mac):
    from . import engine

    try:
        # Detection is platform-aware; macOS checks .app bundles, Windows checks
        # the standard Chrome, Edge and Brave install folders.
        installed = engine.detect_installed_browsers()
    except Exception:
        installed = []
    names = [getattr(browser, "name", str(browser)) for browser in installed]
    if names:
        return _check("browser", "ok", ", ".join(names))
    try:
        chromium = bool(engine.playwright_chromium_installed())
    except Exception:
        chromium = False
    if chromium:
        return _check("browser", "ok", "Chromium")
    return _check("browser", "fail", "no compatible browser", "install_chromium")


def _driver_check():
    from . import engine

    try:
        argv = engine.playwright_driver_command()
    except Exception:
        argv = None
    if argv and os.path.isfile(str(argv[0])):
        return _check("driver", "ok", "Playwright driver ready")
    return _check("driver", "fail", "Playwright driver missing")


def _keychain_check(is_mac):
    from . import session

    if not is_mac:
        # The encrypted session file is the supported store away from macOS.
        return _check("keychain", "ok", "encrypted session file")
    try:
        available = bool(session.keychain_probe(is_mac=is_mac))
    except Exception:
        available = False
    if available:
        return _check("keychain", "ok", "Keychain available")
    return _check("keychain", "warn", "Keychain unavailable; encrypted session file fallback")


def _disk_check():
    from . import config

    try:
        free = shutil.disk_usage(config.DATA_DIR).free
    except Exception as exc:
        return _check("disk", "fail", type(exc).__name__)
    gigabytes = free / float(1024 ** 3)
    if free < MIN_FREE_BYTES:
        return _check("disk", "warn", "{:.1f} GB free; keep 0.5 GB free".format(gigabytes))
    return _check("disk", "ok", "{:.1f} GB free".format(gigabytes))


def _probe_check(check_id, value):
    """Turn a test/smoke probe (bool or dict) into a normalised check."""
    if isinstance(value, dict):
        return _check(
            check_id,
            value.get("status", "unknown"),
            value.get("detail", ""),
            value.get("repair", ""),
        )
    return _check(check_id, "ok" if value else "fail")


def check_report(probes=None, is_mac=None, runner=None):
    """Run every setup check in order and return a machine-readable report."""
    from . import config

    probes = dict(probes or {})
    is_mac = config.IS_MAC if is_mac is None else bool(is_mac)
    builders = {
        "data_dir": _data_dir_check,
        "browser": lambda: _browser_check(is_mac),
        "driver": _driver_check,
        "keychain": lambda: _keychain_check(is_mac),
        "disk": _disk_check,
        "signature": lambda: _signature_check(
            is_mac, runner=runner, is_windows=config.IS_WINDOWS
        ),
    }
    checks = []
    for check_id in CHECK_IDS:
        if check_id in probes:
            checks.append(_probe_check(check_id, probes[check_id]))
            continue
        try:
            checks.append(builders[check_id]())
        except Exception as exc:  # one broken probe must not hide the others
            checks.append(_check(check_id, "unknown", type(exc).__name__))

    status = "ok"
    for item in checks:
        if STATUS_RANK[item["status"]] > STATUS_RANK[status]:
            status = item["status"]
    return {
        "checks": checks,
        "status": status,
        "repairable": sum(1 for item in checks if item["repair"]),
    }


def summarise(report):
    """One line for the log: ``4/6 checks ok, 1 warn, 1 fail``."""
    checks = list((report or {}).get("checks") or [])
    total = len(checks)
    if total == 0:
        return "no checks"
    counts = {state: sum(1 for item in checks if item.get("status") == state) for state in STATUSES}
    if counts["ok"] == total:
        return "{}/{} checks ok".format(total, total)
    parts = ["{}/{} checks ok".format(counts["ok"], total)]
    for state in ("warn", "fail", "unknown"):
        if counts[state]:
            parts.append("{} {}".format(counts[state], state))
    return ", ".join(parts)


def run_repair(name, log=None):
    """Run one safe repair; returns ``(ok, short detail)`` and never raises."""
    logger = log or (lambda *_args, **_kwargs: None)
    if name == "install_chromium":
        from . import engine

        logger("[SETUP] Installing Chromium...")
        try:
            engine.install_playwright_chromium(logger)
        except Exception as exc:
            return False, type(exc).__name__
        try:
            ready = bool(engine.playwright_chromium_installed())
        except Exception:
            ready = False
        return ready, "Chromium installed" if ready else "Chromium install did not complete"

    if name == "clear_locks":
        from . import config, engine, multi

        profile_dirs = [engine.profile_directory(config.PROFILE_DIR)]
        for number in multi.ACCOUNTS:
            profile_dirs.append(multi.profile_dir(number))
        removed = []
        for profile_dir in dict.fromkeys(profile_dirs):
            try:
                os.makedirs(profile_dir, mode=0o700, exist_ok=True)
            except OSError as exc:
                return False, "cannot create profile: {}".format(exc)
            try:
                for name in engine.clear_singleton_locks(profile_dir):
                    if name not in removed:
                        removed.append(name)
            except Exception as exc:
                return False, type(exc).__name__
        return True, "removed={}".format(",".join(removed) or "none")

    if name == "open_data_dir":
        from . import config

        if config.IS_WINDOWS:
            try:
                os.startfile(config.DATA_DIR)  # type: ignore[attr-defined]
            except OSError as exc:
                return False, str(exc)
            return True, config.DATA_DIR
        if not config.IS_MAC:
            return False, "not macOS"
        try:
            subprocess.run(
                ["open", config.DATA_DIR],
                check=False,
                **proc.hidden_kwargs(is_windows=False),
            )
        except OSError as exc:
            return False, str(exc)
        return True, config.DATA_DIR

    return False, "unknown repair: {}".format(name)
