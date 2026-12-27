"""Regression tests for 3.7.28: organize-the-words sentence questions.

On the last question (12/12) GlobalExam shows "Terminer" in the footer and a
pool of word tiles that still have to be placed.  The bot must place every
pool tile in sentence order before it validates or presses "Terminer".
"""

import asyncio
from types import SimpleNamespace

from client.orbit import engine, globalexam
from client.tests.test_engine_recovery import make_controller

ACTIVITY_URL = "https://general.global-exam.com/activity/101/content/1"
RESULT_URL = "https://general.global-exam.com/activity/101/result"


def organize_question():
    return {
        "exam_question_type_code": "SORTING",
        "exam_answers": [
            {"name": "The", "order": 1},
            {"name": "director", "order": 2},
            {"name": "assessed", "order": 3},
            {"name": "the", "order": 4},
            {"name": "designs.", "order": 5},
        ],
    }


class WordOrderSim:
    """Small fake of the answer box and the word pool."""

    def __init__(self, expected, box=None, pool=None):
        self.expected = list(expected)
        self.box = list(box or [])
        self.pool = list(pool or [])
        self.clicks = []
        self.fail_clicks = False

    def state(self):
        placed_words = [word.lower() for word in self.box]
        pool_words = [word.lower() for word in self.pool]
        order_ok = bool(placed_words) and placed_words == [
            word.lower() for word in self.expected
        ][: len(placed_words)]
        return {
            "detected": True,
            "box_found": True,
            "placed": len(self.box),
            "placed_words": placed_words,
            "total": len(self.expected),
            "pool": len(self.pool),
            "pool_words": pool_words,
            "order_ok": order_ok,
        }

    async def word_order_state(self, ans_objects):
        return self.state()

    async def click_word_order_tile(self, word, zone="pool", index=None):
        self.clicks.append((zone, word, index))
        if self.fail_clicks:
            return False
        if zone == "box":
            if index is None or index < 0 or index >= len(self.box):
                return False
            removed = self.box.pop(index)
            self.pool.append(removed)
            return True
        candidates = [
            i for i, item in enumerate(self.pool) if item.lower() == word.lower()
        ]
        if not candidates:
            return False
        exact = [i for i in candidates if self.pool[i] == word]
        chosen = exact[0] if exact else candidates[0]
        self.box.append(self.pool.pop(chosen))
        return True


def attach_word_order(controller, sim):
    controller.word_order_state = sim.word_order_state
    controller.click_word_order_tile = sim.click_word_order_tile
    controller.dismiss_cookie_popup = lambda: asyncio.sleep(0)
    controller.wait_for_answer_options = lambda *a, **k: asyncio.sleep(0, True)
    controller.confirm_placement_fill = lambda: asyncio.sleep(0, result=None)
    controller._sleep = lambda delay: asyncio.sleep(0)


def test_12_of_12_organize_words_places_all_words_then_terminer_shows_result():
    logs = []
    controller = make_controller(logs=logs)
    controller.running = True
    controller.page = SimpleNamespace(url=ACTIVITY_URL)
    controller.current_question = 12
    controller.current_total_questions = 12
    # Screenshot state: three tiles placed in the box, two left in the pool.
    sim = WordOrderSim(
        expected=["The", "director", "assessed", "the", "designs."],
        box=["The", "assessed", "designs."],
        pool=["the", "director"],
    )
    attach_word_order(controller, sim)
    validation_clicks = []

    async def fake_validation_control():
        # Terminer must only be pressed once every word is in the box.
        assert sim.box == sim.expected
        assert sim.pool == []
        validation_clicks.append("Terminer")
        controller.page.url = RESULT_URL
        return "Terminer"

    async def fail_next(labels, allow_links=False):
        raise AssertionError("Terminer must not be clicked again as a next control")

    controller.click_validation_control = fake_validation_control
    controller.real_click_button_or_link = fail_next
    controller.close_popups = lambda: asyncio.sleep(0)
    controller._record_score = lambda q_num: asyncio.sleep(0)
    controller._persist_position = lambda: None

    question = organize_question()
    assert asyncio.run(controller.solve_question(question)) is True
    assert controller._answer_registered is True
    assert controller._answer_kind == "placement"
    assert controller._placement_incomplete is False
    assert sim.box == ["The", "director", "assessed", "the", "designs."]
    assert sim.pool == []
    # Wrong placed tiles were cut back to the pool before the ordered rebuild.
    assert any(zone == "box" for zone, _word, _index in sim.clicks)
    assert validation_clicks == []
    assert controller.answers_given == 5
    assert any("Fill-in-the-blank words placed (5/5)" in line for line in logs)

    assert asyncio.run(engine.BotController.validate_and_advance(controller, 101, 12)) is True
    assert validation_clicks == ["Terminer"]
    assert controller.page.url == RESULT_URL
    assert controller.running is True


def test_pool_tiles_remaining_means_incomplete_and_never_presses_terminer():
    logs, statuses, events = [], [], []
    controller = make_controller(logs=logs, statuses=statuses, events=events)
    controller.running = True
    controller.page = SimpleNamespace(url=ACTIVITY_URL)
    controller.current_question = 12
    controller.current_total_questions = 12
    sim = WordOrderSim(
        expected=["The", "director", "assessed", "the", "designs."],
        box=["The", "assessed", "designs."],
        pool=["the", "director"],
    )
    sim.fail_clicks = True
    attach_word_order(controller, sim)

    async def fail_validation():
        raise AssertionError("Incomplete words must not validate or press Terminer")

    controller.click_validation_control = fail_validation

    assert asyncio.run(controller.solve_question(organize_question())) is False
    assert controller._answer_registered is False
    assert controller._placement_incomplete is True
    assert sim.pool == ["the", "director"]
    assert any("still in the pool" in line for line in logs)


def test_placement_fill_complete_requires_empty_pool_and_all_words():
    incomplete = {
        "detected": True,
        "box_found": True,
        "placed": 3,
        "placed_words": ["the", "assessed", "designs."],
        "total": 5,
        "pool": 2,
        "pool_words": ["the", "director"],
        "order_ok": False,
    }
    assert engine.BotController.placement_fill_complete(incomplete, 5, 3, []) is False
    complete = dict(incomplete, placed=5, pool=0, pool_words=["the", "director"], order_ok=True)
    # Pool words were still listed from the same probe: count is what matters.
    complete["placed_words"] = ["the", "director", "assessed", "the", "designs."]
    assert engine.BotController.placement_fill_complete(complete, 5, 5, []) is True
    # Legacy fill-in-the-blank blank state still works.
    blanks = {"detected": True, "filled": 3, "total": 3}
    assert engine.BotController.placement_fill_complete(blanks, 3, 3, []) is True


def test_missing_answer_skip_never_uses_terminer_or_end_of_activity_labels():
    logs, statuses, events = [], [], []
    controller = make_controller(logs=logs, statuses=statuses, events=events)
    controller.running = True
    controller.page = SimpleNamespace(url=ACTIVITY_URL)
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

    assert asyncio.run(controller._advance_past_missing_answer(42, 12)) is True
    for labels in order:
        if isinstance(labels, tuple):
            assert "Terminer" not in labels
            assert "Terminer l'activité" not in labels
            assert "Activité suivante" not in labels
    assert order[1] == engine.INCOMPLETE_ANSWER_NEXT_LABELS
    assert controller.running is True


def test_click_validation_control_uses_terminer_on_last_question_with_answer():
    controller = make_controller()
    labels_seen = []

    async def fake_wait(timeout=None, labels=None):
        labels_seen.append(labels)
        if labels == engine.LAST_QUESTION_VALIDATION_LABELS:
            return {
                "text": "Terminer >",
                "frame": "main",
                "box": {"x": 0.0, "y": 0.0, "width": 80.0, "height": 30.0},
                "visible": True,
                "enabled": True,
            }
        return None

    async def fake_click(candidate, method):
        return True

    async def fake_change(before, timeout=None):
        return True

    controller.dismiss_cookie_popup = lambda: asyncio.sleep(0)
    controller.wait_for_clickable_validation = fake_wait
    controller._click_candidate = fake_click
    controller._wait_for_answer_change = fake_change
    controller._answer_registered = True

    assert asyncio.run(controller.click_validation_control()) == "Terminer >"
    assert labels_seen == [None, engine.LAST_QUESTION_VALIDATION_LABELS]


def test_click_validation_control_does_not_use_terminer_without_an_answer():
    controller = make_controller()
    labels_seen = []

    async def fake_wait(timeout=None, labels=None):
        labels_seen.append(labels)
        return None

    controller.dismiss_cookie_popup = lambda: asyncio.sleep(0)
    controller.wait_for_clickable_validation = fake_wait
    controller._answer_registered = False

    assert asyncio.run(controller.click_validation_control()) is None
    assert labels_seen == [None]


def test_validate_and_advance_does_not_click_terminer_twice_as_next_control():
    logs = []
    controller = make_controller(logs=logs)
    controller.running = True
    controller.page = SimpleNamespace(url=ACTIVITY_URL)
    controller._answer_registered = True
    next_calls = []

    async def fake_validation():
        return "Terminer"

    async def click_next(labels, allow_links=False):
        next_calls.append(tuple(labels))
        return None

    async def advanced(part_id, q_num, timeout=7.0, before_url=None):
        return True

    controller.click_validation_control = fake_validation
    controller.real_click_button_or_link = click_next
    controller._slide_advanced = advanced
    controller._record_score = lambda q_num: asyncio.sleep(0)
    controller._sleep = lambda delay: asyncio.sleep(0)
    controller.close_popups = lambda: asyncio.sleep(0)
    controller._persist_position = lambda: None

    assert asyncio.run(controller.validate_and_advance(101, 12)) is True
    assert next_calls == []
    assert any("Terminer" in line and "validation control" in line for line in logs)


def test_organize_word_ordering_is_treated_as_placement():
    assert engine.BotController.is_placement_question_type("SORTING") is True
    assert engine.BotController.is_placement_question_type(
        globalexam.QUESTION_TYPE_FILL_BLANK_SELECT
    ) is True
