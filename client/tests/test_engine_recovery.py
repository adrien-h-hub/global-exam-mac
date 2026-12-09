"""The engine must survive a dead Playwright driver instead of staying stopped."""

import asyncio

import pytest

from client.orbit import engine, ui


def make_controller(ready=None, logs=None, statuses=None, events=None):
    return engine.BotController(
        (logs if logs is not None else []).append,
        (statuses if statuses is not None else []).append,
        lambda *args: None,
        lambda *args: None,
        ready_callback=ready,
        event_callback=(
            (lambda name, payload: events.append((name, payload)))
            if events is not None
            else None
        ),
    )


def run_loop(controller, delays):
    async def fake_sleep(delay):
        delays.append(delay)

    controller._sleep = fake_sleep
    asyncio.run(controller.main_loop())


def test_transient_driver_disconnect_restarts_automatically():
    logs, statuses, delays, attempts = [], [], [], []
    controller = make_controller(logs=logs, statuses=statuses)

    async def fake_run():
        attempts.append(True)
        if len(attempts) == 1:
            raise RuntimeError("Connection closed while reading from the driver")
        controller.shutdown_requested = True

    controller._run_engine = fake_run
    run_loop(controller, delays)

    assert len(attempts) == 2
    assert delays == [engine.ENGINE_RESTART_BASE_DELAY]
    assert any("Restarting 1/2" in line for line in logs)
    assert any("restarting automatically" in line.lower() for line in statuses)
    assert controller.engine_alive is False
    assert controller.browser_ready is False


def test_transient_disconnect_marks_a_running_batch_for_resume():
    delays, attempts = [], []
    controller = make_controller()
    controller.running = True

    async def fake_run():
        attempts.append(True)
        if len(attempts) == 1:
            raise RuntimeError("Connection closed while reading from the driver")
        controller.shutdown_requested = True

    controller._run_engine = fake_run
    run_loop(controller, delays)

    assert controller.resume_after_reconnect is True
    assert controller.consume_resume_intent() is True
    assert controller.consume_resume_intent() is False


def test_persistent_driver_failure_stops_after_the_restart_budget():
    logs, statuses, delays, attempts = [], [], [], []
    controller = make_controller(logs=logs, statuses=statuses)

    async def always_closed():
        attempts.append(True)
        raise RuntimeError("Connection closed while reading from the driver")

    controller._run_engine = always_closed
    run_loop(controller, delays)

    assert len(attempts) == engine.ENGINE_MAX_RESTARTS + 1
    assert delays == [engine.engine_restart_delay(1), engine.engine_restart_delay(2)]
    assert "after 2 automatic restarts" in " ".join(logs)
    assert statuses[-1].startswith("Error:")
    assert "Restart Engine" in statuses[-1]


def test_a_configuration_error_is_not_retried():
    logs, statuses, delays, attempts = [], [], [], []
    controller = make_controller(logs=logs, statuses=statuses)

    async def blocked():
        attempts.append(True)
        raise PermissionError("Permission denied while opening the executable")

    controller._run_engine = blocked
    run_loop(controller, delays)

    assert len(attempts) == 1
    assert delays == []
    assert "[FATAL] Engine stopped unexpectedly" in logs[0]
    assert "Restart Engine" in statuses[-1]


def test_shutdown_does_not_retry_or_start_the_engine():
    delays, attempts = [], []
    controller = make_controller()
    controller.shutdown_requested = True

    async def fake_run():
        attempts.append(True)

    controller._run_engine = fake_run
    run_loop(controller, delays)

    assert attempts == []
    assert delays == []
    assert controller.engine_alive is False


def test_manual_restart_interrupts_idle_loop():
    controller = make_controller()
    controller.running = True
    controller.browser_ready = True
    controller.request_restart()

    assert controller.restart_requested is True
    assert controller.running is False
    assert controller.browser_ready is False
    assert controller.resume_after_reconnect is True
    with pytest.raises(engine.EngineRestartRequested):
        controller._check_restart()
    # The request is consumed, or the supervisor would raise forever.
    assert controller.restart_requested is False

    controller.shutdown_requested = True
    controller._check_restart()  # quitting wins over a pending restart


def test_manual_restart_opens_a_new_engine_session():
    logs, statuses, delays, attempts = [], [], [], []
    controller = make_controller(logs=logs, statuses=statuses)

    async def fake_run():
        attempts.append(True)
        if len(attempts) == 1:
            controller.request_restart()
            controller._check_restart()  # what the real idle loop does
        else:
            controller.shutdown_requested = True

    controller._run_engine = fake_run
    run_loop(controller, delays)

    assert len(attempts) == 2
    assert "Restart requested" in " ".join(logs)
    assert any("Restarting browser engine" in status for status in statuses)
    assert controller.engine_alive is False


def test_reset_for_restart_makes_a_finished_controller_reusable():
    controller = make_controller()
    controller.shutdown_requested = True
    controller.restart_requested = True
    controller.browser_ready = True
    controller.engine_error = "boom"
    controller.page = object()
    controller.context = object()
    controller.browser = object()

    controller.reset_for_restart()

    assert controller.shutdown_requested is False
    assert controller.restart_requested is False
    assert controller.browser_ready is False
    assert controller.engine_error is None
    assert controller.page is controller.context is controller.browser is None

    controller.resume_after_reconnect = True
    controller.reset_for_restart(preserve_resume=True)
    assert controller.resume_after_reconnect is True
    controller.reset_for_restart()
    assert controller.resume_after_reconnect is False


@pytest.mark.parametrize(
    "message, transient",
    [
        ("Connection closed while reading from the driver", True),
        ("Target page, context or browser has been closed", True),
        ("WebSocket error: socket hang up", True),
        ("read ECONNRESET", True),
        ("Protocol error (Browser.close)", True),
        ("Permission denied", False),
        ("Executable doesn't exist", False),
        ("", False),
    ],
)
def test_transient_error_classification(message, transient):
    assert engine.engine_error_is_transient(message) is transient


def test_restart_delay_is_bounded_and_tolerates_bad_values():
    assert engine.engine_restart_delay(1) == 2.0
    assert engine.engine_restart_delay(2) == 4.0
    assert engine.engine_restart_delay(99) == engine.ENGINE_RESTART_MAX_DELAY
    assert engine.engine_restart_delay("bad") == 2.0


def test_a_stable_session_resets_the_retry_budget():
    assert engine.engine_session_was_stable(None) is False
    assert engine.engine_session_was_stable(100.0, now=130.0) is False
    assert engine.engine_session_was_stable(100.0, now=170.0) is True
    assert engine.engine_session_was_stable("bad", now=170.0) is False


def test_a_long_lived_session_gets_a_fresh_retry_budget(monkeypatch):
    logs, statuses, delays, attempts = [], [], [], []
    controller = make_controller(logs=logs, statuses=statuses)
    monkeypatch.setattr(engine.time, "monotonic", lambda: 200.0)

    async def die_after_working():
        attempts.append(True)
        controller.engine_ready_at = 100.0  # pretend it connected a while ago
        if len(attempts) == 3:
            controller.shutdown_requested = True
            return
        raise RuntimeError("Connection closed while reading from the driver")

    controller._run_engine = die_after_working
    run_loop(controller, delays)

    # Every failure follows a stable minute, so none of them exhausts the
    # budget; shutdown ends the test instead of the retry limit.
    assert len(attempts) == 3
    assert "after 2 automatic restarts" not in " ".join(logs)


def test_menu_offers_the_engine_restart_command():
    spec = ui.menu_spec("OrbitAutoPilot", "3.4.8", is_mac=True)
    items = {
        item["label"]: item for section in spec for item in section["items"] if "label" in item
    }
    assert items["Restart Browser Engine"]["command"] == "restart-engine"


class FakePage:
    def __init__(self, result=None, error=None):
        self.result = result
        self.error = error
        self.calls = []

    async def evaluate(self, script, selectors):
        self.calls.append(selectors)
        if self.error:
            raise self.error
        return self.result


def test_probe_selectors_counts_each_anchor():
    report = asyncio.run(
        engine.probe_selectors(
            FakePage([2, 0, 5]),
            {"app": "#app", "answers": "label", "images": "img"},
        )
    )
    assert report == {"app": 2, "answers": 0, "images": 5}
    assert engine.missing_selectors(report) == ["answers"]


def test_probe_selectors_tolerates_a_dead_page_and_bad_counts():
    assert asyncio.run(engine.probe_selectors(FakePage(error=RuntimeError("gone")))) == {}
    assert asyncio.run(engine.probe_selectors(FakePage("not-a-list"))) == {}
    assert engine.missing_selectors({}) == []


def test_check_selectors_logs_missing_anchors_and_keeps_the_report():
    logs = []
    controller = make_controller(logs=logs)
    controller.page = FakePage([1, 0, 1, 0])
    report = asyncio.run(controller.check_selectors())
    assert report == {"app": 1, "buttons": 0, "answers": 1, "images": 0}
    assert controller.selector_report == report
    assert any("buttons" in line for line in logs)
    # Images are optional: a text-only slide must not look like a broken page.
    assert all("images" not in line for line in logs)


def test_check_selectors_logs_success_when_every_anchor_is_present():
    logs = []
    controller = make_controller(logs=logs)
    controller.page = FakePage([1, 1, 1, 1])
    asyncio.run(controller.check_selectors())
    assert any("verified" in line for line in logs)


def test_exact_slide_fast_forward_helpers():
    controller = make_controller()
    controller.resume_question = 5
    assert controller.should_fast_forward(3) is True
    assert controller.should_fast_forward("4") is True
    assert controller.should_fast_forward(5) is False
    assert controller.should_fast_forward(0) is False
    assert controller.should_fast_forward("nope") is False

    controller.mark_slide_advanced(3)
    assert controller.resume_question == 4
    assert controller.current_question == 3
    controller.mark_slide_advanced("bad")
    assert controller.resume_question == 0

    controller.current_question = 4
    controller.current_part_id = 99
    controller.resume_slide_attempts = 2
    controller._reset_slide_tracking()
    assert controller.resume_question == 0
    assert controller.current_question == 0
    assert controller.current_part_id is None
    assert controller.resume_slide_attempts == 0


def test_a_fatal_error_emits_the_engine_stopped_event():
    events = []
    controller = make_controller(events=events)

    async def blocked():
        raise PermissionError("Permission denied")

    controller._run_engine = blocked
    run_loop(controller, [])
    assert events and events[0][0] == "engine_stopped"
    assert "Permission denied" in events[0][1]["message"]


def test_a_broken_event_callback_never_stops_the_engine():
    logs = []
    controller = make_controller(logs=logs)

    def boom(name, payload):
        raise RuntimeError("UI gone")

    controller.event_callback = boom
    controller._emit_event("batch_complete", {})
    assert any("Event callback failed" in line for line in logs)


def test_persisting_position_keeps_the_next_unsolved_slide(monkeypatch, tmp_path):
    from client.orbit import state

    path = tmp_path / "batch.json"
    monkeypatch.setattr(engine, "BATCH_STATE_PATH", str(path))
    controller = make_controller()
    controller.batch_target = 5
    controller.completed_activities = 1
    controller.resume_url = "https://app.global-exam.com/activity/7/content/9"
    controller.part_id = 42
    controller.current_part_id = 42
    controller.current_question = 3
    controller.resume_question = 4
    controller._persist_position()
    saved = state.load_batch(str(path))
    assert saved["question"] == 4
    assert saved["part_id"] == 42


def test_engine_failure_is_persisted_for_a_later_support_bundle(tmp_path, monkeypatch):
    path = tmp_path / "engine_error.json"
    monkeypatch.setattr(engine, "ENGINE_ERROR_PATH", str(path))
    logs = []
    controller = make_controller(logs=logs)
    controller.selector_report = {"answers": 0}

    async def blocked():
        raise PermissionError("Permission denied while opening the executable")

    controller._run_engine = blocked
    run_loop(controller, [])

    stored = engine.read_engine_error(str(path))
    assert stored["type"] == "PermissionError"
    assert "Permission denied" in stored["message"]
    assert "PermissionError" in stored["traceback"]
    assert stored["selector_report"] == {"answers": 0}
    assert any(line.startswith("[FATAL] PermissionError") for line in logs)


def test_a_browser_launch_failure_is_persisted_and_emits_stopped(tmp_path, monkeypatch):
    path = tmp_path / "engine_error.json"
    monkeypatch.setattr(engine, "ENGINE_ERROR_PATH", str(path))
    events = []
    logs = []
    controller = make_controller(logs=logs, events=events)

    async def no_browser():
        controller.engine_error = "No compatible browser could be launched."

    controller._run_engine = no_browser
    run_loop(controller, [])

    stored = engine.read_engine_error(str(path))
    assert stored["message"] == "No compatible browser could be launched."
    assert events and events[0][0] == "engine_stopped"
    assert any(line.startswith("[FATAL] EngineError") for line in logs)
