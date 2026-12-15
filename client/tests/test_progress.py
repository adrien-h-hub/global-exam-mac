"""Live progress maths, state names, throttling and safe UI painting."""

import asyncio
import time
import tkinter as tk
from types import SimpleNamespace

from client.app import GlobalExamDashboard
from client.orbit import progress
from client.orbit.engine import BotController


def test_score_percentage_uses_only_available_page_data():
    assert progress.score_percentage(3, 4, True) == 75
    assert progress.score_percentage(1, 3, True) == 33
    assert progress.score_percentage(9, 4, True) == 100
    assert progress.score_percentage(3, 4, False) is None
    assert progress.score_percentage(0, 0, True) is None
    assert progress.score_percentage("bad", "bad", True) is None


def test_about_minutes_and_estimating_state():
    assert progress.about_minutes(None) is None
    assert progress.about_minutes(0) == 0
    assert progress.about_minutes(30) == 1
    assert progress.about_minutes(90) == 2
    assert progress.about_minutes(-1) is None


def test_estimate_remaining_uses_recent_pace_then_average():
    assert progress.estimate_remaining(60, 1, 4) == 180
    assert progress.estimate_remaining(60, 1, 4, samples=[(0, 0), (60, 1)]) == 180
    assert progress.estimate_remaining(60, 0, 4) is None
    assert progress.estimate_remaining(60, 4, 4) == 0


def test_progress_tracker_updates_eta_from_recent_samples():
    tracker = progress.ProgressTracker()
    tracker.reset(now=0, completed=0)
    first = tracker.update(
        {"completed": 1, "target": 4, "question": 0, "questions": 0},
        now=60,
    )
    assert first["remaining_seconds"] == 180
    second = tracker.update(
        {"completed": 2, "target": 4, "question": 0, "questions": 0},
        now=120,
    )
    assert second["remaining_seconds"] == 120
    assert second["eta_minutes"] == 2


def test_snapshot_has_batch_activity_answers_and_score():
    snapshot = progress.build_snapshot(
        {
            "state": "running",
            "running": True,
            "completed": 2,
            "target": 5,
            "question": 3,
            "questions": 10,
            "activity": "Reading",
            "answers": 7,
            "correct": 3,
            "score_total": 4,
            "score_available": True,
            "elapsed_seconds": 120,
        },
        now=120,
    )
    assert snapshot["batch_ratio"] == 0.4
    assert snapshot["activity_ratio"] == 0.3
    assert snapshot["answers"] == 7
    assert snapshot["score"] == 75
    assert snapshot["score_available"] is True
    assert snapshot["activity"] == "Reading"


def test_snapshot_never_invents_an_unknown_score():
    snapshot = progress.build_snapshot(
        {
            "state": "running",
            "completed": 1,
            "target": 4,
            "correct": 3,
            "score_total": 4,
            "score_available": False,
        }
    )
    assert snapshot["score"] is None
    assert snapshot["score_available"] is False


def test_each_state_has_a_clear_existing_text_key():
    expected = {
        "running": "engine.running",
        "paused": "engine.paused",
        "page_changed": "engine.page_changed",
        "licence_invalid": "keepalive.log.licence_invalid",
        "finished": "engine.completed",
        "idle": "engine.waiting_login",
    }
    for state, key in expected.items():
        assert progress.normalise_state(state) == state
        assert progress.state_text_key(state) == key
        assert progress.build_snapshot({"state": state})["state"] == state


def test_throttle_allows_at_most_one_paint_per_second():
    throttle = progress.Throttle(1.0)
    assert throttle.allow(0.0) is True
    assert throttle.allow(0.2) is False
    assert throttle.allow(0.9) is False
    assert throttle.allow(1.0) is True
    assert throttle.should_apply(1.5) is False
    assert throttle.should_apply(2.0) is True


def test_slow_event_feed_keeps_only_one_pending_ui_paint():
    paints = []
    jobs = []
    dashboard = SimpleNamespace(
        _closed=False,
        _live_progress_tracker=progress.ProgressTracker(),
        _live_progress_throttle=progress.Throttle(1.0),
        _live_progress_payload={},
        _live_progress_pending=None,
        _live_progress_job=None,
        _live_progress_state=progress.STATE_IDLE,
        _paint_live_progress=lambda now=None: paints.append(now),
    )

    def fake_after(delay, callback):
        jobs.append((delay, callback))
        dashboard._live_progress_job = "job"
        return "job"

    dashboard.after = fake_after
    dashboard._flush_live_progress = lambda: GlobalExamDashboard._flush_live_progress(
        dashboard
    )
    dashboard._live_progress_tracker.reset(now=0, completed=0)

    for index in range(20):
        GlobalExamDashboard._apply_live_progress(
            dashboard,
            {
                "state": "running",
                "running": True,
                "completed": index % 3,
                "target": 5,
                "question": index,
                "questions": 20,
            },
        )

    assert len(paints) == 1
    assert len(jobs) == 1
    assert jobs[0][0] >= 50


def test_a_broken_widget_does_not_escape_the_progress_painter():
    class BrokenWidget:
        def configure(self, **kwargs):
            raise tk.TclError("window is gone")

    dashboard = SimpleNamespace(
        _closed=False,
        _live_progress_tracker=progress.ProgressTracker(),
        _live_progress_payload={
            "state": "running",
            "running": True,
            "completed": 1,
            "target": 5,
        },
        appearance="dark",
        _tr=lambda key, **kwargs: key,
        live_state_lbl=BrokenWidget(),
    )
    dashboard._live_progress_tracker.update(dashboard._live_progress_payload, now=0)
    GlobalExamDashboard._paint_live_progress(dashboard, now=1)


def test_engine_sends_small_progress_events_without_browser_polling():
    events = []
    controller = BotController(
        lambda *args: None,
        lambda *args: None,
        lambda *args: None,
        lambda *args: None,
        event_callback=lambda name, payload: events.append((name, payload)),
    )
    controller.running = True
    controller.batch_target = 5
    controller.completed_activities = 2
    controller.current_question = 3
    controller.current_total_questions = 10
    controller.answers_given = 7
    controller.score_correct = 3
    controller.score_total = 4
    controller.score_available = True
    controller._progress_started_at = time.monotonic()

    controller._emit_progress("running", total_q=10, force=True)

    assert events
    name, payload = events[-1]
    assert name == "progress"
    assert payload["completed"] == 2
    assert payload["target"] == 5
    assert payload["question"] == 3
    assert payload["questions"] == 10
    assert payload["answers"] == 7
    assert payload["score_available"] is True
    assert payload["correct"] == 3
    assert payload["score_total"] == 4


def test_engine_score_probe_returns_none_when_page_has_no_markers():
    class Page:
        async def evaluate(self, script):
            return {"available": False, "correct": 0, "total": 0}

    controller = BotController(
        lambda *args: None,
        lambda *args: None,
        lambda *args: None,
        lambda *args: None,
    )
    controller.page = Page()
    assert asyncio.run(controller.probe_score()) is None
