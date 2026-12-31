"""Pure live-progress maths and state names for the dashboard.

The engine sends small snapshots. This module turns them into ratios, a recent
pace estimate and a score only when the page supplied right/wrong markers.
"""

import time

STATE_RUNNING = "running"
STATE_PAUSED = "paused"
STATE_PAGE_CHANGED = "page_changed"
STATE_LICENCE_INVALID = "licence_invalid"
STATE_FINISHED = "finished"
STATE_IDLE = "idle"
STATE_KEYS = {
    STATE_RUNNING: "engine.running",
    STATE_PAUSED: "engine.paused",
    STATE_PAGE_CHANGED: "engine.page_changed",
    STATE_LICENCE_INVALID: "keepalive.log.licence_invalid",
    STATE_FINISHED: "engine.completed",
    STATE_IDLE: "engine.waiting_login",
}
DEFAULT_WINDOW_SECONDS = 60.0
DEFAULT_MAX_SAMPLES = 12


def _number(value, default=0.0):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def clamp_ratio(value):
    return max(0.0, min(1.0, _number(value, 0.0)))


def normalise_state(value, running=False):
    text = str(value or "").strip().lower().replace("-", "_")
    aliases = {
        "pagechanged": STATE_PAGE_CHANGED,
        "page_changed": STATE_PAGE_CHANGED,
        "licence": STATE_LICENCE_INVALID,
        "license": STATE_LICENCE_INVALID,
        "licence_invalid": STATE_LICENCE_INVALID,
        "license_invalid": STATE_LICENCE_INVALID,
        "complete": STATE_FINISHED,
        "completed": STATE_FINISHED,
        "finished": STATE_FINISHED,
        "paused": STATE_PAUSED,
        "running": STATE_RUNNING,
        "idle": STATE_IDLE,
    }
    if text in aliases:
        return aliases[text]
    return STATE_RUNNING if running else STATE_IDLE


def state_text_key(state):
    return STATE_KEYS.get(normalise_state(state), STATE_KEYS[STATE_IDLE])


def score_percentage(correct, total, available=True):
    """Return a percentage only when the page supplied right/wrong data."""
    if not available:
        return None
    total = int(_number(total, 0))
    if total <= 0:
        return None
    correct = max(0, min(total, int(_number(correct, 0))))
    return int(round(100.0 * correct / total))


def about_minutes(seconds):
    """Whole minutes for the 'about X min' label, or None while estimating."""
    if seconds is None:
        return None
    value = _number(seconds, -1.0)
    if value < 0:
        return None
    if value <= 0:
        return 0
    return max(1, int(round(value / 60.0)))


def progress_units(payload):
    """Batch units, including the current activity fraction when known."""
    completed = max(0.0, _number(payload.get("completed"), 0.0))
    question = max(0.0, _number(payload.get("question"), 0.0))
    questions = max(0.0, _number(payload.get("questions"), 0.0))
    if questions > 0 and question > 0:
        completed += min(0.99, question / questions)
    return completed


def _activity_pause_seconds(payload):
    """Mean human pause for one activity unit (one activity's questions).

    The engine sends the pause for one question; one batch unit is one
    activity, so the pause is multiplied by the question count when known.
    """
    payload = payload if isinstance(payload, dict) else {}
    pause = max(0.0, _number(payload.get("pause_seconds"), 0.0))
    questions = max(0.0, _number(payload.get("questions"), 0.0))
    if questions > 0:
        pause *= questions
    return pause


def estimate_remaining(elapsed_seconds, completed, total, samples=None, pause_seconds=0.0):
    """Estimate seconds left from recent samples, else the average pace.

    ``pause_seconds`` is the mean human pause per unit. It is added for every
    unit still to do, so the estimate counts the chosen rhythm.
    """
    total = max(0.0, _number(total, 0.0))
    completed = max(0.0, _number(completed, 0.0))
    if total <= completed:
        return 0.0
    extra = max(0.0, _number(pause_seconds, 0.0)) * (total - completed)
    base = None
    if samples and len(samples) >= 2:
        first_at, first_done = samples[0]
        last_at, last_done = samples[-1]
        delta_time = _number(last_at) - _number(first_at)
        delta_done = _number(last_done) - _number(first_done)
        if delta_time > 0 and delta_done > 0:
            base = (total - completed) / (delta_done / delta_time)
    if base is None:
        elapsed = max(0.0, _number(elapsed_seconds, 0.0))
        if elapsed > 0 and completed > 0:
            base = (total - completed) / (completed / elapsed)
    if base is None:
        return extra if extra > 0 else None
    return max(0.0, base + extra)


class ProgressTracker:
    """Keep a short recent-pace window for one running batch."""

    def __init__(self, window_seconds=DEFAULT_WINDOW_SECONDS, max_samples=DEFAULT_MAX_SAMPLES):
        self.window_seconds = max(1.0, _number(window_seconds, DEFAULT_WINDOW_SECONDS))
        self.max_samples = max(2, int(max_samples))
        self.started_at = None
        self.samples = []
        self.payload = {}

    def reset(self, now=None, completed=0):
        now = time.monotonic() if now is None else _number(now, 0.0)
        self.started_at = now
        self.samples = [(now, max(0.0, _number(completed, 0.0)))]
        self.payload = {}
        return self

    def update(self, payload, now=None):
        now = time.monotonic() if now is None else _number(now, 0.0)
        payload = dict(payload or {})
        if self.started_at is None:
            self.started_at = now
        units = progress_units(payload)
        self.payload = payload
        self.samples.append((now, units))
        cutoff = now - self.window_seconds
        recent = [sample for sample in self.samples if sample[0] >= cutoff]
        self.samples = recent or self.samples[-2:]
        if len(self.samples) > self.max_samples:
            self.samples = self.samples[-self.max_samples :]
        return self.snapshot(now)

    def elapsed(self, now=None):
        if self.started_at is None:
            return 0.0
        now = time.monotonic() if now is None else _number(now, 0.0)
        return max(0.0, now - self.started_at)

    def remaining(self, now=None, units=None, total=None):
        now = time.monotonic() if now is None else _number(now, 0.0)
        units = progress_units(self.payload) if units is None else _number(units, 0.0)
        total = _number(self.payload.get("target"), 0.0) if total is None else _number(total, 0.0)
        return estimate_remaining(
            self.elapsed(now),
            units,
            total,
            samples=self.samples,
            pause_seconds=_activity_pause_seconds(self.payload),
        )

    def snapshot(self, now=None):
        return build_snapshot(self.payload, tracker=self, now=now)


class Throttle:
    """Allow at most one UI paint per interval; callers keep the latest value."""

    def __init__(self, interval=1.0):
        self.interval = max(0.0, _number(interval, 1.0))
        self.last = None

    def allow(self, now=None):
        now = time.monotonic() if now is None else _number(now, 0.0)
        if self.last is None or now - self.last >= self.interval:
            self.last = now
            return True
        return False

    should_apply = allow


def build_snapshot(payload, tracker=None, now=None):
    """Turn one engine snapshot into display-ready values."""
    now = time.monotonic() if now is None else _number(now, 0.0)
    payload = dict(payload or {})
    state = normalise_state(payload.get("state"), running=bool(payload.get("running")))
    target = max(0, int(_number(payload.get("target"), 0)))
    completed = max(0, int(_number(payload.get("completed"), 0)))
    question = max(0, int(_number(payload.get("question"), 0)))
    questions = max(0, int(_number(payload.get("questions"), 0)))
    batch_ratio = clamp_ratio(completed / target) if target else 0.0
    activity_ratio = clamp_ratio(question / questions) if questions else None
    elapsed = _number(payload.get("elapsed_seconds"), 0.0)
    if tracker is not None:
        elapsed = tracker.elapsed(now)
        remaining = tracker.remaining(now)
    else:
        remaining = estimate_remaining(
            elapsed,
            progress_units(payload),
            target,
            samples=None,
            pause_seconds=_activity_pause_seconds(payload),
        )
    available = bool(payload.get("score_available"))
    score = score_percentage(payload.get("correct"), payload.get("score_total"), available)
    return {
        "state": state,
        "state_key": state_text_key(state),
        "activity": str(payload.get("activity") or "").strip(),
        "question": question,
        "questions": questions,
        "batch_ratio": batch_ratio,
        "activity_ratio": activity_ratio,
        "elapsed_seconds": max(0.0, elapsed),
        "remaining_seconds": remaining,
        "eta_minutes": about_minutes(remaining),
        "answers": max(0, int(_number(payload.get("answers"), 0))),
        "score": score,
        "score_available": score is not None,
        "correct": max(0, int(_number(payload.get("correct"), 0))),
        "score_total": max(0, int(_number(payload.get("score_total"), 0))),
        "completed": completed,
        "target": target,
    }
