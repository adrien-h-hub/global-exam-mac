"""Renewal banner rules: when to show it and what the button opens.

The renewal link is a plain URL set by the owner on the licence row. There is
no payment inside the app: the button only opens that page in the browser.
"""

import webbrowser

from . import plans

BANNER_DAYS = 5
MAX_URL = 500
MAX_MESSAGE = 500


def clean_url(value):
    """Return a usable https link, or an empty string."""
    text = str(value or "").strip()
    if not text or len(text) > MAX_URL:
        return ""
    if not text.lower().startswith("https://"):
        return ""
    return text


def clean_message(value):
    """Return the owner's short message, trimmed."""
    return str(value or "").strip()[:MAX_MESSAGE]


def open_renew_url(url):
    """Open the renewal link in the default browser. False when invalid."""
    target = clean_url(url)
    if not target:
        return False
    try:
        return bool(webbrowser.open(target, new=2))
    except Exception:
        return False


def banner(licence, today=None):
    """Return the renewal banner state for one licence payload.

    ``show`` turns on when 5 days or less remain and also when the licence is
    expired. ``action`` is ``url`` when the owner set a link, ``message`` when
    only a message is set, and ``none`` when both are empty.
    """
    data = licence if isinstance(licence, dict) else {}
    result = {
        "show": False,
        "expired": False,
        "days_left": None,
        "url": clean_url(data.get("renew_url")),
        "message": clean_message(data.get("renew_message")),
        "action": "none",
    }
    status = plans.licence_status(data, today)
    if status == "blocked" or str(data.get("status") or "").strip().lower() == "blocked":
        return result
    expired = status == "expired" or str(data.get("error") or "") == "expired"
    if expired:
        result.update(show=True, expired=True, days_left=0)
    else:
        evaluated_days = plans.evaluate_licence(data, today)["days_left"]
        # With an end date the date is the reference, like the licence column;
        # a stale payload days_left must not show a different number.
        has_end_date = bool(data.get("end_date") or data.get("expires_at"))
        days = evaluated_days if has_end_date else data.get("days_left")
        if not isinstance(days, int) or isinstance(days, bool):
            days = evaluated_days
        if days is None or days > BANNER_DAYS:
            result["days_left"] = days
            return result
        result.update(show=True, days_left=max(0, days))
    if result["url"]:
        result["action"] = "url"
    elif result["message"]:
        result["action"] = "message"
    return result
