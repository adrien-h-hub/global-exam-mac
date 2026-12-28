"""Regression tests for 3.7.30: match-the-phrases questions.

Screenshot 1/12 "User Interface": three left phrases with dashed empty boxes
and a pool of three tiles below, with "Passer" in the footer and no "Valider".
The bot must pair every phrase with the right tile from the answer data, check
all boxes are filled, and never freeze.  A truly unknown question type must
click "Passer" and continue to the next question.
"""

import asyncio
from types import SimpleNamespace

import pytest

from client.orbit import engine, globalexam, i18n, validation
from client.tests.test_engine_recovery import make_controller

ACTIVITY_URL = "https://general.global-exam.com/activity/101/content/1"
RESULT_URL = "https://general.global-exam.com/activity/101/result"

SCREEN = {
    "left": [
        "Look up",
        "Look down",
        "The aim of user experience is",
    ],
    "tiles": [
        "at the bottom left corner.",
        "to increase the quality of life for the player.",
        "in the corner, at the top left.",
    ],
    "pairs": {
        "Look up": "in the corner, at the top left.",
        "Look down": "at the bottom left corner.",
        "The aim of user experience is": "to increase the quality of life for the player.",
    },
}


def screenshot_question():
    """ASSOCIATE question JSON for the exact 1/12 screenshot."""
    return {
        "exam_question_type_code": "ASSOCIATE",
        "exam_answers": [
            {"name": "Look up", "order": 1, "is_right_answer": True},
            {"name": "in the corner, at the top left.", "order": 1, "is_right_answer": True},
            {"name": "Look down", "order": 2, "is_right_answer": True},
            {"name": "at the bottom left corner.", "order": 2, "is_right_answer": True},
            {"name": "The aim of user experience is", "order": 3, "is_right_answer": True},
            {
                "name": "to increase the quality of life for the player.",
                "order": 3,
                "is_right_answer": True,
            },
        ],
    }


class MatchingSim:
    """Fake matching slide: left phrases, dashed boxes and a tile pool."""

    def __init__(self, left=None, tiles=None, supported=("left_then_tile",), advance_when_done=False):
        self.left = list(left if left is not None else SCREEN["left"])
        self.boxes = ["" for _ in self.left]
        self.tiles = list(tiles if tiles is not None else SCREEN["tiles"])
        self.supported = set(supported)
        self.advance_when_done = advance_when_done
        self.pending_left = None
        self.pending_tile = None
        self.pending_box = None
        self.clicks = []
        self.drags = []

    def done(self):
        return all(self.boxes)

    def _place(self, box_index, tile_index):
        if box_index is None or tile_index is None:
            return False
        if box_index < 0 or box_index >= len(self.boxes) or self.boxes[box_index]:
            return False
        if tile_index < 0 or tile_index >= len(self.tiles):
            return False
        self.boxes[box_index] = self.tiles.pop(tile_index)
        return True

    async def matching_state(self):
        if self.advance_when_done and self.done():
            return {
                "detected": False,
                "boxes": [],
                "left": [],
                "tiles": [],
                "total_boxes": 0,
                "filled_count": 0,
                "complete": False,
            }
        boxes = [
            {"index": index, "text": text, "empty": not text}
            for index, text in enumerate(self.boxes)
        ]
        left = [
            {"index": index, "text": text, "box_index": index}
            for index, text in enumerate(self.left)
        ]
        tiles = [
            {"index": index, "text": text}
            for index, text in enumerate(self.tiles)
        ]
        filled = sum(1 for text in self.boxes if text)
        return {
            "detected": True,
            "boxes": boxes,
            "left": left,
            "tiles": tiles,
            "total_boxes": len(boxes),
            "filled_count": filled,
            "complete": bool(self.boxes) and filled >= len(self.boxes),
        }

    async def matching_click(self, role, index=None):
        self.clicks.append((role, index))
        if role == "left":
            if "left_then_tile" in self.supported:
                self.pending_left = index
                self.pending_tile = None
            return index in range(len(self.left))
        if role == "tile":
            if index is None or index < 0 or index >= len(self.tiles):
                return False
            if "left_then_tile" in self.supported and self.pending_left is not None:
                placed = self._place(self.pending_left, index)
                self.pending_left = None
                return placed
            if "box_then_tile" in self.supported and self.pending_box is not None:
                placed = self._place(self.pending_box, index)
                self.pending_box = None
                return placed
            if "tile_then_box" in self.supported:
                self.pending_tile = index
                return True
            return False
        if role == "box":
            if index is None:
                return False
            if "tile_then_box" in self.supported and self.pending_tile is not None:
                placed = self._place(index, self.pending_tile)
                self.pending_tile = None
                return placed
            if "box_then_tile" in self.supported:
                self.pending_box = index
                return True
            if "left_then_tile" in self.supported and self.pending_left is not None:
                return True
            return False
        return False

    async def matching_drag(self, source_role, source_index, target_role, target_index):
        self.drags.append((source_role, source_index, target_role, target_index))
        if "drag_tile_box" not in self.supported:
            return False
        if source_role != "tile" or target_role != "box":
            return False
        return self._place(target_index, source_index)


def attach_matching(controller, sim):
    controller.matching_state = sim.matching_state
    controller.matching_click = sim.matching_click
    controller.matching_drag = sim.matching_drag
    controller.dismiss_cookie_popup = lambda: asyncio.sleep(0)
    controller.wait_for_answer_options = lambda *a, **k: asyncio.sleep(0, True)
    controller.has_answer_controls = lambda: asyncio.sleep(0, False)
    controller._sleep = lambda delay: asyncio.sleep(0)


def test_exact_screenshot_1_of_12_matches_all_phrases_and_auto_validates():
    logs = []
    controller = make_controller(logs=logs)
    controller.running = True
    controller.page = SimpleNamespace(url=ACTIVITY_URL)
    controller.current_question = 1
    controller.current_total_questions = 12
    sim = MatchingSim(advance_when_done=True)
    attach_matching(controller, sim)

    assert asyncio.run(controller.solve_question(screenshot_question())) is True
    assert controller._answer_registered is True
    assert controller._answer_kind == "matching"
    assert controller._placement_incomplete is False
    assert sim.boxes == [
        "in the corner, at the top left.",
        "at the bottom left corner.",
        "to increase the quality of life for the player.",
    ]
    assert sim.tiles == []
    assert controller.answers_given == 3
    # Left phrase click, then tile click: no skip control is used.
    assert ("left", 0) in sim.clicks
    assert ("tile", 2) in sim.clicks
    assert controller._matching_auto_advanced is True
    joined = "\n".join(logs)
    assert "Matching pairs placed (3/3)." in joined
    assert i18n.t("engine.matching_auto_validated") in joined
    assert "Passer" not in joined

    # The site validated by itself: no Valider or Passer click is needed.
    async def fail_validation():
        raise AssertionError("No Valider button exists on this screenshot")

    async def fail_next(labels, allow_links=False):
        raise AssertionError("Passer/Valider must not be clicked after auto-validation")

    controller.click_validation_control = fail_validation
    controller.real_click_button_or_link = fail_next
    assert asyncio.run(controller.validate_and_advance(101, 1)) is True
    assert controller._matching_auto_advanced is False
    assert controller.running is True


def test_exact_screenshot_1_of_12_uses_passer_only_after_all_pairs_are_matched():
    logs = []
    controller = make_controller(logs=logs)
    controller.running = True
    controller.page = SimpleNamespace(url=ACTIVITY_URL)
    controller.current_question = 1
    controller.current_total_questions = 12
    sim = MatchingSim(advance_when_done=False)
    attach_matching(controller, sim)

    assert asyncio.run(controller.solve_question(screenshot_question())) is True
    assert sim.boxes == [
        "in the corner, at the top left.",
        "at the bottom left corner.",
        "to increase the quality of life for the player.",
    ]
    assert controller._answer_kind == "matching"
    assert controller._matching_auto_advanced is False

    order = []

    async def no_valider():
        order.append("valider_attempt")
        return None

    async def click_buttons(labels, allow_links=False):
        order.append(tuple(labels))
        if any(validation.is_skip_label(label) for label in labels):
            return "Passer"
        return None

    async def advanced(part_id, q_num, timeout=7.0, before_url=None):
        return True

    controller.click_validation_control = no_valider
    controller.real_click_button_or_link = click_buttons
    controller._slide_advanced = advanced
    controller.close_popups = lambda: asyncio.sleep(0)
    controller._record_score = lambda q_num: asyncio.sleep(0)

    assert asyncio.run(controller.validate_and_advance(101, 1)) is True
    assert order[0] == "valider_attempt"
    # Passer is only used after the three pairs are matched, never to skip
    # an unanswered matching question.
    assert any("Passer" in labels for labels in order if isinstance(labels, tuple))
    assert controller.running is True


@pytest.mark.parametrize(
    "mode",
    ("left_then_tile", "tile_then_box", "box_then_tile", "drag_tile_box"),
)
def test_any_interaction_mode_matches_generic_number_of_pairs(mode):
    left = ["One", "Two", "Three", "Four"]
    tiles = ["right four", "right one", "right three", "right two"]
    pairs = {
        "One": "right one",
        "Two": "right two",
        "Three": "right three",
        "Four": "right four",
    }
    question = {
        "exam_question_type_code": "ASSOCIATE",
        "exam_answers": [
            {"name": "One", "order": 1, "is_right_answer": True},
            {"name": "right one", "order": 1, "is_right_answer": True},
            {"name": "Two", "order": 2, "is_right_answer": True},
            {"name": "right two", "order": 2, "is_right_answer": True},
            {"name": "Three", "order": 3, "is_right_answer": True},
            {"name": "right three", "order": 3, "is_right_answer": True},
            {"name": "Four", "order": 4, "is_right_answer": True},
            {"name": "right four", "order": 4, "is_right_answer": True},
        ],
    }
    controller = make_controller()
    controller.running = True
    controller.page = SimpleNamespace(url=ACTIVITY_URL)
    sim = MatchingSim(left=left, tiles=tiles, supported=(mode,), advance_when_done=False)
    attach_matching(controller, sim)

    assert asyncio.run(controller.solve_question(question)) is True
    assert sim.boxes == [pairs[item] for item in left]
    assert controller.answers_given == 4
    if mode == "drag_tile_box":
        assert sim.drags
    else:
        assert sim.drags == []
    if mode == "left_then_tile":
        assert ("left", 0) in sim.clicks


def test_matching_pairs_handles_order_groups_and_ordered_answer_lists():
    controller = make_controller()
    left = ["Look up", "Look down"]
    tiles = ["bottom", "top"]

    grouped = [
        {"text": "Look up", "order": 1, "raw": {}},
        {"text": "top", "order": 1, "raw": {}},
        {"text": "Look down", "order": 2, "raw": {}},
        {"text": "bottom", "order": 2, "raw": {}},
    ]
    assert controller.matching_pairs({}, grouped, left, tiles) == {
        "look up": "top",
        "look down": "bottom",
    }

    consecutive = [
        {"text": "Look up", "order": 1, "raw": {}},
        {"text": "top", "order": 2, "raw": {}},
        {"text": "Look down", "order": 3, "raw": {}},
        {"text": "bottom", "order": 4, "raw": {}},
    ]
    assert controller.matching_pairs({}, consecutive, left, tiles) == {
        "look up": "top",
        "look down": "bottom",
    }

    halves = [
        {"text": "Look up", "order": 1, "raw": {}},
        {"text": "Look down", "order": 2, "raw": {}},
        {"text": "top", "order": 3, "raw": {}},
        {"text": "bottom", "order": 4, "raw": {}},
    ]
    assert controller.matching_pairs({}, halves, left, tiles) == {
        "look up": "top",
        "look down": "bottom",
    }

    right_only = [
        {"text": "top", "order": 1, "raw": {}},
        {"text": "bottom", "order": 2, "raw": {}},
    ]
    assert controller.matching_pairs({}, right_only, left, tiles) == {
        "look up": "top",
        "look down": "bottom",
    }

    explicit = [
        {"text": "Look up", "order": None, "raw": {"match": "top"}},
        {"text": "Look down", "order": None, "raw": {"match": "bottom"}},
        {"text": "top", "order": None, "raw": {}},
        {"text": "bottom", "order": None, "raw": {}},
    ]
    assert controller.matching_pairs({}, explicit, left, tiles) == {
        "look up": "top",
        "look down": "bottom",
    }


def test_matching_failure_is_marked_for_passer_fallback():
    logs = []
    controller = make_controller(logs=logs)
    controller.running = True
    controller.page = SimpleNamespace(url=ACTIVITY_URL)
    # The site never reacts to any click or drag.
    sim = MatchingSim(supported=())
    attach_matching(controller, sim)

    assert asyncio.run(controller.solve_question(screenshot_question())) is False
    assert controller._answer_registered is False
    assert controller._answer_kind == "matching"
    assert controller._placement_incomplete is True
    assert sim.boxes == ["", "", ""]
    joined = "\n".join(logs)
    assert i18n.t("engine.matching_retry") in joined
    assert i18n.t("engine.matching_failed") in joined


def test_unknown_question_type_clicks_passer_and_continues():
    logs, statuses, events = [], [], []
    controller = make_controller(logs=logs, statuses=statuses, events=events)
    controller.running = True
    controller.page = SimpleNamespace(url=ACTIVITY_URL)
    controller.current_total_questions = 12
    controller._sleep = lambda delay: asyncio.sleep(0)
    controller.dismiss_cookie_popup = lambda: asyncio.sleep(0)
    controller.wait_for_answer_options = lambda *a, **k: asyncio.sleep(0, True)
    controller.has_answer_controls = lambda: asyncio.sleep(0, False)
    controller.real_click_word_on_screen = lambda text: asyncio.sleep(0, False)
    controller.click_image_or_indexed_option = lambda *a, **k: asyncio.sleep(0, False)
    controller.try_open_blank_slot = lambda *a, **k: asyncio.sleep(0, False)
    controller.selected_answer_count = lambda: asyncio.sleep(0, None)

    async def no_matching():
        return {
            "detected": False,
            "boxes": [],
            "left": [],
            "tiles": [],
            "total_boxes": 0,
            "filled_count": 0,
            "complete": False,
        }

    controller.matching_state = no_matching
    question = {
        "exam_question_type_code": "HOTSPOT_UNKNOWN",
        "exam_answers": [{"id": 1, "name": "A", "is_right_answer": True}],
    }
    assert asyncio.run(controller.solve_question(question)) is False
    assert controller._answer_registered is False
    assert controller._unsupported_question is True

    order = []

    async def click_buttons(labels, allow_links=False):
        order.append(tuple(labels))
        if any(validation.is_skip_label(label) for label in labels):
            return "Passer"
        return None

    async def advanced(part_id, q_num, timeout=7.0, before_url=None):
        return True

    controller.real_click_button_or_link = click_buttons
    controller._slide_advanced = advanced

    assert asyncio.run(controller._skip_unanswered_question(42, 11)) == "Passer"
    assert order[0] == tuple(validation.SKIP_LABELS)
    assert "Passer" in order[0]
    assert all("Terminer" not in labels for labels in order)
    assert controller.running is True


def test_matching_state_scripts_are_wired_for_real_pages():
    source = __import__("pathlib").Path(engine.__file__).read_text(encoding="utf-8")
    assert "_MATCHING_STATE_SCRIPT" in source
    assert "_MATCHING_POINT_SCRIPT" in source
    assert "async def matching_state" in engine.__dict__["BotController"].__dict__ or hasattr(
        engine.BotController, "matching_state"
    )
    assert hasattr(engine.BotController, "solve_matching_answers")
    assert hasattr(engine.BotController, "matching_pairs")
    assert hasattr(engine.BotController, "_skip_unanswered_question")
    assert engine.BotController.is_placement_question_type(
        globalexam.QUESTION_TYPE_ASSOCIATE
    ) is True
    assert "_unsupported_question" in source
    for language in ("en", "fr"):
        catalog = i18n.CATALOG[language]
        for key in (
            "engine.matching_start",
            "engine.matching_pair",
            "engine.matching_placed",
            "engine.matching_failed",
            "engine.matching_retry",
            "engine.matching_auto_validated",
            "engine.matching_pair_fallback",
            "engine.unknown_question_skip",
            "live.screen.action_matching",
            "live.screen.action_skipping",
        ):
            assert catalog[key]


def test_matching_state_script_reads_screenshot_layout_in_real_browser():
    """Real Chromium check of the DOM script when Chromium is installed."""

    async def scenario(page):
        html = """<!doctype html>
        <html><head><meta charset="utf-8"><style>
          body { font-family: sans-serif; margin: 0; padding: 20px; }
          #app { width: 1000px; }
          .row { display: flex; align-items: center; margin: 14px 0; }
          .phrase { width: 220px; padding: 12px; background: #eee; border-radius: 8px; }
          .arrow { width: 40px; text-align: center; }
          .box { width: 260px; height: 44px; border: 2px dashed #7c3aed; border-radius: 8px; }
          .pool { display: flex; gap: 12px; margin-top: 24px; }
          .tile { padding: 10px 14px; border: 2px solid #7c3aed; border-radius: 10px; }
        </style></head><body><div id="app">
          <div class="question" data-question-id="1">
            <div class="title">Match the phrases to create a logical sentence:</div>
            <div class="row"><div class="phrase">Look up</div><div class="arrow">→</div><div class="box" id="box-0"></div></div>
            <div class="row"><div class="phrase">Look down</div><div class="arrow">→</div><div class="box" id="box-1"></div></div>
            <div class="row"><div class="phrase">The aim of user experience is</div><div class="arrow">→</div><div class="box" id="box-2"></div></div>
            <div class="pool">
              <div class="tile" draggable="true">at the bottom left corner.</div>
              <div class="tile" draggable="true">to increase the quality of life for the player.</div>
              <div class="tile" draggable="true">in the corner, at the top left.</div>
            </div>
          </div>
        </div></body></html>"""
        await page.set_content(html)
        state = await page.evaluate(engine._MATCHING_STATE_SCRIPT)
        assert state["detected"] is True
        assert [box["text"] for box in state["boxes"]] == ["", "", ""]
        assert [item["text"] for item in state["left"]] == [
            "Look up",
            "Look down",
            "The aim of user experience is",
        ]
        assert [tile["text"] for tile in state["tiles"]] == [
            "at the bottom left corner.",
            "to increase the quality of life for the player.",
            "in the corner, at the top left.",
        ]

    async def runner():
        from playwright.async_api import async_playwright

        async with async_playwright() as playright:
            try:
                browser = await playright.chromium.launch(
                    headless=True, args=["--no-sandbox"]
                )
            except Exception as exc:  # pragma: no cover - depends on the machine
                pytest.skip(f"Headless Chromium is not available: {exc}")
            context = await browser.new_context()
            page = await context.new_page()
            try:
                await scenario(page)
            finally:
                await context.close()
                await browser.close()

    asyncio.run(runner())
