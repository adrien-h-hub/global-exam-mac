"""Renewal banner, expired login, empty link and owner settings."""

import types
from pathlib import Path

import pytest

from client import app
from client.orbit import auth, i18n, owner, renewal

ROOT = Path(__file__).resolve().parents[2]
MIGRATION = ROOT / "supabase" / "migrations" / "20261215210000_renewal.sql"


class FakeWidget:
    def __init__(self):
        self.kwargs = {}
        self.packed = []
        self.forgotten = 0

    def configure(self, **kwargs):
        self.kwargs.update(kwargs)

    def pack(self, **kwargs):
        self.packed.append(kwargs)

    def pack_forget(self):
        self.forgotten += 1


# -- the banner threshold --------------------------------------------------


@pytest.mark.parametrize("days", [6, 7, 15, 30])
def test_the_banner_stays_hidden_above_five_days(days):
    info = renewal.banner({"days_left": days, "renew_url": "https://example.com/renew"})
    assert info["show"] is False
    assert info["expired"] is False
    assert info["days_left"] == days


@pytest.mark.parametrize("days", [0, 1, 3, 4, 5])
def test_the_banner_shows_at_five_days_or_less(days):
    info = renewal.banner({"days_left": days, "renew_url": "https://example.com/renew"})
    assert info["show"] is True
    assert info["expired"] is False
    assert info["days_left"] == days
    assert info["action"] == "url"


def test_the_banner_counts_days_from_the_end_date_when_days_left_is_absent():
    info = renewal.banner(
        {"end_date": "2026-12-18", "renew_url": "https://example.com/renew"},
        today="2026-12-15",
    )
    assert info["show"] is True
    assert info["days_left"] == 3


def test_no_banner_without_an_end_date():
    assert renewal.banner({})["show"] is False
    assert renewal.banner({"plan": "month"})["show"] is False


# -- the expired case ------------------------------------------------------


def test_an_expired_licence_offers_the_renew_link():
    info = renewal.banner(
        {"error": "expired", "renew_url": "https://example.com/renew"}
    )
    assert info["show"] is True
    assert info["expired"] is True
    assert info["days_left"] == 0
    assert info["action"] == "url"


def test_a_past_end_date_is_expired():
    info = renewal.banner(
        {"end_date": "2026-12-01", "renew_url": "https://example.com/renew"},
        today="2026-12-15",
    )
    assert info["expired"] is True
    assert info["show"] is True


def test_an_expired_status_is_expired():
    info = renewal.banner({"status": "expired", "end_date": "2999-01-01"})
    assert info["expired"] is True
    assert info["action"] == "none"


def test_a_blocked_licence_shows_no_renewal_banner():
    info = renewal.banner({"status": "blocked", "renew_url": "https://example.com/r"})
    assert info["show"] is False
    assert info["action"] == "none"


# -- the empty URL case ----------------------------------------------------


def test_an_empty_url_shows_the_owner_message():
    info = renewal.banner(
        {
            "days_left": 2,
            "renew_url": "",
            "renew_message": "Écrivez au propriétaire pour renouveler.",
        }
    )
    assert info["show"] is True
    assert info["action"] == "message"
    assert info["url"] == ""
    assert info["message"] == "Écrivez au propriétaire pour renouveler."


def test_empty_url_and_message_leave_no_dead_button():
    info = renewal.banner({"days_left": 2, "renew_url": "  ", "renew_message": ""})
    assert info["action"] == "none"
    assert info["url"] == ""
    assert info["message"] == ""


@pytest.mark.parametrize(
    "url", ["javascript:alert(1)", "http://example.com/file", "ftp://example.com/file", "not a url"]
)
def test_a_non_http_link_is_ignored(url):
    info = renewal.banner({"days_left": 1, "renew_url": url})
    assert info["url"] == ""
    assert info["action"] == "none"


# -- the button opens the right URL ----------------------------------------


def test_the_button_opens_the_exact_renewal_url(monkeypatch):
    opened = []

    def fake_open(url, new=0):
        opened.append((url, new))
        return True

    monkeypatch.setattr(renewal.webbrowser, "open", fake_open)
    target = "https://pay.example.com/renew?licence=ABC-123"
    assert renewal.open_renew_url(target) is True
    assert opened == [(target, 2)]


def test_the_button_never_opens_an_invalid_url(monkeypatch):
    opened = []
    monkeypatch.setattr(
        renewal.webbrowser, "open", lambda *args, **kwargs: opened.append(args) or True
    )
    assert renewal.open_renew_url("") is False
    assert renewal.open_renew_url("javascript:alert(1)") is False
    assert opened == []


def test_the_banner_text_is_the_expected_french_and_english_sentence():
    french = i18n.translate("fr", "renew.banner", days=3)
    english = i18n.translate("en", "renew.banner", days=3)
    assert french == "Il vous reste 3 jours. Renouvelez pour continuer."
    assert english == "You have 3 days left. Renew to continue."
    assert i18n.translate("fr", "renew.button") == "Renouveler"
    assert i18n.translate("fr", "renew.expired_login") == (
        "Votre licence a expiré. Renouvelez-la pour continuer."
    )


# -- auth keeps the renewal fields -----------------------------------------


class FakeClient:
    def __init__(self, result):
        self.result = result
        self.calls = []

    def rpc(self, name, params):
        self.calls.append((name, dict(params)))
        return self

    def execute(self):
        return types.SimpleNamespace(data=self.result)


EXPIRED = {
    "ok": False,
    "error": "expired",
    "plan": "month",
    "end_date": "2026-12-01",
    "days_left": 0,
    "renew_url": "https://example.com/renew",
    "renew_message": "Lien de renouvellement",
}


def test_login_raises_an_expired_error_with_the_renewal_fields():
    client = FakeClient(EXPIRED)
    with pytest.raises(auth.ExpiredLicenceError) as caught:
        auth.authenticate_license(client, "user", "pass", "KEY", ["HWID"])
    assert caught.value.data["renew_url"] == "https://example.com/renew"
    assert caught.value.data["renew_message"] == "Lien de renouvellement"
    assert isinstance(caught.value, auth.AuthError)


def test_the_saved_session_check_keeps_the_renewal_fields_on_expiry():
    status, data = auth.check_saved_licence_details(
        FakeClient(EXPIRED), "user", "KEY", "HWID"
    )
    assert status == "expired"
    assert data["error"] == "expired"
    assert data["renew_url"] == "https://example.com/renew"
    assert data["plan"] == "month"


def test_a_valid_heartbeat_carries_the_renewal_fields():
    licence = {
        "ok": True,
        "license": {
            "plan": "month",
            "end_date": "2026-12-18",
            "days_left": 3,
            "renew_url": "https://example.com/renew",
            "renew_message": "",
        },
    }
    status, data = auth.check_saved_licence_details(
        FakeClient(licence), "user", "KEY", "HWID"
    )
    assert status == "valid"
    assert data["days_left"] == 3
    assert data["renew_url"] == "https://example.com/renew"


# -- the login screen expired state ----------------------------------------


def _login_dashboard():
    dashboard = types.SimpleNamespace(
        appearance="dark",
        _verify_inflight=True,
        _approval_inflight=False,
        _renew_url="",
        login_btn=FakeWidget(),
        error_lbl=FakeWidget(),
        renew_frame=FakeWidget(),
        renew_msg_lbl=FakeWidget(),
        renew_btn=FakeWidget(),
    )
    dashboard._show_error = types.MethodType(app.LoginWindow._show_error, dashboard)
    dashboard._show_expired = types.MethodType(app.LoginWindow._show_expired, dashboard)
    return dashboard


def test_the_expired_login_shows_the_renew_button():
    dashboard = _login_dashboard()
    dashboard._show_expired(EXPIRED)
    assert dashboard._renew_url == "https://example.com/renew"
    assert dashboard.error_lbl.kwargs["text"] == i18n.t("renew.expired_login")
    assert dashboard.renew_btn.packed
    assert dashboard.renew_msg_lbl.forgotten == 1


def test_the_expired_login_shows_the_owner_message_without_a_url():
    dashboard = _login_dashboard()
    dashboard._show_expired(
        {
            "error": "expired",
            "renew_url": "",
            "renew_message": "Écrivez-nous pour renouveler.",
        }
    )
    assert dashboard._renew_url == ""
    assert dashboard.renew_msg_lbl.kwargs["text"] == "Écrivez-nous pour renouveler."
    assert dashboard.renew_msg_lbl.packed
    assert dashboard.renew_btn.forgotten == 1


def test_the_expired_login_without_link_or_message_points_to_the_owner():
    dashboard = _login_dashboard()
    dashboard._show_expired({"error": "expired"})
    assert dashboard.renew_msg_lbl.kwargs["text"] == i18n.t("renew.contact_owner")


def test_the_expired_login_button_opens_the_url(monkeypatch):
    opened = []
    monkeypatch.setattr(
        renewal.webbrowser, "open", lambda url, new=0: opened.append(url) or True
    )
    dashboard = _login_dashboard()
    dashboard._show_expired(EXPIRED)
    dashboard.open_renew_url = types.MethodType(app.LoginWindow.open_renew_url, dashboard)
    dashboard.open_renew_url()
    assert opened == ["https://example.com/renew"]


# -- the dashboard banner --------------------------------------------------


def _dashboard_banner(licence):
    hero = FakeWidget()
    dashboard = types.SimpleNamespace(
        license_data=licence,
        _renew_url="",
        renew_frame=FakeWidget(),
        renew_lbl=FakeWidget(),
        renew_btn=FakeWidget(),
        hero_frame=hero,
        _tr=lambda key, **kwargs: i18n.translate("fr", key, **kwargs),
    )
    dashboard._refresh_renew_banner = types.MethodType(
        app.GlobalExamDashboard._refresh_renew_banner, dashboard
    )
    return dashboard


def test_the_dashboard_banner_shows_the_days_left_and_the_button():
    dashboard = _dashboard_banner(
        {"days_left": 4, "renew_url": "https://example.com/renew"}
    )
    dashboard._refresh_renew_banner()
    assert dashboard.renew_lbl.kwargs["text"] == (
        "Il vous reste 4 jours. Renouvelez pour continuer."
    )
    assert dashboard.renew_btn.packed
    assert dashboard.renew_frame.packed[0]["before"] is dashboard.hero_frame
    assert dashboard._renew_url == "https://example.com/renew"


def test_the_dashboard_banner_hides_above_five_days():
    dashboard = _dashboard_banner(
        {"days_left": 6, "renew_url": "https://example.com/renew"}
    )
    dashboard._refresh_renew_banner()
    assert dashboard.renew_frame.forgotten == 1
    assert dashboard.renew_frame.packed == []


def test_the_dashboard_banner_shows_the_owner_message_when_url_is_empty():
    dashboard = _dashboard_banner(
        {"days_left": 2, "renew_url": "", "renew_message": "Renouvelez par e-mail."}
    )
    dashboard._refresh_renew_banner()
    assert "Renouvelez par e-mail." in dashboard.renew_lbl.kwargs["text"]
    assert dashboard.renew_btn.forgotten == 1
    assert dashboard._renew_url == ""


def test_the_dashboard_renew_button_opens_the_url(monkeypatch):
    opened = []
    monkeypatch.setattr(
        renewal.webbrowser, "open", lambda url, new=0: opened.append(url) or True
    )
    dashboard = _dashboard_banner(
        {"days_left": 1, "renew_url": "https://example.com/renew"}
    )
    dashboard._refresh_renew_banner()
    dashboard.open_renew_url = types.MethodType(
        app.GlobalExamDashboard.open_renew_url, dashboard
    )
    dashboard.open_renew_url()
    assert opened == ["https://example.com/renew"]


# -- the owner panel -------------------------------------------------------


def test_the_owner_panel_saves_the_renewal_fields():
    calls = []

    class Client:
        def rpc(self, name, params):
            calls.append((name, dict(params)))
            return self

        def execute(self):
            return types.SimpleNamespace(data={"ok": True})

    dashboard = types.SimpleNamespace(
        _owner_renewal_dialog=lambda row: ("https://example.com/renew", "Message"),
        _owner_set_status=lambda *args: None,
    )
    captured = {}

    def fake_run_action(action, success_key, **kwargs):
        captured["success_key"] = success_key
        captured["kwargs"] = kwargs
        captured["result"] = action(Client())

    dashboard._owner_run_action = fake_run_action
    dashboard._owner_set_renewal = types.MethodType(
        app.GlobalExamDashboard._owner_set_renewal, dashboard
    )
    dashboard._owner_set_renewal(
        {"license_key": "KEY-A", "renew_url": "", "renew_message": ""}
    )
    assert captured["success_key"] == "owner.success.renewal_changed"
    assert captured["kwargs"] == {"key": "KEY-A"}
    assert calls == [
        (
            "admin_set_renewal",
            {
                "p_license_key": "KEY-A",
                "p_renew_url": "https://example.com/renew",
                "p_renew_message": "Message",
            },
        )
    ]


def test_the_owner_panel_refuses_a_bad_renewal_url():
    messages = []
    dashboard = types.SimpleNamespace(
        _owner_renewal_dialog=lambda row: ("javascript:alert(1)", ""),
        _owner_set_status=lambda text, role: messages.append((text, role)),
        _owner_run_action=lambda *args, **kwargs: pytest.fail("must not run"),
        _tr=lambda key, **kwargs: i18n.t(key, **kwargs),
    )
    dashboard._owner_set_renewal = types.MethodType(
        app.GlobalExamDashboard._owner_set_renewal, dashboard
    )
    dashboard._owner_set_renewal({"license_key": "KEY-A"})
    assert messages and messages[0][1] == "danger"
    assert messages[0][0] == i18n.t("owner.error.invalid_url")


def test_the_owner_helper_calls_admin_set_renewal():
    calls = []

    class Client:
        def rpc(self, name, params):
            calls.append((name, dict(params)))
            return self

        def execute(self):
            return types.SimpleNamespace(data={"ok": True, "license_key": "KEY-A"})

    result = owner.set_renewal(Client(), " KEY-A ", " https://example.com/r ", " Hi ")
    assert result["ok"] is True
    assert calls == [
        (
            "admin_set_renewal",
            {
                "p_license_key": "KEY-A",
                "p_renew_url": "https://example.com/r",
                "p_renew_message": "Hi",
            },
        )
    ]


# -- the migration ---------------------------------------------------------


def test_the_renewal_migration_adds_the_fields_and_keeps_the_old_files():
    sql = MIGRATION.read_text(encoding="utf-8")
    assert "add column if not exists renew_url text" in sql
    assert "add column if not exists renew_message text" in sql
    assert "create or replace function public.admin_set_renewal" in sql
    assert "create or replace function public.login_licence" in sql
    assert "create or replace function public.update_licence_heartbeat" in sql
    assert "create or replace function public.register_device" in sql
    assert "'renew_url', coalesce(v_renew_url, '')" in sql
    assert "'renew_message', coalesce(v_renew_message, '')" in sql
    assert "to service_role" in sql
    names = {path.name for path in MIGRATION.parent.glob("*.sql")}
    assert "20261215120000_lock_legacy_licences.sql" in names
    assert "20261215170000_plans_and_discount_codes.sql" in names
    assert "20261215190000_device_slots_and_approval_codes.sql" in names
    assert "20261215200000_owner_panel.sql" in names
