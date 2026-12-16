"""Regression tests for 3.7.6 dashboard items 22-26."""

import types
from datetime import timedelta

from client import app
from client.orbit import i18n, multi as multi_mode, multi_check, owner, plans, support
from client.tests.test_dashboard_build import FakeCtk, FakeWidget, _bind
from client.tests.test_design_b_multi import _design_dashboard


def test_22_startup_resets_stale_multi_session(monkeypatch, tmp_path):
    monkeypatch.setattr(
        multi_mode,
        "load_state",
        lambda base=None: {"enabled": True, "account_2_connected": True},
    )
    resets = []
    monkeypatch.setattr(multi_mode, "set_enabled", lambda value, base=None: resets.append(value))
    dashboard = _design_dashboard(monkeypatch, tmp_path, [])
    assert dashboard._multi_enabled is False
    assert dashboard._multi_account2_connected is False
    assert resets == [False]


def test_22_account2_engine_stopped_restarts_and_manual_restart_includes_account2():
    calls = []

    def restart(resume=False):
        calls.append(resume)
        return True

    dashboard = types.SimpleNamespace(
        _closed=False,
        _multi_enabled=True,
        _multi_account2_connected=True,
        _multi_bot=types.SimpleNamespace(running=True),
        _restart_multi_account_two=restart,
        _sync_action_buttons=lambda: calls.append("sync"),
        _refresh_history_window=lambda: None,
        append_log=lambda *args: None,
    )
    _bind(dashboard, "_multi_handle_event")
    dashboard._multi_handle_event(2, "engine_stopped", {"message": "dead"})
    assert calls == [True, "sync"]

    restarted = []
    bot = types.SimpleNamespace(
        running=False,
        engine_alive=True,
        request_restart=lambda: restarted.append("request"),
    )
    dashboard = types.SimpleNamespace(
        _closed=False,
        _multi_enabled=True,
        _multi_account2_connected=True,
        _multi_bot=bot,
        append_log=lambda *args: None,
    )
    dashboard._restart_multi_account_two = types.MethodType(
        app.GlobalExamDashboard._restart_multi_account_two, dashboard
    )
    assert dashboard._restart_multi_account_two(resume=True) is True
    assert restarted == ["request"]
    assert bot.resume_after_reconnect is True


def test_23_multi_self_test_repairs_and_copies_report(monkeypatch):
    calls = []

    class Label:
        def configure(self, **kwargs):
            calls.append(("label", kwargs.get("text", "")))

    dashboard = types.SimpleNamespace(
        _closed=False,
        _design_colors=app.ui.design_b_style(),
        multi_check_lbl=Label(),
        _refresh_multi_state=lambda: calls.append(("refresh", None)),
        append_log=lambda text: calls.append(("log", text)),
        clipboard_clear=lambda: calls.append(("clear", None)),
        clipboard_append=lambda text: calls.append(("copy", text)),
        update_idletasks=lambda: None,
    )
    for name in (
        "_multi_check_line",
        "_multi_report_from_checks",
        "_multi_check_done",
        "copy_multi_report",
        "run_multi_self_test",
    ):
        _bind(dashboard, name)
    dashboard._tr = lambda key, **kwargs: i18n.t(key, **kwargs)
    dashboard._multi_last_report = ""
    dashboard._multi_check_rows = []
    checks = [
        {
            "id": "browser_1",
            "ok": True,
            "label_key": "multi.check.browser",
            "params": {"account": 1, "browser": "Microsoft Edge"},
            "detail": "Microsoft Edge",
            "detail_key": "multi.check.detail.browser_ok",
            "detail_params": {"account": 1, "browser": "Microsoft Edge"},
        },
        {
            "id": "port_9223",
            "ok": False,
            "label_key": "multi.check.port",
            "params": {"port": 9223, "account": 2},
            "detail": "conflict",
            "detail_key": "multi.check.detail.port_conflict",
            "detail_params": {},
        },
    ]
    repaired = []
    statuses = [{"ok": False, "checks": checks}, {"ok": True, "checks": checks}]
    monkeypatch.setattr(multi_check, "run_multi_checks", lambda: statuses.pop(0))
    monkeypatch.setattr(multi_check, "repair_multi", lambda: repaired.append(True) or {"ok": True})
    result = dashboard.run_multi_self_test()
    assert repaired == [True]
    assert len(result) == 2
    report = dashboard._multi_last_report
    assert "[PASS]" in report and "[FAIL]" in report
    assert "Port 9223" in report
    assert any(item[0] == "label" and "[FAIL]" in item[1] for item in calls)
    assert dashboard.copy_multi_report() is True
    assert any(item[0] == "copy" and "[FAIL]" in item[1] for item in calls)


def test_24_analyzer_report_copy_and_save_without_click(monkeypatch, tmp_path):
    result = {
        "ok": False,
        "url": "https://exam.test/activity/1",
        "question_type": "QCM",
        "options": [
            {"index": 0, "text": "Option A", "is_right": True},
            {"index": 1, "text": "Option B", "is_right": False},
        ],
        "options_source": "props",
        "validation": {
            "found": True,
            "visible": True,
            "enabled": False,
            "disabled": True,
            "text": "Valider",
            "selector": "button.validate",
            "count": 1,
        },
        "selectors": {
            "saved": {"answer_option": ".option"},
            "matched": {
                "question_area": "main form",
                "validation": "button.validate",
                "options": [".option-a", ".option-b"],
            },
        },
        "missing": ["validation_disabled"],
    }
    copied = []
    dashboard = types.SimpleNamespace(
        append_log=lambda *args: None,
        clipboard_clear=lambda: None,
        clipboard_append=lambda text: copied.append(text),
        update_idletasks=lambda: None,
    )
    dashboard._tr = lambda key, **kwargs: i18n.t(key, **kwargs)
    for name in (
        "_format_analysis_report",
        "_analyze_page_done",
        "copy_analysis_report",
        "save_analysis_report",
    ):
        _bind(dashboard, name)
    dashboard._analysis_report_text = dashboard._format_analysis_report(result)
    text = dashboard._analysis_report_text
    assert "QCM" in text
    assert "Option A" in text and "Option B" in text
    assert "disabled" in text
    assert "main form" in text and "button.validate" in text
    assert "Valider is disabled" in text
    assert dashboard.copy_analysis_report() is True
    assert copied and copied[0] == text
    out = tmp_path / "analysis.txt"
    monkeypatch.setattr(
        app,
        "filedialog",
        types.SimpleNamespace(asksaveasfilename=lambda **kwargs: str(out)),
    )
    monkeypatch.setattr(app.tk_messagebox, "showinfo", lambda *args, **kwargs: None)
    assert dashboard.save_analysis_report() == str(out)
    assert out.read_text(encoding="utf-8").strip() == text
    # The backend report must never invoke click, mouse, keyboard or navigation.
    source = __import__("pathlib").Path("client/orbit/analyzer.py").read_text(encoding="utf-8")
    for forbidden in (".click(", "mouse.", "keyboard.", ".goto(", ".type("):
        assert forbidden not in source


def test_25_support_page_shows_ticket_status_reply_and_dates():
    class Label:
        def __init__(self):
            self.kwargs = {}

        def configure(self, **kwargs):
            self.kwargs.update(kwargs)

    dashboard = types.SimpleNamespace(_support_report_colors=app.ui.dashboard_style("light"))
    dashboard._tr = lambda key, **kwargs: i18n.t(key, **kwargs)
    for name in ("_support_tickets_text", "_support_tickets_done"):
        _bind(dashboard, name)
    result = {
        "ok": True,
        "tickets": [
            {
                "ticket_number": 14,
                "status": "closed",
                "owner_reply": "Fixed in 3.7.6",
                "created_at": "2026-12-15T10:00:00Z",
                "closed_at": "2026-12-16T12:30:00Z",
            }
        ],
    }
    text = dashboard._support_tickets_text(result)
    assert "#14" in text
    assert "closed" in text
    assert "Fixed in 3.7.6" in text
    assert "2026-12-15" in text and "2026-12-16" in text
    label = Label()
    dashboard._support_tickets_lbl = label
    dashboard._support_tickets_done(result)
    assert "#14" in label.kwargs["text"]
    assert "Fixed in 3.7.6" in label.kwargs["text"]


def test_25_client_accepts_sql_tickets_key_and_owner_overwrite_flag():
    class Result:
        data = {
            "ok": True,
            "tickets": [
                {
                    "ticket_number": 3,
                    "status": "open",
                    "owner_reply": "",
                    "created_at": "2026-12-15T10:00:00Z",
                }
            ],
        }

    class Client:
        def __init__(self):
            self.calls = []

        def rpc(self, name, params):
            self.calls.append((name, dict(params)))
            return self

        def execute(self):
            return Result()

    client = Client()
    result = support.list_my_tickets(client, username="alice", license_key="K", hwid="H")
    assert result["ok"] is True
    assert result["rows"][0]["ticket_number"] == 3

    class OwnerClient:
        def __init__(self):
            self.calls = []

        def rpc(self, name, params):
            self.calls.append((name, dict(params)))
            return self

        def execute(self):
            return type("Result", (), {"data": {"ok": True}})()

    owner_client = OwnerClient()
    owner.decide_account(owner_client, 7, "approved", overwrite=True)
    assert owner_client.calls[0][0] == "decide_account"
    assert owner_client.calls[0][1]["p_overwrite"] is True


def test_26_owner_expiring_count_filter_and_extend_buttons(monkeypatch):
    today = plans.today_date()
    soon = (today + timedelta(days=3)).isoformat()
    later = (today + timedelta(days=30)).isoformat()
    rows = [
        {
            "license_key": "SOON",
            "username": "alice",
            "plan": "week",
            "end_date": soon,
            "status": "active",
        },
        {
            "license_key": "LATER",
            "username": "bob",
            "plan": "month",
            "end_date": later,
            "status": "active",
        },
    ]
    monkeypatch.setattr(app, "ctk", FakeCtk)
    dashboard = types.SimpleNamespace(
        _owner_colors=app.ui.dashboard_style("light"),
        _owner_licences_box=FakeWidget(),
        _owner_licence_cards=[],
        _owner_licence_filter_cards=[],
        _owner_licence_filter="all",
        _owner_licence_rows=rows,
        _owner_can_admin=True,
        _tr=lambda key, **kwargs: i18n.t(key, **kwargs),
        append_log=lambda *args: None,
    )
    calls = []

    def action_button(parent, key, command, role="outline"):
        button = FakeWidget()
        button.kwargs["text"] = i18n.t(key)
        button.kwargs["command"] = command
        calls.append(("button", key, command))
        return button

    for name in ("_owner_extend_licence", "_owner_change_plan", "_owner_set_device_slots", "_owner_set_renewal", "_owner_block_licence"):
        setattr(dashboard, name, lambda *args, **kwargs: None)
    dashboard._owner_action_button = action_button
    for name in (
        "_owner_is_expiring_soon",
        "_owner_set_licence_filter",
        "_owner_extend_licence_days",
        "_owner_plan_label",
        "_owner_status_label",
        "_owner_clear_cards",
        "_owner_render_licences",
    ):
        _bind(dashboard, name)
    dashboard._owner_render_licences(rows)
    assert len(dashboard._owner_licence_cards) == 2
    filter_texts = [
        widget.kwargs.get("text")
        for widget in dashboard._owner_licence_filter_cards
        if widget.kwargs.get("text")
    ]
    assert any("Expiring in 7 days: 1" in str(text) for text in filter_texts)
    assert any("Expiring in 7 days (1)" in str(text) for text in filter_texts)
    dashboard._owner_set_licence_filter("expiring")
    assert len(dashboard._owner_licence_cards) == 1
    keys = [item[1] for item in calls if item[0] == "button"]
    assert "owner.action.extend_7" in keys and "owner.action.extend_30" in keys

    actions = []
    dashboard._owner_run_action = lambda action, success_key, **kwargs: actions.append(
        (action, success_key)
    )
    monkeypatch.setattr(owner, "extend_licence", lambda client, key, end: {"ok": True})
    end_7 = dashboard._owner_extend_licence_days(rows[0], 7)
    end_30 = dashboard._owner_extend_licence_days(rows[0], 30)
    assert end_7 == (plans.parse_date(soon) + timedelta(days=7)).isoformat()
    assert end_30 == (plans.parse_date(soon) + timedelta(days=30)).isoformat()
    assert len(actions) == 2
    assert actions[0][1] == "owner.success.extended"
    actions[0][0](object())
    actions[1][0](object())
