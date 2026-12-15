"""Human rhythm: random pauses between questions and the time estimate.

Rapide keeps the old fixed pacing. Normal and prudent add a short random pause
between questions, plus a longer pause every 15 to 25 questions. Every value is
drawn fresh, so the rhythm never looks like a fixed timer.
"""

import random

RHYTHMS = ("fast", "normal", "prudent")
RHYTHM_ORDER = RHYTHMS
DEFAULT_RHYTHM = "normal"

# Short pause between two questions, in seconds.
SHORT_PAUSE = {
    "fast": (0.0, 0.0),
    "normal": (2.0, 6.0),
    "prudent": (6.0, 15.0),
}
# Longer pause, in seconds, every 15 to 25 questions.
LONG_PAUSE = {
    "fast": (0.0, 0.0),
    "normal": (10.0, 20.0),
    "prudent": (10.0, 20.0),
}
LONG_EVERY = {
    "fast": (0, 0),
    "normal": (15, 25),
    "prudent": (15, 25),
}


def normalise_rhythm(value):
    """Return a known rhythm name, or the default."""
    text = str(value or "").strip().lower()
    return text if text in RHYTHMS else DEFAULT_RHYTHM


def _draw(bounds, rng):
    low, high = bounds
    if high <= 0:
        return 0.0
    return round(rng.uniform(low, high), 1)


def pause_seconds(rhythm, rng=None):
    """One short pause for the chosen rhythm, in seconds."""
    return _draw(SHORT_PAUSE[normalise_rhythm(rhythm)], rng or random)


def long_pause_seconds(rhythm, rng=None):
    """One longer pause for the chosen rhythm, in seconds."""
    return _draw(LONG_PAUSE[normalise_rhythm(rhythm)], rng or random)


def next_long_pause_at(rhythm, rng=None):
    """How many questions until the next longer pause; 0 means never."""
    low, high = LONG_EVERY[normalise_rhythm(rhythm)]
    if high <= 0:
        return 0
    return int((rng or random).randint(low, high))


def average_pause(rhythm):
    """Mean pause per question, used by the time estimate."""
    name = normalise_rhythm(rhythm)
    low, high = SHORT_PAUSE[name]
    short = (low + high) / 2.0
    long_low, long_high = LONG_PAUSE[name]
    every_low, every_high = LONG_EVERY[name]
    if every_high <= 0:
        return short
    long_mean = (long_low + long_high) / 2.0
    every_mean = (every_low + every_high) / 2.0
    return short + long_mean / every_mean


def estimate_seconds(questions_left, seconds_per_question, rhythm):
    """Seconds left for a number of questions, pauses included."""
    left = max(0.0, float(questions_left or 0))
    base = max(0.0, float(seconds_per_question or 0))
    return left * (base + average_pause(rhythm))


def format_pause(seconds):
    """Short log text: 4,2 s."""
    try:
        value = max(0.0, float(seconds))
    except (TypeError, ValueError):
        value = 0.0
    return f"{value:.1f}".replace(".", ",") + " s"


class Rhythm:
    """Draw pauses for one batch and keep the longer-pause cadence."""

    def __init__(self, rhythm=DEFAULT_RHYTHM, rng=None):
        self.rng = rng or random.Random()
        self.rhythm = DEFAULT_RHYTHM
        self.questions_since_long = 0
        self.next_long_at = 0
        self.set_rhythm(rhythm)

    def set_rhythm(self, rhythm):
        """Switch rhythm; the cadence restarts from the next question."""
        self.rhythm = normalise_rhythm(rhythm)
        self.questions_since_long = 0
        self.next_long_at = next_long_pause_at(self.rhythm, self.rng)
        return self.rhythm

    def pause(self):
        """The pause before the next question, in seconds."""
        if self.rhythm == "fast":
            return 0.0
        self.questions_since_long += 1
        if self.next_long_at and self.questions_since_long >= self.next_long_at:
            self.questions_since_long = 0
            self.next_long_at = next_long_pause_at(self.rhythm, self.rng)
            return long_pause_seconds(self.rhythm, self.rng)
        return pause_seconds(self.rhythm, self.rng)
