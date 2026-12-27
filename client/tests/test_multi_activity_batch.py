"""Regression tests for 3.7.27: end of activity and multi-activity batches.

On the last question of an activity the footer button no longer says "next
question": it opens the result page or the next activity.  The batch must
finish the activity, handle the result page ("Passer à la suite", "Retour au
parcours") and start the next activity until the batch target is reached.
"""

import asyncio
import re
from types import SimpleNamespace

from client.orbit import engine, globalexam
from client.tests.test_engine_recovery import make_controller


ACTIVITY_URL = "https://general.global-exam.com/activity/101/content/1"
RESULT_URL = "https://general.global-exam.com/activity/101/result"


def test_next_button_labels_include_next_activity_controls():
    for label in (
        "Activité suivante",
        "Prochaine activité",
        "Terminer l'activité",
        "Voir les résultats",
        "Next activity",
        "Finish activity",
    ):
        assert label in engine.NEXT_BUTTON_LABELS


def test_result_text_signature_detects_result_page_without_result_url():
    assert globalexam.result_signature_is_result({"bravo": True}) is True
    assert (
        globalexam.result_signature_is_result(
            {"back": True, "answer_controls": False, "active_control": False}
        )
        is True
    )
    # A normal question with a back link and active controls is not a result.
    assert (
        globalexam.result_signature_is_result(
            {"back": True, "answer_controls": True, "active_control": True}
        )
        is False
    )
    assert globalexam.result_signature_is_result(None) is False


def test_page_shows_result_reads_the_result_text_at_an_activity_url():
    class ResultTextPage:
        url = ACTIVITY_URL

        async def evaluate(self, script):
            assert script == globalexam._RESULT_PAGE_TEXT_SCRIPT
            return {"bravo": True, "back": True}

    assert asyncio.run(globalexam.page_shows_result(ResultTextPage())) is True

    class QuestionPage(ResultTextPage):
        async def evaluate(self, script):
            return {"bravo": False, "back": False}

    assert asyncio.run(globalexam.page_shows_result(QuestionPage())) is False


def test_validate_and_advance_clicks_next_activity_button_on_last_question():
    logs = []
    controller = make_controller(logs=logs)
    controller.running = True
    page = SimpleNamespace(url=ACTIVITY_URL)
    controller.page = page
    clicked = []

    async def fake_validation():
        return "Valider"

    async def fake_next(labels, allow_links=False):
        clicked.append(tuple(labels))
        assert "Activité suivante" in labels
        page.url = RESULT_URL
        return "Activité suivante"

    async def fake_sleep(delay):
        pass

    controller.click_validation_control = fake_validation
    controller.real_click_button_or_link = fake_next
    controller._sleep = fake_sleep
    controller._persist_position = lambda: None

    assert asyncio.run(controller.validate_and_advance(101, 10)) is True
    assert clicked
    assert any("End of activity" in line or "Slide advanced" in line for line in logs)


def test_validate_and_advance_accepts_the_result_page_without_a_next_button():
    logs = []
    controller = make_controller(logs=logs)
    controller.running = True
    page = SimpleNamespace(url=ACTIVITY_URL)
    controller.page = page
    next_calls = []

    async def fake_validation():
        page.url = RESULT_URL
        return "Valider"

    async def no_next(labels, allow_links=False):
        next_calls.append(tuple(labels))
        return None

    async def fake_sleep(delay):
        pass

    controller.click_validation_control = fake_validation
    controller.real_click_button_or_link = no_next
    controller._sleep = fake_sleep
    controller._persist_position = lambda: None

    assert asyncio.run(controller.validate_and_advance(101, 10)) is True
    assert next_calls == []
    assert any("result page shown" in line for line in logs)


def test_five_activity_batch_runs_each_result_to_the_next_activity(monkeypatch):
    logs, statuses, events = [], [], []
    controller = make_controller(logs=logs, statuses=statuses, events=events)

    def on_event(name, payload):
        events.append((name, payload))
        if name == "batch_complete":
            controller.shutdown_requested = True

    controller.event_callback = on_event
    controller.running = True
    controller.target_activities = 5
    controller.time_per_activity_mins = 1
    controller.auto_chain = True
    controller.start_url = globalexam.HOME_URL
    controller.set_rhythm("fast")

    pages_seen = []
    opened_from = []
    visited = []

    class FakePage:
        def __init__(self):
            self.url = globalexam.HOME_URL
            self.gotos = []

        def on(self, *_args):
            pass

        async def goto(self, url, **_kwargs):
            self.gotos.append(url)
            self.url = url

        async def reload(self, **_kwargs):
            pass

        async def evaluate(self, script, payload=None):
            if script == globalexam._RESULT_PAGE_TEXT_SCRIPT:
                return {"bravo": False, "back": False}
            if script == globalexam._POPUP_CLOSE_SCRIPT:
                return {"closed": False}
            return None

    page = FakePage()
    pages_seen.append(page)

    async def fake_open_activity(active_page, **kwargs):
        opened_from.append(active_page.url)
        active_page.url = globalexam.LEVELS_URL
        next_id = 100 + len(opened_from)
        active_page.url = f"https://general.global-exam.com/activity/{next_id}/content/1"
        return True

    async def fake_props():
        match = re.search(r"/activity/(\d+)/content/", page.url)
        if not match:
            return None
        activity_id = int(match.group(1))
        return {
            "examPart": {"data": {"id": activity_id, "is_scorable": True}},
            "examQuestions": {"data": [{"id": activity_id * 10, "exam_answers": []}]},
            "activityPagination": {"meta": {"current_question_number": 1, "total": 1}},
        }

    async def fake_solve(q, q_idx, sabotage=False):
        controller._answer_registered = True
        controller._answer_kind = ""
        return True

    async def fake_validate(part_id, q_num):
        match = re.search(r"/activity/(\d+)/content/", page.url)
        visited.append(int(match.group(1)))
        page.url = f"https://general.global-exam.com/activity/{match.group(1)}/result"
        return True

    async def fake_sleep(delay):
        pass

    async def fake_close():
        return None

    async def fake_launch(playwright, args):
        context = SimpleNamespace(pages=[page], close=fake_close)
        browser = SimpleNamespace(close=fake_close)
        return context, browser

    controller._launch_browser_context = fake_launch
    controller.extract_initial_props = fake_props
    controller.solve_question = fake_solve
    controller.validate_and_advance = fake_validate
    async def fake_selectors():
        return {}

    controller.check_selectors = fake_selectors
    controller._persist_position = lambda: None
    controller._sleep = fake_sleep

    monkeypatch.setattr(globalexam, "open_activity", fake_open_activity)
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

    # Five activities in order, each result page handed to the normal flow.
    assert visited == [101, 102, 103, 104, 105]
    assert opened_from == [
        globalexam.HOME_URL,
        "https://general.global-exam.com/activity/101/result",
        "https://general.global-exam.com/activity/102/result",
        "https://general.global-exam.com/activity/103/result",
        "https://general.global-exam.com/activity/104/result",
    ]
    # The start screen was opened once at launch, never between activities.
    assert page.gotos == [globalexam.HOME_URL]
    assert controller.running is False
    complete = [payload for name, payload in events if name == "batch_complete"]
    assert complete and complete[-1]["completed"] == 5
    assert complete[-1]["target"] == 5
    assert any("All requested activities completed" in line for line in logs)


def test_open_levels_page_clicks_retour_au_parcours_from_text_result_page():
    logs = []

    class TextResultPage:
        def __init__(self):
            self.url = ACTIVITY_URL

        def locator(self, _selector):
            return SimpleNamespace(count=lambda: 0)

        async def wait_for_load_state(self, *_args, **_kwargs):
            return None

        async def evaluate(self, script, payload=None):
            if script == globalexam._RESULT_PAGE_TEXT_SCRIPT:
                return {"bravo": True, "back": True}
            if script == globalexam._POPUP_CLOSE_SCRIPT:
                return {"closed": False}
            if script == globalexam._CLICK_CONTROL_SCRIPT:
                labels = list((payload or {}).get("labels") or [])
                if "Retour au parcours" in labels:
                    self.url = globalexam.LEVELS_URL
                    return {
                        "clicked": True,
                        "text": "Retour au parcours",
                        "selector": "",
                    }
                return {"clicked": False}
            return None

    async def no_sleep(_seconds):
        return None

    page = TextResultPage()
    assert (
        asyncio.run(
            globalexam._open_levels_page(page, log=logs.append, sleep=no_sleep)
        )
        is True
    )
    assert page.url == globalexam.LEVELS_URL
    assert any("Retour au parcours" in line for line in logs)
