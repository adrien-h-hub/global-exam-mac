"""Cadran interface tokens and pure layout/motion helpers.

Cadran is the owner-approved dark minimalist interface: one pale yellow accent,
a slim 72 px icon rail and five full-height tabs.  Everything in this module is
Tk-free so the geometry, easing, arch math, chart models and translations can
be tested without a display.
"""

import math
from datetime import datetime, timezone

from . import history, planner

# -- palette ---------------------------------------------------------------
# Dark is the default; light keeps the same single yellow accent.
THEMES = {
    "dark": {
        "bg": "#0e0f0e",
        "rail": "#141614",
        "surface": "#151614",
        "surface_2": "#1d201d",
        "field": "#0e0f0e",
        "border": "#1f221f",
        "track": "#2b2e2b",
        "text": "#f5f2e9",
        "muted": "#9aa09a",
        "faint": "#8a8f8a",
        "accent": "#f2c46a",
        "accent_text": "#0e0f0e",
        "accent_soft": "#4a3b12",
        "accent_hover": "#f6d187",
        "tooltip_bg": "#1b1e1b",
        "tooltip_border": "#2b2e2b",
        "on_surface_hover": "#1d201d",
        "ticket_hover": "#121412",
        "danger": "#e08b7a",
        "ok": "#8fce9f",
    },
    "light": {
        "bg": "#f6f4ee",
        "rail": "#eceae2",
        "surface": "#ffffff",
        "surface_2": "#e9e6dc",
        "field": "#f1efe8",
        "border": "#e6e2d6",
        "track": "#e3dfd3",
        "text": "#1c1d1a",
        "muted": "#646963",
        "faint": "#646963",
        "accent": "#8a5d12",
        "accent_text": "#ffffff",
        "accent_soft": "#4a3b12",
        "accent_hover": "#b98224",
        "tooltip_bg": "#1c1d1a",
        "tooltip_border": "#1c1d1a",
        "on_surface_hover": "#e9e6dc",
        "ticket_hover": "#e9e6dc",
        "danger": "#c84535",
        "ok": "#0f8a62",
    },
}
# Yellow used for the active rail button and primary buttons in both themes.
ACCENT_YELLOW = "#f2c46a"
ACCENT_ON_YELLOW = "#0e0f0e"

RAIL_WIDTH = 72
RAIL_BUTTON_WIDTH = 48
RAIL_LOGO_HEIGHT = 36
RAIL_PADDING = 12
RAIL_GAP = 8
RAIL_THEME_HEIGHT = 36
PAGE_PADDING = 28
PAGE_GAP = 16
CARD_RADIUS = 12
BUTTON_RADIUS = 10
ARCH_WIDTH = 460
ARCH_HEIGHT = 230
ARCH_RADIUS = 115
PLOT_HEIGHT = 112
TRANSITION_DISTANCE = 90
TRANSITION_MS = 360
INTRO_MS = 1100
PLOT_MS = 1000
TOAST_MS = 1300
REDUCED_MOTION = 0.01

# Tabs in rail order.  The GE logo is the home/activity button.
TABS = (
    {"id": "activity", "icon": "GE", "label_key": "cadran.tab.activity"},
    {"id": "planner", "icon": "◫", "label_key": "cadran.tab.planner"},
    {"id": "farm", "icon": "◈", "label_key": "cadran.tab.farm"},
    {"id": "history", "icon": "◷", "label_key": "cadran.tab.history"},
    {"id": "settings", "icon": "⚙", "label_key": "cadran.tab.settings"},
    {"id": "support", "icon": "?", "label_key": "cadran.tab.support"},
)
TAB_IDS = tuple(tab["id"] for tab in TABS)
# The rail shows the GE logo as Activity, then the four other tab icons.
RAIL_NAV_IDS = ("planner", "farm", "history", "settings", "support")

MONTHS = {
    "fr": (
        "janvier",
        "février",
        "mars",
        "avril",
        "mai",
        "juin",
        "juillet",
        "août",
        "septembre",
        "octobre",
        "novembre",
        "décembre",
    ),
    "en": (
        "January",
        "February",
        "March",
        "April",
        "May",
        "June",
        "July",
        "August",
        "September",
        "October",
        "November",
        "December",
    ),
}
WEEKDAYS_SHORT = {
    "fr": ("LUN", "MAR", "MER", "JEU", "VEN", "SAM", "DIM"),
    "en": ("MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN"),
}
WEEKDAYS_TITLE = {
    "fr": ("Lundi", "Mardi", "Mercredi", "Jeudi", "Vendredi", "Samedi", "Dimanche"),
    "en": ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"),
}
WEEKDAYS_SHORT_TITLE = {
    "fr": ("Lun", "Mar", "Mer", "Jeu", "Ven", "Sam", "Dim"),
    "en": ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"),
}


def palette(theme="dark"):
    """Colour set for ``dark`` or ``light``; anything else uses dark."""
    key = str(theme or "dark").lower()
    return dict(THEMES["light" if key == "light" else "dark"])


def clamp01(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0.0
    if math.isnan(number):
        return 0.0
    return max(0.0, min(1.0, number))


def lerp(start, end, t):
    return start + (end - start) * clamp01(t)


def ease_out_cubic(value):
    t = clamp01(value)
    return 1.0 - (1.0 - t) ** 3


def ease_in_out_cubic(value):
    t = clamp01(value)
    if t < 0.5:
        return 4.0 * t * t * t
    return 1.0 - ((-2.0 * t + 2.0) ** 3) / 2.0


def ease_out_back(value):
    t = clamp01(value)
    c1 = 1.70158
    c3 = c1 + 1.0
    return 1.0 + c3 * (t - 1.0) ** 3 + c1 * (t - 1.0) ** 2


def blend_hex(first, second, amount):
    """Mix two ``#rrggbb`` colours; amount 0 gives first, 1 gives second."""
    a = _hex_rgb(first)
    b = _hex_rgb(second)
    if a is None or b is None:
        return first if amount < 0.5 else second
    t = clamp01(amount)
    return "#%02x%02x%02x" % tuple(
        int(round(a[index] + (b[index] - a[index]) * t)) for index in range(3)
    )


def _hex_rgb(value):
    text = str(value or "").strip().lstrip("#")
    if len(text) == 3:
        text = "".join(char * 2 for char in text)
    if len(text) != 6:
        return None
    try:
        return tuple(int(text[index : index + 2], 16) for index in (0, 2, 4))
    except ValueError:
        return None


def relative_luminance(value):
    """WCAG relative luminance for a ``#rrggbb`` colour, or ``None``."""
    rgb = _hex_rgb(value)
    if rgb is None:
        return None
    channels = []
    for channel in rgb:
        part = channel / 255.0
        channels.append(part / 12.92 if part <= 0.04045 else ((part + 0.055) / 1.055) ** 2.4)
    return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2]


def contrast_ratio(first, second):
    """WCAG contrast ratio between two ``#rrggbb`` colours (1..21)."""
    left = relative_luminance(first)
    right = relative_luminance(second)
    if left is None or right is None:
        return 0.0
    high, low = max(left, right), min(left, right)
    return (high + 0.05) / (low + 0.05)


def rail_heights(
    total_height,
    count=len(RAIL_NAV_IDS),
    *,
    padding=RAIL_PADDING,
    logo_height=RAIL_LOGO_HEIGHT,
    theme_height=RAIL_THEME_HEIGHT,
    gap=RAIL_GAP,
    min_height=44,
    max_height=None,
):
    """Button heights that grow or shrink to fill the rail height.

    The GE logo sits at the top, the theme toggle at the bottom and the nav
    buttons share the remaining space equally so they fill the window height.
    """
    try:
        height = float(total_height)
    except (TypeError, ValueError):
        height = 0.0
    count = max(1, int(count or 1))
    usable = (
        height
        - padding * 2
        - logo_height
        - theme_height
        - gap * (count + 1)
    )
    each = usable / count
    each = max(float(min_height), each)
    if max_height is not None:
        each = min(float(max_height), each)
    return [int(round(each)) for _ in range(count)]


def transition_offsets(current, target, ids=TAB_IDS, from_down=False):
    """Slide offsets for the leaving and entering tab screens.

    Returns ``(old_dx, old_dy, new_dx, new_dy)`` in pixels.  Moving to a later
    tab slides left; moving back slides right; saving moves down to Activity.
    """
    try:
        old_index = list(ids).index(current)
        new_index = list(ids).index(target)
    except ValueError:
        return (0, 0, 0, 0)
    if current == target:
        return (0, 0, 0, 0)
    if from_down:
        return (0, TRANSITION_DISTANCE, 0, -TRANSITION_DISTANCE)
    if new_index >= old_index:
        return (-TRANSITION_DISTANCE, 0, TRANSITION_DISTANCE, 0)
    return (TRANSITION_DISTANCE, 0, -TRANSITION_DISTANCE, 0)


def rounded_rect_perimeter(width, height, radius, steps=8):
    """Clockwise closed outline of a rounded rectangle as line segments.

    Starts at the left end of the top edge, like the SVG ``rect`` stroke in
    the approved preview, so the progress line grows from the top-left.
    """
    w = max(2.0, float(width))
    h = max(2.0, float(height))
    r = max(0.0, min(float(radius), w / 2.0, h / 2.0))
    steps = max(1, int(steps))
    points = [(r, 0.0), (w - r, 0.0)]
    points.extend(_corner_points(w - r, r, r, -90.0, 0.0, steps))
    points.append((w, r))
    points.append((w, h - r))
    points.extend(_corner_points(w - r, h - r, r, 0.0, 90.0, steps))
    points.append((w - r, h))
    points.append((r, h))
    points.extend(_corner_points(r, h - r, r, 90.0, 180.0, steps))
    points.append((0.0, h - r))
    points.append((0.0, r))
    points.extend(_corner_points(r, r, r, 180.0, 270.0, steps))
    points.append(points[0])
    return points


def _corner_points(cx, cy, radius, start_deg, end_deg, steps):
    if radius <= 0:
        return []
    result = []
    for index in range(1, steps + 1):
        angle = math.radians(start_deg + (end_deg - start_deg) * index / steps)
        result.append((cx + radius * math.cos(angle), cy + radius * math.sin(angle)))
    return result


def partial_polyline(points, fraction):
    """First ``fraction`` of a polyline, interpolated on the last segment."""
    points = list(points or [])
    if len(points) < 2:
        return list(points)
    t = clamp01(fraction)
    if t <= 0.0:
        return [points[0]]
    if t >= 1.0:
        return points
    lengths = []
    total = 0.0
    for index in range(1, len(points)):
        x0, y0 = points[index - 1]
        x1, y1 = points[index]
        length = math.hypot(x1 - x0, y1 - y0)
        lengths.append(length)
        total += length
    if total <= 0.0:
        return [points[0], points[-1]]
    target = total * t
    result = [points[0]]
    walked = 0.0
    for index, length in enumerate(lengths):
        if walked + length >= target:
            remain = target - walked
            ratio = (remain / length) if length > 0 else 0.0
            x0, y0 = points[index]
            x1, y1 = points[index + 1]
            result.append((x0 + (x1 - x0) * ratio, y0 + (y1 - y0) * ratio))
            return result
        walked += length
        result.append(points[index + 1])
    return result


def arch_progress(question, questions):
    """Fraction 0..1 for the arch dial."""
    try:
        total = float(questions)
        done = float(question)
    except (TypeError, ValueError):
        return 0.0
    if total <= 0:
        return 0.0
    return clamp01(done / total)


def remaining_text(seconds, tr):
    """Short remaining-time wording used under the arch dial."""
    try:
        total = max(0, int(round(float(seconds))))
    except (TypeError, ValueError):
        total = 0
    if total >= 3600:
        hours, rest = divmod(total, 3600)
        minutes = rest // 60
        return tr("cadran.remaining.hours", h=hours, m=minutes)
    if total >= 60:
        minutes, secs = divmod(total, 60)
        if secs:
            return tr("cadran.remaining.minutes_seconds", m=minutes, s=secs)
        return tr("cadran.remaining.minutes", m=minutes)
    return tr("cadran.remaining.seconds", s=total)


def week_start(now=None):
    moment = now or datetime.now()
    return moment.date() - _timedelta_days(moment.date().weekday())


def _timedelta_days(days):
    from datetime import timedelta

    return timedelta(days=days)


def week_label(now, language="fr"):
    """``Semaine du 14 décembre`` / ``Week of 14 December``."""
    from . import i18n

    start = week_start(now)
    months = MONTHS.get(language, MONTHS["en"])
    date_text = f"{start.day} {months[start.month - 1]}"
    if language == "fr":
        return i18n.translate("fr", "cadran.week_label", date=date_text)
    return i18n.translate("en", "cadran.week_label", date=date_text)


def weekday_short(index, language="fr", upper=False):
    table = WEEKDAYS_SHORT.get(language, WEEKDAYS_SHORT["en"])
    name = table[int(index) % 7]
    return name if upper else name.title()


def weekday_title(index, language="fr"):
    table = WEEKDAYS_TITLE.get(language, WEEKDAYS_TITLE["en"])
    return table[int(index) % 7]


def weekday_short_title(index, language="fr"):
    table = WEEKDAYS_SHORT_TITLE.get(language, WEEKDAYS_SHORT_TITLE["en"])
    return table[int(index) % 7]


def hours_label(count):
    """Compact ``3 h`` / ``0 h`` label for a day card."""
    try:
        value = max(0, int(round(float(count))))
    except (TypeError, ValueError):
        value = 0
    return f"{value} h"


def format_minutes_short(minutes):
    """``2 h 10`` style duration for chart headers."""
    try:
        total = max(0, int(round(float(minutes))))
    except (TypeError, ValueError):
        total = 0
    hours, mins = divmod(total, 60)
    if hours and mins:
        return f"{hours} h {mins:02d}"
    if hours:
        return f"{hours} h"
    return f"{mins} min"


def planner_cards(state):
    """Goal card values for the planner screen and its animated bars."""
    raw = state if isinstance(state, dict) else {}
    plan = planner.calculate_plan(raw)
    activities_done = int(plan.get("activities_done") or 0)
    goal_activities = int(plan.get("goal_activities") or 0)
    activities_ratio = clamp01(plan.get("activities_progress_ratio") or 0.0)
    target_score = float(plan.get("target_score_percent") or 0.0)
    score_percent = plan.get("score_percent")
    score_total = int(plan.get("score_total") or 0)
    if target_score > 0:
        score_ratio = clamp01(
            (float(score_percent) if score_percent is not None else 0.0) / target_score
        )
    else:
        score_ratio = clamp01((float(score_percent) if score_percent is not None else 0.0) / 100.0)
    return {
        "activities_done": activities_done,
        "goal_activities": goal_activities,
        "activities_ratio": activities_ratio,
        "score_percent": score_percent,
        "target_score": target_score,
        "score_total": score_total,
        "score_ratio": score_ratio,
        "done_minutes": plan.get("done_minutes", 0),
        "needed_minutes": plan.get("needed_minutes", 0),
        "time_ratio": clamp01(plan.get("progress_ratio") or 0.0),
        "deadline": plan.get("deadline") or "",
        "days_left": plan.get("days_left"),
        "has_goal": bool(goal_activities or target_score or plan.get("needed_minutes")),
    }


def _week_series(entries, now):
    moment = now or datetime.now(timezone.utc)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    local_date = moment.date()
    monday = local_date - _timedelta_days(local_date.weekday())
    sunday = monday + _timedelta_days(6)
    week_end = moment.replace(
        year=sunday.year, month=sunday.month, day=sunday.day, hour=23, minute=59, second=59, microsecond=0
    )
    return history.daily_series(entries, 7, now=week_end), monday


def chart_models(entries, planner_state, now=None, language="fr"):
    """Three 7-day line charts: time, score and activities with daily goals."""
    series, monday = _week_series(entries, now)
    values_time = [max(0.0, float(item.get("seconds") or 0) / 60.0) for item in series]
    scores_raw = [item.get("score") for item in series]
    values_score = [float(score) if isinstance(score, (int, float)) else 0.0 for score in scores_raw]
    values_activity = [max(0.0, float(item.get("batches") or 0)) for item in series]
    raw_state = planner_state if isinstance(planner_state, dict) else {}
    plan = planner.calculate_plan(raw_state)
    days_left = plan.get("days_left")
    try:
        days_left = max(1, int(days_left))
    except (TypeError, ValueError):
        days_left = 7
    needed = float(plan.get("needed_minutes") or 0.0)
    time_goal = max(15.0, min(720.0, needed / days_left)) if needed > 0 else 60.0
    target_score = float(plan.get("target_score_percent") or 0.0)
    score_goal = target_score if target_score > 0 else 75.0
    goal_activities = float(plan.get("goal_activities") or 0.0)
    activity_goal = max(1.0, min(50.0, goal_activities / days_left)) if goal_activities > 0 else 3.0

    day_labels = [
        weekday_short_title(monday.weekday() + index, language) for index in range(7)
    ]
    catchup_by_day = {}
    catchup_minutes_by_day = {}
    for session in raw_state.get("sessions") or []:
        if not planner.is_catchup_session(session):
            continue
        if str(session.get("status") or "").lower() == "cancelled":
            continue
        day_key = str(session.get("date") or "").strip()
        if not day_key:
            continue
        catchup_by_day[day_key] = catchup_by_day.get(day_key, 0) + 1
        catchup_minutes_by_day[day_key] = catchup_minutes_by_day.get(day_key, 0.0) + float(
            session.get("actual_minutes") or 0.0
        )
    series_dates = [
        item["date"].isoformat()
        if hasattr(item.get("date"), "isoformat")
        else str(item.get("date") or "")
        for item in series
    ]
    catchup_counts = [int(catchup_by_day.get(day_key, 0)) for day_key in series_dates]
    catchup_flags = [count > 0 for count in catchup_counts]
    catchup_sessions = sum(catchup_counts)
    catchup_minutes = sum(catchup_minutes_by_day.get(day_key, 0.0) for day_key in series_dates)
    days = [dict(item, catchup_count=count) for item, count in zip(series, catchup_counts)]

    def build(kind, values, goal, scale_max):
        top = max(1.0, float(scale_max))
        ratios = [clamp01(value / top) for value in values]
        goal_ratio = clamp01(goal / top)
        return {
            "kind": kind,
            "title_key": "cadran.chart." + kind,
            "ratios": ratios,
            "goal_ratio": goal_ratio,
            "goal_value": goal,
            "day_labels": day_labels,
            "raw": values,
            "catchup_counts": list(catchup_counts),
            "catchup_flags": list(catchup_flags),
        }

    time_total = sum(values_time)
    score_samples = [value for value, raw in zip(values_score, scores_raw) if isinstance(raw, (int, float))]
    score_average = round(sum(score_samples) / len(score_samples)) if score_samples else None
    activity_total = int(round(sum(values_activity)))
    time_scale = max([time_goal] + values_time)
    score_scale = max(100.0, max(values_score))
    activity_scale = max([activity_goal] + values_activity)
    return {
        "days": days,
        "charts": [
            build("time", values_time, time_goal, time_scale),
            build("score", values_score, score_goal, score_scale),
            build("activity", values_activity, activity_goal, activity_scale),
        ],
        "summary": {
            "time_minutes": time_total,
            "score_average": score_average,
            "activities": activity_total,
            "time_goal": time_goal,
            "score_goal": score_goal,
            "activity_goal": activity_goal,
            "catchup_sessions": catchup_sessions,
            "catchup_minutes": round(catchup_minutes, 1),
        },
    }


def chart_plot_points(ratios, width, height, top=8.0, bottom=8.0):
    """Map 0..1 ratios to x/y canvas points inside a plot box."""
    values = list(ratios or [])
    try:
        width = max(2.0, float(width))
        height = max(2.0, float(height))
    except (TypeError, ValueError):
        return []
    usable = max(1.0, height - top - bottom)
    count = len(values)
    if count == 0:
        return []
    points = []
    for index, ratio in enumerate(values):
        x = (width * index / (count - 1)) if count > 1 else width / 2.0
        y = top + (1.0 - clamp01(ratio)) * usable
        points.append((x, y))
    return points


def ticket_rows(rows, limit=3):
    """Normalise support ticket rows for the Cadran list."""
    result = []
    for row in rows or ():
        if not isinstance(row, dict):
            continue
        number = row.get("ticket_number")
        status = str(row.get("status") or "open").strip().lower()
        description = str(
            row.get("description") or row.get("subject") or row.get("title") or ""
        ).strip()
        date_text = str(row.get("created_at") or row.get("updated_at") or "").strip()[:16]
        result.append(
            {
                "number": number if number is not None else "—",
                "status": status,
                "description": description,
                "date": date_text or "—",
            }
        )
        if limit and len(result) >= int(limit):
            break
    return result
