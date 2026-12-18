"""Tests for Oeil de garde, planner catch-up and hidden support diagnostics."""

import asyncio
from datetime import datetime
import types

import pytest

from client import app
from client.orbit import discord_alert, engine, globalexam, guard, i18n, planner, support
from client.tests.test_cadran import _cadran_dashboard, _patch_widgets
from client.tests.test_dashboard_build import FakeWidget


@pytest.fixture(autouse=True)
def restore_language():
    previous = i18n.get_language()
    yield
    i18n.set_language(previous)


async def _no_sleep(_seconds):
    await asyncio.sleep(0)


# -- Oeil de garde pure logic ------------------------------------------------

def test_guard_trips_once_on_logged_out_popup_and_stuck():
    watch = guard.GuardWatch()
    alert = watch.observe(
        now=10, url="https://general.global-exam.com/login", logged_out=True
    )
    assert alert["reason"] == guard.LOGGED_OUT
    assert alert["action"] == "reconnect"
    # A second observation returns the same alert, not a chain of alerts.
    again = watch.observe(now=11, url="https://general.global-exam.com/login", logged_out=True)
    assert again == alert
    watch.reset()
    assert watch.alert is None

    popup = watch.observe(
        now=20,
        url="https://general.global-exam.com/activity/1/content/2",
        popup={"text": "Cookie consent"},
    )
    assert popup["reason"] == guard.UNKNOWN_POPUP
    assert popup["action"] == "close"
    assert "Cookie consent" in popup["detail"]

    watch.reset()
    sig = guard.page_signature(
        "https://general.global-exam.com/activity/1/content/2?utm=1", 42, 3
    )
    assert sig == guard.page_signature(
        "https://general.global-exam.com/activity/1/content/2#top", 42, 3
    )
    assert watch.observe(now=100, signature=sig) is None
    assert watch.observe(now=399, signature=sig) is None
    stuck = watch.observe(now=400, signature=sig)
    assert stuck["reason"] == guard.STUCK
    assert stuck["action"] == "retry"
    assert guard.action_for("nonsense") == "retry"


# -- GlobalExam page checks --------------------------------------------------

class _ScriptPage:
    def __init__(self, url="", result=None, press_error=False):
        self.url = url
        self.result = result
        self.pressed = []
        self.press_error = press_error
        self.keyboard = types.SimpleNamespace(press=self._press)

    async def _press(self, key):
        if self.press_error:
            raise RuntimeError("keyboard unavailable")
        self.pressed.append(key)

    async def evaluate(self, script, *args, **kwargs):
        return self.result


def test_globalexam_detects_login_form_unknown_popup_and_dismisses():
    login = _ScriptPage(url="https://general.global-exam.com/login")
    assert asyncio.run(globalexam.looks_logged_out(login)) is True
    assert asyncio.run(globalexam.looks_logged_out(_ScriptPage(url="https://general.global-exam.com/levels/content", result=True))) is True
    assert asyncio.run(globalexam.looks_logged_out(_ScriptPage(url="https://general.global-exam.com/levels/content", result=False))) is False

    popup_page = _ScriptPage(result={"unknown": True, "selector": '[role="dialog"]', "text": "Accept cookies"})
    popup = asyncio.run(globalexam.detect_unknown_popup(popup_page))
    assert popup == {"selector": '[role="dialog"]', "text": "Accept cookies"}
    assert asyncio.run(globalexam.detect_unknown_popup(_ScriptPage(result={"unknown": False}))) is None

    closed_page = _ScriptPage(result={"closed": True, "label": "Accept"})
    logs = []
    assert asyncio.run(
        globalexam.dismiss_unknown_popup(closed_page, log=logs.append, sleep=_no_sleep)
    ) is True
    assert any("Accept" in line for line in logs)

    escape_page = _ScriptPage(result={"closed": False})
    logs = []
    assert asyncio.run(
        globalexam.dismiss_unknown_popup(escape_page, log=logs.append, sleep=_no_sleep)
    ) is True
    assert escape_page.pressed == ["Escape"]
    assert any("Escape" in line for line in logs)


# -- Engine guard integration ------------------------------------------------

def _guard_bot():
    bot = object.__new__(engine.BotController)
    bot.page = types.SimpleNamespace(url="https://general.global-exam.com/activity/1/content/2")
    bot.current_props = {}
    bot.current_question = 0
    bot.guard = guard.GuardWatch()
    bot.guard_alert = None
    bot.guard_dismiss_popup = False
    bot.running = True
    events = []
    logs = []
    statuses = []
    bot._emit_event = lambda name, payload=None: events.append((name, payload))
    bot.log = logs.append
    bot.set_status = statuses.append
    return bot, events, logs, statuses


def test_engine_guard_observe_and_alert_stops_batch_once(monkeypatch):
    async def logged_out(_page):
        return True

    async def no_popup(_page):
        return None

    monkeypatch.setattr(globalexam, "looks_logged_out", logged_out)
    monkeypatch.setattr(globalexam, "detect_unknown_popup", no_popup)
    bot, events, logs, statuses = _guard_bot()
    alert = asyncio.run(bot._guard_observe())
    assert alert["reason"] == guard.LOGGED_OUT
    assert alert["action"] == "reconnect"
    bot._handle_guard_alert(alert)
    assert bot.running is False
    assert bot.guard_alert["action"] == "reconnect"
    assert events and events[0][0] == "guard_alert"
    assert events[0][1]["reason"] == guard.LOGGED_OUT
    assert logs == [i18n.t("guard.log.logged_out")]
    assert statuses == [i18n.t("guard.status.logged_out")]
    # The same alert does not emit a second event until the user acts.
    asyncio.run(bot._guard_observe())
    assert len(events) == 1
    bot.reset_guard()
    assert bot.guard_alert is None

    async def not_logged_out(_page):
        return False

    async def popup(_page):
        return {"text": "Unknown modal", "selector": '[role="dialog"]'}

    monkeypatch.setattr(globalexam, "looks_logged_out", not_logged_out)
    monkeypatch.setattr(globalexam, "detect_unknown_popup", popup)
    bot2, events2, logs2, _ = _guard_bot()
    alert2 = asyncio.run(bot2._guard_observe())
    assert alert2["reason"] == guard.UNKNOWN_POPUP
    assert alert2["action"] == "close"
    bot2._handle_guard_alert(alert2)
    assert bot2.guard_alert["action"] == "close"
    assert logs2 == [i18n.t("guard.log.unknown_popup")]


# -- Cadran guard card -------------------------------------------------------

def test_cadran_guard_card_shows_one_action_and_resumes(monkeypatch):
    _patch_widgets(monkeypatch)
    i18n.set_language("en")
    dashboard = _cadran_dashboard()
    dashboard._cadran_mount()
    assert dashboard._cadran_guard_card.manager == ""

    dashboard._cadran_guard_event({"reason": "logged_out"})
    assert dashboard._cadran_guard_alert["reason"] == "logged_out"
    assert dashboard._cadran_guard_title.kwargs["text"] == i18n.t("cadran.guard.logged_out.title")
    assert dashboard._cadran_guard_btn._text == i18n.t("cadran.guard.logged_out.action")
    # One card only: a second sign replaces the same card.
    dashboard._cadran_guard_event({"reason": "unknown_popup"})
    assert dashboard._cadran_guard_title.kwargs["text"] == i18n.t("cadran.guard.unknown_popup.title")
    assert dashboard._cadran_guard_btn._text == i18n.t("cadran.guard.unknown_popup.action")

    started = []
    dashboard._start_batch_now = lambda: started.append(True)
    dashboard.bot.browser_ready = True
    dashboard.bot.engine_alive = True
    dashboard.bot.guard_dismiss_popup = False
    reason = dashboard._cadran_guard_action()
    assert reason == "unknown_popup"
    assert dashboard.bot.guard_dismiss_popup is True
    assert started == [True]
    assert getattr(dashboard, "_cadran_guard_alert", None) is None
    assert dashboard._cadran_guard_card.manager == ""

    # Restart when the engine is gone; wait for the browser before resuming.
    dashboard.bot.browser_ready = False
    dashboard.bot.engine_alive = False
    restarts = []
    dashboard.restart_engine = lambda: restarts.append(True)
    dashboard._cadran_guard_event({"reason": "stuck"})
    assert dashboard._cadran_guard_action() == "stuck"
    assert restarts == [True]
    assert getattr(dashboard, "_cadran_guard_waiting", False) is True

    # A signed-out page always restarts the engine to run the saved login,
    # even if the old browser still answers for a moment.
    dashboard.bot.browser_ready = True
    dashboard.bot.engine_alive = True
    restarts.clear()
    started.clear()
    dashboard._cadran_guard_event({"reason": "logged_out"})
    assert dashboard._cadran_guard_action() == "logged_out"
    assert restarts == [True]
    assert started == []
    assert getattr(dashboard, "_cadran_guard_waiting", False) is True


def test_app_guard_event_stops_batch_and_keeps_card_payload(monkeypatch):
    received = []
    notifications = []
    dashboard = types.SimpleNamespace(
        _closed=False,
        bot=types.SimpleNamespace(running=True),
        countdown_active=True,
        _cadran_guard_event=lambda payload: received.append(payload),
        _set_live_progress_state=lambda state: None,
        _sync_action_buttons=lambda: None,
        _refresh_next_step=lambda: None,
        _send_notification=lambda *args, **kwargs: notifications.append((args, kwargs)),
        _tr=lambda key, **kwargs: i18n.t(key, **kwargs),
    )
    monkeypatch.setattr(app, "schedule_ui", lambda widget, callback, *args: callback(*args))
    payload = {"reason": "stuck", "action": "retry"}
    app.GlobalExamDashboard.on_engine_event(dashboard, "guard_alert", payload)
    assert dashboard.bot.running is False
    assert dashboard.countdown_active is False
    assert received == [payload]
    # A user on another tab or in the tray still gets a clickable notification.
    assert notifications == [
        (
            (i18n.t("cadran.guard.stuck.title"), i18n.t("cadran.guard.stuck.body")),
            {"action": "guard"},
        )
    ]


def test_app_guard_notification_uses_each_reason(monkeypatch):
    monkeypatch.setattr(app, "schedule_ui", lambda widget, callback, *args: callback(*args))
    for reason in ("logged_out", "stuck", "unknown_popup"):
        notifications = []
        dashboard = types.SimpleNamespace(
            _closed=False,
            bot=types.SimpleNamespace(running=True),
            countdown_active=True,
            _set_live_progress_state=lambda state: None,
            _sync_action_buttons=lambda: None,
            _refresh_next_step=lambda: None,
            _send_notification=lambda *args, **kwargs: notifications.append((args, kwargs)),
            _tr=lambda key, **kwargs: i18n.t(key, **kwargs),
        )
        app.GlobalExamDashboard.on_engine_event(
            dashboard, "guard_alert", {"reason": reason}
        )
        assert notifications == [
            (
                (
                    i18n.t("cadran.guard." + reason + ".title"),
                    i18n.t("cadran.guard." + reason + ".body"),
                ),
                {"action": "guard"},
            )
        ]


# -- Planner catch-up --------------------------------------------------------

def _missed_state():
    state = planner.normalise_state(
        {
            "deadline": "2026-12-20",
            "needed_minutes": 180,
            "slots": {
                "2": [{"start": "09:00", "end": "10:00"}],
                "3": [{"start": "09:00", "end": "11:00"}],
            },
        }
    )
    state = planner.set_enabled(state, True, now=datetime(2026, 12, 16, 8, 0))
    state, _, events, _ = planner.tick(
        state, now=datetime(2026, 12, 16, 11, 0), bot_running=False
    )
    assert any(item["type"] == "slot_missed" for item in events)
    return state


def test_planner_tick_offers_catchup_and_start_catchup_adds_slot_today():
    state = _missed_state()
    catchup = state["catchup"]
    assert catchup["count"] == 1
    assert catchup["minutes"] == 60
    assert state["sessions"][-1]["planned_minutes"] == 60

    new, entry = planner.start_catchup(state, now=datetime(2026, 12, 16, 11, 0))
    assert entry["date"] == "2026-12-16"
    assert entry["start"] == "11:00"
    assert entry["end"] == "12:00"
    assert new["catchup"] is None
    assert new["catchup_slots"][0]["id"] == entry["id"]
    # The one-off slot is now part of the real plan.
    plan = planner.calculate_plan(new, now=datetime(2026, 12, 16, 10, 30))
    dates = {day["date"] for day in plan["per_day"]}
    assert "2026-12-16" in dates
    slot_ids = {
        slot["id"] for day in plan["per_day"] for slot in day["slots"]
    }
    assert entry["id"] in slot_ids


def test_planner_move_catchup_uses_next_free_day_after_existing_slots():
    state = _missed_state()
    new, entry = planner.move_catchup(state, now=datetime(2026, 12, 16, 11, 0))
    assert entry["date"] == "2026-12-17"
    assert entry["start"] == "11:00"
    assert entry["end"] == "12:00"
    assert new["catchup"] is None
    assert new["catchup_slots"][0]["date"] == "2026-12-17"
    # Doing it again offers nothing because the offer was consumed.
    again, missing = planner.move_catchup(new, now=datetime(2026, 12, 16, 11, 0))
    assert missing is None
    assert again["catchup_slots"] == new["catchup_slots"]

    dismissed = planner.dismiss_catchup(state, now=datetime(2026, 12, 16, 11, 0))
    assert dismissed["catchup"] is None
    assert dismissed["catchup_slots"] == []


def test_planner_catchup_roundtrips_through_normalise_state():
    state = _missed_state()
    new, entry = planner.move_catchup(state, now=datetime(2026, 12, 16, 11, 0))
    loaded = planner.normalise_state(new)
    assert loaded["catchup"] is None
    assert loaded["catchup_slots"] == new["catchup_slots"]


def test_planner_catchup_ignores_missing_space_and_keeps_offer():
    state = _missed_state()
    state["deadline"] = "2026-12-16"
    new, entry = planner.move_catchup(state, now=datetime(2026, 12, 16, 11, 0))
    assert entry is None
    assert new["catchup"]["count"] == 1
    assert new["catchup_slots"] == []


def _empty_day_missed_state():
    state = planner.normalise_state(
        {
            "deadline": "2026-12-20",
            "needed_minutes": 60,
            "slots": {"2": [{"start": "09:00", "end": "10:00"}]},
        }
    )
    state = planner.set_enabled(state, True, now=datetime(2026, 12, 16, 8, 0))
    state, _, events, _ = planner.tick(
        state, now=datetime(2026, 12, 16, 11, 0), bot_running=False
    )
    assert any(item["type"] == "slot_missed" for item in events)
    return state


def _multi_missed_state():
    state = planner.normalise_state(
        {
            "deadline": "2026-12-20",
            "needed_minutes": 180,
            "slots": {
                "2": [
                    {"start": "09:00", "end": "10:00"},
                    {"start": "11:00", "end": "12:00"},
                ]
            },
        }
    )
    state = planner.set_enabled(state, True, now=datetime(2026, 12, 16, 8, 0))
    state, _, events, _ = planner.tick(
        state, now=datetime(2026, 12, 16, 12, 30), bot_running=False
    )
    assert any(item["type"] == "slot_missed" for item in events)
    assert state["catchup"]["count"] == 2
    assert state["catchup"]["minutes"] == 120
    return state


def test_planner_move_catchup_uses_an_empty_future_day():
    state = _empty_day_missed_state()
    new, entry = planner.move_catchup(state, now=datetime(2026, 12, 16, 11, 0))
    assert entry is not None
    assert entry["date"] == "2026-12-17"
    assert entry["start"] == "09:00"
    assert entry["end"] == "10:00"
    assert new["catchup"] is None
    assert new["catchup_slots"][0]["date"] == "2026-12-17"


def test_planner_catchup_places_every_missed_slot():
    state = _multi_missed_state()
    moved, entry = planner.move_catchup(state, now=datetime(2026, 12, 16, 12, 30))
    assert entry["count"] == 2
    assert [(item["date"], item["start"], item["end"]) for item in moved["catchup_slots"]] == [
        ("2026-12-17", "09:00", "10:00"),
        ("2026-12-17", "10:00", "11:00"),
    ]
    assert moved["catchup"] is None

    now_state, now_entry = planner.start_catchup(
        state, now=datetime(2026, 12, 16, 12, 30)
    )
    assert now_entry["count"] == 2
    assert [(item["start"], item["end"]) for item in now_state["catchup_slots"]] == [
        ("12:30", "13:30"),
        ("13:30", "14:30"),
    ]
    assert now_state["catchup"] is None


def test_planner_catchup_summary_counts_planned_and_finished_sessions():
    state = _multi_missed_state()
    moved, _entry = planner.move_catchup(state, now=datetime(2026, 12, 16, 12, 30))
    summary = planner.catchup_summary(moved)
    assert summary == {
        "planned": 2,
        "planned_minutes": 120,
        "done": 0,
        "done_minutes": 0.0,
    }
    moved["sessions"].append(
        {
            "id": moved["catchup_slots"][0]["id"],
            "date": "2026-12-17",
            "start": "09:00",
            "end": "10:00",
            "planned_minutes": 60,
            "actual_minutes": 42.0,
            "status": "completed",
            "at": 1.0,
        }
    )
    moved["sessions"].append(
        {
            "id": "catchup:cancelled",
            "date": "2026-12-17",
            "start": "10:00",
            "end": "11:00",
            "planned_minutes": 60,
            "actual_minutes": 0.0,
            "status": "cancelled",
            "at": 2.0,
        }
    )
    summary = planner.catchup_summary(moved)
    assert summary == {
        "planned": 1,
        "planned_minutes": 60,
        "done": 1,
        "done_minutes": 42.0,
    }


# -- Cadran planner catch-up UI ---------------------------------------------

class _FixedDateTime(datetime):
    @classmethod
    def now(cls, tz=None):
        return datetime(2026, 12, 16, 11, 0)


def test_cadran_catchup_card_buttons_update_planner_state(monkeypatch):
    _patch_widgets(monkeypatch)
    i18n.set_language("en")
    monkeypatch.setattr(app.cadran_ui, "datetime", _FixedDateTime)
    saved = []
    monkeypatch.setattr(
        app.cadran_ui.planner, "save_state", lambda *args: saved.append(args[1])
    )
    monkeypatch.setattr(app.cadran_ui.planner, "load_state", lambda *args: None)
    dashboard = _cadran_dashboard()
    dashboard._planner_state = _missed_state()
    dashboard._cadran_mount()
    dashboard._cadran_show_tab("planner", animate=False)
    dashboard._cadran_refresh_planner(animate=False)
    assert dashboard._cadran_catchup_card.manager == "pack"
    assert "60" in dashboard._cadran_catchup_body.kwargs["text"] or "1 h" in dashboard._cadran_catchup_body.kwargs["text"]
    assert dashboard._cadran_catchup_now_btn._text == i18n.t("cadran.catchup.now")

    assert dashboard._cadran_catchup_move() is True
    assert saved and saved[-1]["catchup"] is None
    assert saved[-1]["catchup_slots"][0]["date"] == "2026-12-17"
    assert "2026-12-17" in dashboard._cadran_planner_status.kwargs["text"]

    dashboard._planner_state = _missed_state()
    assert dashboard._cadran_catchup_now() is True
    assert saved[-1]["catchup_slots"][0]["date"] == "2026-12-16"
    assert saved[-1]["catchup_slots"][0]["start"] == "11:00"

    dashboard._planner_state = _missed_state()
    assert dashboard._cadran_catchup_dismiss() is True
    assert saved[-1]["catchup"] is None
    assert saved[-1]["catchup_slots"] == []


def test_cadran_catchup_card_reports_multiple_slots(monkeypatch):
    _patch_widgets(monkeypatch)
    i18n.set_language("en")
    monkeypatch.setattr(app.cadran_ui, "datetime", _FixedDateTime)
    saved = []
    monkeypatch.setattr(
        app.cadran_ui.planner, "save_state", lambda *args: saved.append(args[1])
    )
    monkeypatch.setattr(app.cadran_ui.planner, "load_state", lambda *args: None)
    dashboard = _cadran_dashboard()
    dashboard._planner_state = _multi_missed_state()
    dashboard._cadran_mount()
    dashboard._cadran_show_tab("planner", animate=False)
    dashboard._cadran_refresh_planner(animate=False)
    assert dashboard._cadran_catchup_move() is True
    assert len(saved[-1]["catchup_slots"]) == 2
    assert saved[-1]["catchup"] is None
    assert "2" in dashboard._cadran_planner_status.kwargs["text"]
    assert "2" in dashboard._cadran_plan_catchup_lbl.kwargs["text"]

    dashboard._planner_state = _multi_missed_state()
    assert dashboard._cadran_catchup_now() is True
    assert len(saved[-1]["catchup_slots"]) == 2
    assert "2" in dashboard._cadran_planner_status.kwargs["text"]


# -- Hidden diagnostic log in support ---------------------------------------

class _TicketClient:
    def __init__(self, response):
        self.response = response

    def rpc(self, name, params):
        return self

    def execute(self):
        return types.SimpleNamespace(data=self.response)


def test_support_ticket_forwards_hidden_log_to_discord_alert(monkeypatch):
    alerts = []
    monkeypatch.setattr(
        discord_alert,
        "notify_ticket_saved",
        lambda **kwargs: alerts.append(kwargs) or True,
    )
    report = {
        "report_text": "summary",
        "settings": {"license_key": "***"},
        "log_tail": ["DIAGNOSTIC-LOG-MARKER-123", "second line"],
    }
    result = support.create_ticket(
        _TicketClient({"ok": True, "ticket_number": 77}),
        username="alice",
        license_key="KEY",
        hwid="HWID",
        version="3.7.17",
        os_name="macOS",
        description="stuck",
        report=report,
    )
    assert result == {"ok": True, "ticket_number": 77}
    assert alerts and alerts[0]["report"] == report

    payload = discord_alert.build_ticket_payload(
        77,
        "alice",
        "3.7.17",
        "macOS",
        "stuck",
        report=report,
    )
    assert "DIAGNOSTIC-LOG-MARKER-123" in payload["content"]
    assert "hidden from user" in payload["content"].lower()
    assert len(payload["content"]) <= 2000
    long_payload = discord_alert.build_ticket_payload(
        78,
        "alice",
        "3.7.17",
        "macOS",
        "stuck",
        report={"log_tail": ["x" * 5000]},
    )
    assert len(long_payload["content"]) <= 2000
    plain = discord_alert.build_ticket_payload(79, "alice", "3.7.17", "macOS", "stuck")
    assert "Diagnostic log" not in plain["content"]


def test_cadran_support_sends_hidden_log_without_showing_it(monkeypatch):
    _patch_widgets(monkeypatch)
    i18n.set_language("en")
    dashboard = _cadran_dashboard()
    dashboard._cadran_mount()
    dashboard._cadran_show_tab("support", animate=False)
    dashboard._cadran_ticket_subject.insert(0, "Subject")
    dashboard._cadran_ticket_message.insert("1.0", "Message")

    class FakeThread:
        def __init__(self, target, daemon=False):
            self.target = target
            self.daemon = daemon

        def start(self):
            self.target()

    monkeypatch.setattr(app.cadran_ui.threading, "Thread", FakeThread)
    marker = "SECRET-DIAGNOSTIC-LOG-MARKER"
    monkeypatch.setattr(
        app.cadran_ui.support,
        "write_support_report",
        lambda **kw: ("archive.zip", "report"),
    )
    monkeypatch.setattr(
        app.cadran_ui.support,
        "build_ticket_report",
        lambda path, text: {
            "report_text": "summary",
            "settings": {"license_key": "***"},
            "log_tail": [marker, "line 2"],
        },
    )
    captured = []

    def fake_create_ticket(*args, **kwargs):
        captured.append(kwargs)
        return {"ok": True, "ticket_number": 42}

    monkeypatch.setattr(app.cadran_ui.support, "create_ticket", fake_create_ticket)
    dashboard._cadran_schedule = lambda obj, fn, result: fn(result)
    dashboard._cadran_send_ticket()

    assert captured and captured[0]["report"]["log_tail"][0] == marker
    assert "42" in dashboard._cadran_support_status.kwargs["text"]

    def texts(widget):
        result = []
        if isinstance(widget, FakeWidget):
            for key in ("text", "placeholder_text"):
                value = widget.kwargs.get(key)
                if isinstance(value, str):
                    result.append(value)
            buffer = getattr(widget, "_buffer", "")
            if isinstance(buffer, str):
                result.append(buffer)
            for child in widget.children:
                result.extend(texts(child))
        return result

    all_text = "\n".join(
        text
        for screen in dashboard._cadran_screens.values()
        for text in texts(screen)
    )
    assert marker not in all_text
    assert "SECRET-DIAGNOSTIC" not in all_text

    # The legacy support dialog does not offer a Copy summary button.
    source = open("client/app.py", encoding="utf-8").read()
    dialog = source.split("self._support_ticket_send_btn = self._dialog_button(", 1)[1]
    dialog = dialog.split("def _support_ticket_error_text", 1)[0]
    assert "copy_support_summary" not in dialog
