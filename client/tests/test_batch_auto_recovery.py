"""Regression tests for 3.7.29: the bot must not stop by itself in a batch.

A slow page, a pop-up, a navigation, a lost browser session or an unexpected
question type must trigger a wait/retry/recovery before the batch stops.  When
it really stops, the log says clearly why.
"""

import asyncio
from types import SimpleNamespace

import pytest

from client.orbit import engine, globalexam, guard, i18n
from client.tests.test_engine_recovery import make_controller

ACTIVITY_URL = "https://general.global-exam.com/activity/101/content/1"


class RecoveryPage:
    def __init__(self, url=ACTIVITY_URL):
        self.url = url
        self.reloads = 0
        self.gotos = []

    def on(self, *_args):
        pass

    async def reload(self, **_kwargs):
        self.reloads += 1

    async def goto(self, url, **_kwargs):
        self.gotos.append(url)
        self.url = url

    async def evaluate(self, script, payload=None):
        return None


def test_timeouts_navigation_and_crashes_restart_instead_of_stopping():
    for message in (
        "Timeout 30000ms exceeded",
        "Execution context was destroyed, most likely because of a navigation",
        "net::ERR_CONNECTION_RESET",
        "Page crashed",
        "Browser disconnected",
        "Target page, context or browser has been closed",
    ):
        assert engine.engine_error_is_transient(message) is True
    assert engine.engine_error_is_transient("Permission denied") is False


def test_activity_open_waits_and_retries_before_stopping(monkeypatch):
    logs, statuses, events = [], [], []
    sleeps = []
    controller = make_controller(logs=logs, statuses=statuses, events=events)
    controller.page = RecoveryPage("https://www.global-exam.com/")
    attempts = []

    async def fake_ensure():
        attempts.append(True)
        return len(attempts) >= 3

    async def fake_dismiss(*args, **kwargs):
        return False

    async def fake_looks_logged_out(_page):
        return False

    async def fake_sleep(delay):
        sleeps.append(delay)

    controller._ensure_activity_page = fake_ensure
    controller._sleep = fake_sleep
    monkeypatch.setattr(globalexam, "dismiss_unknown_popup", fake_dismiss)
    monkeypatch.setattr(globalexam, "looks_logged_out", fake_looks_logged_out)

    assert asyncio.run(controller._ensure_activity_page_with_retry(attempts=4)) is True
    assert attempts == [True, True, True]
    assert sleeps == [engine.RECOVERY_WAIT_SECONDS, engine.RECOVERY_WAIT_SECONDS * 2]
    assert any("[RECOVERY]" in line for line in logs)
    assert not any("[BATCH STOP]" in line for line in logs)


def test_activity_open_gives_up_after_retries(monkeypatch):
    logs, statuses, events = [], [], []
    sleeps = []
    controller = make_controller(logs=logs, statuses=statuses, events=events)
    controller.page = RecoveryPage("https://www.global-exam.com/")
    attempts = []

    async def always_false():
        attempts.append(True)
        return False

    async def fake_dismiss(*args, **kwargs):
        return False

    async def fake_looks_logged_out(_page):
        return False

    async def fake_sleep(delay):
        sleeps.append(delay)

    controller._ensure_activity_page = always_false
    controller._sleep = fake_sleep
    monkeypatch.setattr(globalexam, "dismiss_unknown_popup", fake_dismiss)
    monkeypatch.setattr(globalexam, "looks_logged_out", fake_looks_logged_out)

    assert asyncio.run(controller._ensure_activity_page_with_retry(attempts=3)) is False
    assert len(attempts) == 3
    assert sleeps == [engine.RECOVERY_WAIT_SECONDS, engine.RECOVERY_WAIT_SECONDS * 2]


def test_main_loop_logs_batch_stop_when_activity_never_opens(monkeypatch):
    logs, statuses, events = [], [], []
    controller = make_controller(logs=logs, statuses=statuses, events=events)

    def on_event(name, payload):
        events.append((name, payload))
        if name == "engine_paused":
            controller.shutdown_requested = True

    controller.event_callback = on_event
    controller.running = True
    controller.target_activities = 2
    controller.start_url = globalexam.HOME_URL
    page = RecoveryPage(globalexam.HOME_URL)

    async def fake_ensure_with_retry():
        return False

    async def fake_sleep(delay):
        pass

    async def fake_close():
        return None

    async def fake_launch(_playwright, _args):
        context = SimpleNamespace(pages=[page], close=fake_close)
        browser = SimpleNamespace(close=fake_close)
        return context, browser

    controller._launch_browser_context = fake_launch
    controller._ensure_activity_page_with_retry = fake_ensure_with_retry
    controller._sleep = fake_sleep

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

    assert controller.running is False
    assert ("engine_paused", {"reason": "activity"}) in events
    reason = i18n.t("engine.stop_reason.activity")
    stop_lines = [line for line in logs if line.startswith("[BATCH STOP]")]
    assert len(stop_lines) == 1
    assert reason in stop_lines[0]
    assert "Question: 0" in stop_lines[0]
    assert page.url in stop_lines[0]
    assert "Page state:" in stop_lines[0]
    assert i18n.t("engine.batch_stopped_status", reason=reason) in statuses


def test_guard_unknown_popup_is_closed_and_the_batch_continues(monkeypatch):
    logs, statuses, events = [], [], []
    sleeps = []
    controller = make_controller(logs=logs, statuses=statuses, events=events)
    controller.running = True
    controller.page = RecoveryPage(ACTIVITY_URL)
    controller._sleep = lambda delay: sleeps.append(delay) or asyncio.sleep(0)
    popup = {"open": True}

    async def dismiss(_page, **kwargs):
        popup["open"] = False
        return True

    async def detect(_page):
        return {"text": "popup", "selector": '[role="dialog"]'} if popup["open"] else None

    monkeypatch.setattr(globalexam, "dismiss_unknown_popup", dismiss)
    monkeypatch.setattr(globalexam, "detect_unknown_popup", detect)

    alert = {"reason": guard.UNKNOWN_POPUP, "action": "close"}
    assert asyncio.run(controller._recover_from_guard_alert(alert)) == "recovered"
    assert controller.running is True
    assert controller.guard_alert is None
    assert controller.guard.alert is None
    assert popup["open"] is False
    assert events == []
    assert sleeps == [engine.RECOVERY_WAIT_SECONDS]
    assert any("[RECOVERY]" in line for line in logs)
    assert not any(i18n.t("guard.log.unknown_popup") in line for line in logs)


def test_guard_stuck_page_reloads_the_activity_and_continues(monkeypatch):
    logs, statuses, events = [], [], []
    sleeps = []
    controller = make_controller(logs=logs, statuses=statuses, events=events)
    controller.running = True
    controller.page = RecoveryPage(ACTIVITY_URL)
    controller._sleep = lambda delay: sleeps.append(delay) or asyncio.sleep(0)

    async def no_dismiss(*args, **kwargs):
        return False

    async def not_logged_out(_page):
        return False

    monkeypatch.setattr(globalexam, "dismiss_unknown_popup", no_dismiss)
    monkeypatch.setattr(globalexam, "looks_logged_out", not_logged_out)

    alert = {"reason": guard.STUCK, "action": "retry"}
    assert asyncio.run(controller._recover_from_guard_alert(alert)) == "recovered"
    assert controller.page.reloads == 1
    assert controller.running is True
    assert controller.guard_alert is None
    assert events == []


def test_guard_signed_out_page_signs_in_again_and_continues(monkeypatch):
    logs, statuses, events = [], [], []
    controller = make_controller(logs=logs, statuses=statuses, events=events)
    controller.running = True
    controller.page = RecoveryPage(ACTIVITY_URL)
    controller._sleep = lambda delay: asyncio.sleep(0)
    controller.set_globalexam_credentials("user@example.com", "secret")
    state = {"out": True}

    async def looks_logged_out(_page):
        return state["out"]

    async def no_dismiss(*args, **kwargs):
        return False

    async def fake_login():
        state["out"] = False
        return True

    monkeypatch.setattr(globalexam, "looks_logged_out", looks_logged_out)
    monkeypatch.setattr(globalexam, "dismiss_unknown_popup", no_dismiss)
    controller._login_globalexam = fake_login

    alert = {"reason": guard.LOGGED_OUT, "action": "reconnect"}
    assert asyncio.run(controller._recover_from_guard_alert(alert)) == "recovered"
    assert state["out"] is False
    assert controller.running is True
    assert controller.guard_alert is None
    assert events == []


def test_guard_popup_that_stays_stops_after_recovery_budget(monkeypatch):
    logs, statuses, events = [], [], []
    sleeps = []
    controller = make_controller(logs=logs, statuses=statuses, events=events)
    controller.running = True
    controller.page = RecoveryPage(ACTIVITY_URL)
    controller._sleep = lambda delay: sleeps.append(delay) or asyncio.sleep(0)

    async def dismiss(_page, **kwargs):
        return False

    async def detect(_page):
        return {"text": "blocking popup", "selector": '[role="dialog"]'}

    monkeypatch.setattr(globalexam, "dismiss_unknown_popup", dismiss)
    monkeypatch.setattr(globalexam, "detect_unknown_popup", detect)
    alert = {"reason": guard.UNKNOWN_POPUP, "action": "close"}

    for _ in range(engine.GUARD_RECOVERY_MAX_ATTEMPTS):
        assert asyncio.run(controller._recover_from_guard_alert(alert)) == "retry"
        assert controller.running is True
    assert asyncio.run(controller._recover_from_guard_alert(alert)) == "stop"
    assert controller.running is False
    assert any(name == "guard_alert" for name, _payload in events)
    assert any(i18n.t("guard.log.unknown_popup") in line for line in logs)
    assert any(i18n.t("engine.recovery_gave_up", reason=i18n.t("engine.stop_reason.unknown_popup"), max=3) in line for line in logs)
    assert sleeps == [
        engine.RECOVERY_WAIT_SECONDS,
        engine.RECOVERY_WAIT_SECONDS * 2,
        engine.RECOVERY_WAIT_SECONDS * 3,
    ]


def test_missing_answer_is_retried_and_the_batch_continues(monkeypatch):
    logs, statuses, events = [], [], []
    sleeps = []
    controller = make_controller(logs=logs, statuses=statuses, events=events)
    controller.running = True
    controller.page = RecoveryPage(ACTIVITY_URL)
    controller._defer_stop = True
    controller._sleep = lambda delay: sleeps.append(delay) or asyncio.sleep(0)

    async def no_dismiss(*args, **kwargs):
        return False

    monkeypatch.setattr(globalexam, "dismiss_unknown_popup", no_dismiss)

    asyncio.run(controller._stop_missing_answer(3))
    assert controller._pending_stop == {"reason": "answer", "slide": 3}
    assert controller.running is True
    assert events == []

    assert asyncio.run(controller._resolve_batch_stop("answer", key="42_Q3", slide=3)) is True
    assert controller.running is True
    assert controller._pending_stop is None
    assert controller.page.reloads == 1
    assert events == []
    assert any("[RECOVERY]" in line for line in logs)
    assert not any("[BATCH STOP]" in line for line in logs)
    assert i18n.t("engine.recovery_try", reason=i18n.t("engine.stop_reason.answer"), attempt=1, max=3) in logs


def test_missing_answer_stops_with_clear_log_when_recovery_fails(monkeypatch):
    logs, statuses, events = [], [], []
    sleeps = []
    controller = make_controller(logs=logs, statuses=statuses, events=events)
    controller.running = True
    controller.page = RecoveryPage("https://www.global-exam.com/")
    controller._defer_stop = True
    controller._sleep = lambda delay: sleeps.append(delay) or asyncio.sleep(0)

    async def no_dismiss(*args, **kwargs):
        return False

    async def no_open(_page, **kwargs):
        return False

    async def not_logged_out(_page):
        return False

    async def no_login(_page):
        return True

    monkeypatch.setattr(globalexam, "dismiss_unknown_popup", no_dismiss)
    monkeypatch.setattr(globalexam, "open_activity", no_open)
    monkeypatch.setattr(globalexam, "looks_logged_out", not_logged_out)
    monkeypatch.setattr(globalexam, "login", no_login)

    asyncio.run(controller._stop_missing_answer(3))
    assert asyncio.run(controller._resolve_batch_stop("answer", key="42_Q3", slide=3)) is False
    assert controller.running is False
    assert controller._pending_stop is None
    assert ("engine_paused", {"reason": "answer", "slide": 3}) in events
    reason = i18n.t("engine.stop_reason.answer")
    stop_lines = [line for line in logs if line.startswith("[BATCH STOP]")]
    assert len(stop_lines) == 1
    assert reason in stop_lines[0]
    assert "Question: 3" in stop_lines[0]
    assert controller.page.url in stop_lines[0]
    assert "Page state:" in stop_lines[0]
    assert i18n.t("engine.recovery_gave_up", reason=reason, max=3) in logs
    assert sleeps == [
        engine.RECOVERY_WAIT_SECONDS,
        engine.RECOVERY_WAIT_SECONDS * 2,
        engine.RECOVERY_WAIT_SECONDS * 3,
    ]


def test_page_change_failure_is_retried_then_stops_with_clear_log(monkeypatch):
    logs, statuses, events = [], [], []
    sleeps = []
    controller = make_controller(logs=logs, statuses=statuses, events=events)
    controller.running = True
    controller.page = RecoveryPage("https://www.global-exam.com/")
    controller._defer_stop = True
    controller._sleep = lambda delay: sleeps.append(delay) or asyncio.sleep(0)

    async def fake_report(*args, **kwargs):
        return {"screenshot": "shot.png", "report": "report.json", "tried": []}

    async def no_dismiss(*args, **kwargs):
        return False

    async def no_open(_page, **kwargs):
        return False

    async def not_logged_out(_page):
        return False

    monkeypatch.setattr(engine.resolver, "report_page_change", fake_report)
    monkeypatch.setattr(globalexam, "dismiss_unknown_popup", no_dismiss)
    monkeypatch.setattr(globalexam, "open_activity", no_open)
    monkeypatch.setattr(globalexam, "looks_logged_out", not_logged_out)

    assert asyncio.run(
        controller._page_changed_failure("answer_field", ("Réponse", "Answer"))
    ) is False
    # The failure is deferred: the batch is not stopped yet.
    assert controller.running is True
    assert controller._pending_stop["reason"] == "selector"
    assert events == []

    assert asyncio.run(
        controller._resolve_batch_stop("selector", key="42_Q3")
    ) is False
    assert controller.running is False
    assert controller._pending_stop is None
    paused = [payload for name, payload in events if name == "engine_paused"]
    assert paused and paused[-1]["reason"] == "selector"
    assert paused[-1]["step"] == "answer_field"
    assert paused[-1]["report"] == "report.json"
    assert paused[-1]["screenshot"] == "shot.png"
    reason = i18n.t("engine.stop_reason.selector")
    stop_lines = [line for line in logs if line.startswith("[BATCH STOP]")]
    assert len(stop_lines) == 1
    assert reason in stop_lines[0]
    assert "Question:" in stop_lines[0]
    assert controller.page.url in stop_lines[0]
    assert "Page state:" in stop_lines[0]
    assert statuses[-1] == i18n.t("engine.page_changed")


def test_unmarked_question_no_longer_stops_the_batch_by_itself():
    logs = []
    controller = make_controller(logs=logs)
    controller.running = True
    question = {
        "exam_question_type_code": "SINGLE_CHOICE",
        "exam_answers": [
            {"id": 1, "name": "A"},
            {"id": 2, "name": "B"},
        ],
    }
    assert asyncio.run(controller.solve_question(question)) is False
    assert controller.running is True
    assert controller._answer_registered is False
    assert any("retrying instead of guessing" in line for line in logs)


@pytest.mark.parametrize(
    "reason",
    (
        "activity",
        "logged_out",
        "stuck",
        "unknown_popup",
        "answer",
        "validation",
        "selector",
        "placement",
        "next_activity",
    ),
)
def test_every_stop_reason_has_a_clear_message(reason):
    label = engine.BotController._stop_reason_label(reason)
    assert label and label != "engine.stop_reason." + reason
    message = i18n.t("engine.batch_stopped", reason=label)
    assert message.startswith("[BATCH STOP]")
    assert label in message
