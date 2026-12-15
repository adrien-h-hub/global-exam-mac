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
    "language": "auto",
    "appearance": "system",
    "channel": "stable",
    "notifications": True,
    "reduce_motion": False,
    "onboarded": False,
    # Optional HTTPS manifest, used by Windows users who keep a Gist manifest.
    "update_url": "",
}
SETTINGS_LIMITS = {
    "activities": (1, 25),
    "minutes": (5, 60),
    "accuracy": (75, 95),
}
BOOL_SETTINGS = ("auto_chain", "notifications", "reduce_motion", "onboarded")
TEXT_SETTINGS = ("update_url",)
CHOICES = {
    "language": ("auto", "en", "fr"),
    "appearance": ("system", "light", "dark"),
    "channel": ("stable", "beta"),
}

# Ready-made automation profiles. They only change the four queue controls; the
# second group (language, channel, notifications) stays as the user set it.
PRESETS = {
    "quick": {"activities": 5, "minutes": 10, "accuracy": 85, "auto_chain": True},
    "focus": {"activities": 10, "minutes": 25, "accuracy": 90, "auto_chain": True},
    "marathon": {"activities": 25, "minutes": 45, "accuracy": 80, "auto_chain": True},
}
PRESET_ORDER = ("quick", "focus", "marathon")
MAX_QUESTION = 999

# Batch progress within the current activity. 0/None means "start at the first
# slide"; the engine fills these after every captured question.
DEFAULT_BATCH = {
    "target": 0,
    "completed": 0,
    "url": "",
    "last_result": "",
    "question": 0,
    "part_id": None,
}


def _clamp_int(value, default, low, high):
    try:
        number = int(round(float(value)))
    except (TypeError, ValueError):
        number = default
    return max(low, min(high, number))


def _normalise_bool(value, default):
    return default if not isinstance(value, bool) else value


def normalise_settings(raw):
    """Return a complete, in-range settings dict from arbitrary JSON data."""
    if not isinstance(raw, dict):
        raw = {}
    result = {}
    for key, default in SETTINGS_DEFAULTS.items():
        value = raw.get(key, default)
        if key in BOOL_SETTINGS:
            result[key] = _normalise_bool(value, default)
        elif key in TEXT_SETTINGS:
            text = str(value or "").strip()
            result[key] = text if text.lower().startswith("https://") else ""
        elif key in CHOICES:
            text = str(value or "").strip().lower()
            result[key] = text if text in CHOICES[key] else default
        else:
            low, high = SETTINGS_LIMITS[key]
            result[key] = _clamp_int(value, default, low, high)
    return result


def apply_preset(settings, name):
    """Copy settings and apply one built-in preset (unknown names change nothing)."""
    values = PRESETS.get(str(name or "").lower())
    merged = normalise_settings(settings)
    if values:
        merged.update(values)
    return normalise_settings(merged)


def match_preset(settings):
    """Name of the preset whose four queue controls match, else ``custom``."""
    values = normalise_settings(settings)
    for name in PRESET_ORDER:
        preset = PRESETS[name]
        if all(values[key] == value for key, value in preset.items()):
            return name
    return "custom"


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
    """Persist every dashboard preference; returns True on success."""
    return _atomic_write(
        path, {"format": 2, "settings": normalise_settings(settings)}
    )


def _safe_resume_url(value):
    """Only reopen a GlobalExam HTTPS page from persisted state."""
    if not isinstance(value, str) or not value.startswith("https://"):
        return ""
    host = (urlparse(value).hostname or "").lower()
    if host == "global-exam.com" or host.endswith(".global-exam.com"):
        return value
    return ""


def _safe_part_id(value):
    """A GlobalExam part id is an int (or a short numeric string); keep it small."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return value if 0 <= value <= 10**9 else None
    text = str(value).strip()
    if text.isdigit() and len(text) <= 12:
        return int(text)
    return None


def load_batch(path):
    """Return a resumable batch, including its last page and slide."""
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
    question = _clamp_int(raw.get("question"), 0, 0, MAX_QUESTION)
    return {
        "target": target,
        "completed": completed,
        "url": _safe_resume_url(raw.get("url")),
        "last_result": _safe_resume_url(raw.get("last_result")),
        "question": question,
        "part_id": _safe_part_id(raw.get("part_id")),
    }


def save_batch(path, target, completed, url="", last_result="", question=0, part_id=None):
    """Remember activity progress and the exact slide needed to continue it."""
    try:
        target = int(target)
        completed = int(completed)
    except (TypeError, ValueError):
        return False
    if target < 1 or completed < 0 or completed >= target:
        return False
    question = _clamp_int(question, 0, 0, MAX_QUESTION)
    return _atomic_write(
        path,
        {
            "format": 2,
            "target": target,
            "completed": completed,
            "url": _safe_resume_url(url),
            "last_result": _safe_resume_url(last_result),
            "question": question,
            "part_id": _safe_part_id(part_id),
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
