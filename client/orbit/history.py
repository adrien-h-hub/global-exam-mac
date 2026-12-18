"""Batch history: a small, append-only record of finished and stopped batches.

New records are one JSON object per line in the Application Support folder.
The file is owner-only, capped at :data:`MAX_LINES` records and one year, and
readers tolerate a missing, corrupt or older JSON-list file. Nothing here
imports Tk or touches the network, so the totals and chart maths are testable.
"""

import csv
import io
import json
import os
import tempfile
from datetime import datetime, timedelta, timezone

MAX_RECORDS = 5000
MAX_LINES = 5000
MAX_AGE_DAYS = 365
MAX_TARGET = 25
MIN_MINUTES, MAX_MINUTES = 5, 60
MIN_ACCURACY, MAX_ACCURACY = 75, 95
STATUSES = ("completed", "stopped")
LICENCE_STATES = ("valid", "invalid", "unknown")
FIELDS = ("finished_at", "target", "completed", "minutes", "accuracy", "status")
CSV_HEADER = list(FIELDS)


def _as_int(value):
    """Coerce an int or a numeric string, but never a bool or a fraction."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        try:
            return int(text)
        except ValueError:
            try:
                number = float(text)
            except ValueError:
                return None
            return int(round(number)) if number.is_integer() else None
    return None


def _iso_timestamp(value):
    """Return a normalised UTC ISO string, or ``None`` when it is not a date."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _parse_timestamp(value):
    """Parse a stored ISO timestamp, or return ``None``."""
    text = _iso_timestamp(value)
    if not text:
        return None
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None


def _replaces(existing, record):
    """True when a same-id record is newer or the newer completed record."""
    old_at = _parse_timestamp(existing.get("finished_at"))
    new_at = _parse_timestamp(record.get("finished_at"))
    if new_at is None:
        return False
    if record.get("status") == "completed":
        return True
    if old_at is None:
        return True
    return new_at > old_at


def normalise_record(raw):
    """Return a clean six-field legacy record, or ``None`` when invalid."""
    if not isinstance(raw, dict):
        return None
    finished_at = _iso_timestamp(raw.get("finished_at"))
    if not finished_at:
        return None
    target = _as_int(raw.get("target"))
    completed = _as_int(raw.get("completed"))
    minutes = _as_int(raw.get("minutes"))
    accuracy = _as_int(raw.get("accuracy"))
    status = raw.get("status")
    if not isinstance(status, str):
        return None
    status = status.strip().lower()
    if target is None or not 1 <= target <= MAX_TARGET:
        return None
    if completed is None or not 0 <= completed <= target:
        return None
    if minutes is None or not MIN_MINUTES <= minutes <= MAX_MINUTES:
        return None
    if accuracy is None or not MIN_ACCURACY <= accuracy <= MAX_ACCURACY:
        return None
    if status not in STATUSES:
        return None
    return {
        "finished_at": finished_at,
        "target": target,
        "completed": completed,
        "minutes": minutes,
        "accuracy": accuracy,
        "status": status,
    }


def normalise_entry(raw):
    """Return a clean history entry, or ``None`` when it cannot be used.

    The six legacy fields stay present so old CSV exports and readers keep
    working. New fields describe answers, a page-shown score, duration,
    restarts and the licence state.
    """
    if not isinstance(raw, dict):
        return None
    finished_at = _iso_timestamp(raw.get("finished_at"))
    if not finished_at:
        return None
    target = _as_int(raw.get("target"))
    activities = _as_int(raw.get("activities"))
    if activities is None:
        activities = target
    if target is None:
        target = activities
    completed = _as_int(raw.get("completed"))
    if completed is None:
        completed = _as_int(raw.get("answers"))
    if completed is None:
        completed = 0
    if target is None or not 1 <= target <= MAX_TARGET:
        return None
    if not 0 <= completed <= target:
        return None
    minutes = _as_int(raw.get("minutes"))
    duration = _as_int(raw.get("duration"))
    if duration is None:
        duration = _as_int(raw.get("duration_seconds"))
    if duration is None:
        if minutes is None:
            return None
        duration = completed * minutes * 60
    if duration < 0:
        return None
    if minutes is None:
        minutes = max(0, int(round(duration / 60 / max(1, completed)))) if duration else 0
    if not 0 <= minutes <= MAX_MINUTES:
        return None
    score = _as_int(raw.get("score"))
    if score is not None and not 0 <= score <= 100:
        score = None
    accuracy = _as_int(raw.get("accuracy"))
    if accuracy is None:
        accuracy = score if score is not None else MIN_ACCURACY
    if not 0 <= accuracy <= 100:
        return None
    status = raw.get("status", "completed")
    if not isinstance(status, str):
        return None
    status = status.strip().lower()
    if status not in STATUSES:
        return None
    answers = _as_int(raw.get("answers"))
    if answers is None:
        answers = completed
    if answers < 0:
        answers = 0
    restarts = _as_int(raw.get("restarts"))
    if restarts is None or restarts < 0:
        restarts = 0
    licence_state = str(raw.get("licence_state") or "unknown").strip().lower()
    if licence_state not in LICENCE_STATES:
        licence_state = "unknown"
    batch_id = str(raw.get("batch_id") or "").strip()
    activity = str(raw.get("activity") or "").strip()
    account = str(raw.get("account") or "").strip()[:40]
    return {
        "finished_at": finished_at,
        "activities": activities,
        "target": target,
        "completed": completed,
        "answers": answers,
        "score": score,
        "duration": duration,
        "minutes": minutes,
        "accuracy": accuracy,
        "restarts": restarts,
        "licence_state": licence_state,
        "status": status,
        "batch_id": batch_id,
        "activity": activity,
        "account": account,
    }


def _atomic_write_text(path, text):
    """Write text beside the target then replace it, keeping mode ``0600``."""
    directory = os.path.dirname(os.path.abspath(path)) or "."
    handle = None
    try:
        os.makedirs(directory, mode=0o700, exist_ok=True)
        handle = tempfile.NamedTemporaryFile(
            "w", encoding="utf-8", dir=directory, prefix=".orbit-history-", delete=False
        )
        with handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(handle.name, 0o600)
        os.replace(handle.name, path)
    except (OSError, TypeError, ValueError):
        if handle is not None:
            try:
                os.unlink(handle.name)
            except OSError:
                pass
        return False
    return True


def _append_line(path, entry):
    """Append one JSON line, creating an owner-only file when needed."""
    directory = os.path.dirname(os.path.abspath(path)) or "."
    try:
        os.makedirs(directory, mode=0o700, exist_ok=True)
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry, separators=(",", ":")) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(path, 0o600)
    except (OSError, TypeError, ValueError):
        return False
    return True


def _write_entries(path, entries):
    text = "".join(json.dumps(entry, separators=(",", ":")) + "\n" for entry in entries)
    return _atomic_write_text(path, text)


def _read_text(path):
    try:
        with open(path, "r", encoding="utf-8") as handle:
            return handle.read()
    except (OSError, ValueError):
        return ""


def _read_raw(path):
    """Return ``(entries, is_jsonl)`` in file order, tolerating bad lines."""
    text = _read_text(path)
    stripped = text.strip()
    if not stripped:
        return [], True
    if stripped.startswith("["):
        try:
            raw = json.loads(stripped)
        except ValueError:
            return [], False
        if not isinstance(raw, list):
            return [], False
        entries = []
        for item in raw:
            entry = normalise_entry(item)
            if entry is not None:
                entries.append(entry)
        return entries, False
    entries = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            item = json.loads(line)
        except ValueError:
            continue
        entry = normalise_entry(item)
        if entry is not None:
            entries.append(entry)
    return entries, True


def load_entries(path):
    """Saved batches with every field, newest first."""
    if not path:
        return []
    entries, is_jsonl = _read_raw(path)
    return list(reversed(entries)) if is_jsonl else entries


def load_history(path):
    """Saved batches in the legacy six-field shape, newest first."""
    if not path:
        return []
    entries, is_jsonl = _read_raw(path)
    if is_jsonl:
        return [
            {key: entry[key] for key in FIELDS}
            for entry in reversed(entries)
        ]
    records = []
    for entry in entries:
        record = normalise_record(entry)
        if record is not None:
            records.append(record)
    return records


def _cutoff(now=None):
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    return now.astimezone(timezone.utc) - timedelta(days=MAX_AGE_DAYS)


def record_entry(path, entry):
    """Append one entry, skipping a resumed batch and trimming old records."""
    record = normalise_entry(entry)
    if record is None or not path:
        return False
    cutoff = _cutoff()
    record_at = _parse_timestamp(record["finished_at"])
    if record_at is None or record_at < cutoff:
        return False
    text = _read_text(path)
    stripped = text.strip()
    if not stripped:
        return _append_line(path, record)
    if not stripped.startswith("["):
        lines = [line for line in text.splitlines() if line.strip()]
        if not record["batch_id"] and len(lines) < MAX_LINES:
            # The common case: the oldest line is still inside the one-year
            # window, so no full parse is needed before an append.
            try:
                oldest = normalise_entry(json.loads(lines[0]))
            except ValueError:
                oldest = None
            oldest_at = _parse_timestamp(oldest["finished_at"]) if oldest else None
            if oldest_at is not None and oldest_at >= cutoff:
                return _append_line(path, record)
    entries, is_jsonl = _read_raw(path)
    batch_id = record["batch_id"]
    if batch_id:
        same_id = [
            existing for existing in entries if existing["batch_id"] == batch_id
        ]
        if same_id and not any(_replaces(existing, record) for existing in same_id):
            return False
    fresh = [
        existing
        for existing in entries
        if (_parse_timestamp(existing["finished_at"]) or cutoff) >= cutoff
        and not (batch_id and existing["batch_id"] == batch_id)
    ]
    fresh.append(record)
    if len(fresh) > MAX_LINES:
        fresh = fresh[-MAX_LINES:]
    if is_jsonl and len(fresh) == len(entries) + 1 and fresh[:-1] == entries:
        return _append_line(path, record)
    return _write_entries(path, fresh)


def record_batch(
    path,
    target,
    completed,
    minutes,
    accuracy,
    status="completed",
    finished_at=None,
    answers=None,
    score=None,
    duration=None,
    restarts=0,
    licence_state="unknown",
    batch_id="",
    activity="",
    account="",
):
    """Append one batch to the history and persist it atomically."""
    if finished_at is None:
        finished_at = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    if answers is None:
        answers = completed
    if duration is None:
        try:
            duration = int(completed) * int(minutes) * 60
        except (TypeError, ValueError):
            duration = 0
    return record_entry(
        path,
        {
            "finished_at": finished_at,
            "activities": target,
            "target": target,
            "completed": completed,
            "answers": answers,
            "score": score,
            "duration": duration,
            "minutes": minutes,
            "accuracy": accuracy,
            "restarts": restarts,
            "licence_state": licence_state,
            "status": status,
            "batch_id": batch_id,
            "activity": activity,
            "account": account,
        },
    )


def clear_history(path):
    """Remove the history file; a missing file counts as success."""
    if not path:
        return True
    try:
        os.unlink(path)
    except FileNotFoundError:
        return True
    except OSError:
        return False
    return True


def replace_entries(path, entries):
    """Replace the history with valid entries given newest first."""
    if not path:
        return False
    ordered = []
    for raw in reversed(list(entries or ())):
        entry = normalise_entry(raw)
        if entry is not None:
            ordered.append(entry)
    return _write_entries(path, ordered)


ACCOUNT_FILTERS = ("all", "1", "2")


def _normalise_account(value):
    text = str(value or "").strip().lower()
    if text in ("", "all", "tous", "*"):
        return ""
    for prefix in ("account ", "compte ", "compte"):
        if text.startswith(prefix):
            text = text[len(prefix):].strip()
            break
    return text


def filter_entries(entries, account="all"):
    """Valid history entries for one account, or all accounts for 'all'."""
    wanted = _normalise_account(account)
    selected = []
    for raw in entries or ():
        entry = normalise_entry(raw)
        if entry is None:
            continue
        if wanted and _normalise_account(entry.get("account")) != wanted:
            continue
        selected.append(entry)
    return selected


def account_totals(entries):
    """Batches, activities, answers and time for all, account 1 and account 2."""
    totals = {
        key: {
            "batches": 0,
            "activities": 0,
            "answers": 0,
            "minutes": 0,
            "duration": 0,
            "scores": [],
        }
        for key in ACCOUNT_FILTERS
    }
    for raw in entries or ():
        entry = normalise_entry(raw)
        if entry is None:
            continue
        keys = ["all"]
        account = _normalise_account(entry.get("account"))
        if account in ("1", "2"):
            keys.append(account)
        for key in keys:
            bucket = totals[key]
            bucket["batches"] += 1
            bucket["activities"] += entry["completed"]
            bucket["answers"] += entry["answers"]
            bucket["minutes"] += entry["completed"] * entry["minutes"]
            bucket["duration"] += entry["duration"]
            if entry["score"] is not None:
                bucket["scores"].append(entry["score"])
    result = {}
    for key, bucket in totals.items():
        scores = bucket["scores"]
        result[key] = {
            "batches": bucket["batches"],
            "activities": bucket["activities"],
            "answers": bucket["answers"],
            "minutes": bucket["minutes"],
            "duration": bucket["duration"],
            "score": round(sum(scores) / len(scores)) if scores else None,
        }
    return result


def summary(records):
    """Totals over records: batches, completed activities, minutes."""
    batches = activities = minutes = 0
    for entry in records or ():
        record = normalise_entry(entry)
        if record is None:
            continue
        batches += 1
        activities += record["completed"]
        minutes += record["completed"] * record["minutes"]
    return {"batches": batches, "activities": activities, "minutes": minutes}


def _now(now=None):
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    return now


def _entry_day(entry, now):
    moment = _parse_timestamp(entry["finished_at"])
    if moment is None:
        return None
    return moment.astimezone(now.tzinfo).date()


def totals(entries, now=None):
    """Today and this-week totals: batches, answers and seconds."""
    now = _now(now)
    today = now.date()
    week_start = today - timedelta(days=today.weekday())
    result = {
        "today": {"batches": 0, "answers": 0, "seconds": 0},
        "week": {"batches": 0, "answers": 0, "seconds": 0},
    }
    for raw in entries or ():
        entry = normalise_entry(raw)
        if entry is None:
            continue
        day = _entry_day(entry, now)
        if day is None:
            continue
        if day == today:
            bucket = result["today"]
            bucket["batches"] += 1
            bucket["answers"] += entry["answers"]
            bucket["seconds"] += entry["duration"]
        if week_start <= day <= today:
            bucket = result["week"]
            bucket["batches"] += 1
            bucket["answers"] += entry["answers"]
            bucket["seconds"] += entry["duration"]
    return result


def daily_series(entries, days=14, now=None):
    """One bucket per day, oldest first, with seconds, batches and mean score."""
    now = _now(now)
    try:
        days = max(1, int(days))
    except (TypeError, ValueError):
        days = 14
    start = now.date() - timedelta(days=days - 1)
    buckets = {}
    for offset in range(days):
        day = start + timedelta(days=offset)
        buckets[day] = {"date": day, "seconds": 0, "batches": 0, "scores": []}
    for raw in entries or ():
        entry = normalise_entry(raw)
        if entry is None:
            continue
        day = _entry_day(entry, now)
        if day not in buckets:
            continue
        bucket = buckets[day]
        bucket["seconds"] += entry["duration"]
        bucket["batches"] += 1
        if entry["score"] is not None:
            bucket["scores"].append(entry["score"])
    series = []
    for day in sorted(buckets):
        bucket = buckets[day]
        scores = bucket["scores"]
        series.append(
            {
                "date": day,
                "seconds": bucket["seconds"],
                "batches": bucket["batches"],
                "score": round(sum(scores) / len(scores)) if scores else None,
            }
        )
    return series


def chart_points(values, width, height, padding=0):
    """Map values to ``(x, y)`` points; ``None`` stays a gap in the line."""
    try:
        width = max(1.0, float(width))
        height = max(1.0, float(height))
        padding = max(0.0, float(padding))
    except (TypeError, ValueError):
        return []
    values = list(values or ())
    if not values:
        return []
    numbers = [float(value) for value in values if isinstance(value, (int, float))]
    if not numbers:
        return [None for _ in values]
    low, high = min(numbers), max(numbers)
    span = high - low
    usable_w = max(1.0, width - 2 * padding)
    usable_h = max(1.0, height - 2 * padding)
    points = []
    for index, value in enumerate(values):
        if not isinstance(value, (int, float)):
            points.append(None)
            continue
        x = padding + (usable_w * index / (len(values) - 1) if len(values) > 1 else usable_w / 2)
        if span == 0:
            y = padding + usable_h / 2
        else:
            y = padding + (high - float(value)) / span * usable_h
        points.append((x, y))
    return points


def bar_rects(values, width, height, gap=2):
    """Map values to ``(x0, y0, x1, y1)`` bars; ``None`` stays empty."""
    try:
        width = max(1.0, float(width))
        height = max(1.0, float(height))
        gap = max(0.0, float(gap))
    except (TypeError, ValueError):
        return []
    values = list(values or ())
    if not values:
        return []
    numbers = [float(value) for value in values if isinstance(value, (int, float))]
    high = max(numbers) if numbers else 0.0
    slot = width / len(values)
    bar_width = max(1.0, slot - gap)
    rects = []
    for index, value in enumerate(values):
        if not isinstance(value, (int, float)):
            rects.append(None)
            continue
        x0 = index * slot + gap / 2
        if high <= 0:
            y0 = height
        else:
            y0 = height - (max(0.0, float(value)) / high) * height
        rects.append((x0, y0, x0 + bar_width, height))
    return rects


def to_csv(records):
    """Render records as CSV text, in the order given, with a stable header."""
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=CSV_HEADER, lineterminator="\n")
    writer.writeheader()
    for entry in records or ():
        record = normalise_entry(entry)
        if record is not None:
            writer.writerow({key: record[key] for key in FIELDS})
    return buffer.getvalue()


def export_csv(path, records):
    """Write the CSV export atomically; returns False when the file cannot be written."""
    if not path:
        return False
    return _atomic_write_text(path, to_csv(records))


def recent(records, limit=10):
    """The first ``limit`` valid legacy records, newest first."""
    try:
        limit = int(limit)
    except (TypeError, ValueError):
        limit = 0
    if limit <= 0:
        return []
    result = []
    for entry in records or ():
        record = normalise_record(entry)
        if record is None:
            continue
        result.append(record)
        if len(result) >= limit:
            break
    return result


def recent_entries(entries, limit=20):
    """The first ``limit`` valid entries, newest first."""
    try:
        limit = int(limit)
    except (TypeError, ValueError):
        limit = 0
    if limit <= 0:
        return []
    result = []
    for raw in entries or ():
        entry = normalise_entry(raw)
        if entry is None:
            continue
        result.append(entry)
        if len(result) >= limit:
            break
    return result
