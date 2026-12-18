"""Backup and restore for Planner, History and Settings.

Backups contain only normalised app data.  Passwords, licence keys and browser
profiles stay out of the file.  Files are validated before restore, and a
failed restore puts the previous files back.
"""

import json
import os
import tempfile
from datetime import datetime, timezone

from . import config, history, planner, state

BACKUP_FORMAT = "orbitautopilot-backup"
BACKUP_VERSION = 1
MAX_BACKUP_BYTES = 10 * 1024 * 1024


class BackupError(ValueError):
    """User-facing backup error with a translation key and optional detail."""

    def __init__(self, key, detail=""):
        self.key = str(key)
        self.detail = str(detail or "")
        super().__init__(self.detail or self.key)


def _reject_constant(value):
    raise ValueError("non-finite JSON number: " + str(value))


def _now_iso(now=None):
    moment = now or datetime.now(timezone.utc)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _normalise(raw):
    if not isinstance(raw, dict) or raw.get("format") != BACKUP_FORMAT:
        raise BackupError("cadran.backup.error.format")
    if raw.get("format_version") != BACKUP_VERSION:
        raise BackupError("cadran.backup.error.version")
    if not isinstance(raw.get("settings"), dict) or not isinstance(
        raw.get("planner"), dict
    ):
        raise BackupError("cadran.backup.error.missing")
    raw_history = raw.get("history")
    if not isinstance(raw_history, list):
        raise BackupError("cadran.backup.error.missing")
    entries = []
    for item in raw_history:
        entry = history.normalise_entry(item)
        if entry is not None:
            entries.append(entry)
    if raw_history and not entries:
        raise BackupError("cadran.backup.error.history")
    return {
        "format": BACKUP_FORMAT,
        "format_version": BACKUP_VERSION,
        "created_at": str(raw.get("created_at") or "").strip()[:80],
        "app_version": str(raw.get("app_version") or "").strip()[:40],
        "settings": state.normalise_settings(raw["settings"]),
        "planner": planner.normalise_state(raw["planner"]),
        "history": entries,
    }


def build_backup(
    *,
    settings_path=None,
    planner_path=None,
    history_path=None,
    now=None,
    version="",
):
    """Return backup data for the three user files.  No credentials are read."""
    settings_path = config.SETTINGS_PATH if settings_path is None else settings_path
    planner_path = config.PLANNER_STATE_PATH if planner_path is None else planner_path
    history_path = config.HISTORY_PATH if history_path is None else history_path
    return {
        "format": BACKUP_FORMAT,
        "format_version": BACKUP_VERSION,
        "created_at": _now_iso(now),
        "app_version": str(version or config.CURRENT_VERSION or "").strip()[:40],
        "settings": state.load_settings(settings_path),
        "planner": planner.load_state(planner_path),
        "history": history.load_entries(history_path),
    }


def _replace_file(path, data, prefix):
    """Atomically write bytes to ``path`` with owner-only permissions."""
    directory = os.path.dirname(os.path.abspath(path)) or "."
    temp_path = None
    try:
        os.makedirs(directory, mode=0o700, exist_ok=True)
        fd, temp_path = tempfile.mkstemp(dir=directory, prefix=prefix)
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temp_path, 0o600)
        os.replace(temp_path, path)
        return True
    except OSError:
        if temp_path:
            try:
                os.unlink(temp_path)
            except OSError:
                pass
        return False


def _atomic_write(path, payload):
    try:
        data = json.dumps(
            payload, indent=2, sort_keys=True, allow_nan=False
        ).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise BackupError("cadran.backup.error.write", exc.__class__.__name__) from exc
    if not _replace_file(path, data, ".orbit-backup-"):
        raise BackupError("cadran.backup.error.write", "write")


def export_backup(
    path,
    *,
    settings_path=None,
    planner_path=None,
    history_path=None,
    now=None,
    version="",
):
    """Write a backup file and return the exported payload."""
    if not path:
        raise BackupError("cadran.backup.error.write", "missing path")
    payload = build_backup(
        settings_path=settings_path,
        planner_path=planner_path,
        history_path=history_path,
        now=now,
        version=version,
    )
    _atomic_write(path, payload)
    return payload


def load_backup(path):
    """Read and validate a backup file.  Raises ``BackupError`` on bad files."""
    try:
        if os.path.getsize(path) > MAX_BACKUP_BYTES:
            raise BackupError("cadran.backup.error.too_large")
        with open(path, "r", encoding="utf-8") as handle:
            raw = json.load(handle, parse_constant=_reject_constant)
    except BackupError:
        raise
    except (OSError, ValueError, TypeError, OverflowError) as exc:
        raise BackupError("cadran.backup.error.read", exc.__class__.__name__) from exc
    return _normalise(raw)


def preview(payload):
    """Return a short summary shown before restoring a backup."""
    backup = _normalise(payload)
    weekly_slots = sum(len(items or ()) for items in backup["planner"]["slots"].values())
    return {
        "created_at": backup["created_at"],
        "app_version": backup["app_version"],
        "history": len(backup["history"]),
        "planner_sessions": len(backup["planner"]["sessions"]),
        "weekly_slots": weekly_slots,
        "deadline": backup["planner"]["deadline"],
    }


def _read_bytes(path):
    try:
        with open(path, "rb") as handle:
            return handle.read()
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise BackupError("cadran.backup.error.read", exc.__class__.__name__) from exc


def _write_bytes(path, data):
    if data is None:
        try:
            os.unlink(path)
        except FileNotFoundError:
            pass
        except OSError:
            return False
        return True
    return _replace_file(path, data, ".orbit-restore-")


def restore_backup(
    payload,
    *,
    settings_path=None,
    planner_path=None,
    history_path=None,
):
    """Replace Settings, Planner and History with validated backup data."""
    backup = _normalise(payload)
    settings_path = config.SETTINGS_PATH if settings_path is None else settings_path
    planner_path = config.PLANNER_STATE_PATH if planner_path is None else planner_path
    history_path = config.HISTORY_PATH if history_path is None else history_path
    previous = {
        path: _read_bytes(path)
        for path in (settings_path, planner_path, history_path)
    }
    try:
        if not state.save_settings(settings_path, backup["settings"]):
            raise BackupError("cadran.backup.error.write", "settings")
        if not planner.save_state(planner_path, backup["planner"]):
            raise BackupError("cadran.backup.error.write", "planner")
        if not history.replace_entries(history_path, backup["history"]):
            raise BackupError("cadran.backup.error.write", "history")
    except Exception as exc:
        for path, data in previous.items():
            _write_bytes(path, data)
        if isinstance(exc, BackupError):
            raise
        raise BackupError("cadran.backup.error.write", exc.__class__.__name__) from exc
    return backup
