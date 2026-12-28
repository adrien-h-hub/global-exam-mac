"""The engine must survive a dead Playwright driver instead of staying stopped."""

import asyncio
import shutil
import subprocess
from types import SimpleNamespace

import pytest

from client.orbit import engine, i18n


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


def test_engine_error_can_be_cleared_after_a_retry(tmp_path):
    path = tmp_path / "engine_error.json"
    assert engine.write_engine_error(RuntimeError("boom"), path=str(path)) is True
    assert engine.read_engine_error(str(path))["message"] == "boom"
    assert engine.clear_engine_error(str(path)) is True
    assert engine.read_engine_error(str(path)) is None
    assert engine.clear_engine_error(str(path)) is True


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


def test_click_validation_control_waits_for_a_clickable_control():
    controller = make_controller()
    calls = []

    async def fake_dismiss():
        calls.append("cookie")

    async def fake_wait(timeout=None):
        calls.append("wait")
        return None

    controller.dismiss_cookie_popup = fake_dismiss
    controller.wait_for_clickable_validation = fake_wait

    assert asyncio.run(controller.click_validation_control()) is None
    assert calls == ["cookie", "wait"]
    assert controller._validation_click_failed is False


def test_click_validation_control_closes_the_cookie_popup_first():
    controller = make_controller()
    calls = []

    async def fake_dismiss():
        calls.append("cookie")

    async def fake_wait(timeout=None):
        calls.append("wait")
        return {
            "text": "Valider",
            "frame": "main",
            "box": {"x": 0.0, "y": 0.0, "width": 10.0, "height": 10.0},
            "visible": True,
            "enabled": True,
        }

    async def fake_click(candidate, method):
        calls.append(method)
        return True

    async def fake_change(before, timeout=None):
        return True

    controller.dismiss_cookie_popup = fake_dismiss
    controller.wait_for_clickable_validation = fake_wait
    controller._click_candidate = fake_click
    controller._wait_for_answer_change = fake_change

    assert asyncio.run(controller.click_validation_control()) == "Valider"
    assert calls == ["cookie", "wait", "mouse"]


def test_dismiss_cookie_popup_accepts_a_visible_banner():
    logs = []
    controller = make_controller(logs=logs)
    clicks = []

    class FakeMouse:
        async def click(self, x, y):
            clicks.append((x, y))

    class FakePage:
        mouse = FakeMouse()

        async def evaluate(self, script, payload):
            assert payload["acceptLabels"]
            assert payload["strongAcceptLabels"]
            assert payload["knownBannerSelectors"]
            assert payload["bannerSelectors"]
            return {"text": "Tout accepter", "action": "accept", "x": 12.5, "y": 34.5}

    controller.page = FakePage()

    async def fake_sleep(delay):
        pass

    async def already_closed():
        return False

    controller._sleep = fake_sleep
    controller._cookie_target_is_visible = already_closed

    assert asyncio.run(controller.dismiss_cookie_popup()) == "Tout accepter"
    assert clicks == [(12.5, 34.5)]
    assert any("[COOKIE] Accepted" in line for line in logs)


def test_dismiss_cookie_popup_hides_the_banner_when_the_click_fails():
    controller = make_controller()
    actions = []

    class FakeMouse:
        async def click(self, x, y):
            actions.append("click")

    class FakePage:
        mouse = FakeMouse()

        async def evaluate(self, script, payload):
            return {"text": "Tout accepter", "action": "accept", "x": 12.5, "y": 34.5}

    async def still_visible():
        return True

    async def fake_hide():
        actions.append("hide")
        return True

    async def fake_sleep(delay):
        pass

    controller.page = FakePage()
    controller._cookie_target_is_visible = still_visible
    controller.hide_cookie_popup = fake_hide
    controller._sleep = fake_sleep

    assert asyncio.run(controller.dismiss_cookie_popup()) == "Tout accepter"
    assert actions == ["click", "hide"]


def test_dismiss_cookie_popup_reports_a_banner_that_stays_visible():
    logs = []
    controller = make_controller(logs=logs)

    class FakeMouse:
        async def click(self, x, y):
            pass

    class FakePage:
        mouse = FakeMouse()

        async def evaluate(self, script, payload):
            return {"text": "Accepter", "action": "accept", "x": 12.5, "y": 34.5}

    async def still_visible():
        return True

    async def cannot_hide():
        return False

    async def fake_sleep(delay):
        pass

    controller.page = FakePage()
    controller._cookie_target_is_visible = still_visible
    controller.hide_cookie_popup = cannot_hide
    controller._sleep = fake_sleep

    assert asyncio.run(controller.dismiss_cookie_popup()) is None
    assert any("still visible after the click" in line for line in logs)


def test_hide_cookie_popup_logs_only_when_a_known_banner_is_hidden():
    logs = []
    controller = make_controller(logs=logs)

    class FakePage:
        def __init__(self, count):
            self.count = count

        async def evaluate(self, script, selectors):
            assert selectors == list(engine.COOKIE_BANNER_ROOTS)
            return self.count

    async def fake_sleep(delay):
        pass

    controller._sleep = fake_sleep
    controller.page = FakePage(1)
    assert asyncio.run(controller.hide_cookie_popup()) is True
    assert any("Hid the cookie popup because" in line for line in logs)

    controller.page = FakePage(0)
    assert asyncio.run(controller.hide_cookie_popup()) is False


def test_dismiss_cookie_popup_hides_a_banner_without_a_button():
    logs = []
    controller = make_controller(logs=logs)

    class FakePage:
        async def evaluate(self, script, payload):
            return {"text": "cookie banner", "action": "hidden"}

    controller.page = FakePage()

    async def fake_sleep(delay):
        pass

    controller._sleep = fake_sleep

    assert asyncio.run(controller.dismiss_cookie_popup()) == "cookie banner"
    assert any("Hid the cookie popup" in line for line in logs)


def test_dismiss_cookie_popup_does_nothing_without_a_banner():
    logs = []
    controller = make_controller(logs=logs)

    class FakePage:
        async def evaluate(self, script, payload):
            return None

    controller.page = FakePage()
    assert asyncio.run(controller.dismiss_cookie_popup()) is None
    assert logs == []


def test_dismiss_cookie_popup_survives_a_dead_page():
    controller = make_controller()

    class BrokenPage:
        async def evaluate(self, script, payload):
            raise RuntimeError("page gone")

    controller.page = BrokenPage()
    assert asyncio.run(controller.dismiss_cookie_popup()) is None


def test_real_click_button_or_link_scrolls_down_until_it_finds_the_control():
    controller = make_controller()
    calls = []

    async def fake_find(labels, allow_links=False):
        calls.append("find")
        return "Valider" if calls.count("find") >= 3 else None

    async def fake_top():
        calls.append("top")

    async def fake_down():
        calls.append("down")

    controller._find_and_click_control = fake_find
    controller.scroll_page_to_top = fake_top
    controller.scroll_page_down = fake_down

    assert asyncio.run(
        controller.real_click_button_or_link(
            ["Valider"], allow_links=True, scroll=True
        )
    ) == "Valider"
    assert calls == ["find", "top", "find", "down", "find"]


def test_real_click_button_or_link_stops_when_the_page_cannot_scroll():
    controller = make_controller()
    calls = []

    class FakePage:
        async def evaluate(self, script, payload=None):
            return None

    async def no_find(labels, allow_links=False):
        calls.append("find")
        return None

    async def fake_top():
        calls.append("top")

    async def no_move():
        calls.append("down")
        return False

    controller.page = FakePage()
    controller._find_and_click_control = no_find
    controller.scroll_page_to_top = fake_top
    controller.scroll_page_down = no_move

    assert asyncio.run(
        controller.real_click_button_or_link("Valider", scroll=True)
    ) is None
    assert calls == ["find", "top", "find", "down", "find"]


def test_real_click_button_or_link_does_not_scroll_unless_asked():
    controller = make_controller()
    scrolls = []

    class FakePage:
        async def evaluate(self, script, payload):
            return None

    async def no_find(labels, allow_links=False):
        return None

    async def fake_top():
        scrolls.append("top")

    async def fake_down():
        scrolls.append("down")

    controller.page = FakePage()
    controller._find_and_click_control = no_find
    controller.scroll_page_to_top = fake_top
    controller.scroll_page_down = fake_down

    assert asyncio.run(controller.real_click_button_or_link(["Plus tard"])) is None
    assert scrolls == []


def test_scroll_page_down_sends_the_configured_step():
    controller = make_controller()
    steps = []

    class FakePage:
        async def evaluate(self, script, step):
            steps.append(step)

    controller.page = FakePage()

    async def fake_sleep(delay):
        pass

    controller._sleep = fake_sleep
    asyncio.run(controller.scroll_page_down())
    assert steps == [engine.SCROLL_STEP_PX]


def test_embedded_page_scripts_parse_as_javascript(tmp_path):
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")

    names = sorted(
        name for name in dir(engine)
        if name.startswith("_") and name.endswith("_SCRIPT")
    )
    assert names
    for name in names:
        path = tmp_path / f"{name}.js"
        path.write_text(getattr(engine, name), encoding="utf-8")
        result = subprocess.run(
            [node, "--check", str(path)], capture_output=True, text=True
        )
        assert result.returncode == 0, f"{name}: {result.stderr[:500]}"


def test_validate_and_advance_returns_true_when_the_next_control_appears():
    controller = make_controller()
    controller.page = SimpleNamespace(url="https://app.global-exam.com/activity/7/content/9")
    attempts, waits, persisted = [], [], []

    async def fake_validation():
        attempts.append(True)
        return "Valider"

    async def fake_next(labels, allow_links=False):
        assert allow_links is True
        return "Suivant"

    async def fake_wait(part_id, timeout=6.5, old_question=None):
        waits.append((part_id, timeout, old_question))
        return True

    async def fake_sleep(delay):
        pass

    controller.click_validation_control = fake_validation
    controller.real_click_button_or_link = fake_next
    controller.wait_for_slide_change = fake_wait
    controller._sleep = fake_sleep
    controller._persist_position = lambda: persisted.append(True)

    assert asyncio.run(controller.validate_and_advance(42, 3)) is True
    assert attempts == [True]
    assert waits == [(42, 7.0, 3)]
    assert persisted == [True]
    assert controller.resume_question == 4


def test_validate_and_advance_retries_a_click_without_a_next_step():
    logs = []
    controller = make_controller(logs=logs)
    controller.page = SimpleNamespace(url="https://app.global-exam.com/activity/7/content/9")
    attempts = []

    async def fake_validation():
        attempts.append(True)
        return "Valider"

    async def no_next(labels, allow_links=False):
        return None

    async def no_change(part_id, timeout=6.5, old_question=None):
        return False

    async def fake_buttons(limit=8):
        return ["Valider", "Annuler"]

    async def fake_sleep(delay):
        pass

    controller.click_validation_control = fake_validation
    controller.real_click_button_or_link = no_next
    controller.wait_for_slide_change = no_change
    controller.visible_button_texts = fake_buttons
    controller._sleep = fake_sleep

    assert asyncio.run(controller.validate_and_advance(42, 3)) is False
    assert len(attempts) == engine.VALIDATION_MAX_ATTEMPTS
    assert any("did not open the next step" in line for line in logs)
    assert any("Visible controls: Valider | Annuler" in line for line in logs)


def test_validate_and_advance_does_not_mark_a_slide_that_did_not_move():
    logs = []
    controller = make_controller(logs=logs)
    controller.page = SimpleNamespace(url="https://app.global-exam.com/activity/7/content/9")
    attempts, persisted = [], []

    async def fake_validation():
        attempts.append(True)
        return "Valider"

    async def fake_next(labels, allow_links=False):
        return "Suivant"

    async def no_change(part_id, timeout=6.5, old_question=None):
        return False

    async def fake_sleep(delay):
        pass

    controller.click_validation_control = fake_validation
    controller.real_click_button_or_link = fake_next
    controller.wait_for_slide_change = no_change
    controller._sleep = fake_sleep
    controller._persist_position = lambda: persisted.append(True)

    assert asyncio.run(controller.validate_and_advance(42, 3)) is False
    assert len(attempts) == engine.VALIDATION_MAX_ATTEMPTS
    assert persisted == []
    assert controller.resume_question == 0
    assert any("did not change the slide" in line for line in logs)
    assert not any("Slide advanced" in line for line in logs)


def test_validate_and_advance_never_advances_without_a_validation_click():
    logs = []
    controller = make_controller(logs=logs)
    controller.page = SimpleNamespace(url="https://app.global-exam.com/activity/7/content/9")
    attempts, next_calls, persisted = [], [], []

    async def no_validation():
        attempts.append(True)
        return None

    async def fake_next(labels, allow_links=False):
        next_calls.append(tuple(labels))
        # The resolver only returns a control whose text is in the labels.
        if any(engine.validation.is_skip_label(label) for label in labels):
            return "Passer"
        if tuple(labels) == tuple(engine.NEXT_BUTTON_LABELS):
            return "Suivant"
        return None

    async def would_move(part_id, timeout=6.5, old_question=None):
        return True

    async def fake_sleep(delay):
        pass

    async def disabled_status():
        return {"text": "Valider", "tag": "button", "disabled": True}

    async def one_selected_answer():
        return 1

    controller.click_validation_control = no_validation
    controller.real_click_button_or_link = fake_next
    controller.wait_for_slide_change = would_move
    controller._sleep = fake_sleep
    controller._persist_position = lambda: persisted.append(True)
    controller.validation_control_status = disabled_status
    controller.selected_answer_count = one_selected_answer

    # Without any accepted validation the slide is left with Passer only,
    # never with a plain next control that would skip an unanswered question.
    assert asyncio.run(controller.validate_and_advance(42, 3)) is True
    assert len(attempts) == engine.VALIDATION_MAX_ATTEMPTS
    assert any(
        any(engine.validation.is_skip_label(label) for label in labels)
        for labels in next_calls
    )
    assert not any(
        tuple(labels) == tuple(engine.NEXT_BUTTON_LABELS) for labels in next_calls
    )
    assert any("No enabled validation button found" in line for line in logs)
    assert any("present but disabled" in line for line in logs)
    assert any("Selected answer inputs: 1" in line for line in logs)
    assert any("Advanced with 'Passer'" in line for line in logs)


def test_validate_and_advance_advances_a_correction_page_without_valider():
    controller = make_controller()
    controller.page = SimpleNamespace(
        url="https://app.global-exam.com/activity/7/content/9/correction"
    )
    persisted = []

    async def no_validation():
        return None

    async def fake_next(labels, allow_links=False):
        return "Suivant"

    async def moved(part_id, timeout=6.5, old_question=None):
        return True

    async def fake_sleep(delay):
        pass

    controller.click_validation_control = no_validation
    controller.real_click_button_or_link = fake_next
    controller.wait_for_slide_change = moved
    controller._sleep = fake_sleep
    controller._persist_position = lambda: persisted.append(True)

    assert asyncio.run(controller.validate_and_advance(42, 3)) is True
    assert persisted == [True]
    assert controller.resume_question == 4


def test_slide_advanced_rejects_a_preexisting_correction_url():
    controller = make_controller()
    url = "https://app.global-exam.com/activity/7/content/9/correction"
    controller.page = SimpleNamespace(url=url)

    async def no_change(part_id, timeout=6.5, old_question=None):
        return False

    controller.wait_for_slide_change = no_change
    assert asyncio.run(
        controller._slide_advanced(42, 3, timeout=1.0, before_url=url)
    ) is False


async def _no_change(part_id, timeout=6.5, old_question=None):
    return False


def test_slide_advanced_accepts_a_new_correction_url():
    controller = make_controller()
    controller.page = SimpleNamespace(
        url="https://app.global-exam.com/activity/7/content/9/correction"
    )
    controller.wait_for_slide_change = _no_change
    assert asyncio.run(
        controller._slide_advanced(
            42,
            3,
            timeout=1.0,
            before_url="https://app.global-exam.com/activity/7/content/9",
        )
    ) is True


def test_a_preexisting_correction_url_alone_does_not_mark_a_slide_done():
    controller = make_controller()
    url = "https://app.global-exam.com/activity/7/content/9/correction"
    controller.page = SimpleNamespace(url=url)
    persisted = []

    async def no_validation():
        return None

    async def fake_next(labels, allow_links=False):
        return "Suivant"

    async def fake_sleep(delay):
        pass

    controller.click_validation_control = no_validation
    controller.real_click_button_or_link = fake_next
    controller.wait_for_slide_change = _no_change
    controller._sleep = fake_sleep
    controller._persist_position = lambda: persisted.append(True)

    assert asyncio.run(controller.validate_and_advance(42, 3)) is False
    assert persisted == []


def test_advance_special_slide_retries_once_then_succeeds():
    controller = make_controller()
    clicks = []
    waits = iter([False, True])

    async def fake_click(labels, allow_links=False):
        clicks.append((tuple(labels), allow_links))
        return "Suivant"

    async def fake_wait(part_id, timeout=6.0, old_question=None):
        return next(waits)

    async def should_not_fail(*args, **kwargs):
        raise AssertionError("failure must not run after a successful retry")

    controller.real_click_button_or_link = fake_click
    controller.wait_for_slide_change = fake_wait
    controller._page_changed_failure = should_not_fail

    assert asyncio.run(
        controller._advance_special_slide(
            42, ["Suivant", "Continuer"], "intro_next"
        )
    ) is True
    assert len(clicks) == 2
    assert clicks[0] == (("Suivant", "Continuer"), False)


def test_advance_special_slide_fails_after_two_tries():
    controller = make_controller()
    clicks = []
    failures = []

    async def fake_click(labels, allow_links=False):
        clicks.append(labels)
        return "Suivant"

    async def fake_wait(part_id, timeout=6.0, old_question=None):
        return False

    async def fake_failure(step="control", labels=(), tried=None):
        failures.append((step, labels))

    controller.real_click_button_or_link = fake_click
    controller.wait_for_slide_change = fake_wait
    controller._page_changed_failure = fake_failure

    assert asyncio.run(
        controller._advance_special_slide(42, engine.NEXT_BUTTON_LABELS, "next", allow_links=True)
    ) is False
    assert len(clicks) == 2
    assert failures == [("next", engine.NEXT_BUTTON_LABELS)]


def test_is_right_flag_accepts_all_known_right_markers():
    assert engine.BotController.is_right_flag({"is_right_answer": True}) is True
    assert engine.BotController.is_right_flag({"is_correct": True}) is True
    assert engine.BotController.is_right_flag({"correct": "true"}) is True
    assert engine.BotController.is_right_flag({"correct": 1}) is True
    assert engine.BotController.is_right_flag({"is_correct": False}) is False
    assert engine.BotController.is_right_flag({}) is False


def test_an_unmarked_question_pauses_instead_of_clicking_every_option():
    logs = []
    controller = make_controller(logs=logs)
    clicks = []

    async def fake_click(text):
        clicks.append(text)
        return True

    controller.real_click_word_on_screen = fake_click
    question = {
        "exam_question_type_code": "SINGLE_CHOICE",
        "exam_answers": [
            {"id": 1, "name": "A"},
            {"id": 2, "name": "B"},
        ],
    }

    assert asyncio.run(controller.solve_question(question)) is False
    assert clicks == []
    assert controller._answer_registered is False
    assert any("No correct answer is marked" in line for line in logs)


def test_visible_button_texts_shortens_and_deduplicates():
    controller = make_controller()

    class FakePage:
        async def evaluate(self, script, limit):
            return [" Valider ", "Valider", "Annuler", "", None, 42]

    controller.page = FakePage()
    assert asyncio.run(controller.visible_button_texts()) == ["Valider", "Annuler"]

    class BrokenPage:
        async def evaluate(self, script, limit):
            raise RuntimeError("page gone")

    controller.page = BrokenPage()
    assert asyncio.run(controller.visible_button_texts()) == []


def test_ensure_answer_selected_clicks_the_input_first():
    logs = []
    controller = make_controller(logs=logs)
    calls = []
    states = iter([False, True])

    async def fake_state(ans):
        return next(states)

    async def fake_option(ans, total, q_idx):
        calls.append("option")
        return True

    async def fake_input(ans):
        calls.append("input")
        return True

    controller.answer_selected_state = fake_state
    controller.click_image_or_indexed_option = fake_option
    controller.click_answer_input = fake_input

    assert asyncio.run(
        controller.ensure_answer_selected({"text": "B", "id": 2, "index": 1}, 4)
    ) is True
    assert calls == ["input"]
    assert any("not selected yet" in line for line in logs)


def test_ensure_answer_selected_falls_back_to_the_option_control():
    controller = make_controller()
    calls = []
    states = iter([False, True])

    async def fake_state(ans):
        return next(states)

    async def fake_input(ans):
        calls.append("input")
        return False

    async def fake_option(ans, total, q_idx):
        calls.append("option")
        return True

    controller.answer_selected_state = fake_state
    controller.click_answer_input = fake_input
    controller.click_image_or_indexed_option = fake_option

    assert asyncio.run(
        controller.ensure_answer_selected({"text": "B", "id": 2, "index": 1}, 4)
    ) is True
    assert calls == ["input", "option"]


def test_ensure_answer_selected_skips_an_answer_that_is_already_checked():
    controller = make_controller()
    calls = []

    async def already_selected(ans):
        return True

    async def should_not_click(*args):
        calls.append(True)
        return True

    controller.answer_selected_state = already_selected
    controller.click_image_or_indexed_option = should_not_click
    controller.click_answer_input = should_not_click

    assert asyncio.run(
        controller.ensure_answer_selected({"text": "B", "id": 2, "index": 1}, 4)
    ) is True
    assert calls == []


def test_ensure_answer_selected_does_not_treat_unknown_state_as_confirmed():
    logs = []
    controller = make_controller(logs=logs)
    calls = []

    async def unknown(ans):
        return None

    async def unconfirmed(*args):
        calls.append(True)
        return True

    controller.answer_selected_state = unknown
    controller.click_image_or_indexed_option = unconfirmed
    controller.click_answer_input = unconfirmed

    assert asyncio.run(
        controller.ensure_answer_selected({"text": "B", "id": None, "index": 1}, 4)
    ) is False
    assert calls
    assert any("No answer is registered" in line for line in logs)


def test_solve_question_rechecks_that_the_text_click_selected_the_input():
    controller = make_controller()
    ensured = []

    class EmptyLocator:
        async def count(self):
            return 0

    class FakePage:
        def locator(self, selector):
            return EmptyLocator()

    async def fake_text_click(text):
        return True

    async def fake_ensure(ans, total, q_idx):
        ensured.append(ans["text"])
        return True

    controller.page = FakePage()
    controller.extract_answer_objects = lambda q, sabotage=False: [
        {"text": "B", "id": 2, "index": 1, "img_slug": None}
    ]
    controller.real_click_word_on_screen = fake_text_click
    controller.ensure_answer_selected = fake_ensure
    question = {
        "exam_answers": [{"id": 2, "name": "B", "is_right_answer": True}],
        "exam_question_type_code": "SINGLE_CHOICE",
    }

    assert asyncio.run(controller.solve_question(question)) is True
    assert ensured == ["B"]


def test_validation_control_status_reports_a_disabled_valider():
    controller = make_controller()

    class FakePage:
        async def evaluate(self, script, payload):
            assert payload["labels"] == list(engine.VALIDATION_BUTTON_LABELS)
            return {"text": "Valider", "tag": "button", "disabled": True}

    controller.page = FakePage()
    status = asyncio.run(controller.validation_control_status())
    assert status == {"text": "Valider", "tag": "button", "disabled": True}


def test_selected_answer_count_reads_the_page_inputs():
    controller = make_controller()

    class FakePage:
        async def evaluate(self, script):
            assert "input[type=\"radio\"]:checked" in script
            return 2

    controller.page = FakePage()
    assert asyncio.run(controller.selected_answer_count()) == 2


def test_visible_controls_details_marks_disabled_controls():
    controller = make_controller()

    class FakePage:
        async def evaluate(self, script, limit):
            return [
                {"tag": "button", "text": "Valider", "disabled": True},
                {"tag": "a", "text": "Suivant", "disabled": False},
                {"tag": "div", "text": "", "disabled": False},
            ]

    controller.page = FakePage()
    details = asyncio.run(controller.visible_controls_details())
    assert details == ['button "Valider" [disabled]', 'a "Suivant"']


def test_the_engine_validates_even_when_an_answer_did_not_register(monkeypatch):
    """The 3.5.2 stall: a missed answer skipped validation and froze the slide."""
    logs, statuses, events = [], [], []
    controller = make_controller(logs=logs, statuses=statuses, events=events)
    controller.running = True
    controller.target_activities = 1
    controller.time_per_activity_mins = 5

    order, sleeps = [], []

    async def fake_sleep(delay):
        sleeps.append(delay)
        order.append("sleep")

    async def fake_goto(*args, **kwargs):
        return None

    async def fake_evaluate(*args, **kwargs):
        return None

    async def fake_close():
        return None

    page = SimpleNamespace(
        url="https://app.global-exam.com/activity/7/content/9",
        goto=fake_goto,
        on=lambda *args: None,
        evaluate=fake_evaluate,
    )
    context = SimpleNamespace(pages=[page], close=fake_close)
    browser = SimpleNamespace(close=fake_close)
    props = {
        "examPart": {"data": {"id": 42, "is_scorable": True}},
        "examQuestions": {"data": [{"id": 9001, "exam_answers": []}]},
        "activityPagination": {"meta": {"current_question_number": 1, "total": 10}},
    }

    async def fake_launch(playwright, args):
        return context, browser

    async def fake_props():
        return props

    async def fake_selectors():
        return {}

    async def missed_answer(q, q_idx, sabotage=False):
        order.append("solve")
        controller.shutdown_requested = True
        return False

    async def should_not_validate(part_id, q_num):
        order.append("validate")
        return False

    controller._launch_browser_context = fake_launch
    controller.extract_initial_props = fake_props
    controller.check_selectors = fake_selectors
    controller._persist_position = lambda: None
    controller.solve_question = missed_answer
    controller.validate_and_advance = should_not_validate
    controller._sleep = fake_sleep
    controller.set_rhythm("fast")

    monkeypatch.setattr(engine.asyncio, "sleep", fake_sleep)
    monkeypatch.setattr(engine.orbit_state, "load_batch", lambda *args, **kwargs: None)
    monkeypatch.setattr(engine.orbit_state, "save_batch", lambda *args, **kwargs: None)

    class FakePlaywright:
        async def __aenter__(self):
            return SimpleNamespace()

        async def __aexit__(self, *exc_info):
            return False

    monkeypatch.setattr("playwright.async_api.async_playwright", lambda: FakePlaywright())

    asyncio.run(controller._run_engine())

    # Pacing waits before the answer, then a missed answer stops the question
    # instead of opening validation or clicking the next/skip control.
    assert [item for item in order if item != "sleep"] == ["solve"]
    assert order[0] == "sleep"
    assert sum(sleeps) == pytest.approx(21.3)
    assert controller.running is False
    assert [event for event in events if event[0] != "progress"] == [
        ("engine_paused", {"reason": "answer", "slide": 1})
    ]
    assert i18n.t("engine.validation_partial") in logs
    assert any(
        i18n.t("engine.answer_not_registered") in line for line in logs
    )
    assert i18n.t("engine.answer_not_registered") in statuses
    assert not any(i18n.t("engine.validation_stuck", slide=1) in line for line in logs)
