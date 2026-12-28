"""Regression tests for 3.7.31: a batch never stops by itself between questions.

After 3.7.30 the bot answered one question and stopped the batch.  These tests
drive the real batch loop, the real matching solver and the real validation
code through a small fake GlobalExam activity: matching question, single
choice question, unknown question type, then the result page.  They also check
the one-line [BATCH STOP] log (reason, question, URL, page state) and the
sliding progress detection when the pagination JSON lags.
"""

import asyncio
from types import SimpleNamespace

import pytest

from client.orbit import engine, globalexam, i18n, validation
from client.tests.test_engine_recovery import make_controller
from client.tests.test_matching_questions import (
    ACTIVITY_URL,
    MatchingSim,
    screenshot_question,
)

RESULT_URL = "https://general.global-exam.com/activity/101/result"
HOME_URL = "https://www.global-exam.com/"

NORMAL_QUESTION = {
    "exam_question_type_code": "SINGLE_SELECTION",
    "exam_answers": [
        {"id": 1, "name": "A", "is_right_answer": True},
        {"id": 2, "name": "B"},
    ],
}

UNKNOWN_QUESTION = {
    "exam_question_type_code": "HOTSPOT_UNKNOWN",
    "exam_answers": [{"id": 1, "name": "A", "is_right_answer": True}],
}

EMPTY_MATCHING = {
    "detected": False,
    "boxes": [],
    "left": [],
    "tiles": [],
    "total_boxes": 0,
    "filled_count": 0,
    "complete": False,
}


class FakeMouse:
    def __init__(self, page):
        self.page = page

    async def click(self, x, y):
        self.page.click_valider()


class FakeFrame:
    def __init__(self, page):
        self.page = page

    async def evaluate(self, script, payload=None):
        if script == engine._VALIDATION_SCROLL_SCRIPT:
            return {"x": 10.0, "y": 10.0, "width": 4.0, "height": 4.0}
        if script == engine._VALIDATION_JS_CLICK_SCRIPT:
            return self.page.click_valider()
        return None


class FakePage:
    """A tiny GlobalExam activity: matching, single choice, unknown, result."""

    def __init__(self, questions=None, auto_advance_matching=False):
        self.questions = questions or {
            1: (screenshot_question(), "matching"),
            2: (NORMAL_QUESTION, "normal"),
            3: (UNKNOWN_QUESTION, "unknown"),
        }
        self.total = len(self.questions)
        self.auto_advance_matching = auto_advance_matching
        self.url = HOME_URL
        self.number = 1
        self.state = "question"
        self.seen = []
        self.mouse = FakeMouse(self)

    def on(self, *_args):
        pass

    async def goto(self, url, **_kwargs):
        self.url = url

    async def reload(self, **_kwargs):
        return None

    def kind(self):
        return self.questions[self.number][1]

    def question(self):
        return self.questions[self.number][0]

    def start(self):
        self.url = ACTIVITY_URL
        self.number = 1
        self.state = "question"
        self.seen.append(1)

    def props(self):
        if self.state == "result":
            return {
                "examPart": {"data": {"id": 101}},
                "examQuestions": {"data": []},
                "activityPagination": {
                    "meta": {
                        "current_question_number": self.total,
                        "total": self.total,
                    }
                },
            }
        return {
            "examPart": {"data": {"id": 101}},
            "examQuestions": {"data": [self.question()]},
            "activityPagination": {
                "meta": {
                    "current_question_number": self.number,
                    "total": self.total,
                }
            },
        }

    def advance(self):
        if self.state != "question":
            return
        if self.number < self.total:
            self.number += 1
            self.seen.append(self.number)
        else:
            self.state = "result"
            self.url = RESULT_URL

    def click_valider(self):
        if self.state != "question":
            return False
        self.advance()
        return True

    def skip_to_next(self):
        self.advance()

    async def evaluate(self, script, payload=None):
        if script == globalexam._RESULT_PAGE_TEXT_SCRIPT:
            done = self.state == "result"
            return {
                "bravo": done,
                "back": done,
                "answer_controls": False,
                "active_control": done,
            }
        if script == engine._PAGE_SIGNATURE_SCRIPT:
            return {
                "url": self.url,
                "part": "101",
                "question": str(self.number) if self.state == "question" else "",
                "validation": self.state == "question",
            }
        if script == engine._SLIDE_FINGERPRINT_SCRIPT:
            return f"{self.kind()} question {self.number} {self.state}"
        if script == globalexam._LOGIN_FORM_SCRIPT:
            return False
        return None


class SiteMatchingSim(MatchingSim):
    """Matching slide bound to the fake page; may auto-advance the site."""

    def __init__(self, page, **kwargs):
        super().__init__(**kwargs)
        self.page = page

    def _place(self, box_index, tile_index):
        placed = super()._place(box_index, tile_index)
        if placed and self.page.auto_advance_matching and self.done():
            self.page.advance()
        return placed


def build_site_controller(page, logs=None):
    logs = list(logs or [])
    statuses, events = [], []
    controller = make_controller(logs=logs, statuses=statuses, events=events)

    def on_event(name, payload):
        events.append((name, payload))
        if name == "batch_complete":
            controller.shutdown_requested = True

    controller.event_callback = on_event
    controller.page = page
    controller.running = True
    controller.target_activities = 1
    controller.auto_chain = True
    controller.time_per_activity_mins = 1
    controller.target_accuracy = 100.0
    controller.set_rhythm("fast")

    async def fake_sleep(_delay):
        return None

    async def fake_close():
        return None

    async def fake_launch(_playwright, _args):
        context = SimpleNamespace(pages=[page], close=fake_close)
        browser = SimpleNamespace(close=fake_close)
        return context, browser

    async def fake_props():
        return page.props()

    async def fake_ensure_activity():
        page.start()
        return True

    async def fake_click(labels, allow_links=False, scroll=False):
        if any(validation.is_skip_label(label) for label in labels):
            page.skip_to_next()
            return "Passer"
        return None

    async def fake_wait_validation(timeout=6.0, labels=None):
        if (
            labels is None
            and page.state == "question"
            and page.kind() == "normal"
        ):
            return {
                "text": "Valider",
                "visible": True,
                "enabled": True,
                "box": {"x": 10.0, "y": 10.0, "width": 40.0, "height": 20.0},
                "frame": "main",
                "frame_ref": FakeFrame(page),
            }
        return None

    async def no_selectors():
        return {}

    async def no_popups():
        return 0

    async def no_cookie():
        return None

    async def answer_ready(*_args, **_kwargs):
        return True

    async def no_answer_controls():
        return False

    controller._launch_browser_context = fake_launch
    controller.extract_initial_props = fake_props
    controller._ensure_activity_page = fake_ensure_activity
    controller.check_selectors = no_selectors
    controller.close_popups = no_popups
    controller.dismiss_cookie_popup = no_cookie
    controller.real_click_button_or_link = fake_click
    controller.wait_for_clickable_validation = fake_wait_validation
    controller.wait_for_answer_options = answer_ready
    controller.has_answer_controls = no_answer_controls
    controller._persist_position = lambda: None
    controller._sleep = fake_sleep

    sim = SiteMatchingSim(page)

    async def matching_state():
        if page.state != "question" or page.kind() != "matching":
            return dict(EMPTY_MATCHING)
        return await sim.matching_state()

    controller.matching_state = matching_state
    controller.matching_click = sim.matching_click
    controller.matching_drag = sim.matching_drag

    real_solve = controller.solve_question

    async def route_solve(q, q_idx=0, sabotage=False):
        q_type = q.get("exam_question_type_code")
        if q_type == "SINGLE_SELECTION":
            controller._answer_registered = True
            controller._answer_kind = ""
            controller._unsupported_question = False
            return True
        if q_type == "HOTSPOT_UNKNOWN":
            controller._answer_registered = False
            controller._answer_kind = ""
            controller._unsupported_question = True
            return False
        return await real_solve(q, q_idx, sabotage=sabotage)

    controller.solve_question = route_solve
    return controller, logs, statuses, events, fake_sleep, sim


class FakePlaywright:
    async def __aenter__(self):
        return SimpleNamespace()

    async def __aexit__(self, *_exc_info):
        return False


def patch_loop_environment(monkeypatch, fake_sleep):
    monkeypatch.setattr(engine.asyncio, "sleep", fake_sleep)
    monkeypatch.setattr(engine.orbit_state, "load_batch", lambda *a, **k: None)
    monkeypatch.setattr(engine.orbit_state, "save_batch", lambda *a, **k: None)
    monkeypatch.setattr(engine.orbit_state, "clear_batch", lambda *a, **k: None)
    monkeypatch.setattr(
        "playwright.async_api.async_playwright", lambda: FakePlaywright()
    )


@pytest.mark.parametrize("auto_advance", (False, True))
def test_loop_answers_matching_normal_and_unknown_questions_end_to_end(
    monkeypatch, auto_advance
):
    """Matching, normal and unknown slides all run; the activity finishes."""
    page = FakePage(auto_advance_matching=auto_advance)
    controller, logs, statuses, events, fake_sleep, sim = build_site_controller(page)
    patch_loop_environment(monkeypatch, fake_sleep)

    asyncio.run(controller._run_engine())

    # Every question was reached in order and none ended the batch.
    assert page.seen == [1, 2, 3]
    assert page.state == "result"
    assert controller.running is False
    joined = "\n".join(logs)
    assert not any(line.startswith("[BATCH STOP]") for line in logs)
    assert "Matching pairs placed (3/3)." in joined
    if auto_advance:
        assert i18n.t("engine.matching_auto_validated") in joined
    else:
        # No Valider button: the bot leaves the matched slide with Passer.
        assert "No Valider button on this matching question" in joined
        assert "Advanced with 'Passer'" in joined
    assert i18n.t("engine.unknown_question_skip") in joined
    assert "Passer" in joined
    # The matching pairs were really placed by the matching solver.
    assert sim.boxes == [
        "in the corner, at the top left.",
        "at the bottom left corner.",
        "to increase the quality of life for the player.",
    ]
    complete = [payload for name, payload in events if name == "batch_complete"]
    assert complete and complete[-1]["completed"] == 1
    assert complete[-1]["target"] == 1


def test_loop_retries_a_slide_marked_done_that_did_not_move(monkeypatch):
    """A false 'slide moved' must not park the bot until the watchdog."""
    page = FakePage(questions={1: (NORMAL_QUESTION, "normal")})
    controller, logs, statuses, events, fake_sleep, _sim = build_site_controller(page)
    patch_loop_environment(monkeypatch, fake_sleep)
    calls = []

    async def fake_solve(q, q_idx=0, sabotage=False):
        calls.append(page.number)
        controller._answer_registered = True
        controller._answer_kind = ""
        controller._unsupported_question = False
        if len(calls) >= 2:
            page.advance()
        return True

    async def fake_validate(part_id, q_num):
        # Pretend the slide moved while the page still shows the same question.
        return True

    controller.solve_question = fake_solve
    controller.validate_and_advance = fake_validate

    asyncio.run(controller._run_engine())

    assert calls == [1, 1]
    assert page.state == "result"
    assert controller.running is False
    assert any(i18n.t("engine.slide_stuck_retry") in line for line in logs)
    assert not any(line.startswith("[BATCH STOP]") for line in logs)
    complete = [payload for name, payload in events if name == "batch_complete"]
    assert complete and complete[-1]["completed"] == 1


def test_stop_line_has_reason_question_url_and_page_state(monkeypatch):
    logs, statuses, events = [], [], []
    controller = make_controller(logs=logs, statuses=statuses, events=events)
    controller.running = True
    controller.current_question = 4
    controller.current_total_questions = 12
    controller._defer_stop = True

    class StopPage:
        url = HOME_URL

        async def evaluate(self, script, payload=None):
            return ["Valider", "Passer"]

    controller.page = StopPage()

    async def no_sleep(_delay):
        return None

    async def no_dismiss(*_args, **_kwargs):
        return False

    async def no_open(*_args, **_kwargs):
        return False

    async def not_logged_out(_page):
        return False

    async def no_login(_page):
        return True

    controller._sleep = no_sleep
    monkeypatch.setattr(globalexam, "dismiss_unknown_popup", no_dismiss)
    monkeypatch.setattr(globalexam, "open_activity", no_open)
    monkeypatch.setattr(globalexam, "looks_logged_out", not_logged_out)
    monkeypatch.setattr(globalexam, "login", no_login)

    assert asyncio.run(controller._resolve_batch_stop("selector", key="101_Q4", slide=4)) is False
    assert controller.running is False
    stop_lines = [line for line in logs if line.startswith("[BATCH STOP]")]
    assert len(stop_lines) == 1
    line = stop_lines[0]
    assert i18n.t("engine.stop_reason.selector") in line
    assert "Question: 4/12" in line
    assert HOME_URL in line
    assert "Valider, Passer" in line
    assert i18n.t("engine.page_state.yes") in line
    assert i18n.t("engine.page_state.no") in line


def test_wait_for_slide_change_sees_the_visible_counter_when_json_lags(monkeypatch):
    controller = make_controller()

    class LaggingPage:
        def __init__(self):
            self.url = ACTIVITY_URL
            self.counter = "1"

        async def evaluate(self, script, payload=None):
            if script == engine._PAGE_SIGNATURE_SCRIPT:
                return {
                    "url": self.url,
                    "part": "101",
                    "question": self.counter,
                    "validation": False,
                }
            return None

    page = LaggingPage()
    controller.page = page
    props = {
        "examPart": {"data": {"id": 101}},
        "examQuestions": {"data": [NORMAL_QUESTION]},
        "activityPagination": {"meta": {"current_question_number": 1, "total": 12}},
    }

    async def fake_props():
        return props

    async def no_result(_url=None):
        return False

    ticks = []

    async def fake_sleep(delay):
        ticks.append(delay)
        if len(ticks) >= 2:
            page.counter = "2"

    controller.extract_initial_props = fake_props
    controller.on_result_page = no_result
    monkeypatch.setattr(engine.asyncio, "sleep", fake_sleep)

    assert asyncio.run(
        controller.wait_for_slide_change(101, timeout=3.0, old_question=1)
    ) is True
    assert page.counter == "2"


def test_guard_treats_a_new_visible_question_as_progress(monkeypatch):
    controller = make_controller()

    class MovingPage:
        url = ACTIVITY_URL

        def __init__(self):
            self.counter = "1"
            self.fingerprint = "matching question 1 question"

        async def evaluate(self, script, payload=None):
            if script == engine._PAGE_SIGNATURE_SCRIPT:
                return {
                    "url": self.url,
                    "part": "101",
                    "question": self.counter,
                    "validation": False,
                }
            if script == engine._SLIDE_FINGERPRINT_SCRIPT:
                return self.fingerprint
            return None

    page = MovingPage()
    controller.page = page
    controller.current_props = {
        "examPart": {"data": {"id": 101}},
        "examQuestions": {"data": [NORMAL_QUESTION]},
        "activityPagination": {"meta": {"current_question_number": 1, "total": 12}},
    }

    async def not_logged_out(_page):
        return False

    async def no_popup(_page):
        return None

    monkeypatch.setattr(globalexam, "looks_logged_out", not_logged_out)
    monkeypatch.setattr(globalexam, "detect_unknown_popup", no_popup)

    assert asyncio.run(controller._guard_observe()) is None
    first = controller.guard._signature
    page.counter = "2"
    page.fingerprint = "normal question 2 question"
    assert asyncio.run(controller._guard_observe()) is None
    assert controller.guard._signature != first


def test_batch_loop_logs_a_pause_request_with_question_url_and_state(monkeypatch):
    page = FakePage(questions={1: (NORMAL_QUESTION, "normal")})
    controller, logs, statuses, events, fake_sleep, _sim = build_site_controller(page)
    patch_loop_environment(monkeypatch, fake_sleep)

    async def fake_solve(q, q_idx=0, sabotage=False):
        controller._answer_registered = True
        controller._answer_kind = ""
        controller._unsupported_question = False
        return True

    async def fake_validate(part_id, q_num):
        # The user presses Pause while the slide is being handled.
        controller.running = False
        return True

    controller.solve_question = fake_solve
    controller.validate_and_advance = fake_validate
    original_log_stop = controller._log_batch_stop

    async def stop_and_exit(reason, **kwargs):
        label = await original_log_stop(reason, **kwargs)
        controller.shutdown_requested = True
        return label

    controller._log_batch_stop = stop_and_exit

    asyncio.run(controller._run_engine())

    stop_lines = [line for line in logs if line.startswith("[BATCH STOP]")]
    assert len(stop_lines) == 1
    assert i18n.t("engine.stop_reason.requested") in stop_lines[0]
    assert "Question:" in stop_lines[0]
    assert ACTIVITY_URL in stop_lines[0]
    assert "Page state:" in stop_lines[0]
