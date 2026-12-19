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

    time_not_yet = farm.progress(
        {"minutes": 2}, completed=0, elapsed_seconds=119
    )
    assert time_not_yet["reached"] is False
    assert time_not_yet["target"]["minutes"] == 2
    time_ok = farm.progress({"minutes": 2}, completed=0, elapsed_seconds=120)
    assert time_ok["reached"] is True
    assert time_ok["ratios"]["minutes"] == 1.0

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
    controller._progress_started_at = time.monotonic() - 61
    time_done = controller._farm_batch_decision(2, 25)
    assert time_done["reason"] == "farm_reached"
    assert time_done["farm"]["elapsed_seconds"] >= 60
    controller._progress_started_at = None

    controller.clear_farm_target()
    controller.score_available = True
    controller.score_correct, controller.score_total = 9, 10
    controller.set_farm_target(activities=2, score=80, minutes=1)
    controller._progress_started_at = time.monotonic() - 61
    assert controller._farm_batch_decision(1, 2) is None
    combined = controller._farm_batch_decision(2, 2)
    assert combined["reason"] == "farm_reached"
    assert combined["reported_target"] == 2
    controller._progress_started_at = None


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
    assert config.CURRENT_VERSION == "3.7.24"
