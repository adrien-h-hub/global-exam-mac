"""Human rhythm: pause ranges, cadence, estimate and Stop."""

import asyncio
import random
import types

import pytest

from client import app
from client.orbit import engine, i18n, pacing, progress, state


# -- the setting -----------------------------------------------------------


def test_the_default_rhythm_is_normal():
    assert pacing.DEFAULT_RHYTHM == "normal"
    assert state.normalise_settings({})["rhythm"] == "normal"


def test_the_rhythm_setting_persists_and_rejects_unknown_values():
    assert state.normalise_settings({"rhythm": "prudent"})["rhythm"] == "prudent"
    assert state.normalise_settings({"rhythm": "fast"})["rhythm"] == "fast"
    assert state.normalise_settings({"rhythm": "wild"})["rhythm"] == "normal"
    assert state.normalise_settings({"rhythm": None})["rhythm"] == "normal"


# -- pause ranges ----------------------------------------------------------


def test_fast_adds_no_pause():
    rng = random.Random(7)
    assert pacing.pause_seconds("fast", rng) == 0.0
    assert pacing.long_pause_seconds("fast", rng) == 0.0
    assert pacing.next_long_pause_at("fast", rng) == 0
    assert pacing.average_pause("fast") == 0.0


@pytest.mark.parametrize(
    "rhythm,low,high", [("normal", 2.0, 6.0), ("prudent", 6.0, 15.0)]
)
def test_the_short_pause_stays_in_range_and_varies(rhythm, low, high):
    rng = random.Random(3)
    draws = [pacing.pause_seconds(rhythm, rng) for _ in range(200)]
    assert all(low <= value <= high for value in draws)
    assert len(set(draws)) > 5


@pytest.mark.parametrize("rhythm", ["normal", "prudent"])
def test_the_long_pause_stays_in_range(rhythm):
    rng = random.Random(5)
    draws = [pacing.long_pause_seconds(rhythm, rng) for _ in range(100)]
    assert all(10.0 <= value <= 20.0 for value in draws)
    assert len(set(draws)) > 5


@pytest.mark.parametrize("rhythm", ["normal", "prudent"])
def test_the_long_pause_cadence_is_between_15_and_25_questions(rhythm):
    rng = random.Random(11)
    for _ in range(50):
        assert 15 <= pacing.next_long_pause_at(rhythm, rng) <= 25


def test_the_rhythm_draws_a_long_pause_at_the_drawn_cadence():
    rhythm = pacing.Rhythm("normal", rng=random.Random(2))
    cadence = rhythm.next_long_at
    assert 15 <= cadence <= 25
    pauses = [rhythm.pause() for _ in range(cadence)]
    assert all(value < 10.0 for value in pauses[:-1])
    assert 10.0 <= pauses[-1] <= 20.0
    assert rhythm.next_long_at >= 15


def test_prudent_pauses_longer_than_normal():
    assert pacing.average_pause("prudent") > pacing.average_pause("normal") > 0


def test_the_pause_log_is_short_and_french_style():
    assert pacing.format_pause(4.23) == "4,2 s"
    assert (
        i18n.translate("fr", "pacing.log_pause", seconds=pacing.format_pause(4.23))
        == "pause 4,2 s"
    )
    assert (
        i18n.translate("en", "pacing.log_pause", seconds=pacing.format_pause(4.23))
        == "pause 4,2 s"
    )


def test_the_rhythm_strings_exist_in_both_languages():
    for language in ("en", "fr"):
        for key in (
            "rhythm.label",
            "rhythm.fast",
            "rhythm.normal",
            "rhythm.prudent",
            "rhythm.hint",
            "pacing.log_pause",
            "a11y.rhythm",
        ):
            text = i18n.translate(language, key, seconds="1,0 s")
            assert text and text != key, (language, key)


# -- the estimate ----------------------------------------------------------


def test_the_estimate_counts_the_pauses():
    assert progress.estimate_remaining(60, 1, 4) == 180
    assert progress.estimate_remaining(60, 1, 4, pause_seconds=3) == 189
    assert progress.estimate_remaining(0, 0, 4, pause_seconds=3) == 12


def test_the_tracker_adds_the_pauses_to_the_remaining_time():
    tracker = progress.ProgressTracker()
    tracker.reset(now=0)
    tracker.update({"target": 4, "completed": 1, "pause_seconds": 3}, now=60)
    snapshot = tracker.snapshot(now=60)
    assert snapshot["remaining_seconds"] == 189


def test_the_engine_payload_carries_the_pause_average():
    controller = engine.BotController(
        log_callback=lambda *args: None,
        status_callback=lambda *args: None,
        progress_callback=lambda *args: None,
        telemetry_callback=lambda *args: None,
    )
    controller.set_rhythm("fast")
    assert controller._progress_payload()["pause_seconds"] == 0.0
    controller.set_rhythm("normal")
    assert controller._progress_payload()["pause_seconds"] == pytest.approx(
        pacing.average_pause("normal")
    )


def _dashboard(rhythm="fast"):
    dashboard = types.SimpleNamespace(
        rhythm_name=rhythm,
        appearance="dark",
        _initialising_settings=False,
        _themed_buttons=[],
        rhythm_buttons={},
        bot=types.SimpleNamespace(
            time_per_activity_mins=10,
            current_total_questions=20,
            running=False,
            target_activities=5,
            completed_activities=0,
            batch_target=5,
            set_rhythm=lambda name: None,
        ),
        est_val_lbl=types.SimpleNamespace(configure=lambda **kwargs: None),
        act_slider=types.SimpleNamespace(get=lambda: 5),
        remaining_seconds=0,
    )
    dashboard._schedule_settings_save = lambda: None
    dashboard._sync_rhythm_buttons = lambda: None
    dashboard._refresh_estimate = lambda: None
    dashboard._current_settings = lambda: {
        "activities": 5,
        "minutes": 10,
        "accuracy": 85,
        "rhythm": dashboard.rhythm_name,
    }
    dashboard._estimated_remaining = types.MethodType(
        app.GlobalExamDashboard._estimated_remaining, dashboard
    )
    dashboard.set_rhythm = types.MethodType(app.GlobalExamDashboard.set_rhythm, dashboard)
    return dashboard


def test_the_estimate_grows_with_the_rhythm():
    dashboard = _dashboard("fast")
    fast = dashboard._estimated_remaining(5, 0)
    dashboard.set_rhythm("normal")
    normal = dashboard._estimated_remaining(5, 0)
    dashboard.set_rhythm("prudent")
    prudent = dashboard._estimated_remaining(5, 0)
    assert fast == 5 * 10 * 60
    assert normal > fast
    assert prudent > normal


def test_the_estimate_after_a_settings_change_during_a_batch():
    dashboard = _dashboard("fast")
    dashboard.bot.running = True
    dashboard.bot.completed_activities = 2
    dashboard._refresh_estimate = types.MethodType(
        app.GlobalExamDashboard._refresh_estimate, dashboard
    )
    dashboard._refresh_estimate()
    fast = dashboard.remaining_seconds
    dashboard.set_rhythm("prudent")
    dashboard._refresh_estimate()
    assert dashboard.remaining_seconds > fast
    assert dashboard.remaining_seconds == dashboard._estimated_remaining(5, 2)


def test_the_estimate_counts_the_questions_left():
    dashboard = _dashboard("normal")
    assert dashboard._estimated_remaining(5, 0) > dashboard._estimated_remaining(5, 3)


# -- Stop during a pause ---------------------------------------------------


def _controller():
    controller = engine.BotController(
        log_callback=lambda *args: None,
        status_callback=lambda *args: None,
        progress_callback=lambda *args: None,
        telemetry_callback=lambda *args: None,
    )
    sleeps = []

    async def fake_sleep(seconds):
        sleeps.append(seconds)

    controller._sleep = fake_sleep
    controller.sleeps = sleeps
    return controller


def test_a_pause_sleeps_in_small_steps():
    controller = _controller()
    controller.running = True
    assert asyncio.run(controller._human_pause(5.0)) is True
    assert sum(controller.sleeps) == pytest.approx(5.0)
    assert len(controller.sleeps) > 1


def test_stop_during_a_pause_returns_at_once():
    controller = _controller()
    controller.running = False
    assert asyncio.run(controller._human_pause(5.0)) is False
    assert controller.sleeps == []


def test_a_shutdown_request_leaves_the_pause():
    controller = _controller()
    controller.running = True
    controller.shutdown_requested = True
    assert asyncio.run(controller._human_pause(5.0)) is False
    assert controller.sleeps == []


def test_the_engine_switches_rhythm_at_once():
    controller = _controller()
    assert controller.rhythm_name == "normal"
    assert controller.set_rhythm("prudent") == "prudent"
    assert controller.rhythm.rhythm == "prudent"
    assert controller.set_rhythm("nonsense") == "normal"
