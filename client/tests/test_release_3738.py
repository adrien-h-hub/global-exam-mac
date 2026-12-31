"""Tests for 3.7.38: the batch moves between activities and time edits apply."""

import asyncio
import re
import types
from pathlib import Path
from types import SimpleNamespace

from client import app
from client.orbit import engine, globalexam, i18n
from client.tests.test_cadran import _cadran_dashboard, _patch_widgets
from client.tests.test_engine_recovery import make_controller

ROOT = Path(__file__).resolve().parents[2]
TITLE = "Compréhension écrite"


def test_release_3738_docs_and_kept_fixes():
    version = (ROOT / "client" / "VERSION").read_text(encoding="utf-8").strip()
    assert version == "3.7.40"
    notes = (ROOT / "RELEASE_NOTES.md").read_text(encoding="utf-8")
    assert "## 3.7.38" in notes
    section = notes.split("## 3.7.38", 1)[1].split("\n## ", 1)[0]
    assert "### Français" in section
    assert "### English" in section
    assert "Global-Exam-Bot-3.7.38-windows-x64.zip" in section
    assert "Global-Exam-Bot-3.7.38-macOS.dmg" in section
    assert "3.7.37" in section
    for old in ("## 3.7.37", "## 3.7.36", "## 3.7.35", "## 3.7.34"):
        assert old in notes
    security = (ROOT / "SECURITY.md").read_text(encoding="utf-8")
    assert "Current release: 3.7.40" in security
    for name in ("README.md", "README.fr.md", "CONTRACTS.md", "requirements.txt"):
        text = (ROOT / name).read_text(encoding="utf-8")
        assert "3.7.40" in text
    migrations = list((ROOT / "supabase" / "migrations").glob("*.sql"))
    assert not any("3738" in item.name for item in migrations)


def _props(ids, title=TITLE, state="TODO"):
    return {
        "modeItems": {
            "data": [
                {
                    "id": 7,
                    "translations": {"title": "Module 1"},
                    "activities": [
                        {
                            "id": activity_id,
                            "translations": {"title": title},
                            "stats": {"state": state},
                        }
                        for activity_id in ids
                    ],
                }
            ]
        }
    }


def test_repeated_activity_title_never_blocks_the_next_activity():
    props = _props([101, 102, 103])
    picked = globalexam.pick_next_activity(
        props, skip_ids=["101"], skip_titles=[TITLE]
    )
    assert picked["id"] == 102
    # Counted ids stay skipped even when titles repeat.
    picked = globalexam.pick_next_activity(
        props, skip_ids=["101", "102"], skip_titles=[TITLE]
    )
    assert picked["id"] == 103
    # A title skip still works while another activity with another title exists.
    mixed = _props([101, 102])
    mixed["modeItems"]["data"][0]["activities"][1]["translations"]["title"] = "Autre"
    assert (
        globalexam.pick_next_activity(mixed, skip_titles=[TITLE])["id"] == 102
    )

    rows = [
        {"row_id": "ge-flow-item-7-101", "title": TITLE, "text": TITLE},
        {"row_id": "ge-flow-item-7-102", "title": TITLE, "text": TITLE},
        {"row_id": "ge-flow-item-7-103", "title": TITLE, "text": TITLE},
    ]
    picked_row = globalexam.pick_dom_activity(
        rows, skip_ids=["101"], skip_titles=[TITLE]
    )
    assert picked_row["row_id"] == "ge-flow-item-7-102"
    assert (
        globalexam.pick_dom_activity(
            rows, skip_ids=["101", "102", "103"], skip_titles=[TITLE]
        )
        is None
    )


class _BatchPage:
    def __init__(self, url):
        self.url = url
        self.gotos = []

    def on(self, *_args):
        pass

    async def goto(self, url, **_kwargs):
        self.gotos.append(url)
        self.url = url

    async def reload(self, **_kwargs):
        pass

    async def evaluate(self, script, payload=None):
        if script == globalexam._RESULT_PAGE_TEXT_SCRIPT:
            return {"bravo": False, "back": False, "answer_controls": False}
        if script == globalexam._POPUP_CLOSE_SCRIPT:
            return {"closed": False}
        return None


def _fake_launch(page):
    async def fake_close():
        return None

    async def fake_launch(playwright, args):
        context = SimpleNamespace(pages=[page], close=fake_close)
        browser = SimpleNamespace(close=fake_close)
        return context, browser

    return fake_launch


def _run_farm_engine(monkeypatch, controller, page, open_activity, validate):
    async def fake_props():
        match = re.search(r"/activity/(\d+)/content/", page.url)
        if not match:
            return None
        activity_id = int(match.group(1))
        return {
            "examPart": {
                "data": {
                    "id": activity_id,
                    "is_scorable": True,
                    "translations": {"title": TITLE},
                }
            },
            "examQuestions": {"data": [{"id": activity_id * 10, "exam_answers": []}]},
            "activityPagination": {"meta": {"current_question_number": 1, "total": 1}},
        }

    async def fake_solve(q, q_idx, sabotage=False):
        controller._answer_registered = True
        controller._answer_kind = ""
        return True

    async def fake_sleep(delay):
        pass

    controller._launch_browser_context = _fake_launch(page)
    controller.extract_initial_props = fake_props
    controller.solve_question = fake_solve
    controller.validate_and_advance = validate

    async def fake_selectors():
        return {}

    controller.check_selectors = fake_selectors
    controller._persist_position = lambda: None
    controller._sleep = fake_sleep
    monkeypatch.setattr(globalexam, "open_activity", open_activity)
    monkeypatch.setattr(engine.asyncio, "sleep", fake_sleep)
    monkeypatch.setattr(engine.orbit_state, "load_batch", lambda *a, **k: None)
    monkeypatch.setattr(engine.orbit_state, "save_batch", lambda *a, **k: None)
    monkeypatch.setattr(engine.orbit_state, "clear_batch", lambda *a, **k: None)

    class FakePlaywright:
        async def __aenter__(self):
            return SimpleNamespace()

        async def __aexit__(self, *_exc_info):
            return False

    monkeypatch.setattr(
        "playwright.async_api.async_playwright", lambda: FakePlaywright()
    )
    asyncio.run(controller._run_engine())


def test_farm_batch_continues_when_all_activities_share_a_title(monkeypatch):
    """A repeated title in the parcours must not pause the batch after each activity."""
    logs, events = [], []
    controller = make_controller(logs=logs, events=events)

    def on_event(name, payload):
        events.append((name, payload))
        if name == "batch_complete":
            controller.shutdown_requested = True

    controller.event_callback = on_event
    controller.running = True
    controller.auto_chain = True
    controller.set_farm_target(activities=3, minutes=30)
    controller.target_activities = 3
    controller.start_url = globalexam.HOME_URL
    controller.set_rhythm("fast")
    page = _BatchPage(globalexam.HOME_URL)
    props = _props([101, 102, 103])
    visited, opened = [], []

    async def pick_open(active_page, **kwargs):
        opened.append(
            (
                tuple(kwargs.get("skip_ids") or ()),
                tuple(kwargs.get("skip_titles") or ()),
            )
        )
        # Same picker as the real site: ids and titles are both passed along.
        chosen = globalexam.pick_next_activity(
            props,
            skip_ids=kwargs.get("skip_ids"),
            skip_titles=kwargs.get("skip_titles"),
        )
        if not chosen:
            return False
        active_page.url = (
            f"https://general.global-exam.com/activity/{chosen['id']}/content/1"
        )
        return True

    async def validate(part_id, q_num):
        match = re.search(r"/activity/(\d+)/content/", page.url)
        visited.append(int(match.group(1)))
        page.url = f"https://general.global-exam.com/activity/{visited[-1]}/result"
        return True

    _run_farm_engine(monkeypatch, controller, page, pick_open, validate)

    # Three activities with the same title: 101, then 102, then 103, no pause.
    assert visited == [101, 102, 103]
    assert opened == [
        ((), ()),
        (("101",), (TITLE,)),
        (("101", "102"), (TITLE,)),
    ]
    assert not any(name == "engine_paused" for name, _payload in events)
    assert not any(line.startswith("[BATCH STOP]") for line in logs)
    complete = [payload for name, payload in events if name == "batch_complete"]
    assert complete and complete[-1]["completed"] == 3
    assert complete[-1]["reason"] == "farm_reached"


def test_changed_time_per_activity_applies_at_the_next_activity(monkeypatch):
    logs, events = [], []
    controller = make_controller(logs=logs, events=events)

    def on_event(name, payload):
        events.append((name, payload))
        if name == "batch_complete":
            controller.shutdown_requested = True

    controller.event_callback = on_event
    controller.running = True
    controller.auto_chain = True
    controller.set_farm_target(activities=3, minutes=30)
    controller.target_activities = 3
    controller.start_url = globalexam.HOME_URL
    controller.set_rhythm("fast")
    clock = {"elapsed": 0.0}
    controller.farm_activity_elapsed = lambda: clock["elapsed"]
    page = _BatchPage(globalexam.HOME_URL)
    visited, opened = [], []

    async def fake_open(active_page, **kwargs):
        opened.append(tuple(kwargs.get("skip_ids") or ()))
        clock["elapsed"] = 0.0
        active_page.url = (
            f"https://general.global-exam.com/activity/{100 + len(opened)}/content/1"
        )
        return True

    async def validate(part_id, q_num):
        match = re.search(r"/activity/(\d+)/content/", page.url)
        activity_id = int(match.group(1))
        visited.append(activity_id)
        if activity_id == 101:
            # End of activity 1 (result page), then the user lowers the time
            # per activity from 30 to 5 before the next activity starts.
            page.url = "https://general.global-exam.com/activity/101/result"
            controller.set_farm_target(activities=3, minutes=5)
        elif activity_id == 102:
            # Activity 2 has no result page yet: it runs into its new limit.
            clock["elapsed"] = 5 * 60 + 1
        else:
            page.url = "https://general.global-exam.com/activity/103/result"
        return True

    _run_farm_engine(monkeypatch, controller, page, fake_open, validate)

    assert visited == [101, 102, 103]
    assert opened == [(), ("101",), ("101", "102")]
    # Activity 2 was cut by the new 5-minute limit, not by the old 30 minutes.
    assert any("(5 min)" in line for line in logs)
    assert not any("(30 min)" in line for line in logs)
    complete = [payload for name, payload in events if name == "batch_complete"]
    assert complete and complete[-1]["completed"] == 3


def test_editing_farm_time_while_running_updates_the_bot_at_once(monkeypatch):
    _patch_widgets(monkeypatch)
    dashboard = _cadran_dashboard(tab="farm")
    dashboard._cadran_mount()
    logs = []
    dashboard.append_log = logs.append
    dashboard._cadran_farm_apply_live = types.MethodType(
        app.GlobalExamDashboard._cadran_farm_apply_live, dashboard
    )
    starts = []
    dashboard.start_bot = lambda: starts.append(True)
    dashboard._cadran_farm_entries["activities"].insert_text("3")
    dashboard._cadran_farm_entries["minutes"].insert_text("30")
    assert dashboard._cadran_start_farm() is True
    assert starts == [True]
    assert dashboard.bot.farm_time_target_seconds == 1800
    assert dashboard.bot.farm_activity_target == 3
    assert dashboard.bot.target_activities == 3

    # The Farm batch is running (the start click is not needed again).
    dashboard.bot.running = True
    dashboard._farm_start_requested = False
    dashboard._farm_running_started = True
    entry = dashboard._cadran_farm_entries["minutes"]
    entry.delete(0, "end")
    entry.insert_text("10")
    dashboard._cadran_farm_preview()

    assert dashboard.bot.farm_time_target_seconds == 600
    assert dashboard._farm_target["minutes"] == 10
    # The batch size chosen at start stays fixed.
    assert dashboard.bot.farm_activity_target == 3
    assert dashboard.bot.target_activities == 3
    assert any("10 min" in line for line in logs)
    assert dashboard._cadran_farm_total_lbl.kwargs["text"] == i18n.t(
        "cadran.farm.total", activities=3, minutes=10, total="30 min"
    )

    # Raising it again applies right away too.
    entry.delete(0, "end")
    entry.insert_text("45")
    dashboard._cadran_farm_preview()
    assert dashboard.bot.farm_time_target_seconds == 2700

    # A cleared or invalid field keeps the last valid limit.
    entry.delete(0, "end")
    dashboard._cadran_farm_preview()
    assert dashboard.bot.farm_time_target_seconds == 2700
    entry.insert_text("abc")
    dashboard._cadran_farm_preview()
    assert dashboard.bot.farm_time_target_seconds == 2700

    # The next Start click reads the typed value again.
    dashboard.bot.running = False
    dashboard._clear_farm_batch()
    entry.delete(0, "end")
    entry.insert_text("12")
    assert dashboard._cadran_start_farm() is True
    assert dashboard.bot.farm_time_target_seconds == 720


def test_changed_farm_time_is_logged_in_both_languages():
    for lang in ("en", "fr"):
        text = i18n.translate(lang, "farm.log.time_changed", minutes=10)
        assert "10" in text and "[FARM]" in text
    assert "10 min" in i18n.translate("fr", "farm.log.time_changed", minutes=10)
    assert "next activities" in i18n.translate("en", "farm.log.time_changed", minutes=10)


def test_preferences_panel_saves_the_live_time_not_a_stale_copy(monkeypatch):
    """Toggling "Reduce motion" saves the current slider value, not an old one."""
    saved = []
    monkeypatch.setattr(
        app.orbit_state,
        "save_settings",
        lambda path, values: saved.append(dict(values)),
    )
    slider = lambda value: SimpleNamespace(get=lambda: value)
    dashboard = SimpleNamespace(
        act_slider=slider(5),
        time_slider=slider(42),
        acc_slider=slider(85),
        question_count=20,
        rhythm_name="normal",
        auto_chain_switch=SimpleNamespace(get=lambda: 1),
        _notifications_switch=SimpleNamespace(get=lambda: 1),
        _reduce_motion_switch=SimpleNamespace(get=lambda: 1),
        _settings_job=None,
        settings={
            "minutes": 15,
            "activities": 5,
            "accuracy": 85,
            "language": "fr",
            "appearance": "system",
            "channel": "stable",
            "notifications": True,
            "reduce_motion": False,
            "auto_start": False,
            "onboarded": True,
            "update_url": "",
            "update_snooze_version": "",
            "update_snooze_until": 0,
            "update_installed_version": "",
        },
    )
    dashboard._current_settings = types.MethodType(
        app.GlobalExamDashboard._current_settings, dashboard
    )
    dashboard._save_settings_now = types.MethodType(
        app.GlobalExamDashboard._save_settings_now, dashboard
    )
    app.GlobalExamDashboard.on_preferences_toggle(dashboard)

    assert saved and saved[-1]["minutes"] == 42
    assert saved[-1]["reduce_motion"] is True
    assert dashboard.settings["minutes"] == 42


def test_between_activities_reuses_the_start_retry_budget():
    source = (ROOT / "client" / "orbit" / "engine.py").read_text(encoding="utf-8")
    block = source.split(
        "[NEXT ACTIVITY] Opening the next activity from the parcours", 1
    )[1][:1600]
    assert (
        "if await self._ensure_activity_page_with_retry():\n"
        "                            self._activity_started_at = time.monotonic()"
        in block
    )
    assert "if await self._ensure_activity_page():" not in block
