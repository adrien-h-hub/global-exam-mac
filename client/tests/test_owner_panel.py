import json
from pathlib import Path

import pytest

from client import app
from client.orbit import i18n, owner, plans
from scripts import licence_admin

from client.tests.test_dashboard_build import FakeWidget, _dialog_dashboard, _bind


@pytest.fixture(autouse=True)
def restore_language():
    previous = i18n.get_language()
    yield
    i18n.set_language(previous)


class Result:
    def __init__(self, data):
        self.data = data


class FakeRpc:
    def __init__(self, client, name, params):
        self.client = client
        self.name = name
        self.params = params

    def execute(self):
        self.client.calls.append((self.name, dict(self.params)))
        if isinstance(self.client.response, Exception):
            raise self.client.response
        return Result(self.client.response)


class FakeClient:
    def __init__(self, response=None):
        self.response = response
        self.calls = []

    def rpc(self, name, params):
        return FakeRpc(self, name, params)


OWNER_METHODS = (
    "_is_owner_account",
    "_owner_plan_label",
    "_owner_status_label",
    "_owner_set_status",
    "_owner_error_text",
    "open_owner_panel",
    "_close_owner_panel",
    "_owner_cancel_refresh",
    "_owner_schedule_refresh",
    "_owner_refresh_tick",
    "_owner_refresh_async",
    "_owner_refresh_finished",
    "_owner_clear_cards",
    "_owner_render_requests",
    "_owner_action_button",
    "_owner_render_licences",
    "_owner_render_tickets",
    "_owner_close_ticket",
    "_owner_action_done",
    "_owner_run_action",
    "_owner_accept_request",
    "_owner_refuse_request",
    "_owner_block_licence",
    "_owner_unblock_licence",
    "_owner_extend_licence",
    "_owner_change_plan",
    "_owner_set_device_slots",
    "_owner_set_renewal",
)


def _owner_dashboard(monkeypatch):
    dashboard = _dialog_dashboard(monkeypatch)
    dashboard.license_data = {"is_owner": True}
    dashboard._closed = False
    dashboard._owner_window = FakeWidget()
    dashboard._owner_colors = app.ui.dashboard_style("light")
    dashboard._owner_status_lbl = FakeWidget()
    dashboard._owner_can_admin = True
    dashboard._owner_admin_client = object()
    dashboard._owner_refreshing = False
    dashboard._owner_refresh_job = None
    dashboard._owner_request_cards = []
    dashboard._owner_licence_cards = []
    dashboard._owner_ticket_cards = []
    dashboard._owner_tickets_box = FakeWidget()
    dashboard._owner_prompt_window = None
    dashboard._owner_confirm_window = None
    for name in OWNER_METHODS:
        _bind(dashboard, name)
    dashboard._owner_refresh_async = lambda: None
    dashboard._owner_schedule_refresh = lambda: None
    return dashboard


def _sync_action(dashboard):
    def run(action, success_key, **kwargs):
        result = action(dashboard._owner_admin_client)
        app.GlobalExamDashboard._owner_action_done(
            dashboard, result, success_key, kwargs
        )

    dashboard._owner_run_action = run


def test_owner_flag_only_accepts_server_boolean_true():
    assert plans.is_owner({"is_owner": True}) is True
    assert plans.is_owner({"is_owner": False}) is False
    assert plans.is_owner({"is_owner": "true"}) is False
    assert plans.is_owner({}) is False
    assert plans.is_owner(None) is False


def test_owner_panel_is_hidden_for_normal_licence(monkeypatch):
    dashboard = _dialog_dashboard(monkeypatch)
    dashboard.license_data = {}
    dashboard._closed = False
    for name in (
        "_is_owner_account",
        "open_owner_panel",
        "_owner_set_status",
        "_owner_error_text",
    ):
        _bind(dashboard, name)
    opened = []
    dashboard._open_dialog = lambda *args, **kwargs: opened.append(args)
    app.GlobalExamDashboard.open_owner_panel(dashboard)
    assert opened == []
    assert getattr(dashboard, "_owner_window", None) is None
    assert dashboard._is_owner_account() is False


def test_owner_panel_missing_key_stays_read_only(monkeypatch):
    dashboard = _owner_dashboard(monkeypatch)
    monkeypatch.setattr(
        app,
        "load_secrets",
        lambda: ({"SUPABASE_URL": "https://project.supabase.co"}, None),
    )
    monkeypatch.setattr(
        app.owner,
        "load_owner_credentials",
        lambda **kwargs: (
            "https://project.supabase.co",
            "",
            "/tmp/orbit/owner_key.json",
        ),
    )
    dashboard._owner_window = None
    app.GlobalExamDashboard.open_owner_panel(dashboard)
    assert dashboard._owner_can_admin is False
    assert "/tmp/orbit/owner_key.json" in dashboard._owner_status_lbl.kwargs["text"]
    # Only the dialog footer buttons exist; rows stay read-only.
    assert len(dashboard._themed_buttons) == 2
    assert "owner.key_missing" not in dashboard._owner_status_lbl.kwargs["text"]


def test_owner_panel_renders_pending_requests_and_licences(monkeypatch):
    dashboard = _owner_dashboard(monkeypatch)
    monkeypatch.setattr(
        app,
        "load_secrets",
        lambda: ({"SUPABASE_URL": "https://project.supabase.co"}, None),
    )
    monkeypatch.setattr(
        app.owner,
        "load_owner_credentials",
        lambda **kwargs: (
            "https://project.supabase.co",
            "sb_secret_test_owner_key",
            "/tmp/orbit/owner_key.json",
        ),
    )
    monkeypatch.setattr(
        app.owner, "create_owner_client", lambda url, key: object()
    )
    dashboard._owner_window = None
    app.GlobalExamDashboard.open_owner_panel(dashboard)
    assert dashboard._owner_can_admin is True
    requests_result = {
        "ok": True,
        "rows": [
            {
                "id": 2,
                "username": "alice",
                "email": "alice@example.com",
                "license_key": "KEY-A",
                "desired_plan": "month",
                "message": "Hello",
                "created_at": "2026-12-15T10:00:00Z",
                "status": "pending",
            },
            {
                "id": 1,
                "username": "old",
                "status": "refused",
            },
        ],
    }
    licences_result = {
        "ok": True,
        "rows": [
            {
                "license_key": "KEY-A",
                "app_username": "alice",
                "plan": "month",
                "end_date": "2027-01-14",
                "status": "active",
                "device_limit": 2,
                "devices": [{"hwid": "ABCDEF1234567890ABCDEF", "status": "active"}],
            }
        ],
    }
    app.GlobalExamDashboard._owner_refresh_finished(
        dashboard, requests_result, licences_result
    )
    assert len(dashboard._owner_request_cards) == 1
    assert len(dashboard._owner_licence_cards) == 1
    assert dashboard._owner_request_rows == requests_result["rows"]
    assert dashboard._owner_licence_rows == licences_result["rows"]


def test_owner_accept_and_refuse_call_decide_account(monkeypatch):
    dashboard = _owner_dashboard(monkeypatch)
    _sync_action(dashboard)
    calls = []

    def fake_decide(client, request_id, decision, **kwargs):
        calls.append((request_id, decision, kwargs))
        return {"ok": True}

    monkeypatch.setattr(app.owner, "decide_account", fake_decide)
    dashboard._owner_confirm = lambda *args: True
    app.GlobalExamDashboard._owner_accept_request(
        dashboard,
        {
            "id": 7,
            "username": "alice",
            "license_key": "KEY-A",
            "desired_plan": "exam",
        },
    )
    assert calls == [
        (7, "approved", {"license_key": "KEY-A", "plan": "exam"})
    ]
    assert dashboard._owner_status_lbl.kwargs["text"] == i18n.t(
        "owner.success.accepted"
    )

    calls.clear()
    dashboard._owner_prompt = lambda *args, **kwargs: "Payment not received"
    app.GlobalExamDashboard._owner_refuse_request(
        dashboard, {"id": 8, "username": "bob"}
    )
    assert calls == [(8, "refused", {"note": "Payment not received"})]


def test_owner_licence_buttons_call_right_admin_rpcs(monkeypatch):
    dashboard = _owner_dashboard(monkeypatch)
    _sync_action(dashboard)
    calls = []

    def record(name, result=None):
        def handler(client, *args):
            calls.append((name, args))
            return result or {"ok": True}

        monkeypatch.setattr(app.owner, name, handler)

    record("set_licence_status")
    record("extend_licence")
    record("set_plan")
    record("set_device_limit")
    dashboard._owner_confirm = lambda *args: True

    row = {"license_key": "KEY-A", "app_username": "alice", "plan": "week"}
    app.GlobalExamDashboard._owner_block_licence(dashboard, row)
    app.GlobalExamDashboard._owner_unblock_licence(dashboard, row)

    dashboard._owner_prompt = lambda *args, **kwargs: "2027-02-28"
    app.GlobalExamDashboard._owner_extend_licence(dashboard, row)

    dashboard._owner_prompt = lambda *args, **kwargs: "exam"
    app.GlobalExamDashboard._owner_change_plan(dashboard, row)

    dashboard._owner_prompt = lambda *args, **kwargs: "3"
    app.GlobalExamDashboard._owner_set_device_slots(dashboard, row)

    assert calls == [
        ("set_licence_status", ("KEY-A", "blocked")),
        ("set_licence_status", ("KEY-A", "active")),
        ("extend_licence", ("KEY-A", "2027-02-28")),
        ("set_plan", ("KEY-A", "exam")),
        ("set_device_limit", ("KEY-A", 3)),
    ]

    calls.clear()
    dashboard._owner_prompt = lambda *args, **kwargs: "6"
    app.GlobalExamDashboard._owner_set_device_slots(dashboard, row)
    assert calls == []
    assert dashboard._owner_status_lbl.kwargs["text"] == i18n.t(
        "owner.error.invalid_slots"
    )


@pytest.mark.parametrize(
    "error, expected_key",
    [
        ("not_found", "owner.error.not_found"),
        ("already_decided", "owner.error.already_decided"),
        ("backend_refused", None),
    ],
)
def test_owner_refused_action_shows_server_error(
    monkeypatch, error, expected_key
):
    dashboard = _owner_dashboard(monkeypatch)
    _sync_action(dashboard)
    dashboard._owner_confirm = lambda *args: True
    monkeypatch.setattr(
        app.owner,
        "decide_account",
        lambda *args, **kwargs: {"ok": False, "error": error},
    )
    app.GlobalExamDashboard._owner_accept_request(
        dashboard, {"id": 3, "username": "alice"}
    )
    expected = (
        i18n.t(expected_key) if expected_key is not None else error
    )
    assert dashboard._owner_status_lbl.kwargs["text"] == expected


def test_owner_refresh_timer_repeats_every_minute(monkeypatch):
    dashboard = _dialog_dashboard(monkeypatch)
    dashboard._owner_window = FakeWidget()
    dashboard._owner_can_admin = True
    dashboard._owner_refresh_job = None
    dashboard._owner_refreshing = False
    scheduled = []
    cancelled = []
    refreshed = []

    def after(delay, callback, *args):
        scheduled.append((delay, callback))
        return len(scheduled)

    def after_cancel(job):
        cancelled.append(job)

    dashboard.after = after
    dashboard.after_cancel = after_cancel
    dashboard._owner_refresh_async = lambda: refreshed.append(True)
    for name in ("_owner_cancel_refresh", "_owner_schedule_refresh", "_owner_refresh_tick"):
        _bind(dashboard, name)

    app.GlobalExamDashboard._owner_schedule_refresh(dashboard)
    assert scheduled[0][0] == 60000
    scheduled[0][1]()
    assert refreshed == [True]
    assert len(scheduled) == 2
    assert scheduled[1][0] == 60000
    dashboard._owner_refresh_job = 99
    app.GlobalExamDashboard._owner_cancel_refresh(dashboard)
    assert cancelled == [99]
    app.GlobalExamDashboard._close_owner_panel(dashboard)
    assert dashboard._owner_window is None


def test_owner_rpc_helpers_and_errors():
    client = FakeClient({"ok": True, "license_key": "KEY-A"})
    result = owner.set_licence_status(client, "KEY-A", "blocked")
    assert result["ok"] is True
    assert client.calls == [
        (
            "admin_set_licence_status",
            {"p_license_key": "KEY-A", "p_status": "blocked"},
        )
    ]

    listing = FakeClient([{"license_key": "KEY-A"}])
    rows = owner.list_licences(listing)
    assert rows["ok"] is True
    assert rows["rows"] == [{"license_key": "KEY-A"}]

    failing = FakeClient(RuntimeError("server said no"))
    failure = owner.list_account_requests(failing)
    assert failure["ok"] is False
    assert failure["error"] == "request_failed"
    assert "server said no" in failure["detail"]


def test_owner_key_loader_uses_file_or_environment_and_ignores_bundled_key(tmp_path):
    key_file = tmp_path / "owner_key.json"
    key_file.write_text(
        json.dumps(
            {
                "SUPABASE_URL": "https://file.supabase.co",
                "SUPABASE_SERVICE_ROLE_KEY": "sb_secret_file_key",
            }
        ),
        encoding="utf-8",
    )
    url, key, path = owner.load_owner_credentials(
        env={},
        data_dir=tmp_path,
        app_secrets={"SUPABASE_URL": "https://bundled.supabase.co"},
    )
    assert (url, key, path) == (
        "https://file.supabase.co",
        "sb_secret_file_key",
        str(key_file),
    )

    env_url, env_key, _ = owner.load_owner_credentials(
        env={
            "SUPABASE_URL": "https://env.supabase.co",
            "SUPABASE_SERVICE_ROLE_KEY": "sb_secret_env_key",
        },
        data_dir=tmp_path / "empty",
        app_secrets={"SUPABASE_URL": "https://bundled.supabase.co"},
    )
    assert (env_url, env_key) == ("https://env.supabase.co", "sb_secret_env_key")

    url, key, path = owner.load_owner_credentials(
        env={},
        data_dir=tmp_path / "empty",
        app_secrets={
            "SUPABASE_URL": "https://bundled.supabase.co",
            "SUPABASE_KEY": "publishable-key",
        },
    )
    assert url == "https://bundled.supabase.co"
    assert key == ""
    assert path.endswith("owner_key.json")
    assert owner.owner_credentials_ready(url, key) is False


def test_owner_panel_renders_tickets_newest_first_and_closes_with_reply(monkeypatch):
    dashboard = _owner_dashboard(monkeypatch)
    _sync_action(dashboard)
    tickets_result = {
        "ok": True,
        "rows": [
            {
                "ticket_number": 1234,
                "app_username": "alice",
                "app_version": "3.7.0",
                "os": "macOS 15.1",
                "description": "Écran bloqué",
                "masked_report": {
                    "report_text": "App version: 3.7.0",
                    "settings": {"license_key": "***"},
                    "log_tail": ["line 1", "line 2"],
                },
                "status": "new",
                "owner_reply": "",
                "created_at": "2026-12-15T12:00:00Z",
            },
            {
                "ticket_number": 1200,
                "app_username": "bob",
                "app_version": "3.6.0",
                "os": "Windows 11",
                "description": "Old ticket",
                "masked_report": "Old masked report",
                "status": "closed",
                "owner_reply": "Done",
                "created_at": "2026-12-14T09:00:00Z",
            },
        ],
    }
    labels = []

    class RecordingLabel(FakeWidget):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            labels.append(self)

    from client.tests.test_dashboard_build import FakeCtk

    class TicketCtk(FakeCtk):
        CTkLabel = RecordingLabel

    monkeypatch.setattr(app, "ctk", TicketCtk)
    app.GlobalExamDashboard._owner_refresh_finished(
        dashboard, {"ok": True, "rows": []}, {"ok": True, "rows": []}, tickets_result
    )
    assert dashboard._owner_ticket_rows == tickets_result["rows"]
    assert len(dashboard._owner_ticket_cards) == 2
    ticket_texts = [
        str(label.kwargs.get("text") or "")
        for label in labels
        if "#" in str(label.kwargs.get("text") or "")
    ]
    assert len(ticket_texts) == 2
    first_text = ticket_texts[0]
    assert "#1234" in first_text
    assert "3.7.0" in first_text
    assert "macOS 15.1" in first_text
    assert "Écran bloqué" in first_text
    assert "license_key" in first_text
    assert "***" in first_text
    assert "line 2" in first_text
    second_text = ticket_texts[1]
    assert "#1200" in second_text
    assert "Done" in second_text

    calls = []

    def fake_close(client, number, reply=""):
        calls.append((number, reply))
        return {"ok": True, "ticket_number": number, "status": "closed"}

    monkeypatch.setattr(app.owner, "close_support_ticket", fake_close)
    dashboard._owner_confirm = lambda *args: True
    reply_entry = FakeWidget()
    reply_entry.value = "Fixed in 3.7.2"
    app.GlobalExamDashboard._owner_close_ticket(
        dashboard, tickets_result["rows"][0], reply_entry
    )
    assert calls == [(1234, "Fixed in 3.7.2")]
    assert dashboard._owner_status_lbl.kwargs["text"] == i18n.t(
        "owner.success.ticket_closed"
    )


def test_owner_ticket_helpers_newest_first_and_rpc_params():
    rows = [
        {"ticket_number": 1, "created_at": "2026-12-14T10:00:00Z"},
        {"ticket_number": 4, "created_at": "2026-12-15T10:00:00Z"},
        {"ticket_number": 3, "created_at": "2026-12-15T10:00:00Z"},
    ]
    assert [row["ticket_number"] for row in owner.newest_tickets(rows)] == [
        4,
        3,
        1,
    ]
    assert owner.ticket_report_preview(
        {"report_text": "Summary", "settings": {"license_key": "***"}}
    ).startswith("Summary")
    assert owner.ticket_report_preview(None) == ""

    client = FakeClient({"ok": True})
    result = owner.close_support_ticket(client, 1234, "  Fixed  ")
    assert result["ok"] is True
    assert client.calls == [
        (
            "admin_close_support_ticket",
            {"p_ticket_number": 1234, "p_reply": "Fixed"},
        )
    ]
    listing = FakeClient([{"ticket_number": 1234}])
    rows = owner.list_support_tickets(listing)
    assert rows["ok"] is True
    assert rows["rows"] == [{"ticket_number": 1234}]
    assert listing.calls == [("admin_list_support_tickets", {})]
    invalid = owner.close_support_ticket(client, "abc")
    assert invalid == {"ok": False, "error": "invalid"}


def test_owner_helpers_filter_pending_and_list_devices():
    rows = [
        {"id": 1, "status": "pending", "created_at": "2026-12-14"},
        {"id": 2, "status": "refused", "created_at": "2026-12-15"},
        {"id": 3, "status": "pending", "created_at": "2026-12-15"},
    ]
    pending = owner.pending_requests(rows)
    assert [row["id"] for row in pending] == [3, 1]

    long_hwid = "ABCDEF1234567890ABCDEF"
    row = {
        "devices": [
            {"hwid": long_hwid, "status": "active"},
            {"hwid": "SHORT", "status": "idle"},
        ],
        "device_limit": 3,
    }
    devices = owner.licence_devices(row)
    assert devices == ["ABCDEF12...ABCDEF (active)", "SHORT (idle)"]
    assert owner.licence_devices({"hwid": "SINGLE"}) == ["SINGLE"]
    assert owner.licence_devices({}) == []


def test_owner_migration_adds_flag_and_owner_only_admin_rpcs():
    sql = Path("supabase/migrations/20261215200000_owner_panel.sql").read_text(
        encoding="utf-8"
    )
    assert "add column if not exists is_owner boolean not null default false" in sql
    assert "'is_owner', coalesce(v_is_owner, false)" in sql
    assert "'is_owner', coalesce(v_row.is_owner, false)" in sql
    assert "'is_owner', coalesce(l.is_owner, false)" in sql
    assert "create or replace function public.admin_set_plan" in sql
    assert "create or replace function public.admin_set_device_limit" in sql
    assert "v_limit < 1 or v_limit > 5" in sql
    assert "from public.licence_devices d" in sql
    assert "create or replace function public.register_device" in sql
    assert "device_not_registered" in sql
    role = "service_" + "role"
    assert f"grant execute on function public.admin_set_plan(text, text)\n    to {role};" in sql
    assert f"grant execute on function public.admin_list_licences()\n    to {role};" in sql
    assert "grant execute on function public.login_licence(text, text, text, text[])" in sql


def test_admin_script_has_plan_and_device_slot_commands():
    args = licence_admin.parse_args(
        ["set-plan", "--license-key", "KEY-A", "--plan", "exam"]
    )
    assert licence_admin.build_rpc(args) == (
        "admin_set_plan",
        {"p_license_key": "KEY-A", "p_plan": "exam"},
    )
    args = licence_admin.parse_args(
        ["set-device-slots", "--license-key", "KEY-A", "--limit", "4"]
    )
    assert licence_admin.build_rpc(args) == (
        "admin_set_device_limit",
        {"p_license_key": "KEY-A", "p_device_limit": 4},
    )
    args = licence_admin.parse_args(
        ["set-device-slots", "--license-key", "KEY-A", "--limit", "0"]
    )
    with pytest.raises(licence_admin.AdminError):
        licence_admin.build_rpc(args)
