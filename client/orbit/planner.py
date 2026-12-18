"""Semester planner: free slots, progress and auto-launch state machine.

The planner is pure Python (no Tk).  It stores one small JSON file beside the
other user data, calculates how much work each free slot needs to reach the
semester goal, and runs a deterministic tick that can be called from the UI
timer or from tests.  All times are local wall-clock times so a closed app or
a sleeping laptop is handled the same way: finished slots are simply missed.
"""

import copy
import json
import math
import os
import re
import tempfile
from datetime import date, datetime, time, timedelta

STATE_FORMAT = 1
WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
MAX_SESSIONS = 80
MAX_PROCESSED = 500
MAX_DEADLINE_DAYS = 3660
DEFAULT_ACTIVITY_MINUTES = 15

_TIME_RE = re.compile(r"^(\d{1,2})[:hH](\d{2})$")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _finite(value, default=0.0):
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return default
    if not math.isfinite(number):
        return default
    return number


def _clamped_int(value, default=0, low=0, high=10**6):
    number = _finite(value, None)
    if number is None:
        number = default
    return max(low, min(high, int(round(number))))


def _timestamp(value):
    number = _finite(value, 0.0)
    return max(0.0, number)


def parse_time(value):
    """Return minutes after midnight for ``HH:MM`` (also accepts ``9h00``)."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        number = _finite(value, None)
        if number is None or number < 0 or number >= 24 * 60:
            return None
        return int(round(number))
    text = str(value or "").strip()
    match = _TIME_RE.match(text)
    if not match:
        return None
    hours, minutes = int(match.group(1)), int(match.group(2))
    if hours < 0 or hours > 23 or minutes < 0 or minutes > 59:
        return None
    return hours * 60 + minutes


def parse_end_time(value):
    """Parse a slot end time; ``24:00`` is the midnight at the end of the day."""
    text = str(value or "").strip()
    if text in ("24:00", "24h00", "24h", "24"):
        return 24 * 60
    return parse_time(value)


def format_time(minutes):
    """Format minutes after midnight as ``HH:MM``."""
    total = _clamped_int(minutes, 0, 0, 24 * 60 - 1)
    return f"{total // 60:02d}:{total % 60:02d}"


def format_end_time(minutes):
    """Format a slot end time; 1440 minutes is shown as ``24:00``."""
    number = _clamped_int(minutes, 0, 0, 24 * 60)
    if number >= 24 * 60:
        return "24:00"
    return format_time(number)


def _combine_day_minutes(day, minutes):
    """Local datetime for ``minutes`` after midnight; 1440 is next midnight."""
    total = _clamped_int(minutes, 0, 0, 24 * 60)
    if total >= 24 * 60:
        return datetime.combine(day + timedelta(days=1), time(0, 0))
    return datetime.combine(day, time(total // 60, total % 60))


def format_duration(minutes):
    """Human duration used in the planner labels and logs."""
    total = _clamped_int(minutes, 0, 0, 10**6)
    hours, mins = divmod(total, 60)
    if hours and mins:
        return f"{hours} h {mins:02d} min"
    if hours:
        return f"{hours} h"
    return f"{mins} min"


def parse_deadline(value):
    """Parse ``YYYY-MM-DD`` into a date, or return ``None``."""
    text = str(value or "").strip()
    if not _DATE_RE.match(text):
        return None
    try:
        return datetime.strptime(text, "%Y-%m-%d").date()
    except ValueError:
        return None


def _weekday_index(key):
    text = str(key or "").strip().lower()
    if text in WEEKDAYS:
        return WEEKDAYS.index(text)
    for short, full in (
        ("mon", "monday"),
        ("tue", "tuesday"),
        ("wed", "wednesday"),
        ("thu", "thursday"),
        ("fri", "friday"),
        ("sat", "saturday"),
        ("sun", "sunday"),
    ):
        if text == full:
            return WEEKDAYS.index(short)
    try:
        number = int(text)
    except (TypeError, ValueError):
        return None
    if 0 <= number <= 6:
        return number
    return None


def normalise_slots(raw):
    """Seven weekday lists of non-overlapping ``{start, end}`` windows."""
    collected = {index: [] for index in range(7)}
    if not isinstance(raw, dict):
        return {str(index): [] for index in range(7)}
    for key, value in raw.items():
        index = _weekday_index(key)
        if index is None:
            continue
        entries = value if isinstance(value, list) else [value]
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            start = parse_time(entry.get("start"))
            end = parse_end_time(entry.get("end"))
            if start is None or end is None or end <= start:
                continue
            collected[index].append((start, end))
    result = {}
    for index in range(7):
        intervals = sorted(collected[index])
        merged = []
        for start, end in intervals:
            if merged and start <= merged[-1][1]:
                merged[-1] = (merged[-1][0], max(merged[-1][1], end))
            else:
                merged.append((start, end))
        result[str(index)] = [
            {"start": format_time(start), "end": format_end_time(end)}
            for start, end in merged
        ]
    return result


def _normalise_session(item):
    if not isinstance(item, dict):
        return None
    status = str(item.get("status") or "completed").strip().lower()
    if status not in (
        "completed",
        "incomplete",
        "manual",
        "not_started",
        "missed",
        "goal_reached",
        "cancelled",
    ):
        status = "completed"
    return {
        "id": str(item.get("id") or ""),
        "date": str(item.get("date") or ""),
        "start": str(item.get("start") or ""),
        "end": str(item.get("end") or ""),
        "planned_minutes": _clamped_int(item.get("planned_minutes"), 0, 0, 24 * 60),
        "actual_minutes": round(
            max(0.0, _finite(item.get("actual_minutes"), 0.0)), 1
        ),
        "status": status,
        "at": _timestamp(item.get("at")),
    }


def _normalise_active(raw):
    if not isinstance(raw, dict):
        return None
    slot_id = str(raw.get("slot_id") or "").strip()
    slot_end = _timestamp(raw.get("slot_end_ts"))
    if not slot_id or slot_end <= 0:
        return None
    stop_at = _timestamp(raw.get("stop_at_ts")) or slot_end
    return {
        "slot_id": slot_id,
        "date": str(raw.get("date") or ""),
        "start": str(raw.get("start") or ""),
        "end": str(raw.get("end") or ""),
        "slot_start_ts": _timestamp(raw.get("slot_start_ts")),
        "slot_end_ts": slot_end,
        "stop_at_ts": stop_at,
        "accounted_at": _timestamp(raw.get("accounted_at")),
        "start_ts": _timestamp(raw.get("start_ts")),
        "planned_minutes": _clamped_int(
            raw.get("planned_minutes"), 0, 0, 24 * 60
        ),
        "minutes_worked": round(
            max(0.0, _finite(raw.get("minutes_worked"), 0.0)), 3
        ),
        "owned": bool(raw.get("owned", True)),
        "started": bool(raw.get("started", False)),
        "paused_notified": bool(raw.get("paused_notified", False)),
    }


def _normalise_catchup(raw):
    """Pending missed-slot offer; ``None`` when there is nothing to catch up."""
    if not isinstance(raw, dict):
        return None
    count = _clamped_int(raw.get("count"), 0, 0, 10000)
    minutes = _clamped_int(raw.get("minutes"), 0, 0, 7 * 24 * 60)
    if count <= 0 or minutes <= 0:
        return None
    slots = []
    for item in raw.get("slots") or []:
        if not isinstance(item, dict):
            continue
        day = parse_deadline(item.get("date"))
        start = parse_time(item.get("start"))
        end = parse_end_time(item.get("end"))
        if day is None or start is None or end is None or end <= start:
            continue
        slots.append(
            {
                "date": day.isoformat(),
                "start": format_time(start),
                "end": format_end_time(end),
                "minutes": _clamped_int(
                    item.get("minutes"), int(round((end - start))), 0, 24 * 60
                ),
            }
        )
    return {
        "count": count,
        "minutes": minutes,
        "slots": slots[-5:],
        "at": _timestamp(raw.get("at")),
    }


def _normalise_catchup_slots(raw):
    """One-off catch-up slots moved to a free day or added right now."""
    result = []
    seen = set()
    for item in raw or []:
        if not isinstance(item, dict):
            continue
        day = parse_deadline(item.get("date"))
        start = parse_time(item.get("start"))
        end = parse_end_time(item.get("end"))
        if day is None or start is None or end is None or end <= start:
            continue
        slot_id = str(item.get("id") or "").strip() or (
            f"catchup:{day.isoformat()}T{format_time(start)}-{format_end_time(end)}"
        )
        if slot_id in seen:
            continue
        seen.add(slot_id)
        result.append(
            {
                "id": slot_id[:80],
                "date": day.isoformat(),
                "start": format_time(start),
                "end": format_end_time(end),
            }
        )
        if len(result) >= 50:
            break
    return sorted(result, key=lambda item: (item["date"], item["start"]))


def default_state():
    return normalise_state({})


def normalise_state(raw):
    """Return a complete planner state from arbitrary JSON data."""
    if not isinstance(raw, dict):
        raw = {}
    deadline = raw.get("deadline")
    deadline_text = deadline.isoformat() if isinstance(deadline, date) else str(deadline or "").strip()
    if parse_deadline(deadline_text) is None:
        deadline_text = ""
    needed_raw = raw.get("needed_minutes")
    if needed_raw is None and raw.get("needed_hours") is not None:
        hours = _finite(raw.get("needed_hours"), 0.0)
        needed_raw = hours * 60.0
    needed_minutes = _clamped_int(needed_raw, 0, 0, 525600)
    processed = []
    seen = set()
    for item in raw.get("processed_slots") or []:
        text = str(item or "").strip()
        if text and text not in seen:
            seen.add(text)
            processed.append(text)
    if len(processed) > MAX_PROCESSED:
        processed = processed[-MAX_PROCESSED:]
    sessions = []
    for item in raw.get("sessions") or []:
        session = _normalise_session(item)
        if session is not None:
            sessions.append(session)
    if len(sessions) > MAX_SESSIONS:
        sessions = sessions[-MAX_SESSIONS:]
    target_score = _finite(raw.get("target_score_percent"), 0.0)
    target_score = round(max(0.0, min(100.0, target_score)), 1)
    return {
        "format": STATE_FORMAT,
        "enabled": bool(raw.get("enabled", False)),
        "deadline": deadline_text,
        "needed_minutes": needed_minutes,
        "goal_activities": _clamped_int(raw.get("goal_activities"), 0, 0, 100000),
        "target_score_percent": target_score,
        "activities_done": _clamped_int(raw.get("activities_done"), 0, 0, 1000000),
        "score_correct": _clamped_int(raw.get("score_correct"), 0, 0, 10**9),
        "score_total": _clamped_int(raw.get("score_total"), 0, 0, 10**9),
        "progress_batch_id": str(raw.get("progress_batch_id") or "")[:120],
        "progress_batch_completed": _clamped_int(
            raw.get("progress_batch_completed"), 0, 0, 1000000
        ),
        "progress_batch_correct": _clamped_int(
            raw.get("progress_batch_correct"), 0, 0, 10**9
        ),
        "progress_batch_score_total": _clamped_int(
            raw.get("progress_batch_score_total"), 0, 0, 10**9
        ),
        "slots": normalise_slots(raw.get("slots")),
        "minutes_done": round(max(0.0, _finite(raw.get("minutes_done"), 0.0)), 2),
        "processed_slots": processed,
        "missed_slots": _clamped_int(raw.get("missed_slots"), 0, 0, 10**6),
        "catchup": _normalise_catchup(raw.get("catchup")),
        "catchup_slots": _normalise_catchup_slots(raw.get("catchup_slots")),
        "sessions": sessions,
        "active_session": _normalise_active(raw.get("active_session")),
        "tracking_since": _timestamp(raw.get("tracking_since")),
        "last_tick": _timestamp(raw.get("last_tick")),
        "goal_announced": bool(raw.get("goal_announced", False)),
        "updated_at": _timestamp(raw.get("updated_at")),
    }


def _reject_json_constant(value):
    raise ValueError("non-finite JSON number: " + str(value))


def _atomic_write(path, payload):
    directory = os.path.dirname(os.path.abspath(path)) or "."
    try:
        os.makedirs(directory, mode=0o700, exist_ok=True)
        handle = tempfile.NamedTemporaryFile(
            "w", encoding="utf-8", dir=directory, prefix=".orbit-planner-", delete=False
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


def load_state(path):
    """Load the planner JSON; corrupt or missing data gives a safe default."""
    try:
        with open(path, "r", encoding="utf-8") as handle:
            raw = json.load(handle, parse_constant=_reject_json_constant)
    except (OSError, ValueError, TypeError):
        raw = None
    return normalise_state(raw)


def save_state(path, state):
    """Save the planner JSON atomically with owner-only permissions."""
    return _atomic_write(path, normalise_state(state))


def set_enabled(state, enabled, now=None):
    """Turn auto-launch on/off while keeping progress and session history."""
    values = copy.deepcopy(normalise_state(state))
    was_enabled = values["enabled"]
    values["enabled"] = bool(enabled)
    moment = now or datetime.now()
    moment_ts = moment.timestamp()
    if values["enabled"] and not was_enabled:
        # Slots finished before the user turned the planner on are not missed.
        values["tracking_since"] = moment_ts
        values["goal_announced"] = bool(
            values["needed_minutes"] > 0
            and values["minutes_done"] >= values["needed_minutes"] - 1e-6
        )
    values["updated_at"] = moment_ts
    return values


def record_progress(state, payload, now=None):
    """Add one engine progress snapshot to the planner goal counters.

    The engine sends batched counters (``completed``, ``correct``,
    ``score_total``) that reset for each new ``batch_id``.  The planner keeps
    cumulative totals and only adds positive deltas, so a restarted app or
    batch does not count the same activity or answer twice.
    """
    values = copy.deepcopy(normalise_state(state))
    if not isinstance(payload, dict):
        return values, False
    moment = now or datetime.now()
    batch_id = str(payload.get("batch_id") or "").strip()[:120]
    completed = _clamped_int(payload.get("completed"), 0, 0, 1000000)
    correct = _clamped_int(payload.get("correct"), 0, 0, 10**9)
    score_total = _clamped_int(
        payload.get("score_total", payload.get("total")), 0, 0, 10**9
    )
    if score_total < correct:
        score_total = correct
    changed = False
    if batch_id != values["progress_batch_id"]:
        values["progress_batch_id"] = batch_id
        values["progress_batch_completed"] = 0
        values["progress_batch_correct"] = 0
        values["progress_batch_score_total"] = 0
        changed = True
    stored_completed = int(values["progress_batch_completed"])
    if completed > stored_completed:
        values["activities_done"] = int(values["activities_done"]) + (
            completed - stored_completed
        )
        values["progress_batch_completed"] = completed
        changed = True
    stored_correct = int(values["progress_batch_correct"])
    stored_total = int(values["progress_batch_score_total"])
    if correct >= stored_correct and score_total >= stored_total:
        delta_correct = correct - stored_correct
        delta_total = score_total - stored_total
        if delta_correct > 0 or delta_total > 0:
            values["score_correct"] = int(values["score_correct"]) + delta_correct
            values["score_total"] = int(values["score_total"]) + delta_total
            values["progress_batch_correct"] = correct
            values["progress_batch_score_total"] = score_total
            changed = True
    else:
        # The engine rebuilt its batch score counters after a reconnect.
        values["progress_batch_correct"] = correct
        values["progress_batch_score_total"] = score_total
        changed = True
    if changed:
        values["updated_at"] = moment.timestamp()
    return values, changed


def _local_day_start(day):
    return datetime.combine(day, time(0, 0))


def _occurrences(state, first_day, last_day):
    """Yield every free-slot occurrence between two calendar days inclusive."""
    if last_day < first_day:
        return
    slot_map = state.get("slots") or {}
    for offset in range((last_day - first_day).days + 1):
        day = first_day + timedelta(days=offset)
        for slot in slot_map.get(str(day.weekday()), []) or []:
            start_minutes = parse_time(slot.get("start"))
            end_minutes = parse_end_time(slot.get("end"))
            if start_minutes is None or end_minutes is None or end_minutes <= start_minutes:
                continue
            start_dt = _combine_day_minutes(day, start_minutes)
            end_dt = _combine_day_minutes(day, end_minutes)
            yield {
                "id": f"{day.isoformat()}T{format_time(start_minutes)}-{format_end_time(end_minutes)}",
                "date": day.isoformat(),
                "weekday": day.weekday(),
                "start": format_time(start_minutes),
                "end": format_end_time(end_minutes),
                "start_dt": start_dt,
                "end_dt": end_dt,
                "start_ts": start_dt.timestamp(),
                "end_ts": end_dt.timestamp(),
            }
    for extra in state.get("catchup_slots") or []:
        if not isinstance(extra, dict):
            continue
        day = parse_deadline(extra.get("date"))
        if day is None or day < first_day or day > last_day:
            continue
        start_minutes = parse_time(extra.get("start"))
        end_minutes = parse_end_time(extra.get("end"))
        if start_minutes is None or end_minutes is None or end_minutes <= start_minutes:
            continue
        start_dt = _combine_day_minutes(day, start_minutes)
        end_dt = _combine_day_minutes(day, end_minutes)
        yield {
            "id": str(extra.get("id") or f"catchup:{day.isoformat()}T{format_time(start_minutes)}-{format_end_time(end_minutes)}"),
            "date": day.isoformat(),
            "weekday": day.weekday(),
            "start": format_time(start_minutes),
            "end": format_end_time(end_minutes),
            "start_dt": start_dt,
            "end_dt": end_dt,
            "start_ts": start_dt.timestamp(),
            "end_ts": end_dt.timestamp(),
            "catchup": True,
        }


def _allocate(remaining_minutes, available_minutes):
    """Split the remaining work across slots, largest remainder method."""
    total_available = sum(available_minutes)
    if remaining_minutes <= 0:
        return [0] * len(available_minutes)
    if total_available <= 0:
        return [0] * len(available_minutes)
    if remaining_minutes >= total_available:
        return list(available_minutes)
    raw = [remaining_minutes * value / total_available for value in available_minutes]
    planned = [min(value, int(math.floor(part))) for part, value in zip(raw, available_minutes)]
    left = remaining_minutes - sum(planned)
    # Distribute leftover minutes by largest fractional part, then chronologically.
    order = sorted(
        range(len(raw)),
        key=lambda index: (-(raw[index] - math.floor(raw[index])), index),
    )
    for index in order:
        if left <= 0:
            break
        if planned[index] < available_minutes[index]:
            planned[index] += 1
            left -= 1
    if left > 0:
        for index, value in enumerate(available_minutes):
            if left <= 0:
                break
            room = value - planned[index]
            if room > 0:
                take = min(room, left)
                planned[index] += take
                left -= take
    return planned


def _goal_metrics(values):
    """Work remaining from the time goal and the activity goal."""
    needed = int(values.get("needed_minutes") or 0)
    done = float(values.get("minutes_done") or 0.0)
    time_remaining_exact = max(0.0, needed - done)
    time_remaining = (
        int(math.ceil(time_remaining_exact - 1e-9))
        if time_remaining_exact > 1e-9
        else 0
    )
    goal_activities = int(values.get("goal_activities") or 0)
    activities_done = int(values.get("activities_done") or 0)
    remaining_activities = max(0, goal_activities - activities_done)
    if needed > 0 and goal_activities > 0:
        minutes_per_activity = float(needed) / float(goal_activities)
    else:
        minutes_per_activity = float(DEFAULT_ACTIVITY_MINUTES)
    activity_minutes = int(
        math.ceil(remaining_activities * minutes_per_activity - 1e-9)
    ) if remaining_activities > 0 else 0
    remaining = max(time_remaining, activity_minutes)
    has_goal = needed > 0 or goal_activities > 0
    work_complete = bool(
        has_goal
        and time_remaining <= 0
        and remaining_activities <= 0
    )
    return {
        "needed": needed,
        "done": done,
        "time_remaining": time_remaining,
        "goal_activities": goal_activities,
        "activities_done": activities_done,
        "remaining_activities": remaining_activities,
        "minutes_per_activity": minutes_per_activity,
        "activity_minutes": activity_minutes,
        "remaining": remaining,
        "has_goal": has_goal,
        "work_complete": work_complete,
    }


def _work_complete(values):
    return _goal_metrics(values)["work_complete"]


def calculate_plan(state, now=None):
    """Calculate free time, per-day/per-slot work and feasibility warnings."""
    values = normalise_state(state)
    moment = (now or datetime.now()).replace(second=0, microsecond=0)
    today = moment.date()
    deadline = parse_deadline(values["deadline"])
    metrics = _goal_metrics(values)
    needed = metrics["needed"]
    done = metrics["done"]
    remaining = metrics["remaining"]
    configured = deadline is not None and metrics["has_goal"]
    deadline_passed = bool(deadline is not None and deadline < today)
    deadline_end = (
        datetime.combine(deadline + timedelta(days=1), time(0, 0))
        if deadline is not None
        else None
    )

    slots = []
    if deadline is not None and not deadline_passed:
        last_day = deadline
        if (last_day - today).days > MAX_DEADLINE_DAYS:
            last_day = today + timedelta(days=MAX_DEADLINE_DAYS)
        for occurrence in _occurrences(values, today, last_day):
            end_dt = occurrence["end_dt"]
            if deadline_end is not None and end_dt > deadline_end:
                end_dt = deadline_end
            start_dt = occurrence["start_dt"]
            if end_dt <= moment:
                continue
            effective_start = max(start_dt, moment)
            if effective_start >= end_dt:
                continue
            minutes = int((end_dt - effective_start).total_seconds() // 60)
            if minutes <= 0:
                continue
            slots.append(
                {
                    "id": occurrence["id"],
                    "date": occurrence["date"],
                    "weekday": occurrence["weekday"],
                    "start": occurrence["start"],
                    "end": occurrence["end"],
                    "start_ts": start_dt.timestamp(),
                    "end_ts": occurrence["end_ts"],
                    "available_minutes": minutes,
                    "planned_minutes": 0,
                    "is_current": start_dt <= moment < occurrence["end_dt"],
                }
            )

    available_total = sum(slot["available_minutes"] for slot in slots)
    planned_values = _allocate(remaining, [slot["available_minutes"] for slot in slots])
    for slot, planned_minutes in zip(slots, planned_values):
        slot["planned_minutes"] = int(planned_minutes)

    per_day = []
    by_date = {}
    for slot in slots:
        day = by_date.get(slot["date"])
        if day is None:
            day = {
                "date": slot["date"],
                "weekday": slot["weekday"],
                "free_minutes": 0,
                "planned_minutes": 0,
                "slots": [],
            }
            by_date[slot["date"]] = day
            per_day.append(day)
        day["free_minutes"] += slot["available_minutes"]
        day["planned_minutes"] += slot["planned_minutes"]
        day["slots"].append(dict(slot))

    next_slot = next(
        (
            dict(slot)
            for slot in slots
            if slot["planned_minutes"] > 0 and slot["end_ts"] > moment.timestamp()
        ),
        None,
    )

    score_correct = int(values["score_correct"])
    score_total = int(values["score_total"])
    score_percent = (
        round(100.0 * score_correct / score_total, 1) if score_total > 0 else None
    )
    target_score = float(values["target_score_percent"])
    score_target_met = bool(
        target_score > 0
        and score_percent is not None
        and score_percent >= target_score - 1e-9
    )

    warnings = []
    if deadline is None:
        warnings.append({"code": "deadline_missing"})
    elif deadline_passed:
        warnings.append({"code": "deadline_passed"})
    if not metrics["has_goal"]:
        warnings.append({"code": "needed_missing"})
    if target_score > 0 and score_percent is not None and not score_target_met:
        warnings.append(
            {
                "code": "score_below_target",
                "current_percent": score_percent,
                "target_percent": target_score,
                "gap_percent": round(target_score - score_percent, 1),
                "correct": score_correct,
                "total": score_total,
            }
        )
    shortfall = max(0, remaining - available_total) if remaining > 0 else 0
    if deadline is not None and metrics["has_goal"] and remaining > 0 and deadline_passed:
        warnings.append(
            {
                "code": "too_little_time",
                "shortfall_minutes": remaining,
                "available_minutes": 0,
                "remaining_minutes": remaining,
                "no_free_time": True,
                "deadline_passed": True,
            }
        )
    elif (
        deadline is not None
        and metrics["has_goal"]
        and remaining > 0
        and available_total < remaining
    ):
        warnings.append(
            {
                "code": "too_little_time",
                "shortfall_minutes": shortfall,
                "available_minutes": available_total,
                "remaining_minutes": remaining,
                "no_free_time": available_total <= 0,
                "deadline_passed": False,
            }
        )

    feasible = bool(
        configured
        and not deadline_passed
        and (remaining <= 0 or available_total >= remaining)
    )
    return {
        "configured": configured,
        "deadline": deadline.isoformat() if deadline is not None else "",
        "deadline_passed": deadline_passed,
        "days_left": max(0, (deadline - today).days) if deadline is not None else 0,
        "needed_minutes": needed,
        "done_minutes": round(done, 2),
        "remaining_minutes": remaining,
        "time_remaining_minutes": metrics["time_remaining"],
        "goal_activities": metrics["goal_activities"],
        "activities_done": metrics["activities_done"],
        "remaining_activities": metrics["remaining_activities"],
        "activity_minutes_estimate": int(
            round(metrics["activity_minutes"])
        ),
        "activities_progress_ratio": min(
            1.0,
            metrics["activities_done"] / metrics["goal_activities"],
        )
        if metrics["goal_activities"] > 0
        else 0.0,
        "target_score_percent": target_score,
        "score_correct": score_correct,
        "score_total": score_total,
        "score_percent": score_percent,
        "score_target_met": score_target_met,
        "work_complete": metrics["work_complete"],
        "available_minutes": available_total,
        "planned_minutes": sum(planned_values),
        "shortfall_minutes": shortfall,
        "progress_ratio": min(1.0, done / needed) if needed > 0 else 0.0,
        "free_slots": slots,
        "per_day": per_day,
        "next_slot": next_slot,
        "warnings": warnings,
        "feasible": feasible,
    }


def recover_after_restart(state, now=None):
    """Close a session left by a previous app process.

    Returns ``(state, changed)``.  If the slot is still active, its processed
    marker is removed so the next tick starts it again for the remaining time.
    """
    values = copy.deepcopy(normalise_state(state))
    active = values.get("active_session")
    if not active:
        return values, False
    moment = now or datetime.now()
    moment_ts = moment.timestamp()
    slot_id = str(active.get("slot_id") or "")
    worked = max(0.0, float(active.get("minutes_worked") or 0.0))
    status = "incomplete" if worked > 0 else "not_started"
    values["sessions"].append(
        {
            "id": slot_id,
            "date": str(active.get("date") or ""),
            "start": str(active.get("start") or ""),
            "end": str(active.get("end") or ""),
            "planned_minutes": int(active.get("planned_minutes") or 0),
            "actual_minutes": round(worked, 1),
            "status": status,
            "at": moment_ts,
        }
    )
    if len(values["sessions"]) > MAX_SESSIONS:
        values["sessions"] = values["sessions"][-MAX_SESSIONS:]
    values["active_session"] = None
    still_in_slot = False
    day = parse_deadline(active.get("date"))
    start_minutes = parse_time(active.get("start"))
    end_minutes = parse_end_time(active.get("end"))
    if day is not None and start_minutes is not None and end_minutes is not None:
        start_dt = _combine_day_minutes(day, start_minutes)
        end_dt = _combine_day_minutes(day, end_minutes)
        still_in_slot = start_dt <= moment < end_dt
    if still_in_slot and slot_id in values["processed_slots"]:
        values["processed_slots"] = [
            item for item in values["processed_slots"] if item != slot_id
        ]
    values["updated_at"] = moment_ts
    return values, True


def tick(state, now=None, bot_running=False, batch_completed=False):
    """Advance planner state; return ``(state, actions, events, changed)``.

    ``actions`` are ``{"type": "start_bot"}`` or
    ``{"type": "stop_bot", "reason": "planner"}``.  ``events`` describe what
    happened so the UI can log it in the user's language.
    """
    values = copy.deepcopy(normalise_state(state))
    moment = now or datetime.now()
    now_ts = moment.timestamp()
    actions = []
    events = []
    changed = False
    plan = calculate_plan(values, moment)
    deadline = parse_deadline(values["deadline"])

    if values["enabled"] and values["tracking_since"] <= 0:
        values["tracking_since"] = now_ts
        changed = True

    def add_processed(slot_id):
        nonlocal changed
        if slot_id and slot_id not in values["processed_slots"]:
            values["processed_slots"].append(slot_id)
            if len(values["processed_slots"]) > MAX_PROCESSED:
                values["processed_slots"] = values["processed_slots"][-MAX_PROCESSED:]
            changed = True

    def record_session(record):
        nonlocal changed
        values["sessions"].append(record)
        if len(values["sessions"]) > MAX_SESSIONS:
            values["sessions"] = values["sessions"][-MAX_SESSIONS:]
        changed = True

    active = values["active_session"]

    def finish_active(status, stop_owned=True):
        nonlocal active, changed
        if not active:
            return
        record_session(
            {
                "id": str(active.get("slot_id") or ""),
                "date": str(active.get("date") or ""),
                "start": str(active.get("start") or ""),
                "end": str(active.get("end") or ""),
                "planned_minutes": int(active.get("planned_minutes") or 0),
                "actual_minutes": round(float(active.get("minutes_worked") or 0.0), 1),
                "status": status,
                "at": now_ts,
            }
        )
        if stop_owned and active.get("owned") and bot_running:
            actions.append({"type": "stop_bot", "reason": "planner"})
        values["active_session"] = None
        active = None
        changed = True

    valid_ids = {slot["id"] for slot in plan["free_slots"]}

    if active:
        owned = bool(active.get("owned"))
        slot_end = float(active.get("slot_end_ts") or 0)
        cancelled_status = ""
        if not values["enabled"]:
            cancelled_status = "disabled"
        elif deadline is None or deadline < moment.date():
            cancelled_status = "deadline"
        elif active.get("slot_id") not in valid_ids and now_ts < slot_end:
            # The slot is gone before its end time: schedule edited or removed.
            # At or after slot_end the normal end-of-slot path completes it.
            cancelled_status = "schedule"

        if not active.get("started"):
            if cancelled_status:
                finish_active("cancelled", stop_owned=owned)
                events.append({"type": "session_cancelled", "reason": cancelled_status})
            elif bot_running:
                active["started"] = True
                active["accounted_at"] = now_ts
                active["paused_notified"] = False
                if owned:
                    planned = max(0, int(active.get("planned_minutes") or 0))
                    active["stop_at_ts"] = (
                        min(slot_end, now_ts + planned * 60) if planned > 0 else slot_end
                    )
                changed = True
            elif now_ts >= slot_end:
                planned = int(active.get("planned_minutes") or 0)
                finish_active("not_started", stop_owned=False)
                events.append(
                    {
                        "type": "slot_ended",
                        "status": "not_started",
                        "planned_minutes": planned,
                        "actual_minutes": 0.0,
                        "manual": not owned,
                    }
                )
            elif owned:
                # Still waiting for the browser/engine: ask again (idempotent).
                actions.append({"type": "start_bot"})

        if active and active.get("started"):
            limit = float(active.get("stop_at_ts") or slot_end)
            last = float(active.get("accounted_at") or now_ts)
            upto = min(now_ts, limit, slot_end)
            if bot_running and upto > last:
                delta = max(0.0, (upto - last) / 60.0)
                active["minutes_worked"] = round(
                    float(active.get("minutes_worked") or 0.0) + delta, 3
                )
                values["minutes_done"] = round(
                    float(values["minutes_done"]) + delta, 2
                )
                changed = True
            if upto > last:
                active["accounted_at"] = upto
                changed = True

            if cancelled_status:
                finish_active("cancelled", stop_owned=owned)
                events.append({"type": "session_cancelled", "reason": cancelled_status})
            else:
                goal = _work_complete(values)
                if goal:
                    finish_active("goal_reached")
                    if not values["goal_announced"]:
                        values["goal_announced"] = True
                        changed = True
                        events.append(
                            {
                                "type": "goal_reached",
                                "minutes_done": round(values["minutes_done"], 1),
                                "needed_minutes": values["needed_minutes"],
                            }
                        )
                elif now_ts >= limit:
                    if owned:
                        status = "completed" if bot_running else "incomplete"
                    else:
                        status = "manual"
                    planned = int(active.get("planned_minutes") or 0)
                    actual = round(float(active.get("minutes_worked") or 0.0), 1)
                    finish_active(status)
                    events.append(
                        {
                            "type": "slot_ended",
                            "status": status,
                            "planned_minutes": planned,
                            "actual_minutes": actual,
                            "manual": not owned,
                        }
                    )
                else:
                    if bot_running:
                        if active.get("paused_notified"):
                            active["paused_notified"] = False
                            changed = True
                    elif owned:
                        if batch_completed:
                            actions.append({"type": "start_bot"})
                            events.append({"type": "batch_restarted"})
                            if active.get("paused_notified"):
                                active["paused_notified"] = False
                                changed = True
                        elif not active.get("paused_notified"):
                            active["paused_notified"] = True
                            changed = True
                            events.append({"type": "session_paused"})

    # Slots that finished since the planner was enabled and were never started
    # are missed: the app was closed or the laptop was asleep.
    if values["enabled"] and deadline is not None and values["tracking_since"] > 0:
        tracking_dt = datetime.fromtimestamp(values["tracking_since"])
        if deadline >= tracking_dt.date():
            active_id = (
                values["active_session"]["slot_id"]
                if values["active_session"]
                else None
            )
            processed_now = set(values["processed_slots"])
            missed = []
            last_day = min(moment.date(), deadline)
            for occurrence in _occurrences(values, tracking_dt.date(), last_day):
                if occurrence["end_dt"] > moment:
                    continue
                if occurrence["end_dt"] <= tracking_dt:
                    continue
                slot_id = occurrence["id"]
                if slot_id in processed_now or slot_id == active_id:
                    continue
                processed_now.add(slot_id)
                add_processed(slot_id)
                values["missed_slots"] = int(values["missed_slots"]) + 1
                planned_minutes = max(
                    1,
                    int(
                        round(
                            (occurrence["end_dt"] - occurrence["start_dt"]).total_seconds()
                            / 60.0
                        )
                    ),
                )
                record_session(
                    {
                        "id": slot_id,
                        "date": occurrence["date"],
                        "start": occurrence["start"],
                        "end": occurrence["end"],
                        "planned_minutes": planned_minutes,
                        "actual_minutes": 0.0,
                        "status": "missed",
                        "at": now_ts,
                    }
                )
                missed.append(
                    {
                        "date": occurrence["date"],
                        "start": occurrence["start"],
                        "end": occurrence["end"],
                        "minutes": planned_minutes,
                    }
                )
            if missed:
                total_minutes = sum(int(item.get("minutes") or 0) for item in missed)
                previous = values.get("catchup")
                if isinstance(previous, dict):
                    catchup = {
                        "count": int(previous.get("count") or 0) + len(missed),
                        "minutes": int(previous.get("minutes") or 0) + total_minutes,
                        "slots": (list(previous.get("slots") or []) + missed)[-5:],
                        "at": now_ts,
                    }
                else:
                    catchup = {
                        "count": len(missed),
                        "minutes": total_minutes,
                        "slots": missed[-5:],
                        "at": now_ts,
                    }
                values["catchup"] = catchup
                changed = True
                events.append(
                    {
                        "type": "slot_missed",
                        "count": len(missed),
                        "minutes": total_minutes,
                        "slots": missed[-5:],
                    }
                )

    # Start the current free slot (if the planner is on and nothing is active).
    if (
        values["enabled"]
        and values["active_session"] is None
        and plan["configured"]
        and not plan["deadline_passed"]
    ):
        current = next((slot for slot in plan["free_slots"] if slot["is_current"]), None)
        if current is not None:
            slot_id = current["id"]
            if slot_id not in values["processed_slots"]:
                planned = int(current.get("planned_minutes") or 0)
                add_processed(slot_id)
                if planned <= 0:
                    goal = _work_complete(values)
                    if goal and not values["goal_announced"]:
                        values["goal_announced"] = True
                        changed = True
                        events.append(
                            {
                                "type": "goal_reached",
                                "minutes_done": round(values["minutes_done"], 1),
                                "needed_minutes": values["needed_minutes"],
                            }
                        )
                elif bot_running:
                    values["active_session"] = {
                        "slot_id": slot_id,
                        "date": current["date"],
                        "start": current["start"],
                        "end": current["end"],
                        "slot_start_ts": current["start_ts"],
                        "slot_end_ts": current["end_ts"],
                        "stop_at_ts": current["end_ts"],
                        "accounted_at": now_ts,
                        "start_ts": now_ts,
                        "planned_minutes": planned,
                        "minutes_worked": 0.0,
                        "owned": False,
                        "started": True,
                        "paused_notified": False,
                    }
                    changed = True
                    events.append(
                        {"type": "already_running", "planned_minutes": planned}
                    )
                else:
                    values["active_session"] = {
                        "slot_id": slot_id,
                        "date": current["date"],
                        "start": current["start"],
                        "end": current["end"],
                        "slot_start_ts": current["start_ts"],
                        "slot_end_ts": current["end_ts"],
                        "stop_at_ts": current["end_ts"],
                        "accounted_at": now_ts,
                        "start_ts": now_ts,
                        "planned_minutes": planned,
                        "minutes_worked": 0.0,
                        "owned": True,
                        "started": False,
                        "paused_notified": False,
                    }
                    changed = True
                    actions.append({"type": "start_bot"})
                    events.append(
                        {
                            "type": "slot_started",
                            "planned_minutes": planned,
                            "until": current["end"],
                            "current": True,
                        }
                    )

    values["last_tick"] = now_ts
    if changed:
        values["updated_at"] = now_ts
    return values, actions, events, changed


def is_catchup_session(session):
    """True when a planner session belongs to a one-off catch-up slot."""
    if not isinstance(session, dict):
        return False
    return str(session.get("id") or "").startswith("catchup:")


def _catchup_durations(catchup, limit=50):
    """Split a missed-slot offer into one duration per missed slot."""
    total = max(0, int(catchup.get("minutes") or 0))
    count = max(1, int(catchup.get("count") or 0))
    slot_minutes = [
        max(0, int(item.get("minutes") or 0))
        for item in catchup.get("slots") or []
        if isinstance(item, dict) and int(item.get("minutes") or 0) > 0
    ]
    if len(slot_minutes) >= count:
        picked = slot_minutes[-count:]
        if sum(picked) == total and all(minutes >= 15 for minutes in picked):
            return picked[:limit]
    if total <= 0:
        return []
    count = min(count, limit, max(1, total // 15) or 1)
    base, extra = divmod(total, count)
    durations = [base + (1 if index < extra else 0) for index in range(count)]
    return [minutes for minutes in durations if minutes > 0]


def _next_catchup_slot(values, moment, minutes, *, allow_today=True, max_days=60):
    """Find a free one-off slot for a missed plan hour.

    Uses the next day that already has planner hours first, then any empty day
    before the deadline.  The catch-up is placed after the last existing window,
    or at 09:00 on an empty day, so it never overlaps or counts twice.
    """
    minutes = max(15, min(23 * 60, int(minutes or 0)))
    deadline = parse_deadline(values.get("deadline"))
    today = moment.date()
    first_offset = 0 if allow_today else 1
    for offset in range(first_offset, max_days + 1):
        day = today + timedelta(days=offset)
        if deadline is not None and day > deadline:
            break
        weekly = values.get("slots", {}).get(str(day.weekday())) or []
        extra = [
            item
            for item in values.get("catchup_slots") or []
            if str(item.get("date") or "") == day.isoformat()
        ]
        intervals = []
        for item in weekly + extra:
            start = parse_time(item.get("start"))
            end = parse_end_time(item.get("end"))
            if start is None or end is None or end <= start:
                continue
            intervals.append((start, end))
        intervals.sort()
        if offset == 0:
            now_minutes = moment.hour * 60 + moment.minute
            if moment.second or moment.microsecond:
                now_minutes += 1
            start_lower = now_minutes
            if start_lower >= 24 * 60:
                continue
        else:
            start_lower = 0
        if intervals:
            start = max(start_lower, intervals[-1][1])
        else:
            start = max(start_lower, 9 * 60) if offset > 0 else start_lower
        end = start + minutes
        if end > 24 * 60:
            continue
        candidate_id = f"catchup:{day.isoformat()}T{format_time(start)}-{format_end_time(end)}"
        existing_ids = {
            str(item.get("id") or "") for item in values.get("catchup_slots") or []
        }
        if candidate_id in existing_ids:
            continue
        return {
            "id": candidate_id,
            "date": day.isoformat(),
            "start": format_time(start),
            "end": format_end_time(end),
            "minutes": minutes,
        }
    return None


def _allocate_catchup(values, moment, catchup, *, allow_today, max_days):
    """Place all missed slots or nothing, so a partial move never loses time."""
    durations = _catchup_durations(catchup)
    if not durations:
        return None
    working = copy.deepcopy(values)
    entries = []
    for minutes in durations:
        entry = _next_catchup_slot(
            working,
            moment,
            minutes,
            allow_today=allow_today,
            max_days=max_days,
        )
        if entry is None:
            return None
        working["catchup_slots"].append(
            {
                "id": entry["id"],
                "date": entry["date"],
                "start": entry["start"],
                "end": entry["end"],
            }
        )
        entries.append(entry)
    summary = dict(entries[0])
    summary["entries"] = entries
    summary["count"] = len(entries)
    return working, entries, summary


def start_catchup(state, now=None):
    """Catch up now: add one-off time today and return ``(state, entry)``."""
    values = copy.deepcopy(normalise_state(state))
    catchup = values.get("catchup")
    if not isinstance(catchup, dict):
        return values, None
    moment = now or datetime.now()
    result = _allocate_catchup(
        values, moment, catchup, allow_today=True, max_days=0
    )
    if result is None:
        return values, None
    working, _entries, summary = result
    working["catchup"] = None
    working["updated_at"] = moment.timestamp()
    return working, summary


def move_catchup(state, now=None):
    """Move the missed time to the next free day: return ``(state, entry)``."""
    values = copy.deepcopy(normalise_state(state))
    catchup = values.get("catchup")
    if not isinstance(catchup, dict):
        return values, None
    moment = now or datetime.now()
    result = _allocate_catchup(
        values, moment, catchup, allow_today=False, max_days=120
    )
    if result is None:
        return values, None
    working, _entries, summary = result
    working["catchup"] = None
    working["updated_at"] = moment.timestamp()
    return working, summary


def catchup_summary(state):
    """Counts and minutes of planned and finished catch-up sessions."""
    values = normalise_state(state)
    done = [
        session
        for session in values.get("sessions") or []
        if is_catchup_session(session)
        and str(session.get("status") or "").lower() != "cancelled"
    ]
    done_ids = {str(session.get("id") or "") for session in done}
    processed = set(values.get("processed_slots") or [])
    planned = 0
    planned_minutes = 0
    for item in values.get("catchup_slots") or []:
        slot_id = str(item.get("id") or "")
        if slot_id in done_ids or slot_id in processed:
            continue
        start = parse_time(item.get("start"))
        end = parse_end_time(item.get("end"))
        if start is None or end is None or end <= start:
            continue
        planned += 1
        planned_minutes += end - start
    done_minutes = sum(float(session.get("actual_minutes") or 0.0) for session in done)
    return {
        "planned": planned,
        "planned_minutes": int(round(planned_minutes)),
        "done": len(done),
        "done_minutes": round(done_minutes, 1),
    }


def dismiss_catchup(state, now=None):
    """Ignore the missed-slot offer without changing the schedule."""
    values = copy.deepcopy(normalise_state(state))
    if not isinstance(values.get("catchup"), dict):
        return values
    moment = now or datetime.now()
    values["catchup"] = None
    values["updated_at"] = moment.timestamp()
    return values
