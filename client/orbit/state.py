"""Small JSON files for user settings and crash-safe batch progress.

Both files live in the Application Support directory (never in the bundle), are
written atomically with owner-only permissions and fall back to safe defaults if
they are corrupt. Nothing here imports Tk, so the behaviour is testable.
"""

import json
import math
import os
import re
import tempfile
from urllib.parse import urlparse

SETTINGS_DEFAULTS = {
    "activities": 5,
    # Questions per activity: 10, 20, 0 (the full exam) or an exact number.
    "questions": 20,
    "minutes": 15,
    "accuracy": 85,
    # Human rhythm: fast, normal or prudent. Normal is the default.
    "rhythm": "normal",
    "auto_chain": True,
    "language": "auto",
    "appearance": "system",
    "channel": "stable",
    "notifications": True,
    "reduce_motion": False,
    "stop_on_missing_answer": True,
    # 24-7 mode: start at login, restart after a crash and resume the batch.
    "auto_start": False,
    "onboarded": False,
    # Optional HTTPS manifest, used by Windows users who keep a Gist manifest.
    "update_url": "",
    # Update popup memory: "Later" snoozes one version for 24 hours; an
    # accepted version is not offered again if the swap fails and the app reopens.
    "update_snooze_version": "",
    "update_snooze_until": 0,
    "update_installed_version": "",
}
_UPDATE_VERSION_RE = re.compile(r"^\d+(\.\d+)*([.-][0-9A-Za-z]+)*$")
SETTINGS_LIMITS = {
    "activities": (1, 25),
    "questions": (0, 999),
    "minutes": (5, 60),
    "accuracy": (75, 95),
}
QUESTION_CHOICES = {"short": 10, "normal": 20, "all": 0}
DEFAULT_QUESTIONS = 20
BOOL_SETTINGS = (
    "auto_chain",
    "notifications",
    "reduce_motion",
    "stop_on_missing_answer",
    "auto_start",
    "onboarded",
)
TEXT_SETTINGS = ("update_url",)
CHOICES = {
    "rhythm": ("fast", "normal", "prudent"),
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


def _finite_float(value, default=None):
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return default
    if not math.isfinite(number):
        return default
    return number


def _clamp_int(value, default, low, high):
    try:
        number = _finite_float(value)
        if number is None:
            number = default
        number = int(round(number))
    except (TypeError, ValueError, OverflowError):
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
        elif key in ("update_snooze_version", "update_installed_version"):
            text = str(value or "").strip()
            result[key] = text if _UPDATE_VERSION_RE.match(text) else ""
        elif key == "update_snooze_until":
            number = _finite_float(value or 0)
            if number is None or number <= 0:
                stamp = 0
            else:
                stamp = int(min(number, 10**11))
            result[key] = max(0, min(stamp, 10**11))
        else:
            low, high = SETTINGS_LIMITS[key]
            result[key] = _clamp_int(value, default, low, high)
    return result


def _update_version_key(value):
    text = str(value or "").strip().lower().lstrip("v")
    text = text.split("+", 1)[0]
    main, _, prerelease = text.partition("-")
    numbers = [int(part) for part in re.findall(r"\d+", main)] or [0]
    if not prerelease:
        return (tuple(numbers), 1, 0)
    rank = 1 if "beta" in prerelease else 2 if "rc" in prerelease else 0
    number = re.search(r"\d+", prerelease)
    return (tuple(numbers), 0, rank * 100000 + (int(number.group()) if number else 0))


def update_prompt_decision(remote_version, local_version, settings, now=None):
    """Decide whether the update popup must be offered.

    Returns ``offer``, ``snoozed`` or ``none``. A snooze only hides the same
    version until its timestamp; a newer version is offered right away. A
    version accepted with "Update now" is hidden for that version so a failed
    swap and relaunch of the old build cannot show the popup again.
    """
    values = normalise_settings(settings)
    remote = str(remote_version or "").strip()
    local = str(local_version or "").strip()
    if not remote or _update_version_key(remote) <= _update_version_key(local):
        return "none"
    if values.get("update_installed_version") == remote:
        return "none"
    until = int(values.get("update_snooze_until") or 0)
    if values.get("update_snooze_version") == remote and until > int(now or 0):
        return "snoozed"
    return "offer"


def snooze_update_settings(settings, version, now=None, hours=24):
    """Return settings that hide this version's popup for 24 hours by default."""
    values = normalise_settings(settings)
    current = _finite_float(
        now if now is not None else __import__("time").time()
    )
    if current is None or current < 0:
        return values
    span = _finite_float(hours, 24.0)
    values["update_snooze_version"] = str(version or "").strip()
    values["update_snooze_until"] = int(
        max(0.0, min(current + max(0.0, span) * 3600, 1e11))
    )
    return normalise_settings(values)


def accept_update_settings(settings, version):
    """Remember an accepted version and clear any older snooze."""
    values = normalise_settings(settings)
    values["update_installed_version"] = str(version or "").strip()
    values["update_snooze_version"] = ""
    values["update_snooze_until"] = 0
    return normalise_settings(values)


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
                json.dump(payload, handle, indent=2, sort_keys=True, allow_nan=False)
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


def _reject_json_constant(value):
    raise ValueError("non-finite JSON number: " + str(value))


def load_settings(path):
    """Load settings; a missing or broken file gives the defaults."""
    try:
        with open(path, "r", encoding="utf-8") as handle:
            raw = json.load(handle, parse_constant=_reject_json_constant)
    except (OSError, ValueError, TypeError, OverflowError):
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


def _safe_visited(value):
    """Short activity keys already counted in the batch, without duplicates."""
    items = []
    for raw in value if isinstance(value, (list, tuple, set)) else ():
        text = str(raw or "").strip()
        if not text or len(text) > 64:
            continue
        if not re.match(r"^[A-Za-z0-9_-]+$", text):
            continue
        if text in items:
            continue
        items.append(text)
        if len(items) >= 200:
            break
    return items


def load_batch(path):
    """Return a resumable batch, including its last page and slide."""
    try:
        with open(path, "r", encoding="utf-8") as handle:
            raw = json.load(handle, parse_constant=_reject_json_constant)
    except (OSError, ValueError, TypeError, OverflowError):
        return None
    if not isinstance(raw, dict):
        return None
    try:
        target = int(raw.get("target"))
        completed = int(raw.get("completed"))
    except (TypeError, ValueError, OverflowError):
        return None
    if target < 1 or completed < 0 or completed >= target:
        return None
    question = _clamp_int(raw.get("question"), 0, 0, MAX_QUESTION)
    result = {
        "target": target,
        "completed": completed,
        "url": _safe_resume_url(raw.get("url")),
        "last_result": _safe_resume_url(raw.get("last_result")),
        "question": question,
        "part_id": _safe_part_id(raw.get("part_id")),
    }
    batch_id = str(raw.get("batch_id") or "").strip()
    if batch_id:
        result["batch_id"] = batch_id[:64]
    visited = _safe_visited(raw.get("visited"))
    if visited:
        result["visited"] = visited
    return result


def save_batch(
    path,
    target,
    completed,
    url="",
    last_result="",
    question=0,
    part_id=None,
    batch_id="",
    visited=None,
):
    """Remember activity progress and the exact slide needed to continue it."""
    try:
        target = int(target)
        completed = int(completed)
    except (TypeError, ValueError, OverflowError):
        return False
    if target < 1 or completed < 0 or completed >= target:
        return False
    question = _clamp_int(question, 0, 0, MAX_QUESTION)
    payload = {
        "format": 2,
        "target": target,
        "completed": completed,
        "url": _safe_resume_url(url),
        "last_result": _safe_resume_url(last_result),
        "question": question,
        "part_id": _safe_part_id(part_id),
    }
    batch_id = str(batch_id or "").strip()
    if batch_id:
        payload["batch_id"] = batch_id[:64]
    visited_items = _safe_visited(visited)
    if visited_items:
        payload["visited"] = visited_items
    return _atomic_write(path, payload)


def clear_batch(path):
    """Remove saved progress after a batch finishes or settings invalidate it."""
    try:
        os.unlink(path)
    except FileNotFoundError:
        return True
    except OSError:
        return False
    return True


def _int_value(value, default=0):
    try:
        return int(value)
    except (TypeError, ValueError, OverflowError):
        return default


def _error_text(error):
    if isinstance(error, dict):
        pieces = []
        for key in ("message", "first_line", "type"):
            value = error.get(key)
            if value:
                pieces.append(str(value))
        return " ".join(pieces).lower()
    return str(error or "").lower()


def _selector_report_missing(report):
    if not isinstance(report, dict) or not report:
        return False
    return any(
        name in report and not report.get(name)
        for name in ("app", "buttons", "answers")
    )


def _classify_engine_error(error, selector_report=None):
    """Map an engine failure to one short, translatable explanation."""
    text = _error_text(error)
    report = selector_report
    if not report and isinstance(error, dict):
        report = error.get("selector_report")
    if any(
        marker in text
        for marker in ("validation stuck", "could not validate", "validate slide", "validation")
    ):
        return "validation"
    if _selector_report_missing(report) or any(
        marker in text
        for marker in (
            "selector",
            "locator",
            "next-step button",
            "next step button",
            "strict mode violation",
        )
    ):
        return "selector"
    if any(
        marker in text
        for marker in (
            "login",
            "log in",
            "sign in",
            "sign-in",
            "unauthorized",
            "forbidden",
            "session expired",
            "http 401",
            "http 403",
            "connexion",
        )
    ):
        return "login"
    if any(
        marker in text
        for marker in (
            "no compatible browser",
            "could not be launched",
            "failed to launch",
            "launching browser",
            "chromium",
            "executable doesn't exist",
            "playwright install",
            "browsertype.launch",
        )
    ):
        return "browser"
    return "generic"


def _first_repair(setup_report):
    if not isinstance(setup_report, dict):
        return ""
    for check in setup_report.get("checks") or []:
        if not isinstance(check, dict):
            continue
        repair = check.get("repair")
        if isinstance(repair, str) and repair.strip():
            return repair.strip()
    return ""


def resolve_next_step(
    *,
    running=False,
    queued=False,
    saved=None,
    engine_error=None,
    paused_error=None,
    selector_report=None,
    setup_report=None,
    preset="custom",
    preset_label=None,
    activities=5,
    minutes=15,
    questions=0,
    pause_seconds=0.0,
):
    """Choose the single most useful next action for the dashboard card.

    Pure data in, dictionary out: the Tk layer formats text and wires buttons,
    so every state (resume, retry, idle, hidden) is testable without a display.
    """
    hidden = {
        "kind": "hidden",
        "tone": "muted",
        "title_key": "",
        "body_key": "",
        "body_params": {},
        "primary_action": "",
        "primary_key": "",
        "actions": [],
        "repair": "",
        "duration_seconds": 0,
        "left": 0,
        "total": 0,
    }
    if running or queued:
        return hidden

    saved_is_dict = isinstance(saved, dict)
    saved_target = _int_value(saved.get("target")) if saved_is_dict else 0
    saved_completed = _int_value(saved.get("completed")) if saved_is_dict else -1
    saved_valid = saved_is_dict and saved_target > 0 and 0 <= saved_completed < saved_target
    saved_question = 0
    if saved_valid:
        saved_question = max(0, _int_value(saved.get("question"), 0))

    if paused_error or engine_error:
        paused_reason = ""
        slide = 0
        if isinstance(paused_error, dict):
            paused_reason = str(paused_error.get("reason") or "").strip().lower()
            slide = max(0, _int_value(paused_error.get("slide"), 0))
        elif paused_error:
            paused_reason = str(paused_error).strip().lower()
        if paused_reason == "selector":
            category = "selector"
        elif paused_reason == "login":
            category = "login"
        elif paused_reason == "answer":
            category = "answer"
        elif paused_reason:
            category = "validation"
        else:
            category = _classify_engine_error(engine_error, selector_report)
        if not slide and isinstance(engine_error, dict):
            slide = max(0, _int_value(engine_error.get("slide"), 0))
        if not slide and saved_valid:
            slide = saved_question
        repair = _first_repair(setup_report)
        retry_key = (
            "next.action.retry"
            if saved_valid and saved_question > 0
            else "next.action.retry_plain"
        )
        actions = ["retry"]
        if repair:
            actions.append("repair")
        actions.extend(["setup", "support"])
        return {
            "kind": "error",
            "tone": "danger",
            "title_key": "next.title.error",
            "body_key": "next.error." + category,
            "body_params": {"slide": slide}
            if category in ("validation", "answer")
            else {},
            "primary_action": "retry",
            "primary_key": retry_key,
            "actions": actions,
            "repair": repair,
            "error_kind": category,
            "slide": slide,
            "duration_seconds": 0,
            "left": 0,
            "total": 0,
        }

    if saved_valid:
        left = saved_target - saved_completed
        minute_count = max(0, _int_value(minutes, 15))
        question_count = max(0, _int_value(questions, 0))
        pause_value = max(0.0, _finite_float(pause_seconds or 0.0, 0.0))
        extra_pause = pause_value * question_count
        suffix = "one" if left == 1 else "many"
        body_key = (
            "next.resume.body_%s_slide" % suffix
            if saved_question > 0
            else "next.resume.body_%s" % suffix
        )
        return {
            "kind": "resume",
            "tone": "accent",
            "title_key": "next.title.resume",
            "body_key": body_key,
            "body_params": {
                "left": left,
                "total": saved_target,
                "slide": saved_question,
            },
            "primary_action": "resume",
            "primary_key": "next.action.resume",
            "actions": ["resume"],
            "repair": "",
            "duration_seconds": int(round(left * (minute_count * 60 + extra_pause))),
            "left": left,
            "total": saved_target,
        }

    activity_count = max(1, _int_value(activities, 5))
    minute_count = max(1, _int_value(minutes, 15))
    question_count = max(0, _int_value(questions, 0))
    pause_value = max(0.0, _finite_float(pause_seconds or 0.0, 0.0))
    extra_pause = pause_value * question_count
    label = str(preset_label or preset or "custom").strip()
    if not label:
        label = "Custom"
    return {
        "kind": "idle",
        "tone": "accent",
        "title_key": "next.title.idle",
        "body_key": "next.idle.body_one" if activity_count == 1 else "next.idle.body_many",
        "body_params": {"preset": label, "activities": activity_count},
        "primary_action": "start",
        "primary_key": "next.action.start",
        "actions": ["start"],
        "repair": "",
        "duration_seconds": int(
            round(activity_count * (minute_count * 60 + extra_pause))
        ),
        "left": activity_count,
        "total": activity_count,
    }
