"""Farm tab: target parsing, progress, engine stop rules and Cadran UI."""

import time

import pytest

from client import app
from client.orbit import cadran, config, farm, i18n
from client.tests.test_cadran import _cadran_dashboard, _patch_widgets
from client.tests.test_engine_recovery import make_controller


def test_parse_target_accepts_any_combo_and_ignores_empty():
    assert farm.parse_target("", "", "") == (None, "cadran.farm.error.empty")
    target, error = farm.parse_target("5", "", "")
    assert error is None
    assert target == {"activities": 5, "score": 0.0, "minutes": 0}
    target, error = farm.parse_target("", "82,5", "")
    assert error is None and target["score"] == 82.5
    target, error = farm.parse_target("4", "75", "30")
    assert error is None
    assert target == {"activities": 4, "score": 75.0, "minutes": 30}


@pytest.mark.parametrize(
    "values, error_key",
    [
        (("0", "", ""), "cadran.farm.error.activities"),
        (("abc", "", ""), "cadran.farm.error.activities"),
        (("1.5", "", ""), "cadran.farm.error.activities"),
        (("1001", "", ""), "cadran.farm.error.activities"),
        (("", "0", ""), "cadran.farm.error.score"),
        (("", "101", ""), "cadran.farm.error.score"),
        (("", "nan", ""), "cadran.farm.error.score"),
        (("", "", "0"), "cadran.farm.error.minutes"),
        (("", "", "abc"), "cadran.farm.error.minutes"),
        (("", "", "1441"), "cadran.farm.error.minutes"),
    ],
)
def test_parse_target_rejects_bad_values(values, error_key):
    assert farm.parse_target(*values) == (None, error_key)
    assert i18n.CATALOG["en"][error_key]
    assert i18n.CATALOG["fr"][error_key]


def test_activity_limit_and_normalise_target():
    assert farm.activity_limit({"activities": 10, "score": 90, "minutes": 5}) == 10
    assert farm.activity_limit({"score": 80}) == farm.SCORE_ONLY_SAFETY_ACTIVITIES
    assert farm.activity_limit({"minutes": 30}) == 60
    assert farm.activity_limit({"minutes": 1}) == farm.MIN_TIME_SAFETY_ACTIVITIES
    assert farm.activity_limit({"minutes": 1440}) == farm.MAX_TIME_SAFETY_ACTIVITIES
    assert farm.normalise_target(
        {"activities": 99.6, "score": 88.88, "minutes": -3}
    ) == {"activities": 100, "score": 88.9, "minutes": 0}
    assert farm.normalise_target({"activities": "x", "score": "nan"}) == {
        "activities": 0,
        "score": 0.0,
        "minutes": 0,
    }
    assert farm.normalise_target(None) == {"activities": 0, "score": 0.0, "minutes": 0}


def test_progress_for_each_target_and_combined():
    activities = farm.progress(
        {"activities": 5}, completed=3, score_available=False, elapsed_seconds=0
    )
    assert activities["has_target"] is True
    assert activities["reached"] is False
    assert activities["ratios"]["activities"] == pytest.approx(0.6)
    assert activities["met"]["activities"] is False

    score_waiting = farm.progress(
        {"score": 80}, completed=1, score_available=False, score_percent=None
    )
    assert score_waiting["reached"] is False
    assert score_waiting["score_available"] is False
    assert score_waiting["ratios"]["score"] == 0.0
    score_ok = farm.progress(
        {"score": 80}, completed=1, score_available=True, score_percent=90
    )
    assert score_ok["reached"] is True
    assert score_ok["score"] == 90.0

    # Time is a limit per activity, so reaching it does not end the batch.
    time_not_yet = farm.progress(
        {"minutes": 2}, completed=0, elapsed_seconds=119
    )
    assert time_not_yet["reached"] is False
    assert time_not_yet["met"]["minutes"] is False
    assert time_not_yet["target"]["minutes"] == 2
    time_ok = farm.progress({"minutes": 2}, completed=0, elapsed_seconds=120)
    assert time_ok["reached"] is False
    assert time_ok["met"]["minutes"] is True
    assert time_ok["ratios"]["minutes"] == 1.0
    # Activities reached ends the batch even when the activity time is not up.
    activities_early = farm.progress(
        {"activities": 2, "minutes": 30}, completed=2, elapsed_seconds=300
    )
    assert activities_early["reached"] is True
    assert activities_early["met"]["minutes"] is False

    combined = farm.progress(
        {"activities": 5, "score": 80, "minutes": 2},
        completed=4,
        score_available=True,
        score_percent=95,
        elapsed_seconds=125,
    )
    assert combined["met"] == {"activities": False, "score": True, "minutes": True}
    assert combined["reached"] is False
    combined_done = farm.progress(
        {"activities": 5, "score": 80, "minutes": 2},
        completed=5,
        score_available=True,
        score_percent=80,
        elapsed_seconds=125,
    )
    assert combined_done["reached"] is True
    assert combined_done["overall_ratio"] == pytest.approx(1.0)
    empty = farm.progress({}, completed=4, elapsed_seconds=10)
    assert empty["has_target"] is False
    assert empty["reached"] is False
    assert farm.score_percent_from_counts(3, 4, True) == 75.0
    assert farm.score_percent_from_counts(3, 4, False) is None
    assert farm.score_percent_from_counts(0, 0, True) is None
    assert farm.format_time(45) == "45 s"
    assert farm.format_time(90) == "1 min 30 s"
    assert farm.format_time(5400) == "1 h 30 min"
    assert farm.format_total(45) == "45 s"
    assert farm.format_total(1800) == "30 min"
    assert farm.format_total(9000) == "2 h 30 min"
    assert farm.format_total(7200) == "2 h"
    # Total farm time is the activity count times the time per activity.
    assert farm.total_time_seconds({"activities": 5, "minutes": 30}) == 5 * 30 * 60
    assert farm.total_time_seconds({"activities": 1, "minutes": 1}) == 60
    assert farm.total_time_seconds({"activities": 5}) == 0
    assert farm.total_time_seconds({"minutes": 30}) == 0
    assert farm.total_time_seconds({"activities": 1000, "minutes": 1440}) == 1000 * 1440 * 60


def test_engine_stops_on_activity_score_time_and_normal_batch():
    controller = make_controller()
    assert controller._farm_batch_decision(2, 3) is None
    normal = controller._farm_batch_decision(3, 3)
    assert normal["reason"] == "completed"
    assert normal["reported_target"] == 3
    assert normal["farm"] is None

    controller.set_farm_target(activities=3)
    assert controller.has_farm_target() is True
    assert controller._farm_batch_decision(2, 3) is None
    done = controller._farm_batch_decision(3, 3)
    assert done["reason"] == "farm_reached"
    assert done["farm"]["reached"] is True
    assert done["reported_target"] == 3

    controller.clear_farm_target()
    assert controller.has_farm_target() is False

    controller.set_farm_target(score=80)
    controller.target_activities = farm.activity_limit({"score": 80})
    controller.score_correct, controller.score_total = 7, 10
    controller.score_available = True
    assert controller._farm_batch_decision(1, controller.target_activities) is None
    controller.score_correct = 8
    score_done = controller._farm_batch_decision(2, controller.target_activities)
    assert score_done["reason"] == "farm_reached"
    assert score_done["farm"]["score"] == 80.0
    assert score_done["reported_target"] == 2

    controller.clear_farm_target()
    controller.score_available = False
    controller.set_farm_target(score=80)
    assert controller._farm_batch_decision(1, 50) is None
    limit = controller._farm_batch_decision(50, 50)
    assert limit["reason"] == "farm_limit"
    assert limit["farm"]["score_available"] is False

    controller.clear_farm_target()
    controller.set_farm_target(minutes=1)
    controller._activity_started_at = time.monotonic() - 61
    # A time-limited activity alone is not a batch target: it caps each
    # activity and the batch goes on to the next activity.
    assert controller.farm_time_limit_reached() is True
    assert controller._farm_batch_decision(2, 25) is None
    assert controller.farm_progress(2)["elapsed_seconds"] >= 60
    controller._activity_started_at = None
    assert controller.farm_activity_elapsed() == 0.0

    controller.clear_farm_target()
    controller.score_available = True
    controller.score_correct, controller.score_total = 9, 10
    controller.set_farm_target(activities=2, score=80, minutes=1)
    controller._activity_started_at = time.monotonic() - 61
    assert controller._farm_batch_decision(1, 2) is None
    combined = controller._farm_batch_decision(2, 2)
    assert combined["reason"] == "farm_reached"
    assert combined["reported_target"] == 2
    # The reported time is the current activity time, not the whole batch.
    assert combined["farm"]["elapsed_seconds"] >= 60
    controller._activity_started_at = None


def test_farm_i18n_keys_exist_in_both_languages():
    keys = [key for key in i18n.CATALOG["en"] if key.startswith(("cadran.farm.", "farm."))]
    assert keys
    for key in keys:
        assert i18n.CATALOG["fr"].get(key), key
        assert i18n.CATALOG["en"][key]
    for key in ("cadran.tab.farm",):
        assert i18n.CATALOG["en"][key] and i18n.CATALOG["fr"][key]


def test_farm_tab_mounts_and_shows_target(monkeypatch):
    _patch_widgets(monkeypatch)
    dashboard = _cadran_dashboard(tab="farm")
    dashboard._cadran_mount()
    assert set(dashboard._cadran_farm_entries) == {"activities", "score", "minutes"}
    assert {
        key: row["value"].kwargs.get("text", "")
        for key, row in dashboard._cadran_farm_rows.items()
    }["activities"].startswith("0")
    dashboard._cadran_show_tab("farm", animate=False)
    assert dashboard._cadran_tab == "farm"


def test_farm_start_validation_progress_and_pause(monkeypatch):
    _patch_widgets(monkeypatch)
    dashboard = _cadran_dashboard(tab="farm")
    starts, stops = [], []
    dashboard.start_bot = lambda: starts.append(True)
    dashboard.stop_bot = lambda: stops.append(True)
    dashboard._cadran_mount()
    dashboard._cadran_show_tab("farm", animate=False)
    assert dashboard._cadran_start_farm() is False
    assert dashboard._cadran_farm_status_lbl.kwargs["text"] == i18n.t(
        "cadran.farm.error.empty"
    )
    assert starts == []

    dashboard._cadran_farm_entries["activities"].insert_text("abc")
    assert dashboard._cadran_start_farm() is False
    assert dashboard._cadran_farm_status_lbl.kwargs["text"] == i18n.t(
        "cadran.farm.error.activities"
    )

    dashboard._cadran_farm_entries["activities"].insert_text("3")
    dashboard._cadran_farm_entries["score"].insert_text("80")
    assert dashboard._cadran_start_farm() is True
    assert starts == [True]
    assert dashboard._farm_active is True
    assert dashboard._farm_target == {"activities": 3, "score": 80.0, "minutes": 0}
    assert dashboard.bot.farm_activity_target == 3
    assert dashboard.bot.farm_score_target == 80.0
    assert dashboard.bot.farm_time_target_seconds == 0
    assert dashboard.bot.target_activities == 3
    assert "3 activities" in dashboard._cadran_farm_target_lbl.kwargs["text"]
    assert "80 %" in dashboard._cadran_farm_target_lbl.kwargs["text"]

    dashboard.bot.running = True
    dashboard.bot.completed_activities = 2
    dashboard._cadran_refresh_farm()
    assert dashboard._cadran_farm_rows["activities"]["value"].kwargs["text"] == "2 / 3"
    assert dashboard._cadran_farm_rows["activities"]["bar"].value == pytest.approx(
        2 / 3
    )
    assert (
        dashboard._cadran_farm_rows["score"]["value"].kwargs["text"]
        == i18n.t("cadran.farm.progress_score_waiting", target="80")
    )
    assert dashboard._cadran_farm_status_lbl.kwargs["text"] == i18n.t(
        "cadran.farm.status.running"
    )
    assert dashboard._cadran_farm_btn._text == i18n.t("cadran.farm.pause")
    assert dashboard._cadran_farm_primary() is True
    assert stops == [True]
    assert dashboard._farm_active is False
    assert dashboard.bot.farm_activity_target == 0
    assert dashboard._cadran_farm_btn._text == i18n.t("cadran.farm.start")


def test_farm_reached_state_and_refresh(monkeypatch):
    _patch_widgets(monkeypatch)
    dashboard = _cadran_dashboard(tab="farm")
    dashboard._cadran_mount()
    dashboard._cadran_show_tab("farm", animate=False)
    dashboard._cadran_farm_entries["activities"].insert_text("2")
    dashboard._cadran_farm_entries["score"].insert_text("85")
    dashboard._cadran_farm_entries["minutes"].insert_text("10")
    assert dashboard._cadran_start_farm() is True
    dashboard.bot.running = False
    dashboard._farm_completed = True
    dashboard._farm_last_payload = {
        "completed": 2,
        "target": 2,
        "reason": "farm_reached",
        "farm": farm.progress(
            {"activities": 2, "score": 85, "minutes": 10},
            completed=2,
            score_available=True,
            score_percent=90,
            elapsed_seconds=120,
        ),
    }
    dashboard._cadran_refresh_farm()
    assert dashboard._cadran_farm_status_lbl.kwargs["text"] == i18n.t(
        "cadran.farm.status.reached"
    )
    assert dashboard._cadran_farm_bar.value == pytest.approx(1.0)
    assert dashboard._cadran_farm_rows["score"]["value"].kwargs["text"] == "90 % / 85 %"
    assert dashboard._cadran_farm_rows["minutes"]["value"].kwargs["text"] == i18n.t(
        "cadran.farm.progress_time",
        elapsed=dashboard._cadran_ui.format_duration(120),
        target=dashboard._cadran_ui.format_duration(600),
    )
    # The total time follows the typed fields: activities x time per activity.
    assert dashboard._cadran_farm_total_lbl.kwargs["text"] == i18n.t(
        "cadran.farm.total", activities=2, minutes=10, total="20 min"
    )
    assert "min per activity" in dashboard._cadran_farm_target_lbl.kwargs["text"]
    assert dashboard._cadran_farm_btn._text == i18n.t("cadran.farm.start")
    # Rebuilding for a theme/language change keeps the typed fields and target.
    dashboard._cadran_rebuild(tab="farm")
    assert dashboard._cadran_farm_entries["activities"].get() == "2"
    assert dashboard._cadran_farm_entries["score"].get() == "85"
    assert dashboard._cadran_farm_entries["minutes"].get() == "10"


def test_farm_target_is_cleared_on_normal_start(monkeypatch):
    _patch_widgets(monkeypatch)
    dashboard = _cadran_dashboard(tab="farm")
    dashboard._cadran_mount()
    dashboard.bot.farm_activity_target = 4
    dashboard.bot.farm_score_target = 70
    dashboard.bot.farm_time_target_seconds = 600
    dashboard._farm_active = True
    dashboard._farm_start_requested = True
    dashboard._clear_farm_batch()
    assert dashboard.bot.farm_activity_target == 0
    assert dashboard.bot.farm_score_target == 0
    assert dashboard.bot.farm_time_target_seconds == 0
    assert dashboard._farm_active is False
    assert dashboard._farm_start_requested is False


def test_farm_source_is_wired_and_planner_untouched():
    source = open("client/orbit/cadran_ui.py", encoding="utf-8").read()
    assert "def _cadran_build_farm" in source
    assert "def _cadran_start_farm" in source
    assert "cadran.farm.start" in source
    assert "cadran.TABS" in source
    assert "def _cadran_screen_content" in source
    assert app.cadran_widgets.CadranButton is not None
    assert "farm" in cadran.TAB_IDS
    assert cadran.TAB_IDS.index("planner") == 1
    assert config.CURRENT_VERSION == "3.7.38"


def test_farm_time_limit_opens_the_next_activity(monkeypatch):
    """A Farm activity that uses its time limit moves to the next one."""
    import asyncio
    import re
    from types import SimpleNamespace

    from client.orbit import engine, globalexam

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

    visited, opened_skips = [], []

    class FakePage:
        def __init__(self):
            self.url = globalexam.HOME_URL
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
                return {"bravo": False, "back": False}
            if script == globalexam._POPUP_CLOSE_SCRIPT:
                return {"closed": False}
            return None

    page = FakePage()

    async def fake_open_activity(active_page, **kwargs):
        opened_skips.append(tuple(kwargs.get("skip_ids") or ()))
        clock["elapsed"] = 0.0
        active_page.url = f"https://general.global-exam.com/activity/{100 + len(opened_skips)}/content/1"
        return True

    async def fake_props():
        match = re.search(r"/activity/(\d+)/content/", page.url)
        if not match:
            return None
        activity_id = int(match.group(1))
        return {
            "examPart": {"data": {"id": activity_id, "is_scorable": True}},
            "examQuestions": {"data": [{"id": activity_id * 10, "exam_answers": []}]},
            "activityPagination": {"meta": {"current_question_number": 1, "total": 1}},
        }

    async def fake_solve(q, q_idx, sabotage=False):
        controller._answer_registered = True
        controller._answer_kind = ""
        return True

    async def fake_validate(part_id, q_num):
        match = re.search(r"/activity/(\d+)/content/", page.url)
        visited.append(int(match.group(1)))
        # The activity used its 30-minute limit; no result page is reached.
        clock["elapsed"] = 31 * 60.0
        return True

    async def fake_sleep(delay):
        pass

    async def fake_close():
        return None

    async def fake_launch(playwright, args):
        context = SimpleNamespace(pages=[page], close=fake_close)
        browser = SimpleNamespace(close=fake_close)
        return context, browser

    controller._launch_browser_context = fake_launch
    controller.extract_initial_props = fake_props
    controller.solve_question = fake_solve
    controller.validate_and_advance = fake_validate

    async def fake_selectors():
        return {}

    controller.check_selectors = fake_selectors
    controller._persist_position = lambda: None
    controller._sleep = fake_sleep

    monkeypatch.setattr(globalexam, "open_activity", fake_open_activity)
    monkeypatch.setattr(engine.asyncio, "sleep", fake_sleep)
    monkeypatch.setattr(engine.orbit_state, "load_batch", lambda *a, **k: None)
    monkeypatch.setattr(engine.orbit_state, "save_batch", lambda *a, **k: None)
    monkeypatch.setattr(engine.orbit_state, "clear_batch", lambda *a, **k: None)

    class FakePlaywright:
        async def __aenter__(self):
            return SimpleNamespace()

        async def __aexit__(self, *exc_info):
            return False

    monkeypatch.setattr(
        "playwright.async_api.async_playwright", lambda: FakePlaywright()
    )

    asyncio.run(controller._run_engine())

    # Three activities, each one left when its 30-minute limit is reached.
    # Already counted activities stay skipped for the whole batch.
    assert visited == [101, 102, 103]
    assert opened_skips == [(), ("101",), ("101", "102")]
    assert globalexam.LEVELS_URL in page.gotos
    complete = [payload for name, payload in events if name == "batch_complete"]
    assert complete and complete[-1]["completed"] == 3
    assert complete[-1]["target"] == 3
    assert complete[-1]["reason"] == "farm_reached"
    assert any("Time limit reached for this activity" in line for line in logs)


def test_farm_total_time_text_in_both_languages():
    for lang, expected in (
        ("en", "Total time: 5 × 30 min per activity = 2 h 30 min"),
        ("fr", "Temps total : 5 × 30 min par activité = 2 h 30 min"),
    ):
        assert i18n.translate(lang, "cadran.farm.total", activities=5, minutes=30, total=farm.format_total(9000)) == expected
        assert "par activité" in i18n.translate(lang, "cadran.farm.time") or "per activity" in i18n.translate(lang, "cadran.farm.time")
        assert i18n.translate(lang, "farm.log.activity_time", minutes=30)
