"""An answer must be confirmed before Valider or a next/skip control is clicked."""

import asyncio

from client.orbit import engine, validation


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


def test_a_slide_with_answer_text_is_answered_not_skipped_when_the_click_registers():
    logs = []
    controller = make_controller(logs=logs)
    clicks = []

    async def present_click(text):
        clicks.append(text)
        return True

    async def selected_state(ans):
        return True

    controller.real_click_word_on_screen = present_click
    controller.answer_selected_state = selected_state
    controller.selected_answer_count = lambda: asyncio.sleep(0, result=1)
    controller.dismiss_cookie_popup = lambda: asyncio.sleep(0)
    question = {
        "exam_answers": [{"id": 2, "name": "B", "is_right_answer": True}],
        "exam_question_type_code": "SINGLE_CHOICE",
    }

    assert asyncio.run(controller.solve_question(question)) is True
    assert clicks == ["B"]
    assert controller.answers_given == 1
    assert controller._answer_registered is True


def test_a_text_click_that_selects_nothing_stops_the_question():
    logs = []
    controller = make_controller(logs=logs)

    async def present_click(text):
        return True

    async def unselected(ans):
        return None

    async def click_failed(*args):
        return False

    controller.dismiss_cookie_popup = lambda: asyncio.sleep(0)
    controller.real_click_word_on_screen = present_click
    controller.answer_selected_state = unselected
    controller.click_answer_input = click_failed
    controller.click_image_or_indexed_option = click_failed
    controller.selected_answer_count = lambda: asyncio.sleep(0, result=0)
    question = {
        "exam_answers": [{"id": 2, "name": "B", "is_right_answer": True}],
        "exam_question_type_code": "SINGLE_CHOICE",
    }

    assert asyncio.run(controller.solve_question(question)) is False
    assert controller._answer_registered is False
    assert controller.answers_given == 0
    assert any("No answer is registered" in line for line in logs)


def test_validate_and_advance_never_clicks_valider_or_next_without_an_answer():
    logs, statuses, events = [], [], []
    controller = make_controller(logs=logs, statuses=statuses, events=events)
    controller.page = type("Page", (), {"url": "https://app.global-exam.com/activity/7/content/9"})()
    calls = []

    async def no_controls():
        return False

    async def no_answer():
        return 0

    async def record_validation():
        calls.append("valider")
        return "Valider"

    async def record_next(labels, allow_links=False):
        calls.append(labels)
        return "Suivant"

    controller.has_answer_controls = no_controls
    controller.selected_answer_count = no_answer
    controller._answer_registered = False
    controller.click_validation_control = record_validation
    controller.real_click_button_or_link = record_next

    assert asyncio.run(controller.validate_and_advance(42, 3)) is False
    assert calls == []
    assert controller.running is False
    assert any(engine.i18n.t("engine.answer_not_registered") in line for line in logs)
    assert engine.i18n.t("engine.answer_not_registered") in statuses
    assert events[-1] == (
        "engine_paused",
        {"reason": "answer", "slide": 3},
    )


def test_skip_controls_are_rejected_for_next_requests():
    assert validation.is_skip_label("Passer")
    assert validation.is_skip_label("Passer la question")
    assert validation.is_skip_label("Passer à la question suivante")
    assert validation.is_skip_label("Skip")
    assert validation.is_skip_label("Suivant") is False
    assert validation.labels_allow_skip(engine.NEXT_BUTTON_LABELS) is False
    assert validation.labels_allow_skip(["Passer à la suite"]) is True


def test_find_and_click_does_not_click_a_resolved_skip_control():
    logs = []
    controller = make_controller(logs=logs)
    clicked = []

    class FakeLocator:
        async def count(self):
            return 1

        @property
        def first(self):
            return self

        async def is_visible(self):
            return True

        async def is_enabled(self):
            return True

    class FakePage:
        def locator(self, selector):
            return FakeLocator()

    async def fake_resolve(page, step, labels, **kwargs):
        return {"found": True, "selector": "#skip", "text": "Passer la question"}

    async def fake_click_control(element, label):
        clicked.append(label)
        return label

    controller.page = FakePage()
    controller._click_control = fake_click_control
    import client.orbit.resolver as resolver_module

    original = resolver_module.resolve
    resolver_module.resolve = fake_resolve
    try:
        result = asyncio.run(
            controller._find_and_click_control(engine.NEXT_BUTTON_LABELS, allow_links=True)
        )
    finally:
        resolver_module.resolve = original

    assert result is None
    assert clicked == []
    assert any("Refused skip control" in line for line in logs)
