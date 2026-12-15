from datetime import date

from client import app
from client.orbit import i18n, plans


def test_week_and_month_plan_end_dates_add_the_plan_length():
    start = date(2026, 12, 1)
    assert plans.plan_end_date("week", start) == date(2026, 12, 8)
    assert plans.plan_end_date("month", start) == date(2026, 12, 31)
    assert plans.plan_end_date("exam", start, date(2027, 3, 15)) == date(2027, 3, 15)
    assert plans.plan_end_date("exam", start) is None
    assert plans.plan_end_date("unknown", start) is None


def test_days_left_counts_whole_days_and_never_goes_negative():
    today = date(2026, 12, 15)
    assert plans.days_left("2026-12-31", today) == 16
    assert plans.days_left("2026-12-15", today) == 0
    assert plans.days_left("2026-12-01", today) == 0
    assert plans.days_left(None, today) is None


def test_licence_status_handles_active_expired_and_blocked():
    today = date(2026, 12, 15)
    assert plans.licence_status({"end_date": "2026-12-31"}, today) == "active"
    assert plans.licence_status({"end_date": "2026-12-14"}, today) == "expired"
    assert plans.licence_status({"status": "expired", "end_date": "2026-12-31"}, today) == "expired"
    assert plans.licence_status({"status": "blocked", "end_date": "2026-12-31"}, today) == "blocked"
    assert plans.licence_status({"banned": True, "end_date": "2026-12-31"}, today) == "blocked"


def test_evaluate_licence_returns_plan_dates_and_days_left():
    info = plans.evaluate_licence(
        {
            "plan": "month",
            "start_date": "2026-12-01",
            "end_date": "2026-12-31",
            "status": "active",
        },
        today=date(2026, 12, 15),
    )
    assert info == {
        "plan": "month",
        "start_date": date(2026, 12, 1),
        "end_date": date(2026, 12, 31),
        "days_left": 16,
        "status": "active",
    }
    expired = plans.evaluate_licence(
        {"plan": "week", "end_date": "2026-12-14"}, today=date(2026, 12, 15)
    )
    assert expired["status"] == "expired"
    assert expired["days_left"] == 0


def test_dashboard_plan_label_shows_plan_days_and_clear_states():
    class Label:
        def __init__(self):
            self.text = ""

        def configure(self, **kwargs):
            self.text = kwargs.get("text", self.text)

    dashboard = type("D", (), {})()
    dashboard.licence_plan_lbl = Label()
    dashboard._tr = lambda key, **kwargs: i18n.t(key, **kwargs)
    dashboard.license_data = {
        "plan": "month",
        "end_date": "2999-12-31",
        "status": "active",
    }
    app.GlobalExamDashboard._refresh_licence_plan(dashboard)
    assert "Month plan" in dashboard.licence_plan_lbl.text
    assert "days left" in dashboard.licence_plan_lbl.text

    dashboard.license_data = {"plan": "week", "end_date": "2999-12-31", "status": "blocked"}
    app.GlobalExamDashboard._refresh_licence_plan(dashboard)
    assert dashboard.licence_plan_lbl.text == i18n.t("licence.blocked")

    dashboard.license_data = {"plan": "exam", "end_date": "2999-12-31", "status": "expired"}
    app.GlobalExamDashboard._refresh_licence_plan(dashboard)
    assert dashboard.licence_plan_lbl.text == i18n.t("licence.expired")


def test_discount_validity_checks_active_expiry_uses_and_duplicate():
    today = date(2026, 12, 15)
    base = {
        "code": "WELCOME20",
        "percent": 20,
        "max_uses": 5,
        "used_count": 2,
        "expires_at": "2026-12-31",
        "active": True,
        "already_redeemed": False,
        "today": today,
    }
    assert plans.discount_validity(**base) == {"ok": True, "error": None, "percent": 20}
    assert plans.discount_validity(**{**base, "active": False})["error"] == "inactive"
    assert plans.discount_validity(**{**base, "expires_at": "2026-12-14"})["error"] == "expired"
    assert plans.discount_validity(**{**base, "used_count": 5})["error"] == "exhausted"
    assert plans.discount_validity(**{**base, "already_redeemed": True})["error"] == "already_redeemed"
    assert plans.discount_validity(**{**base, "percent": 0})["error"] == "invalid"
    assert plans.discount_validity(**{**base, "code": " "})["error"] == "invalid"
    assert plans.discount_validity(**{**base, "expires_at": None})["error"] == "invalid"
