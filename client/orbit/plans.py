"""Pure plan, licence-date and discount-code rules.

The server SQL is the source of truth. These helpers keep the desktop UI and
the tests aligned with the same small rules, without Tk or network access.
"""

from datetime import date, datetime, timedelta, timezone

PLANS = {"week": 7, "month": 30, "exam": None}
PLAN_ORDER = ("week", "month", "exam")
LICENCE_STATUSES = ("active", "expired", "blocked")
DISCOUNT_ERRORS = (
    "invalid",
    "inactive",
    "expired",
    "exhausted",
    "already_redeemed",
)


def parse_date(value):
    """Return a date from a date, datetime or ISO string, or ``None``."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()
    if not text:
        return None
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).date()
    except ValueError:
        try:
            return date.fromisoformat(text[:10])
        except ValueError:
            return None


def normalise_plan(value):
    """Return a known plan name, or ``None``."""
    text = str(value or "").strip().lower()
    return text if text in PLANS else None


def is_owner(licence):
    """The server flag is the only source of truth for the owner panel."""
    return isinstance(licence, dict) and licence.get("is_owner") is True


def plan_end_date(plan, start, exam_end=None):
    """Return the end date for a plan.

    ``week`` adds 7 days, ``month`` adds 30 days. ``exam`` uses the date the
    owner sets for that licence and has no fixed length.
    """
    name = normalise_plan(plan)
    start_date = parse_date(start)
    if name is None or start_date is None:
        return None
    if name == "exam":
        return parse_date(exam_end)
    return start_date + timedelta(days=PLANS[name])


def today_date(value=None):
    """Return a date for comparisons; naive datetimes are treated as UTC."""
    if value is None:
        return datetime.now(timezone.utc).date()
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc).date()
    parsed = parse_date(value)
    return parsed or datetime.now(timezone.utc).date()


def days_left(end, today=None):
    """Whole days from today to the end date, or ``None`` when no end date."""
    end_date = parse_date(end)
    if end_date is None:
        return None
    current = today_date(today)
    return max(0, (end_date - current).days)


def licence_status(licence, today=None):
    """Return ``active``, ``expired`` or ``blocked`` for a licence payload."""
    if not isinstance(licence, dict):
        return "expired"
    status = str(licence.get("status") or "active").strip().lower()
    if status == "blocked" or licence.get("banned") is True:
        return "blocked"
    if status == "expired":
        return "expired"
    end = licence.get("end_date") or licence.get("expires_at")
    end_date = parse_date(end)
    if end_date is not None and today_date(today) > end_date:
        return "expired"
    return "active"


def evaluate_licence(licence, today=None):
    """Return the display/evaluation fields for a licence payload."""
    current = today_date(today)
    data = licence if isinstance(licence, dict) else {}
    plan = normalise_plan(data.get("plan")) or "month"
    start = parse_date(data.get("start_date"))
    end = parse_date(data.get("end_date") or data.get("expires_at"))
    status = licence_status(data, current)
    return {
        "plan": plan,
        "start_date": start,
        "end_date": end,
        "days_left": days_left(end, current),
        "status": status,
    }


def discount_validity(
    code,
    percent,
    max_uses,
    used_count,
    expires_at,
    active=True,
    already_redeemed=False,
    today=None,
):
    """Validate a discount-code row before a server redemption is attempted."""
    if not str(code or "").strip():
        return {"ok": False, "error": "invalid", "percent": None}
    try:
        percent_value = int(percent)
    except (TypeError, ValueError):
        return {"ok": False, "error": "invalid", "percent": None}
    if not 1 <= percent_value <= 100:
        return {"ok": False, "error": "invalid", "percent": None}
    if not active:
        return {"ok": False, "error": "inactive", "percent": None}
    expiry = parse_date(expires_at)
    if expiry is None:
        return {"ok": False, "error": "invalid", "percent": None}
    if today_date(today) > expiry:
        return {"ok": False, "error": "expired", "percent": None}
    try:
        max_value = int(max_uses)
        used_value = int(used_count)
    except (TypeError, ValueError):
        return {"ok": False, "error": "invalid", "percent": None}
    if max_value < 0 or used_value < 0:
        return {"ok": False, "error": "invalid", "percent": None}
    if max_value > 0 and used_value >= max_value:
        return {"ok": False, "error": "exhausted", "percent": None}
    if already_redeemed:
        return {"ok": False, "error": "already_redeemed", "percent": None}
    return {"ok": True, "error": None, "percent": percent_value}
