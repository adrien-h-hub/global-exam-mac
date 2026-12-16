"""The Valider click: text matching, the clickable wait, the retry and the stop."""

import asyncio

import pytest

from client.orbit import engine, i18n, validation


# -- text matching ---------------------------------------------------------


def test_normalise_label_ignores_case_accents_and_spaces():
    assert validation.normalise_label("  VALIDER  ") == "valider"
    assert validation.normalise_label("Vérifier") == "verifier"
    assert validation.normalise_label("Valider\u00a0et continuer") == "valider et continuer"
    assert validation.normalise_label("Valider\u202f:") == "valider"


@pytest.mark.parametrize(
    "text",
    [
        "Valider",
        "valider",
        "  Valider  ",
        "VALIDER",
        "Valider et continuer",
        "Valider la réponse",
        "Valider\u00a0la réponse",
        "Vérifier",
        "Verifier",
        "Submit",
        "submit",
        "Confirm",
        "Confirm.",
    ],
)
def test_label_matches_the_known_labels(text):
    assert validation.label_matches(text) is True


@pytest.mark.parametrize(
    "text",
    ["", "   ", "Suivant", "Next", "Question 3", "Confirmé", "Passer"],
)
def test_label_matches_rejects_other_text(text):
    assert validation.label_matches(text) is False


def test_label_matches_accepts_a_custom_list():
    assert validation.label_matches("Terminer", ("Terminer",)) is True
    assert validation.label_matches("Valider", ("Terminer",)) is False


# -- the clickable wait ----------------------------------------------------


def _candidate(**overrides):
    item = {
        "text": "Valider",
        "frame": "main",
        "box": {"x": 10.0, "y": 20.0, "width": 100.0, "height": 30.0},
        "visible": True,
        "enabled": True,
    }
    item.update(overrides)
    return item


def test_box_is_stable_compares_position_and_size():
    first = {"x": 10, "y": 20, "width": 100, "height": 30}
    assert validation.box_is_stable(first, dict(first)) is True
    assert validation.box_is_stable(first, {**first, "x": 11}) is True
    assert validation.box_is_stable(first, {**first, "x": 40}) is False
    assert validation.box_is_stable(first, {**first, "height": 60}) is False
    assert validation.box_is_stable(first, None) is False
    assert validation.box_is_stable({"x": 1}, first) is False


def test_is_clickable_needs_a_visible_enabled_box():
    assert validation.is_clickable(_candidate()) is True
    assert validation.is_clickable(_candidate(visible=False)) is False
    assert validation.is_clickable(_candidate(enabled=False)) is False
    assert validation.is_clickable(_candidate(box={"width": 4, "height": 30})) is False
    assert validation.is_clickable(_candidate(box=None)) is False
    assert validation.is_clickable(None) is False


def test_ready_to_click_waits_for_two_stable_checks():
    first = _candidate()
    assert validation.ready_to_click([first]) is False
    assert validation.ready_to_click([first, _candidate()]) is True
    moved = _candidate(box={"x": 10.0, "y": 90.0, "width": 100.0, "height": 30.0})
    assert validation.ready_to_click([first, moved]) is False
    disabled = _candidate(enabled=False)
    assert validation.ready_to_click([first, disabled]) is False
    assert validation.ready_to_click([]) is False


# -- the retry path --------------------------------------------------------


def test_click_plan_tries_the_mouse_before_javascript():
    assert validation.click_plan() == ("mouse", "javascript")


def test_click_outcome_names_the_method_that_worked():
    assert validation.click_outcome(True, False) == "mouse"
    assert validation.click_outcome(False, True) == "javascript"
    assert validation.click_outcome(True, True) == "mouse"
    assert validation.click_outcome(False, False) is None


def test_answer_accepted_reads_the_page_change():
    before = {"url": "u", "part": "42", "question": "1", "validation": True}
    assert validation.answer_accepted(before, dict(before)) is False
    assert validation.answer_accepted(before, {**before, "question": "2"}) is True
    assert validation.answer_accepted(before, {**before, "url": "v"}) is True
    assert validation.answer_accepted(before, {**before, "part": "43"}) is True
    assert validation.answer_accepted(before, {**before, "validation": False}) is False
    assert validation.answer_accepted(None, before) is False


def test_a_vanished_valider_button_alone_is_not_accepted():
    before = {"url": "u", "part": "42", "question": "1", "validation": True}
    after = {**before, "validation": False}
    assert validation.answer_accepted(before, after) is False


def test_describe_reports_the_frame_the_box_and_the_state():
    text = validation.describe(_candidate())
    assert "frame=main" in text
    assert "x=10 y=20 w=100 h=30" in text
    assert "clickable=yes" in text
    assert "clickable=no" in validation.describe(_candidate(enabled=False))


# -- the engine click ------------------------------------------------------


class FakeMouse:
    def __init__(self, page):
        self.page = page

    async def click(self, x, y):
        self.page.mouse_clicks.append((x, y))
        if self.page.mouse_works:
            self.page.signature = {
                "url": self.page.url,
                "part": "42",
                "question": "2",
                "validation": False,
            }


class FakeFrame:
    name = "main"
    url = "https://app.globalexam.com/activity/42"

    def __init__(self, page):
        self.page = page

    async def evaluate(self, script, arg=None):
        if script is engine._VALIDATION_SCAN_SCRIPT:
            return {
                "count": 1,
                "best": {
                    "text": "Valider",
                    "role": "button",
                    "box": {"x": 10.0, "y": 20.0, "width": 100.0, "height": 30.0},
                    "visible": True,
                    "enabled": True,
                },
            }
        if script is engine._VALIDATION_SCROLL_SCRIPT:
            return {"x": 10.0, "y": 20.0, "width": 100.0, "height": 30.0}
        if script is engine._VALIDATION_JS_CLICK_SCRIPT:
            self.page.js_clicks += 1
            if self.page.js_works:
                self.page.signature = {
                    "url": self.page.url,
                    "part": "42",
                    "question": "2",
                    "validation": False,
                }
            return True
        return None


class FakePage:
    def __init__(self):
        self.url = "https://app.globalexam.com/activity/42"
        self.signature = {
            "url": self.url,
            "part": "42",
            "question": "1",
            "validation": True,
        }
        self.main_frame = FakeFrame(self)
        self.frames = [self.main_frame]
        self.mouse = FakeMouse(self)
        self.mouse_clicks = []
        self.js_clicks = 0
        self.mouse_works = False
        self.js_works = False

    async def evaluate(self, script, arg=None):
        if script is engine._PAGE_SIGNATURE_SCRIPT:
            return dict(self.signature)
        return None


def _controller(page):
    logs = []
    statuses = []
    controller = engine.BotController(
        log_callback=logs.append,
        status_callback=statuses.append,
        progress_callback=lambda *args, **kwargs: None,
        telemetry_callback=lambda *args, **kwargs: None,
        event_callback=lambda *args, **kwargs: None,
    )
    controller.page = page
    controller.logs = logs
    controller.statuses = statuses

    async def no_sleep(_seconds):
        return None

    async def no_props():
        return None

    async def no_cookie():
        return None

    controller._sleep = no_sleep
    controller.extract_initial_props = no_props
    controller.dismiss_cookie_popup = no_cookie
    return controller


def test_the_mouse_click_is_used_when_the_page_moves():
    page = FakePage()
    page.mouse_works = True
    controller = _controller(page)

    clicked = asyncio.run(controller.click_validation_control())

    assert clicked == "Valider"
    assert len(page.mouse_clicks) == 1
    assert page.js_clicks == 0
    assert controller._validation_click_failed is False
    assert any("mouse method" in line for line in controller.logs)


def test_a_dead_mouse_click_retries_once_with_javascript():
    page = FakePage()
    page.js_works = True
    controller = _controller(page)

    clicked = asyncio.run(controller.click_validation_control())

    assert clicked == "Valider"
    assert len(page.mouse_clicks) == 1
    assert page.js_clicks == 1
    assert controller._validation_click_failed is False
    assert any("JavaScript click" in line for line in controller.logs)
    assert any("javascript method" in line for line in controller.logs)


def test_two_dead_clicks_stop_the_click_and_never_repeat():
    page = FakePage()
    controller = _controller(page)

    clicked = asyncio.run(controller.click_validation_control())

    assert clicked is None
    assert len(page.mouse_clicks) == 1
    assert page.js_clicks == 1
    assert controller._validation_click_failed is True
    assert any("did not answer" in line for line in controller.logs)


def test_the_click_lands_on_the_centre_of_the_button():
    page = FakePage()
    page.mouse_works = True
    controller = _controller(page)

    asyncio.run(controller.click_validation_control())

    assert page.mouse_clicks == [(60.0, 35.0)]


# -- the stop message ------------------------------------------------------


def test_the_stop_message_is_clear_in_both_languages():
    french = i18n.translate("fr", "engine.validation_no_response")
    english = i18n.translate("en", "engine.validation_no_response")
    assert french == "Le bouton Valider ne répond pas. Réessayez ou utilisez le mode manuel."
    assert "does not answer" in english
    assert "manual mode" in english


def test_the_stop_message_carries_the_screenshot_and_stops_the_batch(monkeypatch):
    page = FakePage()
    controller = _controller(page)
    controller.running = True

    async def fake_report(_page, step, labels, tried=None, log=None):
        assert step == "validate"
        return {"screenshot": "/tmp/orbit/shot.png", "report": "/tmp/orbit/report.json"}

    monkeypatch.setattr(engine.resolver, "report_page_change", fake_report)
    messages = {
        "engine.validation_no_response": (
            "Le bouton Valider ne répond pas. Réessayez ou utilisez le mode manuel."
        ),
        "engine.validation_screenshot": "Capture d'écran : {path}",
    }
    real_t = engine.i18n.t
    monkeypatch.setattr(
        engine.i18n,
        "t",
        lambda key, **kwargs: (
            messages[key].format(**kwargs)
            if key in messages
            else real_t(key, **kwargs)
        ),
    )

    asyncio.run(controller._stop_validation_no_response())

    assert controller.running is False
    assert controller._selector_failure is True
    assert controller.statuses
    message = controller.statuses[-1]
    assert "Le bouton Valider ne répond pas" in message
    assert "/tmp/orbit/shot.png" in message
    assert controller._last_change_report["report"] == "/tmp/orbit/report.json"


def test_the_click_test_reports_the_candidate():
    page = FakePage()
    controller = _controller(page)

    result = asyncio.run(controller.test_validation_click())

    assert result["found"] is True
    assert result["count"] == 1
    assert result["frame"] == "main"
    assert result["clickable"] is True
    assert result["box"]["width"] == 100.0


def test_the_click_test_says_when_there_is_no_page():
    controller = _controller(None)

    result = asyncio.run(controller.test_validation_click())

    assert result == {"found": False, "count": 0, "reason": "no_page"}


def test_the_probe_refuses_to_run_without_an_engine():
    controller = _controller(FakePage())
    controller.engine_alive = False
    controller.loop = None

    assert controller.probe_validation_click()["reason"] == "no_page"
