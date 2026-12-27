"""Fill-in-the-blank slides place words without radio/checkbox inputs.

Regression from 3.7.4: the answer guard counted only checked radio/checkbox
inputs, so a fill-in-the-blank with its words in the blanks was reported as
"no answer" and the batch stopped before Valider was ever clicked.
"""

import asyncio

from client.orbit import engine, i18n


def make_controller(logs=None, statuses=None, events=None):
    return engine.BotController(
        (logs if logs is not None else []).append,
        (statuses if statuses is not None else []).append,
        lambda *args: None,
        lambda *args: None,
        event_callback=(
            (lambda name, payload: events.append((name, payload)))
            if events is not None
            else None
        ),
    )


def fill_question():
    return {
        "exam_question_type_code": "FILL_BLANK_SELECT",
        "exam_answers": [
            {"name": "wordy", "order": 1, "is_right_answer": True},
            {"name": "argue", "order": 2, "is_right_answer": True},
            {"name": "speech", "order": 3, "is_right_answer": True},
        ],
    }


def test_fill_in_the_blank_places_words_and_registers_the_answer():
    logs = []
    controller = make_controller(logs=logs)
    clicks = []
    ensure_calls = []

    async def click_word(text):
        clicks.append(text)
        return True

    async def blank_state(words=None):
        return {"detected": True, "filled": 3, "total": 3}

    async def ensure(*args, **kwargs):
        ensure_calls.append(args)
        return True

    controller.dismiss_cookie_popup = lambda: asyncio.sleep(0)
    controller.wait_for_answer_options = lambda *a, **k: asyncio.sleep(0, True)
    controller.real_click_word_on_screen = click_word
    controller.filled_blank_state = blank_state
    controller.ensure_answer_selected = ensure
    controller.selected_answer_count = lambda: asyncio.sleep(0, result=0)

    assert asyncio.run(controller.solve_question(fill_question())) is True
    assert clicks == ["wordy", "argue", "speech"]
    assert ensure_calls == []
    assert controller._answer_registered is True
    assert controller._answer_kind == "placement"
    assert controller.answers_given == 3
    assert any("Fill-in-the-blank words placed (3/3)" in line for line in logs)
    assert not any("No answer is registered" in line for line in logs)


def test_fill_in_the_blank_validates_without_radio_inputs():
    logs = []
    controller = make_controller(logs=logs)
    controller.running = True
    controller.page = type(
        "Page", (), {"url": "https://app.global-exam.com/activity/7/content/9"}
    )()
    order = []

    async def no_controls():
        return False

    async def no_radio():
        return 0

    async def click_valider():
        order.append("valider")
        return "Valider"

    async def click_next(labels, allow_links=False):
        order.append(tuple(labels))
        return "Suivant"

    async def advanced(part_id, q_num, timeout=7.0, before_url=None):
        return True

    async def blank_state(words=None):
        return {"detected": True, "filled": 3, "total": 3}

    async def click_word(text):
        return True

    controller.has_answer_controls = no_controls
    controller.selected_answer_count = no_radio
    controller.click_validation_control = click_valider
    controller.real_click_button_or_link = click_next
    controller._slide_advanced = advanced
    controller.dismiss_cookie_popup = lambda: asyncio.sleep(0)
    controller.wait_for_answer_options = lambda *a, **k: asyncio.sleep(0, True)
    controller.real_click_word_on_screen = click_word
    controller.filled_blank_state = blank_state
    controller.close_popups = lambda: asyncio.sleep(0)

    async def confirm_fill():
        order.append("confirm")
        return "Validate"

    controller.confirm_placement_fill = confirm_fill

    question = fill_question()
    assert asyncio.run(controller.solve_question(question)) is True
    # No radio or checkbox is checked (count 0), yet the placement answer counts.
    assert asyncio.run(controller.answer_is_registered()) is True
    assert asyncio.run(controller.validate_and_advance(42, 3)) is True
    assert order[0] == "confirm"
    assert order[1] == "valider"
    assert order[2] == engine.NEXT_BUTTON_LABELS
    assert controller.running is True
    assert not any(engine.i18n.t("engine.answer_not_registered") in line for line in logs)


def test_fill_in_the_blank_retries_once_when_blanks_stay_empty():
    logs = []
    controller = make_controller(logs=logs)
    clicks = []

    async def click_word(text):
        clicks.append(text)
        return True

    states = iter(
        [
            {"detected": True, "filled": 0, "total": 3},
            {"detected": True, "filled": 3, "total": 3},
        ]
    )

    async def blank_state(words=None):
        return next(states)

    controller.dismiss_cookie_popup = lambda: asyncio.sleep(0)
    controller.wait_for_answer_options = lambda *a, **k: asyncio.sleep(0, True)
    controller.real_click_word_on_screen = click_word
    controller.filled_blank_state = blank_state

    class FakePage:
        async def evaluate(self, script, payload=None):
            return None

    controller.page = FakePage()

    assert asyncio.run(controller.solve_question(fill_question())) is True
    assert clicks == ["wordy", "argue", "speech", "wordy", "argue", "speech"]
    assert controller._answer_registered is True
    assert any("trying once more" in line for line in logs)
    assert controller.answers_given == 3


def test_fill_in_the_blank_trusts_word_clicks_when_no_blank_slot_is_detected():
    controller = make_controller()
    clicks = []

    async def click_word(text):
        clicks.append(text)
        return True

    async def blank_state(words=None):
        return {"detected": False, "filled": 0, "total": 0}

    controller.dismiss_cookie_popup = lambda: asyncio.sleep(0)
    controller.wait_for_answer_options = lambda *a, **k: asyncio.sleep(0, True)
    controller.real_click_word_on_screen = click_word
    controller.filled_blank_state = blank_state

    assert asyncio.run(controller.solve_question(fill_question())) is True
    assert clicks == ["wordy", "argue", "speech"]
    assert controller._answer_registered is True


def test_fill_in_the_blank_still_empty_after_retry_reports_failure():
    logs = []
    controller = make_controller(logs=logs)
    calls = []

    async def click_word(text):
        calls.append(text)
        return True

    async def blank_state(words=None):
        return {"detected": True, "filled": 0, "total": 3}

    controller.dismiss_cookie_popup = lambda: asyncio.sleep(0)
    controller.wait_for_answer_options = lambda *a, **k: asyncio.sleep(0, True)
    controller.real_click_word_on_screen = click_word
    controller.filled_blank_state = blank_state

    class FakePage:
        async def evaluate(self, script, payload=None):
            return None

    controller.page = FakePage()

    assert asyncio.run(controller.solve_question(fill_question())) is False
    assert len(calls) == 6
    assert controller._answer_registered is False
    assert controller._answer_kind == "placement"
    assert any("Moving to the next question" in line for line in logs)


def three_blank_question():
    return {
        "exam_question_type_code": "FILL_BLANK_SELECT",
        "exam_answers": [
            {"name": "moving forward", "order": 1, "is_right_answer": True},
            {"name": "assess", "order": 2, "is_right_answer": True},
            {"name": "discuss", "order": 3, "is_right_answer": True},
        ],
    }


def test_three_blanks_filled_one_by_one_and_confirmed_before_valider():
    logs = []
    controller = make_controller(logs=logs)
    order = []
    # The term list closes after a choice. A term lands only after its blank
    # is reopened. The third blank stays empty at first, like the bug report.
    blanks = ["", "", ""]
    opened = []
    terms = ["moving forward", "assess", "discuss"]

    async def open_slot(idx=0):
        opened.append(len(opened))
        order.append("open")
        return True

    async def click_word(text):
        order.append(text)
        if text in terms:
            index = terms.index(text)
            # First pass: only the first two blanks get their term.
            if index < 2 and not blanks[index]:
                blanks[index] = text
                return True
            # The third term needs an opened blank (retry pass).
            if len(opened) >= 1 and not blanks[2]:
                blanks[2] = text
                return True
        return True

    states = []

    async def blank_state(words=None):
        filled = sum(1 for item in blanks if item)
        state = {
            "detected": True,
            "filled": filled,
            "total": 3,
            "empty": [i for i, item in enumerate(blanks) if not item],
            "filled_words": [item for item in blanks if item],
        }
        states.append(state)
        return state

    async def confirm():
        # The fill must be complete before the confirm control is clicked.
        assert blanks == terms
        order.append("confirm")
        return "Validate"

    controller.dismiss_cookie_popup = lambda: asyncio.sleep(0)
    controller.wait_for_answer_options = lambda *a, **k: asyncio.sleep(0, True)
    controller.real_click_word_on_screen = click_word
    controller.filled_blank_state = blank_state
    controller.try_open_blank_slot = open_slot
    controller.confirm_placement_fill = confirm
    controller._sleep = lambda delay: asyncio.sleep(0)

    assert asyncio.run(controller.solve_question(three_blank_question())) is True
    assert blanks == ["moving forward", "assess", "discuss"]
    assert order.count("confirm") == 1
    # Initial three clicks, then only the missing third term.
    assert order.count("moving forward") == 1
    assert order.count("assess") == 1
    assert order.count("discuss") == 2
    assert order[-1] == "confirm"
    assert states[0]["filled"] == 2 and states[-1]["filled"] == 3
    assert controller._answer_registered is True
    assert controller.answers_given == 3
    assert any("Fill-in-the-blank words placed (3/3)" in line for line in logs)
    assert any("Fill confirmed with 'Validate'" in line for line in logs)


def test_partial_fill_is_never_confirmed_or_validated():
    logs = []
    controller = make_controller(logs=logs)
    confirm_calls = []

    async def click_word(text):
        return True

    async def blank_state(words=None):
        # The third blank never fills, like the reported bug.
        return {
            "detected": True,
            "filled": 2,
            "total": 3,
            "empty": [2],
            "filled_words": ["moving forward", "assess"],
        }

    async def confirm():
        confirm_calls.append(True)
        return "Validate"

    controller.dismiss_cookie_popup = lambda: asyncio.sleep(0)
    controller.wait_for_answer_options = lambda *a, **k: asyncio.sleep(0, True)
    controller.real_click_word_on_screen = click_word
    controller.filled_blank_state = blank_state
    controller.try_open_blank_slot = lambda *a, **k: asyncio.sleep(0, True)
    controller.confirm_placement_fill = confirm
    controller._sleep = lambda delay: asyncio.sleep(0)

    class FakePage:
        async def evaluate(self, script, payload=None):
            return None

    controller.page = FakePage()

    assert asyncio.run(controller.solve_question(three_blank_question())) is False
    assert controller._answer_registered is False
    assert confirm_calls == []
    assert any("trying once more" in line for line in logs)
    assert any("Moving to the next question" in line for line in logs)


def test_missing_placement_answer_tries_valider_then_skip_and_moves_on():
    logs, statuses, events = [], [], []
    controller = make_controller(logs=logs, statuses=statuses, events=events)
    controller.running = True
    controller.page = type(
        "Page", (), {"url": "https://app.global-exam.com/activity/7/content/9"}
    )()
    controller._answer_kind = "placement"
    controller.current_total_questions = 12
    order = []

    async def no_valider():
        order.append("valider_attempt")
        return None

    async def click_buttons(labels, allow_links=False):
        order.append(tuple(labels))
        if tuple(labels) == tuple(engine.INCOMPLETE_ANSWER_NEXT_LABELS):
            return None
        return "Passer"

    async def advanced(part_id, q_num, timeout=7.0, before_url=None):
        return True

    controller.click_validation_control = no_valider
    controller.real_click_button_or_link = click_buttons
    controller._slide_advanced = advanced

    assert asyncio.run(controller._advance_past_missing_answer(42, 3)) is True
    assert order[0] == "valider_attempt"
    # A missing answer never uses an end-of-activity control such as Terminer.
    assert order[1] == engine.INCOMPLETE_ANSWER_NEXT_LABELS
    assert "Terminer" not in order[1]
    assert order[2] == tuple(engine.validation.SKIP_LABELS)
    message = i18n.t("engine.answer_skipped_after_retry")
    assert message in statuses
    assert any(message in line for line in logs)
    assert events[-1][0] == "progress"
    assert controller.running is True


def test_placement_validation_stuck_uses_next_control_instead_of_pausing():
    logs, statuses, events = [], [], []
    controller = make_controller(logs=logs, statuses=statuses, events=events)
    controller.page = type(
        "Page", (), {"url": "https://app.global-exam.com/activity/7/content/9"}
    )()
    controller.running = True
    controller._answer_registered = True
    controller._answer_kind = "placement"
    controller.current_total_questions = 12
    order = []

    async def no_controls():
        return False

    async def click_valider():
        order.append("valider")
        return "Valider"

    async def click_buttons(labels, allow_links=False):
        order.append(tuple(labels))
        if tuple(labels) == tuple(engine.NEXT_BUTTON_LABELS):
            return "Suivant"
        return None

    async def advanced(part_id, q_num, timeout=7.0, before_url=None):
        return tuple(order[-1]) == tuple(engine.NEXT_BUTTON_LABELS) and timeout <= 4.0

    controller.has_answer_controls = no_controls
    controller.click_validation_control = click_valider
    controller.real_click_button_or_link = click_buttons
    controller._slide_advanced = advanced
    controller.close_popups = lambda: asyncio.sleep(0)
    controller._record_score = lambda q_num: asyncio.sleep(0)
    controller._sleep = lambda delay: asyncio.sleep(0)

    assert asyncio.run(controller.validate_and_advance(42, 3)) is True
    assert tuple(engine.NEXT_BUTTON_LABELS) in order
    assert any("Advanced with 'Suivant'" in line for line in logs)
    assert controller.running is True
    assert not any(i18n.t("engine.answer_not_registered") in line for line in logs)


def test_radio_question_guard_is_unchanged_when_answer_is_not_selected():
    logs, statuses, events = [], [], []
    controller = make_controller(logs=logs, statuses=statuses, events=events)
    controller.page = type(
        "Page", (), {"url": "https://app.global-exam.com/activity/7/content/9"}
    )()

    async def click_word(text):
        return True

    async def unselected(ans):
        return None

    async def click_failed(*args):
        return False

    async def zero():
        return 0

    controller.dismiss_cookie_popup = lambda: asyncio.sleep(0)
    controller.wait_for_answer_options = lambda *a, **k: asyncio.sleep(0, True)
    controller.real_click_word_on_screen = click_word
    controller.answer_selected_state = unselected
    controller.click_answer_input = click_failed
    controller.click_image_or_indexed_option = click_failed
    controller.selected_answer_count = zero
    question = {
        "exam_question_type_code": "SINGLE_CHOICE",
        "exam_answers": [{"id": 2, "name": "B", "is_right_answer": True}],
    }

    assert asyncio.run(controller.solve_question(question)) is False
    assert controller._answer_kind == ""
    assert controller._answer_registered is False
    assert any("No answer was registered" in line for line in logs)
