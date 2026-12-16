"""Tests for 3.7.15: semester planner calculations, persistence and UI glue."""

import re
import stat
import types
from datetime import datetime
from pathlib import Path

import pytest

from client import app
from client.orbit import config, design as design_b, i18n, planner

ROOT = Path(__file__).resolve().parents[2]
WED = datetime(2026, 12, 16, 8, 0)  # Wednesday
THU = datetime(2026, 12, 17, 8, 0)


@pytest.fixture(autouse=True)
def restore_language():
    previous = i18n.get_language()
    yield
    i18n.set_language(previous)


def make_state(
    deadline="2026-12-20",
    minutes=240,
    slots=None,
    enabled=True,
    enabled_at=WED,
    done=0,
):
    if slots is None:
        slots = {"2": [{"start": "09:00", "end": "11:00"}]}
    state = planner.normalise_state(
        {
            "deadline": deadline,
            "needed_minutes": minutes,
            "slots": slots,
            "minutes_done": done,
        }
    )
    if enabled:
        state = planner.set_enabled(state, True, now=enabled_at)
    return state


class Entry:
    def __init__(self, value=""):
        self.value = value

    def get(self):
        return self.value


class Switch:
    def __init__(self, value=0):
        self.value = value

    def get(self):
        return self.value

    def select(self):
        self.value = 1

    def deselect(self):
        self.value = 0


# -- time and slot helpers -------------------------------------------------


def test_time_parsing_formatting_and_duration():
    assert planner.parse_time("09:00") == 540
    assert planner.parse_time("9:05") == 545
    assert planner.parse_time("09h30") == 570
    assert planner.parse_time("0:00") == 0
    assert planner.parse_time("23:59") == 1439
    for bad in ("24:00", "09:60", "abc", "", None, "-1:00"):
        assert planner.parse_time(bad) is None
    assert planner.format_time(0) == "00:00"
    assert planner.format_time(90) == "01:30"
    assert planner.format_time(1439) == "23:59"
    assert planner.format_duration(0) == "0 min"
    assert planner.format_duration(45) == "45 min"
    assert planner.format_duration(60) == "1 h"
    assert planner.format_duration(90) == "1 h 30 min"
    assert planner.format_duration(-5) == "0 min"
    assert planner.parse_deadline("2026-12-20").isoformat() == "2026-12-20"
    for bad in ("2026-02-30", "20-12-2026", "", None, "2026-13-01"):
        assert planner.parse_deadline(bad) is None


def test_slots_are_normalised_merged_and_sorted():
    raw = {
        "mon": [
            {"start": "14:00", "end": "16:00"},
            {"start": "09:00", "end": "11:00"},
            {"start": "10:30", "end": "12:00"},
        ],
        "1": {"start": "08:00", "end": "09:00"},
        "2": [{"start": "18:00", "end": "09:00"}, {"start": "bad", "end": "10:00"}],
        "tuesday": [{"start": "10:00", "end": "11:00"}],
        "wednesday": [{"start": "14:00", "end": "15:00"}],
        "7": [{"start": "08:00", "end": "09:00"}],
        "noday": [{"start": "08:00", "end": "09:00"}],
    }
    slots = planner.normalise_slots(raw)
    assert set(slots) == {str(index) for index in range(7)}
    assert slots["0"] == [
        {"start": "09:00", "end": "12:00"},
        {"start": "14:00", "end": "16:00"},
    ]
    assert slots["1"] == [
        {"start": "08:00", "end": "09:00"},
        {"start": "10:00", "end": "11:00"},
    ]
    assert slots["2"] == [{"start": "14:00", "end": "15:00"}]
    # "7" is out of the 0-6 weekday range and is ignored.
    assert slots["6"] == []


def test_default_and_broken_states_are_safe():
    defaults = planner.default_state()
    assert defaults["enabled"] is False
    assert defaults["deadline"] == ""
    assert defaults["needed_minutes"] == 0
    assert defaults["slots"] == {str(index): [] for index in range(7)}
    assert defaults["minutes_done"] == 0
    assert defaults["sessions"] == []
    assert defaults["active_session"] is None
    assert planner.normalise_state(None) == defaults
    assert planner.normalise_state("bad") == defaults
    weird = planner.normalise_state(
        {
            "deadline": "not-a-date",
            "needed_hours": 12.5,
            "minutes_done": -5,
            "missed_slots": "7",
            "processed_slots": ["a", "a", "b"],
            "sessions": [{"status": "weird"}, "bad"],
            "enabled": 1,
        }
    )
    assert weird["deadline"] == ""
    assert weird["needed_minutes"] == 750
    assert weird["minutes_done"] == 0
    assert weird["missed_slots"] == 7
    assert weird["processed_slots"] == ["a", "b"]
    assert len(weird["sessions"]) == 1
    assert weird["sessions"][0]["status"] == "completed"
    assert weird["enabled"] is True


# -- schedule calculation --------------------------------------------------


def test_plan_splits_work_proportionally_across_free_slots():
    slots = {
        "2": [{"start": "09:00", "end": "11:00"}],  # Wed 16
        "4": [{"start": "09:00", "end": "11:00"}],  # Fri 18
    }
    state = make_state(minutes=180, slots=slots)
    plan = planner.calculate_plan(state, now=WED)
    assert plan["configured"] is True
    assert plan["feasible"] is True
    assert plan["warnings"] == []
    assert plan["available_minutes"] == 240
    assert plan["planned_minutes"] == 180
    assert [slot["planned_minutes"] for slot in plan["free_slots"]] == [90, 90]
    assert [day["planned_minutes"] for day in plan["per_day"]] == [90, 90]
    assert [day["free_minutes"] for day in plan["per_day"]] == [120, 120]
    assert plan["next_slot"]["date"] == "2026-12-16"

    # Completed work lowers the remaining split.
    state = make_state(minutes=180, slots=slots, done=60)
    plan = planner.calculate_plan(state, now=WED)
    assert plan["remaining_minutes"] == 120
    assert [slot["planned_minutes"] for slot in plan["free_slots"]] == [60, 60]
    assert plan["progress_ratio"] == pytest.approx(60 / 180)

    # Already finished work leaves zero planned minutes.
    state = make_state(minutes=180, slots=slots, done=180)
    plan = planner.calculate_plan(state, now=WED)
    assert plan["remaining_minutes"] == 0
    assert plan["planned_minutes"] == 0
    assert plan["next_slot"] is None
    assert plan["feasible"] is True


def test_plan_uses_largest_remainder_for_three_slots_in_one_day():
    state = make_state(
        minutes=100,
        slots={
            "2": [
                {"start": "09:00", "end": "10:00"},
                {"start": "11:00", "end": "12:00"},
                {"start": "13:00", "end": "14:00"},
            ]
        },
    )
    plan = planner.calculate_plan(state, now=WED)
    assert [slot["planned_minutes"] for slot in plan["free_slots"]] == [34, 33, 33]
    assert sum(slot["planned_minutes"] for slot in plan["free_slots"]) == 100
    assert len(plan["per_day"]) == 1
    assert len(plan["per_day"][0]["slots"]) == 3
    assert plan["per_day"][0]["free_minutes"] == 180
    assert plan["per_day"][0]["planned_minutes"] == 100


def test_plan_warns_when_deadline_is_too_close_and_shows_shortfall():
    slots = {
        "2": [{"start": "09:00", "end": "11:00"}],
        "4": [{"start": "09:00", "end": "11:00"}],
    }
    state = make_state(minutes=300, slots=slots)
    plan = planner.calculate_plan(state, now=WED)
    assert plan["feasible"] is False
    assert plan["available_minutes"] == 240
    assert plan["planned_minutes"] == 240
    assert plan["shortfall_minutes"] == 60
    warning = next(
        item for item in plan["warnings"] if item["code"] == "too_little_time"
    )
    assert warning["shortfall_minutes"] == 60
    assert warning["available_minutes"] == 240
    assert warning["remaining_minutes"] == 300
    assert warning["no_free_time"] is False
    assert warning["deadline_passed"] is False


def test_plan_warns_with_no_free_time_and_past_deadline():
    empty = make_state(minutes=120, slots={})
    plan = planner.calculate_plan(empty, now=WED)
    assert plan["available_minutes"] == 0
    assert plan["feasible"] is False
    warning = next(
        item for item in plan["warnings"] if item["code"] == "too_little_time"
    )
    assert warning["no_free_time"] is True
    assert warning["shortfall_minutes"] == 120

    past = make_state(deadline="2026-12-15", minutes=120, slots={"1": [{"start": "09:00", "end": "11:00"}]})
    plan = planner.calculate_plan(past, now=WED)
    assert plan["deadline_passed"] is True
    assert plan["available_minutes"] == 0
    assert plan["free_slots"] == []
    codes = [item["code"] for item in plan["warnings"]]
    assert "deadline_passed" in codes
    assert "too_little_time" in codes
    assert plan["feasible"] is False

    incomplete = planner.calculate_plan(planner.default_state(), now=WED)
    codes = [item["code"] for item in incomplete["warnings"]]
    assert "deadline_missing" in codes
    assert "needed_missing" in codes
    assert incomplete["configured"] is False


def test_plan_clips_current_slot_and_includes_deadline_day_only():
    state = make_state(
        deadline="2026-12-18",  # Friday
        minutes=120,
        slots={
            "2": [{"start": "09:00", "end": "11:00"}],
            "4": [{"start": "09:00", "end": "10:00"}],
            "5": [{"start": "09:00", "end": "12:00"}],  # after deadline
        },
    )
    mid = planner.calculate_plan(state, now=datetime(2026, 12, 16, 10, 0))
    # Current Wednesday slot has 60 min left, Friday deadline day has 60.
    assert [slot["available_minutes"] for slot in mid["free_slots"]] == [60, 60]
    assert [slot["is_current"] for slot in mid["free_slots"]] == [True, False]
    assert mid["available_minutes"] == 120
    assert [slot["planned_minutes"] for slot in mid["free_slots"]] == [60, 60]
    # Saturday is after the deadline and never appears.
    assert all(slot["date"] <= "2026-12-18" for slot in mid["free_slots"])
    after = planner.calculate_plan(state, now=datetime(2026, 12, 16, 11, 0))
    assert [slot["date"] for slot in after["free_slots"]] == ["2026-12-18"]


def test_plan_available_mid_slot_is_remaining_time():
    state = make_state(
        minutes=60,
        slots={"2": [{"start": "09:00", "end": "11:00"}]},
    )
    plan = planner.calculate_plan(state, now=datetime(2026, 12, 16, 10, 30))
    slot = plan["free_slots"][0]
    assert slot["is_current"] is True
    assert slot["available_minutes"] == 30
    assert slot["planned_minutes"] == 30


# -- tick state machine ----------------------------------------------------


def test_tick_starts_current_slot_and_stops_at_slot_end():
    state = make_state(minutes=240)
    new, actions, events, changed = planner.tick(
        state, now=datetime(2026, 12, 16, 9, 0), bot_running=False
    )
    assert changed is True
    assert actions == [{"type": "start_bot"}]
    assert events[0]["type"] == "slot_started"
    assert events[0]["planned_minutes"] == 120
    assert events[0]["until"] == "11:00"
    active = new["active_session"]
    assert active["owned"] is True
    assert active["started"] is False
    assert new["processed_slots"] == ["2026-12-16T09:00-11:00"]

    new, actions, events, _ = planner.tick(
        new, now=datetime(2026, 12, 16, 9, 0), bot_running=True
    )
    assert actions == [] and events == []
    assert new["active_session"]["started"] is True
    assert new["active_session"]["stop_at_ts"] == new["active_session"]["slot_end_ts"]

    new, actions, events, _ = planner.tick(
        new, now=datetime(2026, 12, 16, 10, 0), bot_running=True
    )
    assert actions == [] and events == []
    assert new["minutes_done"] == pytest.approx(60.0)

    new, actions, events, _ = planner.tick(
        new, now=datetime(2026, 12, 16, 11, 0), bot_running=True
    )
    assert actions == [{"type": "stop_bot", "reason": "planner"}]
    ended = next(item for item in events if item["type"] == "slot_ended")
    assert ended["status"] == "completed"
    assert ended["actual_minutes"] == pytest.approx(120.0)
    assert new["minutes_done"] == pytest.approx(120.0)
    assert new["active_session"] is None
    assert new["sessions"][-1]["status"] == "completed"


def test_tick_stops_owned_bot_at_planned_time_before_slot_end():
    state = make_state(
        minutes=60,
        slots={
            "2": [{"start": "09:00", "end": "13:00"}],
            "4": [{"start": "09:00", "end": "13:00"}],
        },
    )
    # 60 minutes over two 240-minute slots: 30 minutes in each slot.
    new, actions, _, _ = planner.tick(
        state, now=datetime(2026, 12, 16, 9, 0), bot_running=False
    )
    assert actions == [{"type": "start_bot"}]
    new, _, _, _ = planner.tick(
        new, now=datetime(2026, 12, 16, 9, 0), bot_running=True
    )
    stop_at = new["active_session"]["stop_at_ts"]
    assert stop_at == datetime(2026, 12, 16, 9, 30).timestamp()

    new, actions, events, _ = planner.tick(
        new, now=datetime(2026, 12, 16, 9, 20), bot_running=True
    )
    assert actions == [] and events == []
    assert new["minutes_done"] == pytest.approx(20.0)

    new, actions, events, _ = planner.tick(
        new, now=datetime(2026, 12, 16, 9, 30, 30), bot_running=True
    )
    assert actions == [{"type": "stop_bot", "reason": "planner"}]
    ended = next(item for item in events if item["type"] == "slot_ended")
    assert ended["status"] == "completed"
    assert ended["actual_minutes"] == pytest.approx(30.0)
    assert new["minutes_done"] == pytest.approx(30.0)
    assert new["active_session"] is None

    # The same slot never starts a second time.
    later, actions, events, changed = planner.tick(
        new, now=datetime(2026, 12, 16, 10, 0), bot_running=False
    )
    assert actions == [] and events == [] and changed is False
    assert later["active_session"] is None


def test_tick_opening_mid_slot_works_remaining_time_only():
    state = make_state(minutes=60)
    new, actions, events, _ = planner.tick(
        state, now=datetime(2026, 12, 16, 10, 0), bot_running=False
    )
    assert actions == [{"type": "start_bot"}]
    assert events[0]["planned_minutes"] == 60
    new, _, _, _ = planner.tick(
        new, now=datetime(2026, 12, 16, 10, 0), bot_running=True
    )
    assert new["active_session"]["stop_at_ts"] == datetime(
        2026, 12, 16, 11, 0
    ).timestamp()


def test_tick_counts_manual_batch_without_stopping_it():
    state = make_state(minutes=240)
    new, actions, events, _ = planner.tick(
        state, now=datetime(2026, 12, 16, 9, 0), bot_running=True
    )
    assert actions == []
    assert events == [{"type": "already_running", "planned_minutes": 120}]
    assert new["active_session"]["owned"] is False
    assert new["active_session"]["started"] is True

    new, actions, events, _ = planner.tick(
        new, now=datetime(2026, 12, 16, 10, 0), bot_running=True
    )
    assert actions == [] and events == []
    assert new["minutes_done"] == pytest.approx(60.0)

    new, actions, events, _ = planner.tick(
        new, now=datetime(2026, 12, 16, 11, 0), bot_running=True
    )
    assert actions == []
    ended = next(item for item in events if item["type"] == "slot_ended")
    assert ended["status"] == "manual"
    assert ended["actual_minutes"] == pytest.approx(120.0)
    assert new["active_session"] is None
    assert new["minutes_done"] == pytest.approx(120.0)


def test_tick_restarts_batch_that_finished_early_in_owned_slot():
    state = make_state(minutes=120)
    new, _, _, _ = planner.tick(
        state, now=datetime(2026, 12, 16, 9, 0), bot_running=False
    )
    new, _, _, _ = planner.tick(
        new, now=datetime(2026, 12, 16, 9, 0), bot_running=True
    )
    new, _, _, _ = planner.tick(
        new, now=datetime(2026, 12, 16, 9, 50), bot_running=True
    )
    assert new["minutes_done"] == pytest.approx(50.0)

    new, actions, events, _ = planner.tick(
        new,
        now=datetime(2026, 12, 16, 10, 0),
        bot_running=False,
        batch_completed=True,
    )
    assert actions == [{"type": "start_bot"}]
    assert events == [{"type": "batch_restarted"}]
    assert new["active_session"] is not None
    assert new["active_session"]["owned"] is True
    assert new["minutes_done"] == pytest.approx(50.0)

    new, actions, events, _ = planner.tick(
        new, now=datetime(2026, 12, 16, 10, 10), bot_running=True
    )
    assert actions == [] and events == []
    assert new["minutes_done"] == pytest.approx(60.0)


def test_tick_notifies_once_when_user_pauses_and_marks_incomplete():
    state = make_state(minutes=120)
    new, _, _, _ = planner.tick(
        state, now=datetime(2026, 12, 16, 9, 0), bot_running=False
    )
    new, _, _, _ = planner.tick(
        new, now=datetime(2026, 12, 16, 9, 0), bot_running=True
    )
    new, _, _, _ = planner.tick(
        new, now=datetime(2026, 12, 16, 9, 20), bot_running=True
    )
    assert new["minutes_done"] == pytest.approx(20.0)

    new, actions, events, _ = planner.tick(
        new, now=datetime(2026, 12, 16, 9, 30), bot_running=False
    )
    assert actions == []
    assert events == [{"type": "session_paused"}]
    assert new["active_session"]["paused_notified"] is True

    new, actions, events, _ = planner.tick(
        new, now=datetime(2026, 12, 16, 9, 40), bot_running=False
    )
    assert actions == [] and events == []
    assert new["minutes_done"] == pytest.approx(20.0)

    new, actions, events, _ = planner.tick(
        new, now=datetime(2026, 12, 16, 11, 0), bot_running=False
    )
    assert actions == []
    ended = next(item for item in events if item["type"] == "slot_ended")
    assert ended["status"] == "incomplete"
    assert new["sessions"][-1]["status"] == "incomplete"
    assert new["minutes_done"] == pytest.approx(20.0)


def test_tick_marks_missed_slots_once_and_starts_current_slot():
    state = make_state(
        minutes=180,
        slots={
            "2": [
                {"start": "09:00", "end": "10:00"},
                {"start": "14:00", "end": "16:00"},
            ]
        },
        enabled_at=WED,
    )
    new, actions, events, _ = planner.tick(
        state, now=datetime(2026, 12, 16, 15, 0), bot_running=False
    )
    missed = next(item for item in events if item["type"] == "slot_missed")
    assert missed["count"] == 1
    started = next(item for item in events if item["type"] == "slot_started")
    assert started["planned_minutes"] == 60
    assert started["until"] == "16:00"
    assert actions == [{"type": "start_bot"}]
    assert new["missed_slots"] == 1
    assert "2026-12-16T09:00-10:00" in new["processed_slots"]
    assert "2026-12-16T14:00-16:00" in new["processed_slots"]
    assert [item["status"] for item in new["sessions"]] == ["missed"]

    again, actions, events, _ = planner.tick(
        new, now=datetime(2026, 12, 16, 15, 5), bot_running=False
    )
    assert actions == [{"type": "start_bot"}]
    assert not any(item["type"] == "slot_missed" for item in events)
    assert again["missed_slots"] == 1
    assert again["processed_slots"] == new["processed_slots"]


def test_tick_missed_days_and_goal_reached_stops_everything():
    # Friday 18 slot missed while the app is closed over the weekend.
    state = make_state(
        deadline="2026-12-20",
        minutes=120,
        slots={"4": [{"start": "09:00", "end": "10:00"}]},
        enabled_at=datetime(2026, 12, 18, 8, 0),
    )
    new, actions, events, _ = planner.tick(
        state, now=datetime(2026, 12, 19, 12, 0), bot_running=False
    )
    assert actions == []
    missed = next(item for item in events if item["type"] == "slot_missed")
    assert missed["count"] == 1
    assert new["missed_slots"] == 1
    assert new["minutes_done"] == 0
    assert new["sessions"][-1]["status"] == "missed"

    # Past deadline: no start, no active session.
    past = make_state(
        deadline="2026-12-16",
        minutes=60,
        slots={"2": [{"start": "09:00", "end": "11:00"}]},
        enabled_at=datetime(2026, 12, 16, 8, 0),
    )
    new_past, actions, _, _ = planner.tick(
        past, now=datetime(2026, 12, 17, 9, 0), bot_running=False
    )
    assert actions == []
    assert new_past["active_session"] is None
    assert new_past["minutes_done"] == 0


def test_tick_goal_reached_stops_bot_and_future_slots_do_not_start():
    state = make_state(
        minutes=10,
        slots={"2": [{"start": "09:00", "end": "11:00"}]},
    )
    new, actions, _, _ = planner.tick(
        state, now=datetime(2026, 12, 16, 9, 0), bot_running=False
    )
    assert actions == [{"type": "start_bot"}]
    new, _, _, _ = planner.tick(
        new, now=datetime(2026, 12, 16, 9, 0), bot_running=True
    )
    assert new["active_session"]["stop_at_ts"] == datetime(
        2026, 12, 16, 9, 10
    ).timestamp()

    new, actions, events, _ = planner.tick(
        new, now=datetime(2026, 12, 16, 9, 10), bot_running=True
    )
    assert actions == [{"type": "stop_bot", "reason": "planner"}]
    goal = next(item for item in events if item["type"] == "goal_reached")
    assert goal["minutes_done"] == pytest.approx(10.0)
    assert new["minutes_done"] == pytest.approx(10.0)
    assert new["sessions"][-1]["status"] == "goal_reached"
    assert new["active_session"] is None
    assert new["goal_announced"] is True

    new, actions, events, _ = planner.tick(
        new, now=datetime(2026, 12, 16, 9, 20), bot_running=False
    )
    assert actions == [] and events == []

    # A new Friday slot is consumed without a launch because the goal is done.
    new["slots"] = planner.normalise_slots(
        {"2": [{"start": "09:00", "end": "11:00"}], "4": [{"start": "09:00", "end": "11:00"}]}
    )
    new, actions, events, _ = planner.tick(
        new, now=datetime(2026, 12, 18, 9, 0), bot_running=False
    )
    assert actions == []
    assert not any(item["type"] == "goal_reached" for item in events)
    assert new["active_session"] is None
    assert "2026-12-18T09:00-11:00" in new["processed_slots"]


def test_tick_sleep_past_slot_end_accounts_only_slot_time_and_marks_other_slots_missed():
    state = make_state(
        minutes=240,
        slots={
            "2": [
                {"start": "09:00", "end": "11:00"},
                {"start": "12:00", "end": "13:00"},
            ]
        },
    )
    new, _, _, _ = planner.tick(
        state, now=datetime(2026, 12, 16, 9, 0), bot_running=False
    )
    new, _, _, _ = planner.tick(
        new, now=datetime(2026, 12, 16, 9, 0), bot_running=True
    )
    new, _, _, _ = planner.tick(
        new, now=datetime(2026, 12, 16, 10, 0), bot_running=True
    )
    assert new["minutes_done"] == pytest.approx(60.0)

    # The laptop slept until 15:00. The bot flag still says running, but only
    # the slot time until 11:00 can be counted, and the 12:00 slot is missed.
    new, actions, events, _ = planner.tick(
        new, now=datetime(2026, 12, 16, 15, 0), bot_running=True
    )
    assert actions == [{"type": "stop_bot", "reason": "planner"}]
    ended = next(item for item in events if item["type"] == "slot_ended")
    assert ended["status"] == "completed"
    assert ended["actual_minutes"] == pytest.approx(120.0)
    missed = next(item for item in events if item["type"] == "slot_missed")
    assert missed["count"] == 1
    assert new["minutes_done"] == pytest.approx(120.0)
    assert new["missed_slots"] == 1
    assert new["active_session"] is None


def test_tick_disabled_does_nothing_and_disabling_stops_owned_session():
    state = make_state(minutes=120, enabled=False)
    new, actions, events, changed = planner.tick(
        state, now=datetime(2026, 12, 16, 9, 0), bot_running=False
    )
    assert actions == [] and events == [] and changed is False
    assert new["active_session"] is None

    active_state = make_state(minutes=120)
    new, _, _, _ = planner.tick(
        active_state, now=datetime(2026, 12, 16, 9, 0), bot_running=False
    )
    new, _, _, _ = planner.tick(
        new, now=datetime(2026, 12, 16, 9, 0), bot_running=True
    )
    disabled = planner.set_enabled(new, False, now=datetime(2026, 12, 16, 9, 20))
    assert disabled["minutes_done"] == 0
    assert disabled["active_session"] is not None
    stopped, actions, events, _ = planner.tick(
        disabled, now=datetime(2026, 12, 16, 9, 20), bot_running=True
    )
    assert actions == [{"type": "stop_bot", "reason": "planner"}]
    assert events == [{"type": "session_cancelled", "reason": "disabled"}]
    assert stopped["minutes_done"] == pytest.approx(20.0)
    assert stopped["sessions"][-1]["status"] == "cancelled"
    assert stopped["active_session"] is None


def test_tick_schedule_edit_cancels_active_slot_before_its_end():
    state = make_state(minutes=120)
    new, _, _, _ = planner.tick(
        state, now=datetime(2026, 12, 16, 9, 0), bot_running=False
    )
    new, _, _, _ = planner.tick(
        new, now=datetime(2026, 12, 16, 9, 0), bot_running=True
    )
    edited = dict(new)
    edited["slots"] = planner.normalise_slots({"5": [{"start": "09:00", "end": "11:00"}]})
    stopped, actions, events, _ = planner.tick(
        edited, now=datetime(2026, 12, 16, 9, 30), bot_running=True
    )
    assert actions == [{"type": "stop_bot", "reason": "planner"}]
    assert events == [{"type": "session_cancelled", "reason": "schedule"}]
    assert stopped["minutes_done"] == pytest.approx(30.0)
    assert stopped["sessions"][-1]["status"] == "cancelled"


def test_tick_slot_never_started_ends_without_stop_action():
    state = make_state(minutes=120)
    new, actions, _, _ = planner.tick(
        state, now=datetime(2026, 12, 16, 9, 0), bot_running=False
    )
    assert actions == [{"type": "start_bot"}]
    new, actions, events, _ = planner.tick(
        new, now=datetime(2026, 12, 16, 9, 10), bot_running=False
    )
    assert actions == [{"type": "start_bot"}] and events == []
    new, actions, events, _ = planner.tick(
        new, now=datetime(2026, 12, 16, 11, 0), bot_running=False
    )
    assert actions == []
    ended = next(item for item in events if item["type"] == "slot_ended")
    assert ended["status"] == "not_started"
    assert new["sessions"][-1]["status"] == "not_started"
    assert new["active_session"] is None
    assert new["minutes_done"] == 0


def test_restart_during_slot_resumes_remaining_time_and_after_slot_keeps_it_closed():
    state = make_state(minutes=90)
    new, _, _, _ = planner.tick(
        state, now=datetime(2026, 12, 16, 9, 0), bot_running=False
    )
    new, _, _, _ = planner.tick(
        new, now=datetime(2026, 12, 16, 9, 0), bot_running=True
    )
    new, _, _, _ = planner.tick(
        new, now=datetime(2026, 12, 16, 9, 30), bot_running=True
    )
    assert new["minutes_done"] == pytest.approx(30.0)
    assert new["active_session"] is not None

    recovered, changed = planner.recover_after_restart(
        new, now=datetime(2026, 12, 16, 10, 0)
    )
    assert changed is True
    assert recovered["active_session"] is None
    assert recovered["sessions"][-1]["status"] == "incomplete"
    assert recovered["sessions"][-1]["actual_minutes"] == pytest.approx(30.0)
    assert recovered["minutes_done"] == pytest.approx(30.0)
    # The current slot is released so the next tick starts the remaining work.
    assert "2026-12-16T09:00-11:00" not in recovered["processed_slots"]
    resumed, actions, events, _ = planner.tick(
        recovered, now=datetime(2026, 12, 16, 10, 0), bot_running=False
    )
    assert actions == [{"type": "start_bot"}]
    slot_planned = next(
        item["planned_minutes"]
        for item in events
        if item["type"] == "slot_started"
    )
    # 60 minutes left in the slot and 60 minutes of work left.
    assert slot_planned == 60
    assert resumed["active_session"]["owned"] is True

    # If the app opens after the slot ended, the processed slot stays consumed.
    late, changed = planner.recover_after_restart(
        new, now=datetime(2026, 12, 16, 12, 0)
    )
    assert changed is True
    assert "2026-12-16T09:00-11:00" in late["processed_slots"]
    _, actions, events, _ = planner.tick(
        late, now=datetime(2026, 12, 16, 12, 0), bot_running=False
    )
    assert actions == []
    assert not any(item["type"] == "slot_missed" for item in events)

    untouched, changed = planner.recover_after_restart(
        state, now=datetime(2026, 12, 16, 9, 0)
    )
    assert changed is False
    assert untouched["active_session"] is None


def test_set_enabled_preserves_progress_and_resets_missed_window():
    old = make_state(
        minutes=240, slots={"2": [{"start": "09:00", "end": "11:00"}]}, done=60
    )
    old["sessions"] = [
        {
            "id": "x",
            "date": "2026-12-15",
            "start": "09:00",
            "end": "10:00",
            "planned_minutes": 60,
            "actual_minutes": 60,
            "status": "completed",
            "at": 1.0,
        }
    ]
    later = datetime(2026, 12, 18, 12, 0)
    disabled = planner.set_enabled(old, False, now=later)
    assert disabled["enabled"] is False
    assert disabled["minutes_done"] == old["minutes_done"]
    assert disabled["sessions"] == old["sessions"]
    reenabled = planner.set_enabled(disabled, True, now=later)
    assert reenabled["enabled"] is True
    assert reenabled["tracking_since"] == later.timestamp()
    assert reenabled["minutes_done"] == old["minutes_done"]
    assert reenabled["sessions"] == old["sessions"]


# -- persistence -----------------------------------------------------------


def test_planner_state_roundtrip_and_permissions(tmp_path):
    path = tmp_path / "planner.json"
    state = make_state(
        minutes=750,
        slots={
            "0": [{"start": "09:00", "end": "11:30"}],
            "4": [
                {"start": "14:00", "end": "15:00"},
                {"start": "16:00", "end": "17:00"},
            ],
        },
        done=45,
    )
    new, _, _, _ = planner.tick(state, now=datetime(2026, 12, 16, 9, 0))
    new["processed_slots"].append("2026-12-14T09:00-10:00")
    new["missed_slots"] = 2
    new["sessions"].append(
        {
            "id": "2026-12-14T09:00-10:00",
            "date": "2026-12-14",
            "start": "09:00",
            "end": "10:00",
            "planned_minutes": 0,
            "actual_minutes": 0,
            "status": "missed",
            "at": 1.0,
        }
    )
    assert planner.save_state(path, new) is True
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert [item.name for item in tmp_path.iterdir()] == ["planner.json"]
    loaded = planner.load_state(path)
    assert loaded["deadline"] == "2026-12-20"
    assert loaded["needed_minutes"] == 750
    assert loaded["minutes_done"] == 45
    assert loaded["slots"] == planner.normalise_slots(new["slots"])
    assert loaded["processed_slots"] == new["processed_slots"]
    assert loaded["missed_slots"] == 2
    assert loaded["sessions"] == new["sessions"]
    assert loaded["active_session"] == new["active_session"]
    assert loaded["enabled"] == new["enabled"]
    assert loaded["tracking_since"] == new["tracking_since"]

    # A second save replaces the file cleanly.
    new["needed_minutes"] = 900
    new["minutes_done"] = 90
    assert planner.save_state(path, new) is True
    again = planner.load_state(path)
    assert again["needed_minutes"] == 900
    assert again["minutes_done"] == 90
    assert len(list(tmp_path.iterdir())) == 1


@pytest.mark.parametrize(
    "payload",
    [
        "",
        "{not json",
        "[]",
        '{"deadline": "2026-12-20", "minutes_done": NaN}',
        '"text"',
    ],
)
def test_planner_load_falls_back_to_defaults_on_bad_files(tmp_path, payload):
    path = tmp_path / "planner.json"
    path.write_text(payload, encoding="utf-8")
    loaded = planner.load_state(path)
    assert loaded == planner.default_state()


def test_planner_load_missing_file_and_save_failure(tmp_path):
    missing = tmp_path / "missing" / "planner.json"
    assert planner.load_state(missing) == planner.default_state()
    # Writing into a directory path fails cleanly instead of raising.
    directory = tmp_path / "folder"
    directory.mkdir()
    assert planner.save_state(directory, planner.default_state()) is False


def test_planner_state_path_is_in_user_data_dir():
    assert config.PLANNER_STATE_PATH == str(Path(config.DATA_DIR) / "planner.json")
    assert config.PLANNER_STATE_PATH.startswith(config.DATA_DIR)


# -- dashboard glue --------------------------------------------------------


def test_dashboard_planner_event_texts_exist_in_both_languages():
    dashboard = types.SimpleNamespace(_tr=lambda key, **kwargs: i18n.t(key, **kwargs))
    method = types.MethodType(app.GlobalExamDashboard._planner_event_text, dashboard)
    events = [
        {"type": "slot_started", "planned_minutes": 90, "until": "11:00"},
        {"type": "already_running", "planned_minutes": 60},
        {"type": "batch_restarted"},
        {"type": "slot_ended", "status": "completed", "actual_minutes": 60},
        {"type": "slot_ended", "status": "incomplete", "actual_minutes": 30},
        {"type": "slot_ended", "status": "not_started", "actual_minutes": 0},
        {"type": "slot_ended", "status": "manual", "actual_minutes": 60},
        {"type": "session_paused"},
        {"type": "session_cancelled", "reason": "disabled"},
        {"type": "slot_missed", "count": 3},
        {"type": "goal_reached", "minutes_done": 600, "needed_minutes": 600},
    ]
    for language in ("en", "fr"):
        i18n.set_language(language)
        for event in events:
            text = method(event)
            assert text and not text.startswith("planner.")
            assert "[PLANNER]" in text


def test_dashboard_planner_outputs_use_existing_catalog_keys():
    source = (ROOT / "client" / "app.py").read_text(encoding="utf-8")
    keys = set(re.findall(r'"(planner\.[a-z0-9_.]+)"', source))
    assert keys
    for key in keys:
        if key.endswith("."):
            continue
        assert key in i18n.CATALOG["en"], key
        assert key in i18n.CATALOG["fr"], key
    assert "page_inner(\"planning\")" in source
    assert "planner_progress_card" in source
    assert "planning" in design_b.RAIL_PAGES
    assert "planning" in design_b.RAIL_ICONS
    assert design_b.RAIL_LABEL_KEYS["planning"] == "nav.planning"
    assert i18n.CATALOG["en"]["nav.planning"] == "Planning"
    assert i18n.CATALOG["fr"]["nav.planning"] == "Planning"


def test_dashboard_save_planner_reads_form_and_persists(tmp_path, monkeypatch):
    path = tmp_path / "planner.json"
    monkeypatch.setattr(config, "PLANNER_STATE_PATH", str(path))
    logs = []
    statuses = []
    state = make_state(minutes=600, slots={}, done=30)
    state["sessions"] = [
        {
            "id": "old",
            "date": "2026-12-15",
            "start": "09:00",
            "end": "10:00",
            "planned_minutes": 60,
            "actual_minutes": 60,
            "status": "completed",
            "at": 1.0,
        }
    ]
    dashboard = types.SimpleNamespace(
        _planner_state=state,
        planner_deadline_entry=Entry(" 2026-12-20 "),
        planner_needed_entry=Entry("12,5"),
        planner_day_switches={index: Switch(1 if index == 0 else 0) for index in range(7)},
        planner_day_starts={index: Entry("") for index in range(7)},
        planner_day_ends={index: Entry("") for index in range(7)},
        append_log=logs.append,
        _tr=lambda key, **kwargs: i18n.t(key, **kwargs),
        _planner_set_form_status=lambda key="", tone="muted", **kw: statuses.append((key, tone, kw)),
        _refresh_planner_ui=lambda state=None: None,
        _planner_tick=lambda reschedule=True: None,
        planner_form_status_lbl=None,
        _design_colors=None,
    )
    dashboard.planner_day_starts[0] = Entry("09:00")
    dashboard.planner_day_ends[0] = Entry("11:30")
    dashboard._read_planner_form = types.MethodType(
        app.GlobalExamDashboard._read_planner_form, dashboard
    )
    dashboard.save_planner = types.MethodType(
        app.GlobalExamDashboard.save_planner, dashboard
    )
    assert dashboard.save_planner() is True
    saved = planner.load_state(path)
    assert saved["deadline"] == "2026-12-20"
    assert saved["needed_minutes"] == 750
    assert saved["slots"]["0"] == [{"start": "09:00", "end": "11:30"}]
    assert saved["minutes_done"] == 30
    assert saved["sessions"] == state["sessions"]
    assert statuses[-1][0] == "planner.saved"
    assert logs and logs[-1].startswith("[PLANNER]")
    assert path.exists()


def test_dashboard_planner_form_rejects_invalid_values(tmp_path, monkeypatch):
    path = tmp_path / "planner.json"
    monkeypatch.setattr(config, "PLANNER_STATE_PATH", str(path))
    statuses = []
    state = make_state(minutes=600, slots={})
    dashboard = types.SimpleNamespace(
        _planner_state=state,
        planner_deadline_entry=Entry("2026-12-20"),
        planner_needed_entry=Entry("10"),
        planner_day_switches={index: Switch(1 if index == 0 else 0) for index in range(7)},
        planner_day_starts={index: Entry("09:00") for index in range(7)},
        planner_day_ends={index: Entry("11:00") for index in range(7)},
        append_log=lambda text: None,
        _tr=lambda key, **kwargs: i18n.t(key, **kwargs),
        _planner_set_form_status=lambda key="", tone="muted", **kw: statuses.append((key, kw)),
        _refresh_planner_ui=lambda state=None: None,
        _planner_tick=lambda reschedule=True: None,
    )
    dashboard._read_planner_form = types.MethodType(
        app.GlobalExamDashboard._read_planner_form, dashboard
    )
    dashboard.save_planner = types.MethodType(
        app.GlobalExamDashboard.save_planner, dashboard
    )
    dashboard.planner_deadline_entry.value = "2026-02-30"
    assert dashboard.save_planner() is False
    assert statuses[-1][0] == "planner.error.deadline"

    dashboard.planner_deadline_entry.value = "2026-12-20"
    dashboard.planner_needed_entry.value = "abc"
    assert dashboard.save_planner() is False
    assert statuses[-1][0] == "planner.error.needed"

    dashboard.planner_needed_entry.value = "-2"
    assert dashboard.save_planner() is False
    assert statuses[-1][0] == "planner.error.needed"

    dashboard.planner_needed_entry.value = "10"
    dashboard.planner_day_starts[0].value = "25:00"
    assert dashboard.save_planner() is False
    assert statuses[-1][0] == "planner.error.time"
    assert statuses[-1][1]["day"] == i18n.t("planner.day.mon")

    dashboard.planner_day_starts[0].value = "12:00"
    dashboard.planner_day_ends[0].value = "09:00"
    assert dashboard.save_planner() is False
    assert statuses[-1][0] == "planner.error.end_after_start"
    assert not path.exists()


def test_dashboard_planner_enable_toggle_saves_and_logs(tmp_path, monkeypatch):
    path = tmp_path / "planner.json"
    monkeypatch.setattr(config, "PLANNER_STATE_PATH", str(path))
    logs = []
    statuses = []
    state = make_state(minutes=600, slots={}, enabled=False)
    switch = Switch(1)
    dashboard = types.SimpleNamespace(
        _planner_state=state,
        planner_enabled_switch=switch,
        save_planner=lambda silent=False: True,
        append_log=logs.append,
        _tr=lambda key, **kwargs: i18n.t(key, **kwargs),
        _planner_set_form_status=lambda key="", tone="muted", **kw: statuses.append(key),
        _refresh_planner_ui=lambda state=None: None,
        _planner_tick=lambda reschedule=True: None,
    )
    method = types.MethodType(
        app.GlobalExamDashboard.on_planner_enabled_toggle, dashboard
    )
    method()
    assert switch.get() == 1
    saved = planner.load_state(path)
    assert saved["enabled"] is True
    assert saved["tracking_since"] > 0
    assert logs[-1] == i18n.t("planner.log.enabled")
    assert statuses[-1] == "planner.enabled_on"

    switch.value = 0
    method()
    saved = planner.load_state(path)
    assert saved["enabled"] is False
    assert logs[-1] == i18n.t("planner.log.disabled")
    assert statuses[-1] == "planner.enabled_off"


def test_dashboard_planner_launch_and_action_dispatch():
    started = []
    restarted = []
    stopped = []
    dashboard = types.SimpleNamespace(
        _closed=False,
        _planner_waiting_ready=False,
        bot=types.SimpleNamespace(
            running=False,
            browser_ready=False,
            engine_alive=False,
            set_rhythm=lambda value: None,
        ),
        rhythm_name="normal",
        _start_batch_now=lambda: started.append(True),
        restart_engine=lambda: restarted.append(True),
        stop_bot=lambda reason="user": stopped.append(reason),
    )
    dashboard._planner_launch_bot = types.MethodType(
        app.GlobalExamDashboard._planner_launch_bot, dashboard
    )
    dashboard._planner_handle_actions = types.MethodType(
        app.GlobalExamDashboard._planner_handle_actions, dashboard
    )
    assert dashboard._planner_launch_bot() is False
    assert started == [] and restarted == [True]
    assert dashboard._planner_waiting_ready is True

    dashboard.bot.engine_alive = True
    dashboard._planner_waiting_ready = False
    assert dashboard._planner_launch_bot() is False
    assert restarted == [True]
    assert dashboard._planner_waiting_ready is True

    dashboard.bot.browser_ready = True
    assert dashboard._planner_launch_bot() is True
    assert started == [True]
    assert dashboard._planner_waiting_ready is False

    dashboard._planner_handle_actions(
        [{"type": "start_bot"}, {"type": "stop_bot", "reason": "planner"}]
    )
    assert started == [True, True]
    assert stopped == ["planner"]


def test_dashboard_planner_tick_dispatches_saves_and_reschedules(
    tmp_path, monkeypatch
):
    path = tmp_path / "planner.json"
    monkeypatch.setattr(config, "PLANNER_STATE_PATH", str(path))
    logs = []
    handled = []
    refreshed = []
    jobs = []
    state = make_state(minutes=120)
    new_state = dict(state)
    new_state["minutes_done"] = 10
    monkeypatch.setattr(
        app.planner,
        "tick",
        lambda *args, **kwargs: (
            new_state,
            [{"type": "start_bot"}],
            [{"type": "slot_missed", "count": 1}],
            True,
        ),
    )
    dashboard = types.SimpleNamespace(
        _closed=False,
        _planner_state=state,
        _planner_batch_completed=False,
        _planner_tick_job=None,
        bot=types.SimpleNamespace(running=False),
        append_log=logs.append,
        _tr=lambda key, **kwargs: i18n.t(key, **kwargs),
        _planner_handle_actions=lambda actions: handled.extend(actions),
        _refresh_planner_ui=lambda state=None: refreshed.append(state),
        after=lambda delay, callback: jobs.append((delay, callback)) or len(jobs),
    )
    dashboard._planner_event_text = types.MethodType(
        app.GlobalExamDashboard._planner_event_text, dashboard
    )
    dashboard._planner_tick = types.MethodType(
        app.GlobalExamDashboard._planner_tick, dashboard
    )
    dashboard._planner_tick()
    assert handled == [{"type": "start_bot"}]
    assert refreshed and refreshed[-1] is new_state
    assert logs and "1" in logs[-1] and logs[-1].startswith("[PLANNER]")
    assert planner.load_state(path)["minutes_done"] == 10
    assert jobs == [(10000, dashboard._planner_tick)]
    assert dashboard._planner_tick_job == 1

    dashboard._planner_tick(reschedule=False)
    assert len(jobs) == 1


def test_release_docs_version_and_windows_update_fix_are_kept():
    version = (ROOT / "client" / "VERSION").read_text(encoding="utf-8").strip()
    assert version == "3.7.16"
    notes = (ROOT / "RELEASE_NOTES.md").read_text(encoding="utf-8")
    head = notes.split("## 3.7.15", 1)
    assert len(head) == 2
    section = head[1].split("\n## ", 1)[0]
    assert "### Français" in section
    assert "### English" in section
    assert "Global-Exam-Bot-3.7.15-windows-x64.zip" in section
    assert "Global-Exam-Bot-3.7.15-macOS.dmg" in section
    assert "planificateur" in section.lower()
    assert "planner" in section.lower()
    security = (ROOT / "SECURITY.md").read_text(encoding="utf-8")
    assert "Current release: 3.7.16" in security
    workflow = (ROOT / ".github/workflows/build-releases.yml").read_text(
        encoding="utf-8"
    )
    assert workflow.count("pyinstaller==6.9.0") == 2
    launcher_source = (ROOT / "client" / "launcher.py").read_text(encoding="utf-8")
    assert "PYINSTALLER_RESET_ENVIRONMENT" in launcher_source
    # No database migration is part of this release.
    migrations = list((ROOT / "supabase" / "migrations").glob("*.sql"))
    assert not any("planner" in item.name for item in migrations)
