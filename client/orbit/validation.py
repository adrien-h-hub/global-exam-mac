"""Find and click the validation button, including on macOS.

The button is matched by its accessible role and its visible text. The text
match ignores case, accents, surrounding spaces and the non-breaking space.
The helpers here are pure so the click rules can be tested without a browser.
"""

import re
import unicodedata

# The labels GlobalExam has shown for the validation control. "Valider et
# continuer" and "Valider la réponse" match through the "Valider" prefix.
VALIDATION_LABELS = (
    "Valider",
    "Valider et continuer",
    "Valider la réponse",
    "Vérifier",
    "Validez",
    "Submit",
    "Confirm",
    "Validate",
)

# Two samples in a row must show the same box before a click is safe.
STABLE_CHECKS = 2
BOX_TOLERANCE = 2.0
CLICK_TIMEOUT = 6.0
CLICK_POLL = 0.25
ACCEPT_TIMEOUT = 2.0
CLICK_METHODS = ("mouse", "javascript")

_SPACES = re.compile(r"\s+")
_EDGES = " \t\r\n:;,.!?…·-–—"


def normalise_label(value):
    """Lowercase, accent-free, single-spaced text for comparison."""
    text = unicodedata.normalize("NFKD", str(value or ""))
    text = "".join(char for char in text if not unicodedata.combining(char))
    text = text.replace("\u00a0", " ").replace("\u202f", " ")
    text = _SPACES.sub(" ", text)
    return text.strip(_EDGES).lower()


def label_matches(text, labels=VALIDATION_LABELS):
    """True when the visible text is a label, or starts with one."""
    wanted = normalise_label(text)
    if not wanted:
        return False
    for label in labels:
        target = normalise_label(label)
        if not target:
            continue
        if wanted == target or wanted.startswith(target + " "):
            return True
    return False


SKIP_LABELS = (
    "Passer",
    "Passer la question",
    "Passer cette question",
    "Passer la question suivante",
    "Passer à la suite",
    "Skip",
    "Skip question",
)


def is_skip_label(text):
    """True for a skip control that must never be used as a next control."""
    wanted = normalise_label(text)
    if not wanted:
        return False
    for label in SKIP_LABELS:
        target = normalise_label(label)
        if wanted == target or wanted.startswith(target + " "):
            return True
    return wanted.startswith("passer ") or wanted.startswith("skip ")


def labels_allow_skip(labels):
    """True only when the caller explicitly asked for a skip label."""
    return any(is_skip_label(label) for label in (labels or ()))


def box_is_stable(first, second, tolerance=BOX_TOLERANCE):
    """True when two boxes have the same position and size."""
    if not isinstance(first, dict) or not isinstance(second, dict):
        return False
    for key in ("x", "y", "width", "height"):
        try:
            if abs(float(first[key]) - float(second[key])) > tolerance:
                return False
        except (KeyError, TypeError, ValueError):
            return False
    return True


def is_clickable(candidate):
    """True when the candidate is visible, enabled and has a real box."""
    if not isinstance(candidate, dict):
        return False
    if not candidate.get("visible") or not candidate.get("enabled"):
        return False
    box = candidate.get("box")
    if not isinstance(box, dict):
        return False
    try:
        return (
            float(box.get("width") or 0) >= 8
            and float(box.get("height") or 0) >= 8
        )
    except (TypeError, ValueError):
        return False


def ready_to_click(samples):
    """True when the last two samples are clickable and did not move."""
    if not isinstance(samples, list) or len(samples) < STABLE_CHECKS:
        return False
    recent = samples[-STABLE_CHECKS:]
    if not all(is_clickable(item) for item in recent):
        return False
    return box_is_stable(recent[0].get("box"), recent[1].get("box"))


def click_plan():
    """The click methods to try, in order: mouse first, then JavaScript."""
    return CLICK_METHODS


def click_outcome(mouse_changed, javascript_changed):
    """Which click method worked, or None when the page did not move."""
    if mouse_changed:
        return "mouse"
    if javascript_changed:
        return "javascript"
    return None


def answer_accepted(before, after):
    """True when the page moved after the click."""
    if not isinstance(before, dict) or not isinstance(after, dict):
        return False
    if before.get("url") != after.get("url"):
        return True
    if before.get("question") != after.get("question"):
        return True
    if before.get("part") != after.get("part"):
        return True
    return bool(before.get("validation")) and not after.get("validation")


def describe(candidate):
    """Short text for the click test: frame, box and clickable state."""
    if not isinstance(candidate, dict):
        return ""
    box = candidate.get("box") or {}
    try:
        box_text = "x={:.0f} y={:.0f} w={:.0f} h={:.0f}".format(
            float(box.get("x") or 0),
            float(box.get("y") or 0),
            float(box.get("width") or 0),
            float(box.get("height") or 0),
        )
    except (TypeError, ValueError):
        box_text = "-"
    return "frame={frame} box={box} clickable={clickable} text={text}".format(
        frame=candidate.get("frame") or "main",
        box=box_text,
        clickable="yes" if is_clickable(candidate) else "no",
        text=str(candidate.get("text") or "")[:40],
    )
