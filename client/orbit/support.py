"""Support bundle: redacted diagnostics and recent logs in one archive.

"Export Support Bundle" must be safe to email: the full hardware fingerprint is
never included (only a redacted prefix/suffix), no licence key or session token
is read, and the log tail comes from the app's own diagnostics stream.
"""

import json
import os
import platform
import subprocess
import sys
import tempfile
import zipfile
from datetime import datetime, timezone

APP_BUNDLE_NAME = "OrbitAutoPilot"
DEFAULT_LOG_LIMIT = 200
READ_TAIL_BYTES = 256 * 1024


def redact_hwid(value, keep_prefix=4, keep_suffix=4):
    """Keep a short, non-reversible-looking fragment of the hardware id."""
    text = str(value or "").strip()
    if not text:
        return ""
    if len(text) <= keep_prefix + keep_suffix + 1:
        return f"{text[:2]}…{text[-2:]}" if len(text) > 4 else "…"
    return f"{text[:keep_prefix]}…{text[-keep_suffix:]}"


def redact_home(path, home=None):
    """Replace the user's home directory with ``~`` to keep the bundle portable."""
    text = str(path or "")
    home = os.path.expanduser("~") if home is None else str(home)
    if home and text.startswith(home):
        return "~" + text[len(home) :]
    return text


def _run(runner, argv, timeout=5):
    try:
        completed = runner(
            argv, capture_output=True, text=True, check=False, timeout=timeout
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    if getattr(completed, "returncode", 1) != 0:
        return ""
    return (getattr(completed, "stdout", "") or "").strip()


def _safe_size(path):
    try:
        return os.path.getsize(path)
    except OSError:
        return 0


def gather_diagnostics(
    runner=None,
    is_mac=None,
    environ=None,
    version=None,
    data_dir=None,
    log_path=None,
    probes=None,
    now=None,
):
    """Collect a redacted snapshot of the app, machine and macOS integrations.

    ``probes`` lets tests (and the smoke test) supply browser/Keychain results
    without launching a browser or touching a real Keychain.
    """
    from . import config, ui  # imported lazily so this module stays import-light

    probes = dict(probes or {})
    environ = os.environ if environ is None else environ
    runner = subprocess.run if runner is None else runner
    is_mac = config.IS_MAC if is_mac is None else is_mac
    version = config.CURRENT_VERSION if version is None else version
    data_dir = config.DATA_DIR if data_dir is None else data_dir
    log_path = config.LOG_PATH if log_path is None else log_path
    now = now or datetime.now(timezone.utc)

    os_version = ""
    if is_mac:
        os_version = _run(runner, ["sw_vers", "-productVersion"]) or platform.mac_ver()[0]
    else:
        os_version = platform.release()

    browsers = probes.get("browsers")
    if browsers is None:
        try:
            from .engine import detect_installed_browsers

            browsers = [browser.name for browser in detect_installed_browsers()]
        except Exception:
            browsers = []
    chromium = probes.get("chromium")
    if chromium is None:
        try:
            from .engine import playwright_chromium_installed

            chromium = bool(playwright_chromium_installed())
        except Exception:
            chromium = False
    keychain = probes.get("keychain")
    if keychain is None:
        try:
            from .session import keychain_probe

            keychain = bool(keychain_probe(runner=runner, is_mac=is_mac))
        except Exception:
            keychain = False

    hwid_source = probes.get("hwid_source", "")
    hwid_value = probes.get("hwid")
    if hwid_value is None:
        try:
            from .hwid import candidate_hwids, read_platform_uuid

            hwid_value = candidate_hwids(is_mac=is_mac)[0]
            if is_mac and not hwid_source:
                hwid_source = read_platform_uuid(is_mac=is_mac)[1] or ""
        except Exception:
            hwid_value = ""

    session_file = probes.get("session_file")
    if session_file is None:
        session_file = os.path.isfile(os.path.join(data_dir, "session.bin"))

    appearance = probes.get("appearance")
    if appearance is None:
        appearance = ui.detect_appearance(runner=runner, is_mac=is_mac, environ=environ)

    selector_health = probes.get("selector_health") or {}
    if not isinstance(selector_health, dict):
        selector_health = {}
    selector_health = {
        str(name)[:40]: max(0, int(count or 0))
        for name, count in selector_health.items()
    }
    last_error = str(probes.get("last_engine_error") or "").strip()[:300]
    # The in-memory error is gone after an app restart; read the durable copy
    # the engine writes when it stops, so the support bundle still explains it.
    stored = {}
    try:
        from .engine import read_engine_error

        stored = read_engine_error() or {}
    except Exception:
        stored = {}
    if not isinstance(stored, dict):
        stored = {}
    if not last_error:
        last_error = str(stored.get("message") or "").strip()[:300]
    stored_error = {
        "when": str(stored.get("timestamp") or "")[:40],
        "type": str(stored.get("type") or "")[:40],
    }
    stored_selectors = stored.get("selector_report")
    if not selector_health and isinstance(stored_selectors, dict):
        selector_health = {
            str(name)[:40]: max(0, int(count or 0))
            for name, count in stored_selectors.items()
        }

    report = {
        "generated_at": now.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
        "app": {
            "name": APP_BUNDLE_NAME,
            "version": version,
            "frozen": bool(getattr(sys, "frozen", False)),
            "python": platform.python_version(),
            "appearance": appearance,
        },
        "system": {
            "platform": platform.platform(),
            "system": platform.system(),
            "machine": platform.machine(),
            "os_version": os_version,
            # Kept for older diagnostics readers; on Windows it is the Windows
            # release, not a macOS version.
            "macos_version": os_version,
            "locale": environ.get("LANG", ""),
            "timezone": now.astimezone().tzname() or "",
        },
        "paths": {
            "data_dir": redact_home(data_dir),
            "data_dir_writable": os.access(data_dir, os.W_OK) if data_dir else False,
            "log_path": redact_home(log_path),
            "log_bytes": _safe_size(log_path),
        },
        "security": {
            "hwid_redacted": redact_hwid(hwid_value),
            "hwid_source": hwid_source,
            "keychain_available": bool(keychain),
            "session_file_present": bool(session_file),
            "secrets_redacted": True,
        },
        "browsers": {"installed": list(browsers or []), "chromium_installed": bool(chromium)},
        "engine": {
            "selector_health": selector_health,
            "missing_selectors": sorted(
                name for name, count in selector_health.items() if not count
            ),
            "last_error": redact_home(last_error),
            "last_error_when": stored_error.get("when", ""),
            "last_error_type": stored_error.get("type", ""),
            "last_error_traceback": redact_home(
                str(stored.get("traceback") or "")
            )[:4000],
        },
    }
    return report


def format_diagnostics(report):
    """Human-readable rendering of :func:`gather_diagnostics`."""
    lines = ["OrbitAutoPilot support diagnostics"]
    for section, values in report.items():
        if isinstance(values, dict):
            for key, value in values.items():
                lines.append(f"{section}.{key}: {_render(value)}")
        else:
            lines.append(f"{section}: {_render(values)}")
    return "\n".join(lines)


def _render(value):
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (list, tuple)):
        return ", ".join(str(item) for item in value) or "none"
    if value is None:
        return ""
    return str(value)


def recent_log_lines(path, limit=DEFAULT_LOG_LIMIT, max_bytes=READ_TAIL_BYTES):
    """Last ``limit`` lines of a log without loading a huge file into memory."""
    if not path:
        return []
    try:
        with open(path, "rb") as handle:
            handle.seek(0, os.SEEK_END)
            size = handle.tell()
            handle.seek(max(0, size - int(max_bytes)))
            payload = handle.read()
    except OSError:
        return []
    text = payload.decode("utf-8", errors="replace")
    lines = text.splitlines()
    return lines[-int(limit) :] if limit else lines


def default_bundle_dir(home=None):
    """Desktop, then Downloads, then the temporary directory."""
    home = os.path.expanduser("~") if home is None else str(home)
    for name in ("Desktop", "Downloads"):
        candidate = os.path.join(home, name)
        if os.path.isdir(candidate):
            return candidate
    return tempfile.gettempdir()


def write_support_bundle(
    directory=None,
    report=None,
    log_path=None,
    limit=DEFAULT_LOG_LIMIT,
    timestamp=None,
    now=None,
    probes=None,
):
    """Write a zip containing diagnostics and a recent log tail.

    Returns the archive path. The archive never contains the session token, a
    licence key or the full hardware fingerprint.
    """
    from . import config

    directory = directory or default_bundle_dir()
    os.makedirs(directory, exist_ok=True)
    report = report or gather_diagnostics(log_path=log_path, now=now, probes=probes)
    stamp = (timestamp or datetime.now()).strftime("%Y%m%d-%H%M%S")
    archive = os.path.join(directory, f"{APP_BUNDLE_NAME}-support-{stamp}.zip")
    counter = 2
    while os.path.exists(archive):
        archive = os.path.join(directory, f"{APP_BUNDLE_NAME}-support-{stamp}-{counter}.zip")
        counter += 1

    log_path = config.LOG_PATH if log_path is None else log_path
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as bundle:
        bundle.writestr("diagnostics.json", json.dumps(report, indent=2, sort_keys=True) + "\n")
        bundle.writestr("diagnostics.txt", format_diagnostics(report) + "\n")
        lines = recent_log_lines(log_path, limit=limit)
        if lines:
            bundle.writestr("orbitautopilot.log", "\n".join(lines) + "\n")
    config.restrict_permissions(archive, 0o600)
    return archive
