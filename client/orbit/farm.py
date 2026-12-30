"""Target helpers for the Farm tab (without the semester planner).

A farm target can ask for any mix of completed activities, a cumulative score
percentage and a time limit per activity.  A field left empty is ignored.  The
time field caps each activity: when it runs out, the bot opens the next
activity.  The batch stops when the activity count or the score target is
reached.  Everything here is pure so it can be tested without Tk or a browser.
"""

import math

MAX_ACTIVITIES = 1000
MAX_SCORE = 100.0
MAX_MINUTES = 1440
# When no activity count is chosen, the engine still needs a finite batch
# size for its saved progress file.  These caps stop a score-only run.
SCORE_ONLY_SAFETY_ACTIVITIES = 50
MIN_TIME_SAFETY_ACTIVITIES = 25
MAX_TIME_SAFETY_ACTIVITIES = 1000


def _parse_int(text):
    raw = str(text or "").strip().replace(" ", "")
    if not raw:
        return None, None
    if not raw.isdigit():
        return None, "invalid"
    try:
        value = int(raw)
    except ValueError:
        return None, "invalid"
    return value, None


def _parse_number(text):
    raw = str(text or "").strip().replace(" ", "").replace(",", ".")
    if not raw:
        return None, None
    try:
        value = float(raw)
    except (TypeError, ValueError, OverflowError):
        return None, "invalid"
    if not math.isfinite(value):
        return None, "invalid"
    return value, None


def parse_target(activities_text="", score_text="", minutes_text=""):
    """Parse the three form fields.

    Returns ``(target, error_key)``.  ``target`` is a normalised dict when the
    form is valid; ``error_key`` is an i18n key when it is not.  Empty fields
    are allowed, but at least one target must be filled.
    """
    activities, error = _parse_int(activities_text)
    if error or (activities is not None and not (1 <= activities <= MAX_ACTIVITIES)):
        return None, "cadran.farm.error.activities"
    score, error = _parse_number(score_text)
    if error or (score is not None and not (0.0 < score <= MAX_SCORE)):
        return None, "cadran.farm.error.score"
    minutes, error = _parse_int(minutes_text)
    if error or (minutes is not None and not (1 <= minutes <= MAX_MINUTES)):
        return None, "cadran.farm.error.minutes"
    target = {
        "activities": activities or 0,
        "score": round(float(score or 0.0), 1),
        "minutes": minutes or 0,
    }
    if not (target["activities"] or target["score"] or target["minutes"]):
        return None, "cadran.farm.error.empty"
    return target, None


def normalise_target(raw):
    """Return a safe farm target dict from arbitrary data."""
    if not isinstance(raw, dict):
        raw = {}

    def _int(value, high):
        try:
            number = int(round(float(value)))
        except (TypeError, ValueError, OverflowError):
            number = 0
        return max(0, min(high, number))

    def _float(value, high):
        try:
            number = float(value)
        except (TypeError, ValueError, OverflowError):
            number = 0.0
        if not math.isfinite(number):
            number = 0.0
        return round(max(0.0, min(high, number)), 1)

    return {
        "activities": _int(raw.get("activities"), MAX_ACTIVITIES),
        "score": _float(raw.get("score"), MAX_SCORE),
        "minutes": _int(raw.get("minutes"), MAX_MINUTES),
    }


def activity_limit(target):
    """Finite batch size for the engine when a farm target is active."""
    target = normalise_target(target)
    if target["activities"] > 0:
        return target["activities"]
    if target["minutes"] > 0:
        return max(
            MIN_TIME_SAFETY_ACTIVITIES,
            min(MAX_TIME_SAFETY_ACTIVITIES, target["minutes"] * 2),
        )
    return SCORE_ONLY_SAFETY_ACTIVITIES


def selected(target):
    target = normalise_target(target)
    return {
        "activities": target["activities"] > 0,
        "score": target["score"] > 0,
        "minutes": target["minutes"] > 0,
    }


def total_time_seconds(target):
    """Planned total farm time: activity count x time per activity."""
    target = normalise_target(target)
    if not target["activities"] or not target["minutes"]:
        return 0
    return target["activities"] * target["minutes"] * 60


def format_time(seconds):
    """Compact duration for farm logs and progress rows."""
    try:
        total = max(0, int(round(float(seconds))))
    except (TypeError, ValueError):
        total = 0
    hours, rest = divmod(total, 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return f"{hours} h {minutes:02d} min"
    if minutes:
        return f"{minutes} min {secs:02d} s"
    return f"{secs} s"


def format_total(seconds):
    """Compact total time, without the seconds when they are zero."""
    try:
        total = max(0, int(round(float(seconds))))
    except (TypeError, ValueError):
        total = 0
    hours, rest = divmod(total, 3600)
    minutes, secs = divmod(rest, 60)
    if hours and minutes:
        return f"{hours} h {minutes:02d} min"
    if hours:
        return f"{hours} h"
    if minutes:
        return f"{minutes} min"
    return f"{secs} s"

def score_percent_from_counts(correct, total, available=True):
    """Score percentage, or ``None`` when the page did not show score data."""
    if not available:
        return None
    try:
        total = int(total)
        correct = int(correct)
    except (TypeError, ValueError):
        return None
    if total <= 0:
        return None
    correct = max(0, min(total, correct))
    return round(100.0 * correct / total, 1)


def progress(
    target,
    *,
    completed=0,
    score_percent=None,
    score_available=False,
    elapsed_seconds=0.0,
):
    """Progress values and whether every chosen target is reached."""
    target = normalise_target(target)
    chosen = selected(target)
    try:
        completed = max(0, int(completed))
    except (TypeError, ValueError):
        completed = 0
    try:
        elapsed_seconds = max(0.0, float(elapsed_seconds))
    except (TypeError, ValueError):
        elapsed_seconds = 0.0
    score = None
    if score_available and score_percent is not None:
        try:
            score = max(0.0, min(100.0, float(score_percent)))
        except (TypeError, ValueError):
            score = None
    elapsed_minutes = elapsed_seconds / 60.0
    ratios = []
    met = {"activities": False, "score": False, "minutes": False}

    if chosen["activities"]:
        ratio = min(1.0, completed / float(target["activities"]))
        ratios.append(ratio)
        met["activities"] = completed >= target["activities"]
    if chosen["score"]:
        ratio = min(1.0, (score or 0.0) / target["score"])
        ratios.append(ratio)
        met["score"] = score is not None and score >= target["score"] - 1e-9
    if chosen["minutes"]:
        # The time target is a limit for one activity, not a batch target.
        ratio = min(1.0, elapsed_seconds / float(target["minutes"] * 60))
        ratios.append(ratio)
        met["minutes"] = elapsed_seconds >= target["minutes"] * 60 - 1e-9

    has_target = any(chosen.values())
    has_completion = bool(chosen["activities"] or chosen["score"])
    return {
        "target": target,
        "chosen": chosen,
        "has_target": has_target,
        "completed": completed,
        "score": score,
        "score_available": score is not None,
        "elapsed_seconds": elapsed_seconds,
        "elapsed_minutes": round(elapsed_minutes, 2),
        "total_seconds": total_time_seconds(target),
        "ratios": {
            "activities": min(1.0, completed / float(target["activities"]))
            if target["activities"]
            else 0.0,
            "score": min(1.0, (score or 0.0) / target["score"])
            if target["score"]
            else 0.0,
            "minutes": min(1.0, elapsed_seconds / float(target["minutes"] * 60))
            if target["minutes"]
            else 0.0,
        },
        "met": met,
        "reached": bool(
            has_completion
            and all(met[key] for key in ("activities", "score") if chosen[key])
        ),
        "overall_ratio": (sum(ratios) / len(ratios)) if ratios else 0.0,
    }
