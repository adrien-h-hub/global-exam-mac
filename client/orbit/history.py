"""Batch history: a small, crash-safe record of completed activity batches.

The dashboard keeps the last :data:`MAX_RECORDS` batches in a JSON list beside
the other Application Support state. Writes are atomic and owner-only, the same
way :mod:`client.orbit.state` writes settings, and every reader tolerates a
missing or corrupt file. CSV export is offered so a user can keep their own
copy. Nothing here imports Tk or touches the network, so it is testable.
"""

import csv
import io
import json
import os
import tempfile
from datetime import datetime, timezone

MAX_RECORDS = 100
MAX_TARGET = 25
MIN_MINUTES, MAX_MINUTES = 5, 60
MIN_ACCURACY, MAX_ACCURACY = 75, 95
STATUSES = ("completed", "stopped")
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


def normalise_record(raw):
    """Return a clean six-field record, or ``None`` when ``raw`` is invalid."""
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


def _read_records(path):
    try:
        with open(path, "r", encoding="utf-8") as handle:
            raw = json.load(handle)
    except (OSError, ValueError):
        return []
    if not isinstance(raw, list):
        return []
    records = []
    for entry in raw:
        record = normalise_record(entry)
        if record is not None:
            records.append(record)
        if len(records) >= MAX_RECORDS:
            break
    return records


def load_history(path):
    """Saved batches, newest first. A missing or broken file gives ``[]``."""
    if not path:
        return []
    return _read_records(path)


def record_batch(
    path,
    target,
    completed,
    minutes,
    accuracy,
    status="completed",
    finished_at=None,
):
    """Append one batch to the history and persist it atomically."""
    if finished_at is None:
        finished_at = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    record = normalise_record(
        {
            "finished_at": finished_at,
            "target": target,
            "completed": completed,
            "minutes": minutes,
            "accuracy": accuracy,
            "status": status,
        }
    )
    if record is None or not path:
        return False
    records = [record] + _read_records(path)
    return _atomic_write_text(path, json.dumps(records[:MAX_RECORDS], indent=2) + "\n")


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


def summary(records):
    """Totals over the valid records: batches, completed activities, minutes."""
    batches = activities = minutes = 0
    for entry in records or ():
        record = normalise_record(entry)
        if record is None:
            continue
        batches += 1
        activities += record["completed"]
        minutes += record["completed"] * record["minutes"]
    return {"batches": batches, "activities": activities, "minutes": minutes}


def to_csv(records):
    """Render records as CSV text, in the order given, with a stable header."""
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=CSV_HEADER, lineterminator="\n")
    writer.writeheader()
    for entry in records or ():
        record = normalise_record(entry)
        if record is not None:
            writer.writerow(record)
    return buffer.getvalue()


def export_csv(path, records):
    """Write the CSV export atomically; returns False when the file cannot be written."""
    if not path:
        return False
    return _atomic_write_text(path, to_csv(records))


def recent(records, limit=10):
    """The first ``limit`` valid records, newest first."""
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
