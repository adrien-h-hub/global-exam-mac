"""Tests for 3.7.16: activity close fix, credentials, Support and planner goals."""

import asyncio
import json
import types
from datetime import datetime
from pathlib import Path

import pytest

from client import app
from client.orbit import config, globalexam, i18n, planner
from client.orbit.session import SessionStore

ROOT = Path(__file__).resolve().parents[2]
WED = datetime(2026, 12, 16, 8, 0)
MON_LATE = datetime(2026, 12, 14, 23, 30)


@pytest.fixture(autouse=True)
def restore_language():
    previous = i18n.get_language()
    yield
    i18n.set_language(previous)


async def _no_sleep(_seconds):
    await asyncio.sleep(0)


class Entry:
    def __init__(self, value=""):
        self.value = value

    def get(self):
        return self.value


class Configured:
    def __init__(self):
        self.kwargs = {}

    def configure(self, **kwargs):
        self.kwargs.update(kwargs)

    def get(self):
        return self.kwargs.get("text", "")


# -- 1. activity page must stay open ---------------------------------------


class ActivityCloseModelPage:
    """Small page model: the old generic closer clicked the activity X."""

    def __init__(self, url, popup=False):
        self.url = url
        self.popup = popup
        self.popup_done = False
        self.payloads = []
        self.closed = []

    async def evaluate(self, script, payload):
        assert script == globalexam._POPUP_CLOSE_SCRIPT
        self.payloads.append(payload)
        selectors = list(payload.get("selectors") or [])
        if payload.get("protectActivity"):
            generic = {
                str(item).lower()
                for item in (payload.get("genericSelectors") or [])
            }
            for selector in selectors:
                lower = str(selector).lower()
                if lower in (
                    '[data-testid="close-button-desktop"]',
                    '[data-testid="close-button-mobile"]',
                ):
                    # On an activity page this would be the page X.
                    self.closed.append(selector)
                    self.url = globalexam.HOME_URL
                    return {"closed": True, "selector": selector, "label": "X"}
                if lower in generic:
                    # Generic close controls outside a popup container are skipped.
                    continue
            if self.popup and not self.popup_done:
                self.popup_done = True
                return {
                    "closed": True,
                    "selector": '[data-testid="popin-tuto-skip"]',
                    "label": "Passer",
                }
            return {"closed": False}
        if not self.popup_done:
            for selector in selectors:
                if selector in ('[data-testid="close-button-desktop"]', ".pt-close"):
                    self.popup_done = True
                    self.closed.append(selector)
                    return {"closed": True, "selector": selector, "label": "Fermer"}
        return {"closed": False}


def test_close_popups_never_clicks_activity_x_and_still_closes_real_popups():
    activity_url = "https://general.global-exam.com/activity/12/content/3"
    page = ActivityCloseModelPage(activity_url)
    logs = []
    closed = asyncio.run(
        globalexam.close_popups(page, log=logs.append, sleep=_no_sleep)
    )
    assert closed == 0
    assert page.url == activity_url
    assert page.closed == []
    assert page.payloads
    assert all(payload.get("protectActivity") for payload in page.payloads)
    assert '[data-testid="close-button-desktop"]' not in page.payloads[0]["selectors"]
    assert '[data-testid="close-button-mobile"]' not in page.payloads[0]["selectors"]
    assert ".pt-close" in page.payloads[0]["genericSelectors"]

    popup_page = ActivityCloseModelPage(activity_url, popup=True)
    assert (
        asyncio.run(
            globalexam.close_popups(popup_page, log=logs.append, sleep=_no_sleep)
        )
        == 1
    )
    assert popup_page.url == activity_url
    assert any("[POPUP] Closed popup" in line for line in logs)

    result_url = "https://general.global-exam.com/activity/12/result"
    result_page = ActivityCloseModelPage(result_url)
    assert (
        asyncio.run(
            globalexam.close_popups(result_page, log=logs.append, sleep=_no_sleep)
        )
        == 0
    )
    assert result_page.url == result_url


def test_close_popups_keeps_closing_normal_page_popups():
    page = ActivityCloseModelPage(
        "https://general.global-exam.com/levels/content"
    )
    closed = asyncio.run(globalexam.close_popups(page, sleep=_no_sleep))
    assert closed == 1
    assert page.closed and page.closed[0] in (
        '[data-testid="close-button-desktop"]',
        ".pt-close",
    )
    assert not page.payloads[0].get("protectActivity")


def test_popup_script_contains_activity_guard():
    script = globalexam._POPUP_CLOSE_SCRIPT
    assert "protectActivity" in script
    assert "close-button-desktop" in script
    assert "popupRoot" in script
    assert "activityChrome" in script
    assert "dialogLooksLikePopup" in script
    assert '[data-testid="close-button-desktop"]' in globalexam.POPUP_SELECTORS
    assert '[data-testid="close-button-desktop"]' not in globalexam.ACTIVITY_POPUP_SELECTORS


class FakeLocator:
    def __init__(self, count=0):
        self._count = count

    @property
    def first(self):
        return self

    async def count(self):
        return self._count

    async def is_visible(self):
        return self._count > 0

    async def fill(self, _value):
        return None


class ContinueActivityPage:
    """Simulates the parcours -> current activity 'Continuer' path."""

    def __init__(self):
        self.url = globalexam.HOME_URL
        self.popup_payloads = []

    def locator(self, _selector):
        return FakeLocator()

    async def goto(self, url, **_kwargs):
        self.url = url

    async def wait_for_load_state(self, *_args, **_kwargs):
        return None

    def _props(self):
        return {
            "currentActivity": {"id": 99, "stats": {"state": "IN_PROGRESS"}},
            "modeItems": {
                "data": [
                    {
                        "id": 7,
                        "translations": {"title": "Module 1"},
                        "activities": [
                            {
                                "id": 99,
                                "name": "Reading",
                                "translations": {"title": "Reading"},
                                "stats": {"state": "IN_PROGRESS"},
                            }
                        ],
                    }
                ]
            },
        }

    async def evaluate(self, script, arg=None):
        if script == globalexam._POPUP_CLOSE_SCRIPT:
            self.popup_payloads.append(arg)
            if globalexam.is_activity_page(self.url):
                if not arg.get("protectActivity"):
                    self.url = globalexam.HOME_URL
                    return {
                        "closed": True,
                        "selector": '[data-testid="close-button-desktop"]',
                        "label": "X",
                    }
                return {"closed": False}
            return {"closed": False}
        if script == globalexam._PAGE_PROPS_SCRIPT:
            if globalexam.is_levels_page(self.url):
                return json.dumps({"props": self._props()})
            return None
        if script == globalexam._LIST_ACTIVITY_ROWS_SCRIPT:
            return []
        if script == globalexam._CLICK_CONTROL_SCRIPT:
            selectors = (arg or {}).get("selectors") or []
            if any("levels/content" in selector for selector in selectors):
                self.url = globalexam.LEVELS_URL
                return {"clicked": True, "text": "continuer"}
            return {"clicked": False}
        if script == globalexam._CLICK_CURRENT_CONTINUE_SCRIPT:
            self.url = "https://general.global-exam.com/activity/99/content/1"
            return {"clicked": True, "text": "Continuer"}
        return None


def test_open_activity_continue_keeps_activity_page_open():
    page = ContinueActivityPage()
    logs = []
    assert asyncio.run(
        globalexam.open_activity(
            page, log=logs.append, sleep=_no_sleep, timeout=0.2
        )
    ) is True
    assert globalexam.is_activity_page(page.url)
    assert "Clicked 'Continuer'" in "\n".join(logs)
    assert "Activity page opened." in "\n".join(logs)
    assert any(payload.get("protectActivity") for payload in page.popup_payloads)


# -- 2. GlobalExam password show/hide, saved tick and storage --------------


def test_globalexam_password_toggle_and_saved_tick_in_both_languages(tmp_path):
    for language, show_text, hide_text, saved_text in (
        ("en", "Show", "Hide", "✓ Password saved."),
        ("fr", "Afficher", "Masquer", "✓ Mot de passe enregistré."),
    ):
        i18n.set_language(language)
        entry = Configured()
        entry.kwargs["show"] = "*"
        button = Configured()
        dashboard = types.SimpleNamespace(
            _globalexam_show_password=False,
            _globalexam_password_saved=False,
            globalexam_password_entry=entry,
            globalexam_eye_btn=button,
            globalexam_email_entry=Entry("user@example.com"),
            globalexam_password_entry_value="secret",
            _tr=lambda key, **kwargs: i18n.t(key, **kwargs),
        )
        dashboard.globalexam_password_entry = types.SimpleNamespace(
            get=lambda: "secret",
            configure=lambda **kw: entry.kwargs.update(kw),
        )
        dashboard.append_log = lambda _line: None
        dashboard.bot = types.SimpleNamespace()
        dashboard._globalexam_store = SessionStore(
            hwid="test-hwid",
            path=str(tmp_path / f"{language}.bin"),
            is_mac=False,
            keychain=False,
        )
        dashboard.save_globalexam_account = types.MethodType(
            app.GlobalExamDashboard.save_globalexam_account, dashboard
        )
        dashboard.toggle_globalexam_password_visibility = types.MethodType(
            app.GlobalExamDashboard.toggle_globalexam_password_visibility, dashboard
        )
        dashboard.toggle_globalexam_password_visibility()
        assert dashboard._globalexam_show_password is True
        assert entry.kwargs["show"] == ""
        assert button.kwargs["text"] == hide_text
        dashboard.toggle_globalexam_password_visibility()
        assert dashboard._globalexam_show_password is False
        assert entry.kwargs["show"] == "*"
        assert button.kwargs["text"] == show_text

        tick = Configured()
        status = Configured()
        dashboard.globalexam_password_saved_lbl = tick
        dashboard.globalexam_status_lbl = status
        dashboard.appearance = "light"
        dashboard._globalexam_store = SessionStore(
            hwid="test-hwid",
            path=str(tmp_path / f"{language}-save.bin"),
            is_mac=False,
            keychain=False,
        )
        assert dashboard.save_globalexam_account() is True
        assert tick.kwargs["text"] == saved_text
        assert status.kwargs["text"] == i18n.t("globalexam.saved")
        payload = dashboard._globalexam_store.load()
        assert payload == {"email": "user@example.com", "password": "secret"}
        raw = (tmp_path / f"{language}-save.bin").read_text(encoding="ascii")
        assert "secret" not in raw
        assert "user@example.com" not in raw


def test_globalexam_password_save_failure_clears_tick_and_reports_error():
    entry = types.SimpleNamespace(get=lambda: "secret", configure=lambda **_: None)
    tick = Configured()
    status = Configured()

    class BrokenStore:
        def save(self, _payload):
            return False

    dashboard = types.SimpleNamespace(
        globalexam_email_entry=Entry("user@example.com"),
        globalexam_password_entry=entry,
        globalexam_status_lbl=status,
        globalexam_password_saved_lbl=tick,
        _globalexam_store=BrokenStore(),
        bot=types.SimpleNamespace(),
        appearance="light",
        _tr=lambda key, **kwargs: i18n.t(key, **kwargs),
        append_log=lambda _line: None,
    )
    assert app.GlobalExamDashboard.save_globalexam_account(dashboard) is False
    assert dashboard._globalexam_password_saved is False
    assert tick.kwargs["text"] == ""
    assert status.kwargs["text"] == i18n.t("globalexam.save_failed")


def test_globalexam_password_storage_path_and_loading_hooks_exist():
    assert config.GLOBALEXAM_SESSION_PATH.startswith(config.DATA_DIR)
    assert config.GLOBALEXAM_SESSION_PATH.endswith("globalexam.bin")
    source = (ROOT / "client" / "app.py").read_text(encoding="utf-8")
    assert "GLOBALEXAM_SESSION_PATH" in source
    assert "globalexam_eye_btn" in source
    assert "toggle_globalexam_password_visibility" in source
    assert "globalexam_password_saved_lbl" in source
    assert "self.bot.set_globalexam_credentials(" in source
    for language in ("en", "fr"):
        assert "✓" in i18n.translate(language, "globalexam.password_saved")


# -- 3. visible Support button ---------------------------------------------


def test_support_button_opens_existing_ticket_form():
    calls = []
    dashboard = types.SimpleNamespace(
        _support_report_window=None,
        create_support_report=lambda: calls.append("report"),
    )
    dashboard.open_support_form = types.MethodType(
        app.GlobalExamDashboard.open_support_form, dashboard
    )
    assert dashboard.open_support_form() is None
    assert calls == ["report"]

    existing_calls = []
    existing = types.SimpleNamespace(
        winfo_exists=lambda: True,
        deiconify=lambda: existing_calls.append("deiconify"),
        lift=lambda: existing_calls.append("lift"),
        focus_force=lambda: existing_calls.append("focus"),
    )
    dashboard._support_report_window = existing
    assert dashboard.open_support_form() is existing
    assert existing_calls == ["deiconify", "lift", "focus"]
    assert calls == ["report"]

    source = (ROOT / "client" / "app.py").read_text(encoding="utf-8")
    assert '"support.button"' in source
    assert "self.support_btn" in source
    assert "open_support_form" in source
    assert i18n.translate("en", "support.button") == "Support"
    assert i18n.translate("fr", "support.button") == "Assistance"


# -- 4. planner hourly auto-launch calendar --------------------------------


def test_planner_accepts_end_of_day_24_and_schedules_it():
    slots = planner.normalise_slots({"0": [{"start": "23:00", "end": "24:00"}]})
    assert slots["0"] == [{"start": "23:00", "end": "24:00"}]
    state = planner.normalise_state(
        {
            "deadline": "2026-12-14",
            "needed_minutes": 30,
            "slots": slots,
            "enabled": True,
        }
    )
    state = planner.set_enabled(state, True, now=MON_LATE.replace(hour=22))
    plan = planner.calculate_plan(state, now=MON_LATE)
    assert plan["available_minutes"] == 30
    assert plan["planned_minutes"] == 30
    assert plan["next_slot"]["start"] == "23:00"
    assert plan["next_slot"]["end"] == "24:00"
    new, actions, events, _ = planner.tick(state, now=MON_LATE)
    assert actions == [{"type": "start_bot"}]
    assert events and events[0]["type"] == "slot_started"
    assert new["active_session"]["end"] == "24:00"


def test_hour_picker_merges_selected_hours_and_saves_across_restart(tmp_path, monkeypatch):
    path = tmp_path / "planner.json"
    monkeypatch.setattr(config, "PLANNER_STATE_PATH", str(path))
    statuses = []
    refreshed = []
    state = planner.default_state()
    buttons = {
        index: {hour: Configured() for hour in range(24)} for index in range(7)
    }
    dashboard = types.SimpleNamespace(
        _planner_state=state,
        planner_deadline_entry=Entry("2026-12-20"),
        planner_needed_entry=Entry("10"),
        planner_activities_entry=Entry("80"),
        planner_score_entry=Entry("80"),
        planner_hour_buttons=buttons,
        _planner_selected_hours={
            index: set() for index in range(7)
        },
        append_log=lambda _text: None,
        _tr=lambda key, **kwargs: i18n.t(key, **kwargs),
        _planner_set_form_status=lambda key="", tone="muted", **kw: statuses.append(
            (key, kw)
        ),
        _refresh_planner_ui=lambda state=None: refreshed.append(state),
        _planner_tick=lambda reschedule=True: None,
    )
    dashboard._planner_selected_hours[0] = {9, 10, 14, 23}
    dashboard._planner_selected_hours[3] = {8, 9, 10}
    dashboard._read_planner_form = types.MethodType(
        app.GlobalExamDashboard._read_planner_form, dashboard
    )
    dashboard.save_planner = types.MethodType(
        app.GlobalExamDashboard.save_planner, dashboard
    )
    assert dashboard.save_planner() is True
    assert statuses[-1][0] == "planner.saved"
    saved = planner.load_state(path)
    assert saved["slots"]["0"] == [
        {"start": "09:00", "end": "11:00"},
        {"start": "14:00", "end": "15:00"},
        {"start": "23:00", "end": "24:00"},
    ]
    assert saved["slots"]["3"] == [{"start": "08:00", "end": "11:00"}]
    assert saved["goal_activities"] == 80
    assert saved["target_score_percent"] == 80.0
    # A fresh load gives the same launch windows after a restart.
    reloaded = planner.load_state(path)
    assert reloaded["slots"] == saved["slots"]
    assert reloaded["enabled"] == saved["enabled"]

    # Invalid goal inputs are rejected clearly in both languages.
    dashboard.planner_activities_entry.value = "2.5"
    assert dashboard.save_planner() is False
    assert statuses[-1][0] == "planner.error.activities"
    dashboard.planner_activities_entry.value = "80"
    dashboard.planner_score_entry.value = "120"
    assert dashboard.save_planner() is False
    assert statuses[-1][0] == "planner.error.score"


def test_toggle_planner_hour_updates_button_style_and_selection(monkeypatch):
    monkeypatch.setattr(app, "_font", lambda *_args, **_kwargs: None)
    button = Configured()
    dashboard = types.SimpleNamespace(
        planner_hour_buttons={0: {9: button}},
        _planner_selected_hours={0: set()},
        _design_colors={
            "accent": "#1f7a6b",
            "accent_press": "#186355",
            "accent_text": "#ffffff",
            "soft": "#e2e8ee",
            "line": "#cccccc",
            "muted": "#555555",
        },
    )
    dashboard.toggle_planner_hour = types.MethodType(
        app.GlobalExamDashboard.toggle_planner_hour, dashboard
    )
    dashboard.toggle_planner_hour(0, 9)
    assert dashboard._planner_selected_hours[0] == {9}
    assert button.kwargs["fg_color"] == "#1f7a6b"
    dashboard.toggle_planner_hour(0, 9)
    assert dashboard._planner_selected_hours[0] == set()
    assert button.kwargs["fg_color"] == "#e2e8ee"


def test_planner_legacy_start_end_form_path_still_works():
    dashboard = types.SimpleNamespace(
        planner_deadline_entry=Entry("2026-12-20"),
        planner_needed_entry=Entry("10"),
        planner_day_switches={index: types.SimpleNamespace(get=lambda i=index: 1 if i == 0 else 0) for index in range(7)},
        planner_day_starts={index: Entry("09:00") for index in range(7)},
        planner_day_ends={index: Entry("11:00") for index in range(7)},
        _tr=lambda key, **kwargs: i18n.t(key, **kwargs),
    )
    payload, error = app.GlobalExamDashboard._read_planner_form(dashboard)
    assert error is None
    assert payload["slots"]["0"] == [{"start": "09:00", "end": "11:00"}]
    assert payload["goal_activities"] == 0


# -- 5. semester goals: activities, hours and target score -----------------


def test_goal_calculation_uses_remaining_activities_and_shows_score():
    state = planner.normalise_state(
        {
            "deadline": "2026-12-20",
            "needed_minutes": 120,
            "goal_activities": 10,
            "target_score_percent": 80,
            "activities_done": 4,
            "minutes_done": 120,  # time goal done, activities goal not done
            "score_correct": 7,
            "score_total": 10,
            "slots": {"2": [{"start": "09:00", "end": "12:00"}]},
        }
    )
    plan = planner.calculate_plan(state, now=WED)
    assert plan["configured"] is True
    assert plan["time_remaining_minutes"] == 0
    assert plan["remaining_activities"] == 6
    assert plan["activity_minutes_estimate"] == 72  # 6 * (120 / 10)
    assert plan["remaining_minutes"] == 72
    assert plan["planned_minutes"] == 72
    assert plan["activities_progress_ratio"] == pytest.approx(0.4)
    assert plan["score_percent"] == pytest.approx(70.0)
    assert plan["score_target_met"] is False
    assert plan["work_complete"] is False
    warning_codes = [item["code"] for item in plan["warnings"]]
    assert "score_below_target" in warning_codes
    assert "needed_missing" not in warning_codes
    score_warning = next(
        item for item in plan["warnings"] if item["code"] == "score_below_target"
    )
    assert score_warning["gap_percent"] == pytest.approx(10.0)
    assert score_warning["target_percent"] == pytest.approx(80.0)

    state["score_correct"] = 8
    state["activities_done"] = 10
    done_plan = planner.calculate_plan(state, now=WED)
    assert done_plan["score_percent"] == pytest.approx(80.0)
    assert done_plan["score_target_met"] is True
    assert done_plan["work_complete"] is True
    assert all(item["code"] != "score_below_target" for item in done_plan["warnings"])


def test_activity_only_goal_uses_default_estimate_in_planning():
    state = planner.normalise_state(
        {
            "deadline": "2026-12-20",
            "goal_activities": 10,
            "activities_done": 2,
            "slots": {"2": [{"start": "09:00", "end": "12:00"}]},
        }
    )
    plan = planner.calculate_plan(state, now=WED)
    assert plan["configured"] is True
    assert plan["needed_minutes"] == 0
    assert plan["remaining_minutes"] == 8 * planner.DEFAULT_ACTIVITY_MINUTES
    assert plan["planned_minutes"] == 120


def test_tick_waits_for_both_time_and_activity_goals():
    state = planner.normalise_state(
        {
            "deadline": "2026-12-20",
            "needed_minutes": 60,
            "goal_activities": 5,
            "minutes_done": 60,
            "activities_done": 4,
            "slots": {"2": [{"start": "09:00", "end": "10:00"}]},
            "enabled": True,
        }
    )
    state = planner.set_enabled(state, True, now=WED.replace(hour=8))
    new, actions, events, _ = planner.tick(state, now=WED.replace(hour=9))
    assert actions == [{"type": "start_bot"}]
    assert new["active_session"] is not None
    assert all(event.get("type") != "goal_reached" for event in events)

    complete = planner.normalise_state(
        {
            "deadline": "2026-12-20",
            "needed_minutes": 60,
            "goal_activities": 5,
            "minutes_done": 60,
            "activities_done": 5,
            "goal_announced": False,
            "slots": {"2": [{"start": "09:00", "end": "10:00"}]},
            "enabled": True,
        }
    )
    plan = planner.calculate_plan(complete, now=WED)
    assert plan["work_complete"] is True


def test_record_progress_accumulates_activities_and_scores_without_double_count():
    state = planner.default_state()
    first, changed = planner.record_progress(
        state,
        {
            "batch_id": "b1",
            "completed": 1,
            "correct": 4,
            "score_total": 5,
        },
    )
    assert changed is True
    assert first["activities_done"] == 1
    assert first["score_correct"] == 4
    assert first["score_total"] == 5
    repeated, changed = planner.record_progress(
        first,
        {
            "batch_id": "b1",
            "completed": 1,
            "correct": 4,
            "score_total": 5,
        },
    )
    assert changed is False
    assert repeated["activities_done"] == 1
    second, changed = planner.record_progress(
        repeated,
        {
            "batch_id": "b1",
            "completed": 2,
            "correct": 8,
            "score_total": 10,
        },
    )
    assert changed is True
    assert second["activities_done"] == 2
    assert second["score_correct"] == 8
    assert second["score_total"] == 10
    new_batch, changed = planner.record_progress(
        second,
        {
            "batch_id": "b2",
            "completed": 1,
            "correct": 3,
            "score_total": 4,
        },
    )
    assert changed is True
    assert new_batch["activities_done"] == 3
    assert new_batch["score_correct"] == 11
    assert new_batch["score_total"] == 14
    # A reconnect restarts the batch score counters at zero; totals never fall.
    reset, _ = planner.record_progress(
        new_batch,
        {"batch_id": "b2", "completed": 1, "correct": 0, "score_total": 0},
    )
    assert reset["score_correct"] == 11
    assert reset["score_total"] == 14
    assert reset["activities_done"] == 3
    later, _ = planner.record_progress(
        reset,
        {"batch_id": "b2", "completed": 1, "correct": 1, "score_total": 2},
    )
    assert later["score_correct"] == 12
    assert later["score_total"] == 16
    assert later["activities_done"] == 3


def test_goal_fields_and_progress_persist_across_restart(tmp_path):
    path = tmp_path / "planner.json"
    state = planner.normalise_state(
        {
            "deadline": "2026-12-20",
            "needed_minutes": 600,
            "goal_activities": 50,
            "target_score_percent": 80,
            "activities_done": 12,
            "score_correct": 18,
            "score_total": 25,
        }
    )
    assert planner.save_state(path, state) is True
    loaded = planner.load_state(path)
    assert loaded["goal_activities"] == 50
    assert loaded["target_score_percent"] == 80.0
    assert loaded["activities_done"] == 12
    assert loaded["score_correct"] == 18
    assert loaded["score_total"] == 25


def test_dashboard_records_progress_and_renders_goal_lines(tmp_path, monkeypatch):
    path = tmp_path / "planner.json"
    monkeypatch.setattr(config, "PLANNER_STATE_PATH", str(path))
    labels = {}

    def label(name):
        widget = Configured()
        labels[name] = widget
        return widget

    class Bar:
        def __init__(self):
            self.value = None

        def set(self, value):
            self.value = value

    refreshed = []
    dashboard = types.SimpleNamespace(
        _planner_state=planner.normalise_state(
            {
                "deadline": "2026-12-20",
                "needed_minutes": 600,
                "goal_activities": 50,
                "target_score_percent": 80,
                "slots": {"2": [{"start": "09:00", "end": "11:00"}]},
            }
        ),
        _planner_batch_completed=False,
        _planner_tick_job=None,
        bot=types.SimpleNamespace(running=False),
        append_log=lambda _line: None,
        _tr=lambda key, **kwargs: i18n.t(key, **kwargs),
        _planner_handle_actions=lambda _actions: None,
        _refresh_planner_ui=lambda state=None: refreshed.append(state),
        after=lambda delay, callback: 1,
        planner_progress_bar=Bar(),
        planner_progress_lbl=label("progress"),
        planner_goals_lbl=label("goals"),
        planner_summary_lbl=label("summary"),
        planner_next_lbl=label("next"),
        planner_status_lbl=label("status"),
        planner_warning_lbl=label("warning"),
        planner_plan_rows=None,
        planner_last_lbl=label("last"),
        planner_enabled_switch=None,
        _design_colors={
            "text": "#000",
            "muted": "#555",
            "warn": "#A15F00",
            "accent": "#1f7a6b",
            "ok": "#1f7a6b",
        },
    )
    dashboard._planner_record_progress = types.MethodType(
        app.GlobalExamDashboard._planner_record_progress, dashboard
    )
    dashboard._planner_event_text = types.MethodType(
        app.GlobalExamDashboard._planner_event_text, dashboard
    )
    dashboard._planner_warning_text = types.MethodType(
        app.GlobalExamDashboard._planner_warning_text, dashboard
    )
    dashboard._refresh_planner_ui = types.MethodType(
        app.GlobalExamDashboard._refresh_planner_ui, dashboard
    )
    dashboard._planner_record_progress(
        {"batch_id": "b1", "completed": 12, "correct": 15, "score_total": 20}
    )
    assert dashboard._planner_state["activities_done"] == 12
    assert dashboard._planner_state["score_correct"] == 15
    assert dashboard._planner_state["score_total"] == 20
    assert planner.load_state(path)["score_total"] == 20
    dashboard._refresh_planner_ui(dashboard._planner_state)
    goal_text = labels["goals"].kwargs["text"]
    assert "12" in goal_text and "50" in goal_text
    assert "75%" in goal_text and "80" in goal_text
    assert "not reached yet" in goal_text
    assert "target" in goal_text


def test_release_3716_docs_and_kept_fixes():
    version = (ROOT / "client" / "VERSION").read_text(encoding="utf-8").strip()
    assert version == "3.7.26"
    notes = (ROOT / "RELEASE_NOTES.md").read_text(encoding="utf-8")
    assert "## 3.7.16" in notes
    section = notes.split("## 3.7.16", 1)[1].split("\n## ", 1)[0]
    assert "### Français" in section
    assert "### English" in section
    assert "Global-Exam-Bot-3.7.16-windows-x64.zip" in section
    assert "Global-Exam-Bot-3.7.16-macOS.dmg" in section
    assert "3.7.14" in section and "3.7.15" in section
    security = (ROOT / "SECURITY.md").read_text(encoding="utf-8")
    assert "Current release: 3.7.26" in security
    workflow = (ROOT / ".github/workflows/build-releases.yml").read_text(
        encoding="utf-8"
    )
    assert workflow.count("pyinstaller==6.9.0") == 2
    launcher_source = (ROOT / "client" / "launcher.py").read_text(encoding="utf-8")
    assert "PYINSTALLER_RESET_ENVIRONMENT" in launcher_source
    for name in ("README.md", "README.fr.md", "CONTRACTS.md", "requirements.txt"):
        text = (ROOT / name).read_text(encoding="utf-8")
        assert "3.7.26" in text
        assert "3.7.20" not in text
    # No database migration is part of this release.
    migrations = list((ROOT / "supabase" / "migrations").glob("*.sql"))
    assert not any("planner" in item.name or "3716" in item.name for item in migrations)
    assert "def calculate_plan" in (ROOT / "client" / "orbit" / "planner.py").read_text(
        encoding="utf-8"
    )
