"""Support bundle: redacted diagnostics and recent logs in one archive.

"Export Support Bundle" must be safe to email: the full hardware fingerprint is
never included (only a redacted prefix/suffix), no licence key or session token
is read, and the log tail comes from the app's own diagnostics stream.
"""

import json
import os
import platform
import re
import subprocess

from . import proc
import sys
import tempfile
import zipfile
from datetime import datetime, timezone

APP_BUNDLE_NAME = "OrbitAutoPilot"
DEFAULT_LOG_LIMIT = 200
READ_TAIL_BYTES = 256 * 1024
SUPPORT_LOG_LIMIT = 2000
SUPPORT_LOG_BYTES = 4 * 1024 * 1024
SUPPORT_REPAIR_FILES = 10
SECRET_SETTING_PARTS = (
    "license",
    "licence",
    "email",
    "e-mail",
    "password",
    "passwd",
    "pass",
    "answer",
    "secret",
    "token",
)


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
            argv,
            capture_output=True,
            text=True,
            check=False,
            timeout=timeout,
            **proc.hidden_kwargs(),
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


def _tail_lines(path, limit, max_bytes=SUPPORT_LOG_BYTES):
    """Read only the end of a log file, never the whole file."""
    if not path or limit <= 0:
        return []
    try:
        with open(path, "rb") as handle:
            handle.seek(0, os.SEEK_END)
            size = handle.tell()
            handle.seek(max(0, size - int(max_bytes)))
            payload = handle.read()
    except OSError:
        return []
    lines = payload.decode("utf-8", errors="replace").splitlines()
    return lines[-int(limit) :]


def recent_log_lines_rotated(path, limit=SUPPORT_LOG_LIMIT, max_bytes=SUPPORT_LOG_BYTES):
    """Last ``limit`` lines, including a rotated ``.1`` file when needed."""
    current = _tail_lines(path, limit, max_bytes=max_bytes)
    if len(current) >= limit:
        return current[-limit:]
    older = []
    for suffix in (".1", ".2", ".3"):
        candidate = str(path) + suffix
        if not os.path.isfile(candidate):
            continue
        need = limit - len(current) - len(older)
        if need <= 0:
            break
        older = _tail_lines(candidate, need, max_bytes=max_bytes) + older
    return (older + current)[-limit:]


def redact_log_line(line):
    """Remove answer text that the engine may have written to the log."""
    text = str(line or "")
    if "[KEYBOARD TYPE]" in text:
        return re.sub(r"->\s*'.*'", "-> '***'", text)
    if "[Q#" in text and "->" in text:
        return text.split("->", 1)[0] + "-> ***"
    if any(
        tag in text
        for tag in (
            "[CLICK WORD]",
            "[CLICK TEXT]",
            "[CLICK]",
            "[VALIDATE]",
            "[ANSWER]",
        )
    ):
        text = re.sub(r"'[^']*'", "'***'", text)
        return re.sub(r'"[^"]*"', '"***"', text)
    if "[RESOLVE]" in text and "labels:" in text:
        if "(labels:" in text:
            return re.sub(r"\(labels:[^)]*\)", "(labels: ***)", text)
        return re.sub(r"labels:.*$", "labels: ***", text)
    return text


def redact_log_lines(lines):
    return [redact_log_line(line) for line in (lines or [])]


def _secret_setting_key(key):
    normalized = str(key or "").strip().lower().replace("-", "_")
    return any(part.replace("-", "_") in normalized for part in SECRET_SETTING_PARTS)


def redact_settings(value):
    """Recursively replace licence, e-mail and password values with ``***``."""
    if isinstance(value, dict):
        return {
            str(key): "***" if _secret_setting_key(key) else redact_settings(item)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [redact_settings(item) for item in value]
    return value


def count_keepalive_restarts(lines):
    """Count 24-7 automatic restart lines in the log tail."""
    count = 0
    for line in lines or []:
        text = str(line)
        lower = text.lower()
        if "[24-7]" not in text:
            continue
        if "automatic restart" in lower or "redémarrage automatique" in lower:
            count += 1
    return count


def _system_label():
    system = platform.system() or "unknown"
    if system == "Darwin":
        system = "macOS"
        version = platform.mac_ver()[0] or platform.release()
    else:
        version = platform.release()
    return f"{system} {version}".strip()


def system_label():
    """Short OS label sent with a support ticket."""
    return _system_label()


def build_support_report_text(
    *,
    version,
    system,
    language,
    batch,
    activity_lines,
    restart_count,
    generated_at=None,
):
    """Short human-readable report.txt for one support report."""
    moment = generated_at or datetime.now(timezone.utc)
    lines = [
        "OrbitAutoPilot support report",
        f"Generated: {moment.astimezone(timezone.utc).isoformat().replace('+00:00', 'Z')}",
        f"App version: {version}",
        f"System: {system}",
        f"Language: {language}",
    ]
    if isinstance(batch, dict) and batch:
        lines.append(
            "Batch state: target={target} completed={completed} question={question} part_id={part_id}".format(
                target=batch.get("target", 0),
                completed=batch.get("completed", 0),
                question=batch.get("question", 0),
                part_id=batch.get("part_id"),
            )
        )
    else:
        lines.append("Batch state: none")
    lines.append(f"24-7 restarts: {int(restart_count or 0)}")
    lines.append("Last 20 activity lines:")
    recent = list(activity_lines or [])[-20:]
    lines.extend(recent or ["(none)"])
    return "\n".join(lines) + "\n"


def report_summary_text(report_text):
    """Text copied by the Copy summary button."""
    return str(report_text or "").strip() + ("\n" if str(report_text or "").strip() else "")


def _load_json(path):
    try:
        with open(path, "r", encoding="utf-8") as handle:
            value = json.load(handle)
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def _repair_files(directory, limit=SUPPORT_REPAIR_FILES):
    try:
        names = [
            name
            for name in os.listdir(directory)
            if name.startswith("page-change-") and name.endswith((".png", ".json"))
        ]
    except OSError:
        return []
    paths = [os.path.join(directory, name) for name in names]
    paths.sort(key=lambda path: os.path.getmtime(path), reverse=True)
    return paths[: max(0, int(limit))]


def support_report_directory(data_dir=None):
    from . import config

    base = config.DATA_DIR if data_dir is None else data_dir
    directory = os.path.join(str(base), "support")
    os.makedirs(directory, mode=0o700, exist_ok=True)
    return directory


def open_folder(path, runner=None, is_mac=None, is_windows=None):
    """Open a folder in Finder or Explorer; return ``(ok, detail)``."""
    from . import config

    target = str(path or "")
    if not target or not os.path.isdir(target):
        return False, target or "missing folder"
    runner = subprocess.run if runner is None else runner
    is_mac = config.IS_MAC if is_mac is None else is_mac
    is_windows = config.IS_WINDOWS if is_windows is None else is_windows
    try:
        if is_windows:
            os.startfile(target)  # type: ignore[attr-defined]
        elif is_mac:
            runner(["open", target], check=False, **proc.hidden_kwargs(is_windows=False))
        else:
            runner(
                ["xdg-open", target], check=False, **proc.hidden_kwargs(is_windows=False)
            )
    except (OSError, AttributeError) as exc:
        return False, str(exc)
    return True, target


def write_support_report(
    directory=None,
    *,
    data_dir=None,
    log_path=None,
    settings_path=None,
    batch_path=None,
    version=None,
    language=None,
    timestamp=None,
    now=None,
    activity_lines=None,
    restart_count=None,
    return_text=False,
):
    """Write one redacted support zip in the app data support folder.

    The archive contains a bounded log tail, masked settings, recent auto-repair
    screenshots/reports and a short ``report.txt``. It never reads answer fields
    or session data.
    """
    from . import config, i18n
    from . import state as orbit_state

    data_dir = config.DATA_DIR if data_dir is None else data_dir
    directory = directory or support_report_directory(data_dir)
    os.makedirs(directory, mode=0o700, exist_ok=True)
    version = config.CURRENT_VERSION if version is None else version
    log_path = config.LOG_PATH if log_path is None else log_path
    settings_path = config.SETTINGS_PATH if settings_path is None else settings_path
    batch_path = config.BATCH_STATE_PATH if batch_path is None else batch_path
    language = i18n.get_language() if language is None else language
    moment = now or datetime.now(timezone.utc)
    stamp = (timestamp or datetime.now()).strftime("%Y%m%d-%H%M%S")
    safe_version = re.sub(r"[^A-Za-z0-9_.-]+", "-", str(version or "unknown"))[:40]
    archive = os.path.join(
        directory, f"{APP_BUNDLE_NAME}-support-{stamp}-v{safe_version}.zip"
    )
    counter = 2
    while os.path.exists(archive):
        archive = os.path.join(
            directory,
            f"{APP_BUNDLE_NAME}-support-{stamp}-v{safe_version}-{counter}.zip",
        )
        counter += 1

    raw_settings = _load_json(settings_path)
    masked_settings = redact_settings(raw_settings)
    log_lines = recent_log_lines_rotated(log_path, limit=SUPPORT_LOG_LIMIT)
    safe_lines = redact_log_lines(log_lines)
    if activity_lines is None:
        activity_lines = safe_lines[-20:]
    else:
        activity_lines = redact_log_lines(activity_lines)[-20:]
    if restart_count is None:
        restart_count = count_keepalive_restarts(log_lines)
    try:
        batch = orbit_state.load_batch(batch_path) if batch_path else None
    except Exception:
        batch = None
    report_text = build_support_report_text(
        version=version,
        system=_system_label(),
        language=language,
        batch=batch,
        activity_lines=activity_lines,
        restart_count=restart_count,
        generated_at=moment,
    )

    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as bundle:
        bundle.writestr(
            "settings.json",
            json.dumps(masked_settings, indent=2, sort_keys=True) + "\n",
        )
        if safe_lines:
            bundle.writestr("orbitautopilot.log", "\n".join(safe_lines) + "\n")
        bundle.writestr("report.txt", report_text)
        for path in _repair_files(directory):
            try:
                bundle.write(path, arcname="repair/" + os.path.basename(path))
            except OSError:
                continue
    config.restrict_permissions(archive, 0o600)
    if return_text:
        return archive, report_text
    return archive


def build_ticket_report(archive_path, report_text=None, log_limit=200):
    """Return the masked report payload sent to the support ticket server.

    The local zip is kept intact. Only already-masked settings, redacted log
    lines and the short report text are included, and redaction is applied once
    more as a safety net.
    """
    summary = str(report_text or "").strip()
    settings = {}
    log_lines = []
    try:
        with zipfile.ZipFile(archive_path) as bundle:
            names = set(bundle.namelist())
            if "report.txt" in names:
                stored = bundle.read("report.txt").decode("utf-8", errors="replace")
                if stored.strip():
                    summary = stored.strip()
            if "settings.json" in names:
                loaded = json.loads(
                    bundle.read("settings.json").decode("utf-8", errors="replace")
                )
                if isinstance(loaded, dict):
                    settings = redact_settings(loaded)
            if "orbitautopilot.log" in names:
                raw_lines = bundle.read("orbitautopilot.log").decode(
                    "utf-8", errors="replace"
                ).splitlines()
                log_lines = redact_log_lines(
                    raw_lines[-int(log_limit) :] if log_limit else raw_lines
                )
    except (OSError, ValueError, zipfile.BadZipFile):
        pass
    summary_lines = redact_log_lines(summary.splitlines())
    return {
        "report_text": "\n".join(summary_lines)[:12000],
        "settings": settings,
        "log_tail": log_lines,
    }


def create_ticket(
    client,
    *,
    username,
    license_key,
    hwid,
    version,
    os_name,
    description="",
    report=None,
):
    """Send one support ticket through create_support_ticket RPC.

    Returns ``{"ok": True, "ticket_number": ...}`` or an error dictionary.
    Network errors keep a clear ``request_failed`` error so the UI can offer a
    retry without deleting the local report.
    """
    params = {
        "p_username": str(username or "").strip(),
        "p_license_key": str(license_key or "").strip(),
        "p_hwid": str(hwid or "").strip(),
        "p_app_version": str(version or "").strip()[:40],
        "p_os": str(os_name or "").strip()[:120],
        "p_description": str(description or "").strip()[:500],
        "p_report": report if isinstance(report, dict) else {},
    }
    if client is None:
        return {
            "ok": False,
            "error": "request_failed",
            "detail": "Supabase client is not available",
        }
    try:
        response = client.rpc("create_support_ticket", params).execute()
        data = getattr(response, "data", response)
    except Exception as exc:
        return {
            "ok": False,
            "error": "request_failed",
            "detail": (str(exc).strip() or exc.__class__.__name__)[:300],
        }
    if isinstance(data, list) and len(data) == 1 and isinstance(data[0], dict):
        data = data[0]
    if not isinstance(data, dict):
        return {"ok": False, "error": "server_error"}
    if data.get("ok") is False:
        return data
    number = data.get("ticket_number")
    if number is None or isinstance(number, bool):
        return {"ok": False, "error": "server_error"}
    # The ticket is now saved.  Going to Discord is best-effort and runs on a
    # daemon thread in the app so a broken webhook cannot delay or fail this.
    try:
        from . import discord_alert

        alert_kwargs = {
            "ticket_number": number,
            "username": params["p_username"],
            "version": params["p_app_version"],
            "os_name": params["p_os"],
            "description": params["p_description"],
        }
        if isinstance(report, dict) and report:
            alert_kwargs["report"] = report
        discord_alert.notify_ticket_saved(**alert_kwargs)
    except Exception as exc:
        # The ticket is saved; a Discord problem must never fail it, but it
        # must leave a line in the log so a missed alert cannot go silent.
        from . import config

        detail = str(exc).strip().splitlines()[0][:160] if str(exc).strip() else ""
        suffix = f" ({detail})" if detail else ""
        config.emit(
            f"[DISCORD] Ticket alert failed for ticket #{number}: "
            f"{exc.__class__.__name__}{suffix}"
        )
    return {"ok": True, "ticket_number": number}


def list_my_tickets(client, *, username, license_key, hwid):
    """List the signed-in user's own support tickets through an anon RPC.

    Returns ``{"ok": True, "rows": [...]}`` or an error dictionary. Only the
    ticket number, status, owner reply and dates are kept for the UI.
    """
    params = {
        "p_username": str(username or "").strip(),
        "p_license_key": str(license_key or "").strip(),
        "p_hwid": str(hwid or "").strip(),
    }
    if client is None:
        return {
            "ok": False,
            "error": "request_failed",
            "detail": "Supabase client is not available",
        }
    try:
        response = client.rpc("list_my_support_tickets", params).execute()
        data = getattr(response, "data", response)
    except Exception as exc:
        return {
            "ok": False,
            "error": "request_failed",
            "detail": (str(exc).strip() or exc.__class__.__name__)[:300],
        }
    if isinstance(data, list) and len(data) == 1 and isinstance(data[0], dict):
        data = data[0]
    if isinstance(data, list):
        rows = data
        data = {"ok": True, "rows": rows}
    if not isinstance(data, dict):
        return {"ok": False, "error": "server_error"}
    if data.get("ok") is False:
        return data
    rows = data.get("rows")
    if not isinstance(rows, list):
        rows = data.get("tickets")
    if not isinstance(rows, list):
        rows = []
    allowed = (
        "ticket_number",
        "status",
        "owner_reply",
        "created_at",
        "updated_at",
        "closed_at",
    )
    clean_rows = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        clean_rows.append({key: row.get(key) for key in allowed if key in row})
    return {"ok": True, "rows": clean_rows}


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
        lines = redact_log_lines(recent_log_lines(log_path, limit=limit))
        if lines:
            bundle.writestr("orbitautopilot.log", "\n".join(lines) + "\n")
    config.restrict_permissions(archive, 0o600)
    return archive
