"""Watchdog for unattended batch runs ("Oeil de garde").

The watchdog watches three signs while a batch runs:

* the account was signed out (login/auth page or a visible login form);
* the same page and question stayed unchanged for five minutes;
* an unknown pop-up is still blocking the page after known pop-ups were closed.

When one sign appears, the engine stops the batch cleanly and sends one alert
to the dashboard.  The dashboard shows one card with the action for that sign:
reconnect, retry or close.
"""

from urllib.parse import urlparse

LOGGED_OUT = "logged_out"
STUCK = "stuck"
UNKNOWN_POPUP = "unknown_popup"

REASONS = (LOGGED_OUT, STUCK, UNKNOWN_POPUP)
ACTIONS = {
    LOGGED_OUT: "reconnect",
    STUCK: "retry",
    UNKNOWN_POPUP: "close",
}
STUCK_SECONDS = 300.0


def action_for(reason):
    """Button action for one alert reason."""
    return ACTIONS.get(str(reason or ""), "retry")


def page_signature(url="", part_id="", question=None, extra=""):
    """Stable key for "the same page" used by the stuck detector.

    Query strings and fragments are ignored so a reload or tracking parameter
    does not look like progress.  The part and question numbers are included
    because the GlobalExam activity URL can stay the same all activity long.
    """
    text = str(url or "").strip()
    try:
        parsed = urlparse(text)
        path = parsed.path or ""
    except ValueError:
        path = text
    path = path.rstrip("/") or text
    parts = [path, str(part_id or "") if part_id is not None else ""]
    if question is not None:
        parts.append(str(question))
    if extra:
        parts.append(str(extra))
    return "|".join(parts)


class GuardWatch:
    """Pure state machine for the three signs; no Tk and no asyncio."""

    def __init__(self, stuck_seconds=STUCK_SECONDS):
        try:
            self.stuck_seconds = max(1.0, float(stuck_seconds))
        except (TypeError, ValueError):
            self.stuck_seconds = STUCK_SECONDS
        self.reset()

    def reset(self):
        self._signature = None
        self._since = None
        self._alert = None

    @property
    def alert(self):
        return dict(self._alert) if isinstance(self._alert, dict) else None

    def _trip(self, reason, now, url="", detail=""):
        alert = {
            "reason": reason,
            "action": action_for(reason),
            "at": float(now),
            "url": str(url or ""),
            "detail": str(detail or ""),
        }
        self._alert = alert
        return dict(alert)

    def observe(self, *, now, url="", signature="", logged_out=False, popup=None):
        """Return an alert dict when a sign appears, else ``None``.

        Only the first alert is returned until ``reset()`` is called.  That
        prevents a chain of repeated alerts while the dashboard waits for the
        user's choice.
        """
        if self._alert is not None:
            return self.alert
        try:
            moment = float(now)
        except (TypeError, ValueError):
            moment = 0.0
        if logged_out:
            self._signature = None
            self._since = None
            return self._trip(LOGGED_OUT, moment, url, "login")
        if popup:
            self._signature = None
            self._since = None
            detail = popup.get("text") or popup.get("selector") or "popup"
            return self._trip(UNKNOWN_POPUP, moment, url, detail)
        key = str(signature or page_signature(url))
        if not key or key == "|":
            return None
        if self._signature != key:
            self._signature = key
            self._since = moment
            return None
        if self._since is None:
            self._since = moment
            return None
        if moment - self._since >= self.stuck_seconds:
            return self._trip(STUCK, moment, url, key)
        return None
