"""Small JSON files for user settings and crash-safe batch progress.

Both files live in the Application Support directory (never in the bundle), are
written atomically with owner-only permissions and fall back to safe defaults if
they are corrupt. Nothing here imports Tk, so the behaviour is testable.
"""

import json
import os
import tempfile
from urllib.parse import urlparse

SETTINGS_DEFAULTS = {
    "activities": 5,
    "minutes": 15,
    "accuracy": 85,
    "auto_chain": True,
}
SETTINGS_LIMITS = {
    "activities": (1, 25),
    "minutes": (5, 60),
    "accuracy": (75, 95),
}


def _clamp_int(value, default, low, high):
    try:
        number = int(round(float(value)))
    except (TypeError, ValueError):
        number = default
    return max(low, min(high, number))


def normalise_settings(raw):
    """Return a complete, in-range settings dict from arbitrary JSON data."""
    if not isinstance(raw, dict):
        raw = {}
    result = {}
    for key, default in SETTINGS_DEFAULTS.items():
        if key == "auto_chain":
            value = raw.get(key, default)
            result[key] = default if not isinstance(value, bool) else value
            continue
        low, high = SETTINGS_LIMITS[key]
        result[key] = _clamp_int(raw.get(key, default), default, low, high)
    return result


def _atomic_write(path, payload):
    """Write JSON beside the target then replace it, so a crash never truncates."""
    directory = os.path.dirname(os.path.abspath(path)) or "."
    try:
        os.makedirs(directory, mode=0o700, exist_ok=True)
        handle = tempfile.NamedTemporaryFile(
            "w", encoding="utf-8", dir=directory, prefix=".orbit-state-", delete=False
        )
        try:
            with handle:
                json.dump(payload, handle, indent=2, sort_keys=True)
                handle.flush()
                os.fsync(handle.fileno())
            os.chmod(handle.name, 0o600)
            os.replace(handle.name, path)
        except Exception:
            try:
                os.unlink(handle.name)
            except OSError:
                pass
            raise
    except (OSError, TypeError, ValueError):
        return False
    return True


def load_settings(path):
    """Load settings; a missing or broken file gives the defaults."""
    try:
        with open(path, "r", encoding="utf-8") as handle:
            raw = json.load(handle)
    except (OSError, ValueError):
        return dict(SETTINGS_DEFAULTS)
    if isinstance(raw, dict) and "settings" in raw:
        raw = raw["settings"]
    return normalise_settings(raw)


def save_settings(path, settings):
    """Persist the four dashboard controls; returns True on success."""
    return _atomic_write(
        path, {"format": 1, "settings": normalise_settings(settings)}
    )


def _safe_resume_url(value):
    """Only reopen a GlobalExam HTTPS page from persisted state."""
    if not isinstance(value, str) or not value.startswith("https://"):
        return ""
    host = (urlparse(value).hostname or "").lower()
    if host == "global-exam.com" or host.endswith(".global-exam.com"):
        return value
    return ""


def load_batch(path):
    """Return a resumable batch, including its last page and result URL."""
    try:
        with open(path, "r", encoding="utf-8") as handle:
            raw = json.load(handle)
    except (OSError, ValueError):
        return None
    if not isinstance(raw, dict):
        return None
    try:
        target = int(raw.get("target"))
        completed = int(raw.get("completed"))
    except (TypeError, ValueError):
        return None
    if target < 1 or completed < 0 or completed >= target:
        return None
    return {
        "target": target,
        "completed": completed,
        "url": _safe_resume_url(raw.get("url")),
        "last_result": _safe_resume_url(raw.get("last_result")),
    }


def save_batch(path, target, completed, url="", last_result=""):
    """Remember activity progress and the page needed to continue it."""
    try:
        target = int(target)
        completed = int(completed)
    except (TypeError, ValueError):
        return False
    if target < 1 or completed < 0 or completed >= target:
        return False
    return _atomic_write(
        path,
        {
            "format": 1,
            "target": target,
            "completed": completed,
            "url": _safe_resume_url(url),
            "last_result": _safe_resume_url(last_result),
        },
    )


def clear_batch(path):
    """Remove saved progress after a batch finishes or settings invalidate it."""
    try:
        os.unlink(path)
    except FileNotFoundError:
        return True
    except OSError:
        return False
    return True

