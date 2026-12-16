"""Tests for the real GlobalExam site map: selectors, popups, JSON and picker."""

import asyncio
import json
from types import SimpleNamespace

from client.orbit import engine, globalexam


async def _no_sleep(_seconds):
    await asyncio.sleep(0)


def make_controller(logs=None, statuses=None):
    return engine.BotController(
        (logs if logs is not None else []).append,
        (statuses if statuses is not None else []).append,
        lambda *args: None,
        lambda *args: None,
    )


def test_real_urls_and_login_selectors_are_centralized():
    assert globalexam.LOGIN_URL == "https://auth.global-exam.com/login"
    assert globalexam.HOME_URL == "https://general.global-exam.com/"
    assert globalexam.LEVELS_URL == "https://general.global-exam.com/levels/content"
    assert globalexam.LOGIN_EMAIL_SELECTORS[0] == 'input[name="email"]'
    assert globalexam.LOGIN_PASSWORD_SELECTORS[0] == 'input[name="password"]'
    assert globalexam.LOGIN_SUBMIT_SELECTORS[0] == 'button[data-testid="login-button"]'
    assert globalexam.LOGIN_SUBMIT_LABELS == ("Se connecter",)
    assert globalexam.ACTIVITY_PATH_MARKERS == ("/activity/",)
    assert globalexam.is_login_url(globalexam.LOGIN_URL) is True
    assert globalexam.is_levels_page(globalexam.LEVELS_URL) is True
    assert globalexam.is_activity_page(
        "https://general.global-exam.com/activity/12/content/34"
    ) is True
    assert globalexam.is_activity_page(
        "https://general.global-exam.com/activity/12/result"
    ) is False
    assert globalexam.is_home_page(globalexam.HOME_URL) is True
    assert not hasattr(globalexam, "ACTIVITIES_NAV_SELECTORS")
    assert not hasattr(globalexam, "ACTIVITY_START_SELECTORS")


def test_real_popup_selectors_cover_every_mapped_popup():
    assert "POPUP_SELECTORS" in globalexam.SELECTORS or globalexam.SELECTORS["popups"]
    selectors = set(globalexam.POPUP_SELECTORS)
    assert "#axeptio_btn_acceptAll" in selectors
    assert 'button[aria-label="Fermer le guide"]' in selectors
    assert ".pt-close" in selectors
    assert globalexam.GUIDE_CLOSE_SELECTORS == (
        'button[aria-label="Fermer le guide"]',
        ".pt-close",
    )
    assert '[data-testid="popin-tuto-skip"]' in selectors
    assert '[data-testid="popin-tuto-close"]' in selectors
    assert '[data-testid="close-button-desktop"]' in selectors
    assert '[data-testid="close-button-mobile"]' in selectors
    assert 'button[aria-label="Fermer la pop-in"]' in selectors
    assert globalexam.POPUP_DIALOG_SELECTOR == '[role="dialog"]'
    assert globalexam.COOKIE_ACCEPT_SELECTOR == "#axeptio_btn_acceptAll"


def test_real_parcours_and_activity_selectors():
    assert globalexam.ACTIVITY_ROW_ID_TEMPLATE == (
        'div[id="ge-flow-item-{mode_item_id}-{activity_id}"]'
    )
    assert "ge-flow-item-" in globalexam.ACTIVITY_ROW_SELECTOR
    assert globalexam.ACTIVITY_BOARD_CLICK_SELECTOR == "div.cursor-pointer"
    assert globalexam.ACTIVITY_ROW_ACTION_LABELS == ("Lancer", "Continuer")
    assert globalexam.ACTIVITY_SELECTABLE_STATES == ("IN_PROGRESS", "TODO", "NOT_STARTED")
    assert "LOCKED" in globalexam.ACTIVITY_LOCKED_STATES
    assert globalexam.MODULE_SELECTOR_BUTTON == (
        'button[aria-label="Sélectionner un module du parcours"]'
    )
    assert globalexam.CURRENT_ACTIVITY_CONTINUE_LABELS == ("Continuer",)
    assert globalexam.ACTIVITY_MEDIA_NEXT_LABELS == ("Suivant",)
    assert globalexam.ACTIVITY_CORRECTION_NEXT_LABELS == ("Suivant",)
    assert globalexam.ACTIVITY_SKIP_LABELS == ("Passer",)
    assert "Vos réponses" in globalexam.ACTIVITY_CORRECTION_TABS
    assert "Correction" in globalexam.ACTIVITY_CORRECTION_TABS
    assert "Explication" in globalexam.ACTIVITY_CORRECTION_TABS


def test_parse_page_data_reads_script_json_and_html_fallback():
    props = {
        "examPart": {"data": {"id": 9}},
        "examQuestions": {
            "data": [
                {
                    "id": 1,
                    "exam_question_type_code": "SINGLE_SELECTION",
                    "title": "Question",
                    "translations": {"explanation": "Because."},
                    "transcript": [{"content": "Text"}],
                    "exam_answers": [{"name": "A", "order": 1, "is_right_answer": True}],
                }
            ]
        },
    }
    raw = json.dumps({"props": props})
    assert globalexam.parse_page_data(raw) == props
    html = (
        '<html><head><script type="application/json" data-page="app">'
        + raw
        + "</script></head></html>"
    )
    assert globalexam.props_from_html(html) == props
    assert globalexam.parse_page_data("not json") is None
    assert globalexam.props_from_html("<html></html>") is None


def test_read_page_props_prefers_script_and_falls_back_to_html():
    class ScriptPage:
        async def evaluate(self, script):
            assert script == globalexam._PAGE_PROPS_SCRIPT
            return json.dumps({"props": {"modeItems": {"data": []}}})

        async def content(self):
            raise AssertionError("HTML fallback must not run when the script exists")

    assert asyncio.run(globalexam.read_page_props(ScriptPage())) == {
        "modeItems": {"data": []}
    }

    html = (
        '<script data-page="app" type="application/json">'
        + json.dumps({"props": {"modeItems": {"data": [{"id": 5}]}}})
        + "</script>"
    )

    class HtmlPage:
        async def evaluate(self, script):
            return None

        async def content(self):
            return html

    assert asyncio.run(globalexam.read_page_props(HtmlPage())) == {
        "modeItems": {"data": [{"id": 5}]}
    }


def test_pick_next_activity_skips_done_and_prefers_in_progress():
    props = {
        "modeItems": {
            "data": [
                {
                    "id": 7,
                    "translations": {"title": "Module un"},
                    "activities": [
                        {
                            "id": 11,
                            "name": "Done",
                            "translations": {"title": "Done"},
                            "stats": {"state": "DONE"},
                        },
                        {
                            "id": 12,
                            "name": "Current",
                            "translations": {"title": "Current"},
                            "stats": {"state": "IN_PROGRESS"},
                        },
                    ],
                },
                {
                    "id": 8,
                    "translations": {"title": "Module deux"},
                    "activities": [
                        {
                            "id": 21,
                            "name": "Todo",
                            "translations": {"title": "Todo"},
                            "stats": {"state": "TODO"},
                        }
                    ],
                },
            ]
        }
    }
    picked = globalexam.pick_next_activity(props)
    assert picked["id"] == 12
    assert picked["row_id"] == "ge-flow-item-7-12"
    assert picked["module_index"] == 1
    assert picked["module_title"] == "Module un"


def test_pick_next_activity_can_start_todo_without_a_continue_button():
    props = {
        "modeItems": {
            "data": [
                {
                    "id": 70,
                    "translations": {"title": "Module 1"},
                    "activities": [
                        {
                            "id": 101,
                            "name": "First todo",
                            "translations": {"title": "First todo"},
                            "stats": {"state": "NOT_STARTED"},
                        },
                        {
                            "id": 102,
                            "name": "Second todo",
                            "translations": {"title": "Second todo"},
                            "stats": {"state": "TODO"},
                        },
                    ],
                }
            ]
        }
    }
    picked = globalexam.pick_next_activity(props)
    assert picked["id"] == 101
    assert picked["title"] == "First todo"
    assert picked["state"] == "NOT_STARTED"
    assert picked["row_id"] == "ge-flow-item-70-101"

    skipped = globalexam.pick_next_activity(props, skip_ids=["101"])
    assert skipped["id"] == 102
    by_title = globalexam.pick_next_activity(props, skip_titles=["Second todo"])
    assert by_title["id"] == 101


def test_pick_next_activity_returns_none_when_all_done_and_uses_current_activity():
    done_props = {
        "modeItems": {
            "data": [
                {
                    "id": 1,
                    "activities": [
                        {"id": 2, "name": "A", "stats": {"state": "DONE"}},
                        {"id": 3, "name": "B", "stats": {"state": "done"}},
                    ],
                }
            ]
        }
    }
    assert globalexam.pick_next_activity(done_props) is None

    current_props = {
        "modeItems": {"data": []},
        "currentActivity": {
            "id": 55,
            "translations": {"title": "Current only"},
            "stats": {"state": "IN_PROGRESS"},
        },
    }
    picked = globalexam.pick_next_activity(current_props)
    assert picked["id"] == 55
    assert picked["title"] == "Current only"
    assert picked["module_index"] == 0
    assert globalexam.current_activity_id(current_props) == "55"


def test_pick_dom_activity_skips_done_rows_and_uses_first_live_row():
    rows = [
        {"row_id": "ge-flow-item-1-1", "title": "Done", "text": "Terminé Voir"},
        {"row_id": "ge-flow-item-1-2", "title": "Next", "text": "Lancer"},
    ]
    picked = globalexam.pick_dom_activity(rows)
    assert picked["row_id"] == "ge-flow-item-1-2"
    assert picked["title"] == "Next"
    assert globalexam.pick_dom_activity([{"title": "", "row_id": ""}]) is None


class PopupPage:
    def __init__(self, answers):
        self.answers = list(answers)
        self.calls = 0

    async def evaluate(self, script, payload):
        assert script == globalexam._POPUP_CLOSE_SCRIPT
        assert payload == {"selectors": list(globalexam.POPUP_SELECTORS)}
        self.calls += 1
        if self.answers:
            return self.answers.pop(0)
        return {"closed": False}


def test_close_popups_loops_until_every_popup_is_closed():
    page = PopupPage(
        [
            {"closed": True, "selector": "#axeptio_btn_acceptAll", "label": "Accepter"},
            {
                "closed": True,
                "selector": '[data-testid="popin-tuto-skip"]',
                "label": "Passer",
            },
            {
                "closed": True,
                "selector": '[data-testid="close-button-desktop"]',
                "label": "Fermer",
            },
            {"closed": False},
        ]
    )
    logs = []
    closed = asyncio.run(
        globalexam.close_popups(page, log=logs.append, sleep=_no_sleep)
    )
    assert closed == 3
    assert page.calls == 4
    assert len([line for line in logs if line.startswith("[POPUP] Closed")]) == 3
    assert "Passer" in "\n".join(logs)


def test_close_popups_breaks_when_the_same_popup_stays_visible():
    page = PopupPage(
        [
            {"closed": True, "selector": "#axeptio_btn_acceptAll", "label": "Accepter"}
            for _ in range(10)
        ]
    )
    logs = []
    closed = asyncio.run(
        globalexam.close_popups(page, log=logs.append, sleep=_no_sleep, max_rounds=12)
    )
    assert closed == 3
    assert page.calls == 4
    assert len(logs) == 3


def test_close_popups_handles_dialog_and_dead_page():
    page = PopupPage(
        [
            {
                "closed": True,
                "selector": '[role="dialog"]',
                "label": "Fermer la pop-in",
            }
        ]
    )
    logs = []
    assert (
        asyncio.run(globalexam.close_popups(page, log=logs.append, sleep=_no_sleep))
        == 1
    )
    assert any("Fermer la pop-in" in line for line in logs)

    class BrokenPage:
        async def evaluate(self, script, payload):
            raise RuntimeError("page gone")

    assert (
        asyncio.run(globalexam.close_popups(BrokenPage(), sleep=_no_sleep)) == 0
    )
    assert asyncio.run(globalexam.close_popups(None)) == 0


class FakeLocator:
    def __init__(self, page, selector, count):
        self.page = page
        self.selector = selector
        self._count = count

    @property
    def first(self):
        return self

    async def count(self):
        return self._count

    async def is_visible(self):
        return self._count > 0

    async def fill(self, value):
        self.page.filled.append((self.selector, value))

    async def click(self):
        self.page.clicked.append(self.selector)
        if self.selector == 'button[data-testid="login-button"]':
            self.page.url = globalexam.HOME_URL


class SiteLoginPage:
    def __init__(self, url=None):
        self.url = url or globalexam.LOGIN_URL
        self.filled = []
        self.clicked = []
        self.popup_closed = 0

    def locator(self, selector):
        count = 1 if selector in (
            'input[name="email"]',
            'input[name="password"]',
            'button[data-testid="login-button"]',
        ) else 0
        return FakeLocator(self, selector, count)

    async def goto(self, url, **kwargs):
        self.url = url

    async def wait_for_load_state(self, *args, **kwargs):
        pass

    async def evaluate(self, script, arg=None):
        if script == globalexam._POPUP_CLOSE_SCRIPT:
            if self.popup_closed == 0:
                self.popup_closed += 1
                return {
                    "closed": True,
                    "selector": "#axeptio_btn_acceptAll",
                    "label": "Accepter",
                }
            return {"closed": False}
        if script == globalexam._ERROR_TEXT_SCRIPT:
            return ""
        if script == globalexam._CLICK_CONTROL_SCRIPT:
            return {"clicked": False}
        return None


def test_login_uses_the_real_form_and_closes_the_cookie_popup():
    page = SiteLoginPage()
    logs = []
    assert asyncio.run(
        globalexam.login(
            page,
            "owner@example.com",
            "REAL-SECRET-PASS",
            log=logs.append,
            sleep=_no_sleep,
            timeout=2,
        )
    ) is True
    assert page.filled == [
        ('input[name="email"]', "owner@example.com"),
        ('input[name="password"]', "REAL-SECRET-PASS"),
    ]
    assert page.clicked == ['button[data-testid="login-button"]']
    assert page.url == globalexam.HOME_URL
    assert page.popup_closed == 1
    joined = "\n".join(logs)
    assert "Signed in successfully" in joined
    assert "REAL-SECRET-PASS" not in joined


class FakeLevelsSite:
    def __init__(
        self,
        props=None,
        *,
        rows=None,
        popups=None,
        module_required=False,
        direct_open=False,
        current_continue=False,
        board=False,
        header_direct=False,
        popup_after_click=None,
    ):
        self.url = globalexam.HOME_URL
        self.props = props
        self.rows = rows or []
        self.popups = list(popups or [])
        self.module_required = module_required
        self.module_opened = not module_required
        self.direct_open = direct_open
        self.current_continue = current_continue
        self.board = board
        self.header_direct = header_direct
        self.popup_after_click = popup_after_click
        self.visited = []
        self.home_clicked = False
        self.module_selector_clicked = False
        self.module_header_clicked = False
        self.current_clicked = False
        self.circle_clicked = False
        self.action_clicked = False
        self.popup_closed = 0
        self.mouse_clicks = []
        self.mouse = SimpleNamespace(click=self._mouse_click)

    async def _mouse_click(self, x, y):
        self.mouse_clicks.append((x, y))
        if not self.module_opened:
            return
        self.circle_clicked = True
        if self.direct_open:
            self.url = "https://general.global-exam.com/activity/500/content/1"
        if self.popup_after_click:
            self.popups.append(self.popup_after_click)

    def locator(self, selector):
        return FakeLocator(self, selector, 0)

    async def goto(self, url, **kwargs):
        self.visited.append(url)
        self.url = url

    async def wait_for_load_state(self, *args, **kwargs):
        pass

    async def evaluate(self, script, arg=None):
        if script == globalexam._POPUP_CLOSE_SCRIPT:
            if self.popups:
                result = self.popups.pop(0)
                self.popup_closed += 1
                return result
            return {"closed": False}
        if script == globalexam._PAGE_PROPS_SCRIPT:
            if self.props is not None and globalexam.is_levels_page(self.url):
                return json.dumps({"props": self.props})
            return None
        if script == globalexam._LIST_ACTIVITY_ROWS_SCRIPT:
            return self.rows if globalexam.is_levels_page(self.url) else []
        if script == globalexam._CLICK_CONTROL_SCRIPT:
            selectors = (arg or {}).get("selectors") or []
            if any("levels/content" in selector for selector in selectors):
                if not globalexam.is_levels_page(self.url):
                    self.home_clicked = True
                    self.url = globalexam.LEVELS_URL
                    return {"clicked": True, "text": "continuer"}
                return {"clicked": False}
            if any("Sélectionner un module du parcours" in selector for selector in selectors):
                self.module_selector_clicked = True
                return {"clicked": True, "text": "module selector"}
            return {"clicked": False}
        if script == globalexam._CLICK_MODULE_HEADER_SCRIPT:
            if self.header_direct or self.module_selector_clicked:
                self.module_opened = True
                self.module_header_clicked = True
                return {"clicked": True, "text": "module 1"}
            return {"clicked": False}
        if script == globalexam._CLICK_CURRENT_CONTINUE_SCRIPT:
            if self.current_continue:
                self.current_clicked = True
                self.url = "https://general.global-exam.com/activity/500/content/1"
                return {"clicked": True, "text": "Continuer"}
            return {"clicked": False}
        if script == globalexam._PREPARE_ACTIVITY_ROW_SCRIPT:
            if not self.module_opened:
                return {"found": False, "reason": "row-not-found"}
            return {
                "found": True,
                "kind": "div" if self.board else "button",
                "label": (arg or {}).get("title") or "activity",
            }
        if script == globalexam._ACTIVITY_ROW_BOX_SCRIPT:
            if not self.module_opened:
                return {"found": False, "reason": "row-not-found"}
            return {
                "found": True,
                "x": 321,
                "y": 123,
                "kind": "div" if self.board else "button",
            }
        if script == globalexam._CLICK_ROW_ACTION_SCRIPT:
            if not self.module_opened:
                return {"clicked": False, "reason": "row-not-found"}
            self.action_clicked = True
            self.url = "https://general.global-exam.com/activity/500/content/1"
            return {"clicked": True, "text": "Lancer"}
        return None


def _props_for_activity(activity_id=500, state="TODO"):
    return {
        "modeItems": {
            "data": [
                {
                    "id": 70,
                    "translations": {"title": "Module 1"},
                    "activities": [
                        {
                            "id": activity_id,
                            "name": "Reading",
                            "translations": {"title": "Reading"},
                            "stats": {"state": state},
                        }
                    ],
                }
            ]
        }
    }


def test_open_activity_uses_real_home_link_parcours_rows_and_popups():
    page = FakeLevelsSite(
        _props_for_activity(),
        popups=[
            {
                "closed": True,
                "selector": "#axeptio_btn_acceptAll",
                "label": "Accepter",
            }
        ],
        module_required=True,
    )
    logs = []
    assert asyncio.run(
        globalexam.open_activity(page, log=logs.append, sleep=_no_sleep, timeout=1)
    ) is True
    assert page.home_clicked is True
    assert page.module_selector_clicked is True
    assert page.module_header_clicked is True
    assert page.circle_clicked is True
    assert page.action_clicked is True
    assert page.url == "https://general.global-exam.com/activity/500/content/1"
    assert page.popup_closed >= 1
    joined = "\n".join(logs)
    assert "[POPUP] Closed popup" in joined
    assert "Selected activity: 'Reading'" in joined
    assert "Clicked the activity circle" in joined
    assert "Clicked activity action" in joined
    assert "Activity page opened" in joined


def test_open_activity_starts_todo_without_continue_and_supports_direct_open():
    page = FakeLevelsSite(_props_for_activity(state="NOT_STARTED"), direct_open=True)
    logs = []
    assert asyncio.run(
        globalexam.open_activity(page, log=logs.append, sleep=_no_sleep, timeout=1)
    ) is True
    assert page.circle_clicked is True
    assert page.action_clicked is False
    assert "Selected activity: 'Reading'" in "\n".join(logs)

    action_page = FakeLevelsSite(_props_for_activity(state="TODO"))
    logs = []
    assert asyncio.run(
        globalexam.open_activity(
            action_page, log=logs.append, sleep=_no_sleep, timeout=1
        )
    ) is True
    assert action_page.circle_clicked is True
    assert action_page.action_clicked is True
    assert "Clicked activity action 'Lancer'" in "\n".join(logs)


def test_open_activity_uses_current_activity_continue_button():
    props = _props_for_activity(activity_id=501, state="IN_PROGRESS")
    props["currentActivity"] = {
        "id": 501,
        "translations": {"title": "Reading"},
        "stats": {"state": "IN_PROGRESS"},
    }
    page = FakeLevelsSite(props, current_continue=True)
    logs = []
    assert asyncio.run(
        globalexam.open_activity(page, log=logs.append, sleep=_no_sleep, timeout=1)
    ) is True
    assert page.current_clicked is True
    assert page.circle_clicked is False
    assert "current activity card" in "\n".join(logs)


def test_open_activity_uses_dom_rows_when_page_json_is_missing():
    page = FakeLevelsSite(
        None,
        rows=[{"row_id": "ge-flow-item-70-600", "title": "Row fallback", "text": "Lancer"}],
        direct_open=True,
    )
    logs = []
    assert asyncio.run(
        globalexam.open_activity(page, log=logs.append, sleep=_no_sleep, timeout=1)
    ) is True
    assert page.circle_clicked is True
    assert "Page JSON was missing" in "\n".join(logs)


def test_open_activity_reports_all_done_parcours():
    page = FakeLevelsSite(_props_for_activity(state="DONE"))
    page.url = globalexam.LEVELS_URL
    logs = []
    assert asyncio.run(
        globalexam.open_activity(page, log=logs.append, sleep=_no_sleep, timeout=0.02)
    ) is False
    assert "Every activity in the active parcours is already DONE." in "\n".join(logs)


def test_engine_close_popups_method_logs_every_closed_popup():
    logs = []
    controller = make_controller(logs=logs)
    page = PopupPage(
        [
            {
                "closed": True,
                "selector": '[data-testid="popin-tuto-close"]',
                "label": "Fermer",
            },
            {"closed": False},
        ]
    )
    controller.page = page
    controller._sleep = _no_sleep
    assert asyncio.run(controller.close_popups()) == 1
    assert any("[POPUP] Closed popup" in line for line in logs)
    assert asyncio.run(controller.close_popups()) == 0


def test_engine_extract_initial_props_reads_app_script_first():
    props = {"examPart": {"data": {"id": 9}}, "examQuestions": {"data": []}}

    class ScriptPage:
        async def evaluate(self, script):
            assert 'script[data-page="app"]' in script
            assert "dataset.page" in script
            return props

    controller = make_controller()
    controller.page = ScriptPage()
    assert asyncio.run(controller.extract_initial_props()) == props

    html = (
        '<script data-page="app" type="application/json">'
        + json.dumps({"props": props})
        + "</script>"
    )

    class HtmlPage:
        async def evaluate(self, script):
            return None

        async def content(self):
            return html

    controller.page = HtmlPage()
    assert asyncio.run(controller.extract_initial_props()) == props


def test_engine_refreshes_fresh_json_before_reading_the_current_question(monkeypatch):
    logs = []
    controller = make_controller(logs=logs)
    reload_calls = []
    props = {
        "examPart": {"data": {"id": 42}},
        "activityPagination": {"meta": {"current_question_number": 3, "total": 10}},
        "examQuestions": {"data": [{"id": 1}]},
    }

    class FakePage:
        url = "https://general.global-exam.com/activity/500/content/7"

        async def reload(self, **kwargs):
            reload_calls.append(kwargs)

    async def fake_dismiss():
        return None

    async def fake_close():
        return 0

    async def fake_props():
        return props

    controller.page = FakePage()
    controller._sleep = _no_sleep
    controller.dismiss_cookie_popup = fake_dismiss
    controller.close_popups = fake_close
    controller.extract_initial_props = fake_props
    fresh = asyncio.run(controller.refresh_question_props())
    assert reload_calls
    assert fresh == props
    assert controller.current_props == props
    assert controller.current_question == 3
    assert controller.current_part_id == 42
    assert controller.current_url.endswith("/content/7")


def test_json_reading_single_selection_and_associate_pairs():
    controller = make_controller()
    single = {
        "exam_question_type_code": "SINGLE_SELECTION",
        "exam_answers": [
            {"name": "Wrong", "order": 2, "is_right_answer": False},
            {"name": "Right", "order": 1, "is_right_answer": True},
        ],
    }
    answers = controller.json_answer_objects(single)
    assert [item["text"] for item in answers] == ["Right"]
    wrong = controller.json_answer_objects(single, sabotage=True)
    assert [item["text"] for item in wrong] == ["Wrong"]

    associate = {
        "exam_question_type_code": "ASSOCIATE",
        "exam_answers": [
            {"name": "A right", "order": 1, "is_right_answer": True},
            {"name": "B left", "order": 2, "is_right_answer": True},
            {"name": "A left", "order": 1, "is_right_answer": True},
            {"name": "B right", "order": 2, "is_right_answer": True},
        ],
    }
    answers = controller.json_answer_objects(associate)
    orders = [item["order"] for item in answers]
    assert orders == [1, 1, 2, 2]
    assert [item["text"] for item in answers] == [
        "A right",
        "A left",
        "B left",
        "B right",
    ]


def test_json_reading_word_bank_recon_and_sorting():
    controller = make_controller()
    bank = {
        "exam_question_type_code": "FILL_BLANK_SELECT",
        "exam_answers": [
            {"name": "second", "order": 2, "is_right_answer": True},
            {"name": "first", "order": 1, "is_right_answer": True},
        ],
    }
    answers = controller.json_answer_objects(bank)
    assert [item["text"] for item in answers] == ["first", "second"]
    assert [item["text"] for item in controller.json_answer_objects(bank, sabotage=True)] == [
        "second",
        "first",
    ]

    recon = {
        "exam_question_type_code": "FILL_BLANK_RECON",
        "exam_answers": [{"name": "bonjour", "order": None, "is_right_answer": False}],
    }
    answers = controller.json_answer_objects(recon)
    assert [item["text"] for item in answers] == ["bonjour"]
    assert controller.json_answer_objects(recon, sabotage=True)[0]["text"] != "bonjour"

    sorting = {
        "exam_question_type_code": "SORTING",
        "exam_answers": [
            {"name": "three", "order": 3},
            {"name": "one", "order": 1},
            {"name": "two", "order": 2},
        ],
    }
    answers = controller.json_answer_objects(sorting)
    assert [item["text"] for item in answers] == ["one", "two", "three"]
    assert [item["text"] for item in controller.json_answer_objects(sorting, sabotage=True)] == [
        "three",
        "two",
        "one",
    ]


def test_json_reading_falls_back_to_existing_analyzer_for_unknown_type():
    controller = make_controller()
    question = {
        "exam_question_type_code": "SINGLE_CHOICE",
        "exam_answers": [
            {"name": "A", "is_right_answer": False},
            {"name": "B", "is_right_answer": True},
        ],
    }
    assert controller.json_answer_objects(question) is None
    answers = controller.extract_answer_objects(question)
    assert [item["text"] for item in answers] == ["B"]


def test_json_click_types_use_word_click_solver_and_recon_uses_typed_field():
    controller = make_controller()
    for q_type in ("SINGLE_SELECTION", "FILL_BLANK_SELECT", "ASSOCIATE", "SORTING"):
        assert controller.is_choice_question_type(q_type) is True
    assert controller.is_choice_question_type("FILL_BLANK_RECON") is False


def test_part_id_and_activity_name_fallbacks_use_url_and_activity_props():
    controller = make_controller()
    props = {
        "activity": {"translations": {"title": "Lecture"}},
        "activityItemSection": {"data": {"content_parts": [{"id": 77}]}},
    }
    assert engine.BotController._part_id_from_props(
        props, "https://general.global-exam.com/activity/500/content/77"
    ) == "77"
    assert engine.BotController._part_id_from_props(
        {"examPart": {"data": {"id": 42}}}, ""
    ) == 42
    controller.current_props = props
    assert controller._activity_name() == "Lecture"


def test_solve_question_uses_json_recon_answer_before_field_fallback(monkeypatch):
    logs = []
    controller = make_controller(logs=logs)
    typed = []

    class EmptyLocator:
        async def count(self):
            return 0

    class FakePage:
        def locator(self, selector):
            return EmptyLocator()

        async def evaluate(self, script, payload=None):
            return None

    async def fake_has_visible(page, kind):
        return kind == "text"

    async def fake_wait(ans_objects):
        return True

    async def fake_type(text, q_idx=0):
        typed.append(text)
        return True

    async def fake_dismiss():
        return None

    async def fake_close():
        return 0

    controller.page = FakePage()
    controller.dismiss_cookie_popup = fake_dismiss
    controller.close_popups = fake_close
    controller.wait_for_answer_options = fake_wait
    controller.try_type_into_input = fake_type
    monkeypatch.setattr(engine.resolver, "has_visible", fake_has_visible)
    question = {
        "exam_question_type_code": "FILL_BLANK_RECON",
        "exam_answers": [{"name": "bonjour", "is_right_answer": False}],
    }
    assert asyncio.run(controller.solve_question(question)) is True
    assert typed == ["bonjour"]
    assert any("Using the fresh page JSON answer" in line for line in logs)


def test_headless_block_detection_and_offscreen_fallback(monkeypatch):
    class ChallengePage:
        async def evaluate(self, script):
            assert script == globalexam._HEADLESS_BLOCK_SCRIPT
            return "Just a moment... Verify you are human"

    class NormalPage:
        async def evaluate(self, script):
            return "Accueil Bienvenue !"

    class BrokenPage:
        async def evaluate(self, script):
            raise RuntimeError("dead")

    assert asyncio.run(globalexam.looks_like_headless_block(ChallengePage())) is True
    assert asyncio.run(globalexam.looks_like_headless_block(NormalPage())) is False
    assert asyncio.run(globalexam.looks_like_headless_block(BrokenPage())) is False
    assert asyncio.run(globalexam.looks_like_headless_block(None)) is False

    logs = []
    controller = make_controller(logs=logs)
    controller.headless = True
    controller.page = ChallengePage()
    assert asyncio.run(controller._switch_to_hidden_window_if_blocked()) is True
    assert controller._hidden_window_fallback is True
    assert any("hidden off-screen window" in line for line in logs)
    assert asyncio.run(controller._switch_to_hidden_window_if_blocked()) is False

    plain = make_controller()
    plain.page = NormalPage()
    assert asyncio.run(plain._switch_to_hidden_window_if_blocked()) is False
    assert plain._hidden_window_fallback is False


def test_hidden_window_fallback_launches_non_headless_offscreen(monkeypatch):
    captured = []

    monkeypatch.setattr(engine, "ensure_browser", lambda log, set_status: ([], True))

    def fake_plan(profile, args, installed, chromium_ready, headless=False):
        captured.append((list(args), bool(headless)))
        return []

    monkeypatch.setattr(engine, "build_launch_plan", fake_plan)
    controller = make_controller()
    controller._prepare_profile = lambda: "/tmp/profile"

    result = asyncio.run(
        controller._launch_browser_context(None, ["--no-first-run"])
    )
    assert result == (None, None)
    assert captured[-1][1] is True
    assert all(arg not in captured[-1][0] for arg in engine.HIDDEN_WINDOW_ARGS)

    controller._hidden_window_fallback = True
    result = asyncio.run(
        controller._launch_browser_context(None, ["--no-first-run"])
    )
    assert result == (None, None)
    assert captured[-1][1] is False
    assert "--window-position=-32000,-32000" in captured[-1][0]
    assert "--window-size=1440,900" in captured[-1][0]


def test_guide_popup_is_closed_by_the_popup_loop():
    page = PopupPage(
        [
            {
                "closed": True,
                "selector": 'button[aria-label="Fermer le guide"]',
                "label": "Fermer le guide",
            },
            {"closed": False},
        ]
    )
    logs = []
    assert (
        asyncio.run(globalexam.close_popups(page, log=logs.append, sleep=_no_sleep))
        == 1
    )
    assert any("Fermer le guide" in line for line in logs)


def test_pick_next_activity_never_picks_locked_and_uses_module_order():
    props = {
        "modeItems": {
            "data": [
                {
                    "id": 10,
                    "order": 3,
                    "translations": {"title": "Module trois"},
                    "activities": [
                        {
                            "id": 1,
                            "name": "Locked",
                            "stats": {"state": "LOCKED"},
                        },
                        {
                            "id": 2,
                            "name": "Todo",
                            "stats": {"state": "TODO"},
                        },
                        {
                            "id": 3,
                            "name": "Current",
                            "stats": {"state": "IN_PROGRESS"},
                        },
                    ],
                }
            ]
        }
    }
    picked = globalexam.pick_next_activity(props)
    assert picked["id"] == 3
    assert picked["module_index"] == 3
    assert picked["module_title"] == "Module trois"

    props["modeItems"]["data"][0]["activities"][2]["stats"]["state"] = "LOCKED"
    picked = globalexam.pick_next_activity(props)
    assert picked["id"] == 2
    assert picked["state"] == "TODO"

    props["modeItems"]["data"][0]["activities"][1]["stats"]["state"] = "LOCKED"
    assert globalexam.pick_next_activity(props) is None
    assert globalexam._activity_locked_state({"stats": {"state": "LOCKED"}}) is True
    assert globalexam._activity_selectable({"stats": {"state": "LOCKED"}}) is False
    assert globalexam._activity_selectable({"stats": {"state": "TODO"}}) is True

    current_locked = {
        "modeItems": {"data": []},
        "currentActivity": {"id": 9, "stats": {"state": "LOCKED"}},
    }
    assert globalexam.pick_next_activity(current_locked) is None


def test_pick_dom_activity_skips_locked_rows():
    rows = [
        {"row_id": "ge-flow-item-1-1", "title": "Locked", "text": "À débloquer"},
        {"row_id": "ge-flow-item-1-2", "title": "Open", "text": "Lancer"},
    ]
    picked = globalexam.pick_dom_activity(rows)
    assert picked["row_id"] == "ge-flow-item-1-2"
    assert picked["title"] == "Open"


def test_open_activity_reports_all_locked_parcours():
    page = FakeLevelsSite(_props_for_activity(state="LOCKED"))
    page.url = globalexam.LEVELS_URL
    logs = []
    assert asyncio.run(
        globalexam.open_activity(page, log=logs.append, sleep=_no_sleep, timeout=0.02)
    ) is False
    assert (
        "No TODO or IN_PROGRESS activity is available (DONE or LOCKED)."
        in "\n".join(logs)
    )


def test_board_layout_uses_mouse_click_on_div_and_closes_new_popup():
    page = FakeLevelsSite(
        _props_for_activity(state="TODO"),
        module_required=True,
        board=True,
        header_direct=True,
        direct_open=True,
        popup_after_click={
            "closed": True,
            "selector": '[data-testid="popin-tuto-skip"]',
            "label": "Passer",
        },
    )
    logs = []
    assert asyncio.run(
        globalexam.open_activity(page, log=logs.append, sleep=_no_sleep, timeout=1)
    ) is True
    assert page.module_header_clicked is True
    assert page.module_selector_clicked is False
    assert page.mouse_clicks == [(321, 123)]
    assert page.circle_clicked is True
    assert page.action_clicked is False
    assert page.popup_closed >= 1
    joined = "\n".join(logs)
    assert "Clicked the activity circle (div)" in joined
    assert "[POPUP] Closed popup" in joined
    assert "Activity page opened" in joined


def test_click_row_circle_waits_then_reads_a_fresh_box_before_mouse_click():
    events = []

    class BoardClickPage:
        def __init__(self):
            self.mouse = SimpleNamespace(click=self._click)

        async def _click(self, x, y):
            events.append(("mouse", x, y))

        async def evaluate(self, script, payload):
            if script == globalexam._PREPARE_ACTIVITY_ROW_SCRIPT:
                events.append("prepare")
                return {"found": True, "kind": "div", "label": "Reading"}
            if script == globalexam._ACTIVITY_ROW_BOX_SCRIPT:
                events.append("box")
                return {"found": True, "x": 44, "y": 55, "kind": "div"}
            raise AssertionError("unexpected script")

    async def fake_sleep(seconds):
        events.append(("sleep", seconds))

    logs = []
    assert asyncio.run(
        globalexam._click_row_circle(
            BoardClickPage(),
            {"row_id": "ge-flow-item-1-2", "title": "Reading"},
            log=logs.append,
            sleep=fake_sleep,
        )
    ) is True
    assert events == [
        "prepare",
        ("sleep", 0.6),
        "box",
        ("mouse", 44, 55),
        ("sleep", 0.35),
    ]
    assert any("Clicked the activity circle (div)" in line for line in logs)


def test_entry_url_for_never_opens_an_activity_url_directly():
    activity = "https://general.global-exam.com/activity/500/content/77"
    result = "https://general.global-exam.com/activity/500/result"
    assert globalexam.entry_url_for(activity) == globalexam.HOME_URL
    assert globalexam.entry_url_for(result) == globalexam.HOME_URL
    assert globalexam.entry_url_for(globalexam.LOGIN_URL) == globalexam.LOGIN_URL
    assert globalexam.entry_url_for(globalexam.LEVELS_URL) == globalexam.LEVELS_URL


def test_desktop_viewport_is_1440x900_in_launch_plan():
    assert engine.DESKTOP_VIEWPORT == {"width": 1440, "height": 900}
    plan = engine.build_launch_plan("/profile", [], [], True, headless=True)
    assert plan
    for _label, options, _persistent in plan:
        if "viewport" in options:
            assert options["viewport"] == {"width": 1440, "height": 900}
    assert "--window-size=1440,900" in engine.HIDDEN_WINDOW_ARGS
