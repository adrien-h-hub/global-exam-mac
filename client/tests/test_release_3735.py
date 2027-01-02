"""Tests for 3.7.35: the result page never blocks the next activity.

A user reported that the bot finished one activity, stayed on the result page
("Bravo pour ce résultat !"), then went back to the parcours and reopened the
same activity on every run without gaining an activity or time.

The tests cover:

* the result page shown by its text while the URL still looks like an activity;
* a parcours that still offers the finished activity as IN_PROGRESS;
* a restart that finds a result page already counted in the saved batch;
* the skip of already counted activities in the saved batch.
"""

import asyncio
import json
import re
import sys
import types
from types import SimpleNamespace
from urllib.parse import urlparse

from client.orbit import engine, globalexam, i18n, state
from client.tests.test_engine_recovery import make_controller

ACTIVITY_101_URL = "https://general.global-exam.com/activity/101/content/1"
RESULT_101_URL = "https://general.global-exam.com/activity/101/result"
ACTIVITY_102_URL = "https://general.global-exam.com/activity/102/content/1"


def _no_sleep(_seconds):
    async def done():
        return None

    return done()


def _parcours_props(activities):
    return {
        "props": {
            "modeItems": {
                "data": [
                    {
                        "id": 7,
                        "order": 1,
                        "translations": {"title": "Module 1"},
                        "activities": activities,
                    }
                ]
            }
        }
    }


class FakeSite:
    """Small GlobalExam site: parcours activities, questions and result page."""

    def __init__(self, activities=None):
        self.activities = activities or [
            {
                "id": 101,
                "name": "First",
                "translations": {"title": "First"},
                "stats": {"state": "IN_PROGRESS"},
            },
            {
                "id": 102,
                "name": "Second",
                "translations": {"title": "Second"},
                "stats": {"state": "TODO"},
            },
        ]
        self.result_by_text = False
        self.result_url_mode = False
        self.result = False
        self.opened = []
        self.visited = []
        self.solve_calls = []
        self.last_target_row = None

    def title(self, activity_id):
        for item in self.activities:
            if int(item["id"]) == int(activity_id):
                return str(item["translations"]["title"])
        return ""

    def pick(self, skip_ids=(), skip_titles=()):
        skip_ids = {str(item) for item in skip_ids or () if item is not None}
        skip_titles = {
            str(item).strip().lower() for item in skip_titles or () if str(item or "").strip()
        }
        for item in self.activities:
            if str(item["stats"]["state"]).upper() in ("DONE", "LOCKED"):
                continue
            if str(item["id"]) in skip_ids:
                continue
            if self.title(item["id"]).strip().lower() in skip_titles:
                continue
            return item
        return None


class FakePage:
    def __init__(self, site, url=None):
        self.site = site
        self.url = url or globalexam.HOME_URL
        self.gotos = []
        self.clicks = []
        self.mouse = SimpleNamespace(click=self._mouse_click)

    def on(self, *_args):
        pass

    async def goto(self, url, **_kwargs):
        self.gotos.append(url)
        self.url = url

    async def reload(self, **_kwargs):
        pass

    async def wait_for_load_state(self, *_args, **_kwargs):
        return None

    async def _mouse_click(self, _x, _y):
        parsed = urlparse(self.url)
        if parsed.path != "/levels/content":
            return
        for item in self.site.activities:
            if f"-{item['id']}" in str(self.site.last_target_row or ""):
                self.site.result = False
                self.url = f"https://general.global-exam.com/activity/{item['id']}/content/1"
                return

    async def evaluate(self, script, payload=None):
        site = self.site
        if script == globalexam._RESULT_PAGE_TEXT_SCRIPT:
            return {
                "bravo": bool(site.result and site.result_by_text),
                "back": bool(site.result and site.result_by_text),
                "answer_controls": False,
                "active_control": False,
            }
        if script == globalexam._POPUP_CLOSE_SCRIPT:
            return {"closed": False}
        if script == globalexam._PAGE_PROPS_SCRIPT:
            if globalexam.is_levels_page(self.url):
                return json.dumps(_parcours_props(site.activities))
            return None
        if script == globalexam._LIST_ACTIVITY_ROWS_SCRIPT:
            return []
        if script == globalexam._CLICK_CONTROL_SCRIPT:
            labels = (payload or {}).get("labels") or []
            if any("Retour au parcours" in str(label) for label in labels):
                self.clicks.append(tuple(labels))
                self.url = globalexam.LEVELS_URL
                site.result = False
                return {"clicked": True, "text": "retour au parcours"}
            return {"clicked": False}
        if script == globalexam._PREPARE_ACTIVITY_ROW_SCRIPT:
            wanted = str((payload or {}).get("title") or "").strip().lower()
            target = None
            for item in site.activities:
                if site.title(item["id"]).strip().lower() == wanted:
                    target = item
                    break
            if target is None:
                return {"found": False}
            site.last_target_row = f"ge-flow-item-7-{target['id']}"
            return {"found": True, "kind": "button", "label": site.title(target["id"])}
        if script == globalexam._ACTIVITY_ROW_BOX_SCRIPT:
            return {"found": True, "kind": "button", "x": 12, "y": 24}
        return None


class EngineSitePage:
    """Page used by the full engine loop; open_activity is faked."""

    def __init__(self, site):
        self.site = site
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
        site = self.site
        if script == globalexam._RESULT_PAGE_TEXT_SCRIPT:
            return {
                "bravo": bool(site.result and site.result_by_text),
                "back": bool(site.result and site.result_by_text),
                "answer_controls": False,
                "active_control": False,
            }
        if script == globalexam._POPUP_CLOSE_SCRIPT:
            return {"closed": False}
        return None


def _wire_engine(monkeypatch, controller, site, page, *, target=2):
    controller.page = page
    controller.running = True
    controller.auto_chain = True
    controller.target_activities = target
    controller.time_per_activity_mins = 0
    controller.start_url = globalexam.HOME_URL
    controller.set_rhythm("fast")

    async def fake_sleep(_delay):
        return None

    async def fake_close():
        return None

    async def fake_launch(_playwright, _args):
        context = SimpleNamespace(pages=[page], close=fake_close)
        browser = SimpleNamespace(close=fake_close)
        return context, browser

    async def fake_open_activity(active_page, **kwargs):
        skip_ids = tuple(kwargs.get("skip_ids") or ())
        skip_titles = tuple(kwargs.get("skip_titles") or ())
        site.opened.append((skip_ids, skip_titles))
        target_activity = site.pick(skip_ids, skip_titles)
        if target_activity is None:
            return False
        site.result = False
        active_page.url = (
            f"https://general.global-exam.com/activity/{target_activity['id']}/content/1"
        )
        return True

    async def fake_props():
        match = re.search(r"/activity/(\d+)/content/", page.url)
        if not match:
            return None
        activity_id = int(match.group(1))
        return {
            "examPart": {
                "data": {
                    "id": activity_id,
                    "is_scorable": True,
                    "translations": {"title": site.title(activity_id)},
                }
            },
            "examQuestions": {"data": [{"id": activity_id * 10, "exam_answers": []}]},
            "activityPagination": {"meta": {"current_question_number": 1, "total": 1}},
        }

    async def fake_solve(q, q_idx, sabotage=False):
        site.solve_calls.append((page.url, site.result))
        controller._answer_registered = True
        controller._answer_kind = ""
        return True

    async def fake_validate(part_id, q_num):
        match = re.search(r"/activity/(\d+)/content/", page.url)
        activity_id = int(match.group(1))
        site.visited.append(activity_id)
        site.result = True
        if site.result_url_mode:
            page.url = f"https://general.global-exam.com/activity/{activity_id}/result"
        return True

    async def fake_selectors():
        return {}

    controller._launch_browser_context = fake_launch
    controller.extract_initial_props = fake_props
    controller.solve_question = fake_solve
    controller.validate_and_advance = fake_validate
    controller.check_selectors = fake_selectors
    controller._persist_position = lambda: None
    controller._sleep = fake_sleep

    monkeypatch.setattr(globalexam, "open_activity", fake_open_activity)
    monkeypatch.setattr(engine.asyncio, "sleep", fake_sleep)
    monkeypatch.setattr(
        engine.orbit_state, "clear_batch", lambda *args, **kwargs: None
    )


def _run_engine(monkeypatch, controller):
    class FakePlaywright:
        async def __aenter__(self):
            return SimpleNamespace()

        async def __aexit__(self, *_exc_info):
            return False

    pw_pkg = types.ModuleType("playwright")
    pw_api = types.ModuleType("playwright.async_api")
    pw_api.async_playwright = lambda: FakePlaywright()
    pw_pkg.async_api = pw_api
    monkeypatch.setitem(sys.modules, "playwright", pw_pkg)
    monkeypatch.setitem(sys.modules, "playwright.async_api", pw_api)
    asyncio.run(controller._run_engine())


def test_result_text_at_activity_url_moves_to_next_and_skips_repeat(monkeypatch):
    """The result text at an activity URL counts once, leaves, and opens the next activity."""
    site = FakeSite()
    site.result_by_text = True
    page = EngineSitePage(site)
    logs, events = [], []
    controller = make_controller(logs=logs)
    monkeypatch.setattr(engine.orbit_state, "load_batch", lambda *a, **k: None)
    monkeypatch.setattr(engine.orbit_state, "save_batch", lambda *a, **k: None)
    _wire_engine(monkeypatch, controller, site, page, target=2)

    def on_event(name, payload):
        events.append((name, payload))
        if name == "batch_complete":
            controller.shutdown_requested = True

    controller.event_callback = on_event

    _run_engine(monkeypatch, controller)

    # Each activity is answered once; the result page is never answered again.
    assert site.visited == [101, 102]
    assert site.solve_calls == [
        ("https://general.global-exam.com/activity/101/content/1", False),
        ("https://general.global-exam.com/activity/102/content/1", False),
    ]
    # The parcours is asked for the next activity without the finished one.
    assert site.opened[0] == ((), ())
    assert site.opened[1] == (("101",), ("First",))
    complete = [payload for name, payload in events if name == "batch_complete"]
    assert complete and complete[-1]["completed"] == 2
    assert complete[-1]["target"] == 2
    assert not any("did not change after validation" in line for line in logs)


def test_open_activity_leaves_a_result_text_page_through_the_parcours(monkeypatch):
    """open_activity does not treat a result page at an activity URL as an open activity."""
    site = FakeSite()
    site.result = True
    site.result_by_text = True
    site.last_target_row = None
    page = FakePage(site, url=ACTIVITY_101_URL)

    opened = asyncio.run(
        globalexam.open_activity(
            page,
            skip_ids=["101"],
            skip_titles=["First"],
            sleep=_no_sleep,
            timeout=1.0,
        )
    )

    assert opened is True
    assert page.clicks and "Retour au parcours" in page.clicks[0]
    assert page.url == ACTIVITY_102_URL


def test_resume_on_counted_result_does_not_reopen_the_same_activity(monkeypatch):
    """A restart with the finished activity still IN_PROGRESS opens the next one.

    The saved batch has the 3.7.26 shape: no ``visited`` list, only the saved
    result URL.  Updating from 3.7.26 must still skip the finished activity.
    """
    site = FakeSite()
    site.result_url_mode = True
    page = EngineSitePage(site)
    logs, events = [], []
    controller = make_controller(logs=logs)
    saved = {
        "target": 2,
        "completed": 1,
        "url": ACTIVITY_101_URL,
        "last_result": RESULT_101_URL,
        "question": 0,
        "part_id": None,
    }
    monkeypatch.setattr(engine.orbit_state, "load_batch", lambda *a, **k: dict(saved))
    monkeypatch.setattr(engine.orbit_state, "save_batch", lambda *a, **k: None)
    _wire_engine(monkeypatch, controller, site, page, target=2)

    def on_event(name, payload):
        events.append((name, payload))
        if name == "batch_complete":
            controller.shutdown_requested = True

    controller.event_callback = on_event

    _run_engine(monkeypatch, controller)

    # The saved batch already counted 101: it is skipped even if the site shows it IN_PROGRESS.
    assert site.opened[0] == (("101",), ())
    assert site.visited == [102]
    assert site.solve_calls == [
        ("https://general.global-exam.com/activity/102/content/1", False)
    ]
    complete = [payload for name, payload in events if name == "batch_complete"]
    assert complete and complete[-1]["completed"] == 2


def test_same_counted_result_page_never_sticks_on_the_result_page(monkeypatch):
    """3.7.42: after the retry budget the bot reloads the whole page and continues."""
    site = FakeSite()
    site.result_url_mode = True
    page = EngineSitePage(site)
    logs, events, statuses = [], [], []
    controller = make_controller(logs=logs, statuses=statuses, events=events)
    calls = {"open": 0}

    monkeypatch.setattr(engine.orbit_state, "load_batch", lambda *a, **k: None)
    monkeypatch.setattr(engine.orbit_state, "save_batch", lambda *a, **k: None)
    _wire_engine(monkeypatch, controller, site, page, target=2)

    def on_event(name, payload):
        events.append((name, payload))
        if name == "batch_complete":
            controller.shutdown_requested = True

    controller.event_callback = on_event

    original_open = globalexam.open_activity

    async def stuck_open(active_page, **kwargs):
        calls["open"] += 1
        if calls["open"] == 1:
            return await original_open(active_page, **kwargs)
        if calls["open"] == 2:
            # The parcours sends the bot back to the same result page.
            site.opened.append(
                (
                    tuple(kwargs.get("skip_ids") or ()),
                    tuple(kwargs.get("skip_titles") or ()),
                )
            )
            active_page.url = RESULT_101_URL
            return True
        # The next activity never opens until the full page reload (home -> parcours).
        if page.gotos.count(globalexam.LEVELS_URL) >= 2:
            return await original_open(active_page, **kwargs)
        return False

    monkeypatch.setattr(globalexam, "open_activity", stuck_open)

    _run_engine(monkeypatch, controller)

    # The result page was handled once and never answered again.
    assert site.visited == [101, 102]
    assert len(site.solve_calls) == 2
    assert sum("[COMPLETED]" in line for line in logs) == 2
    assert not any("did not change after validation" in line for line in logs)
    # It tried the next activity from the parcours, skipping 101, for the
    # whole retry budget; then it did a full page reload and opened 102.
    assert calls["open"] == 1 + engine.ACTIVITY_OPEN_RETRIES + 1
    assert site.opened[0] == ((), ())
    assert site.opened[1] == (("101",), ("First",))
    assert site.opened[-1] == (("101",), ("First",))
    assert page.gotos[-2:] == [globalexam.HOME_URL, globalexam.LEVELS_URL]
    assert i18n.t("engine.activity_full_reload") in logs
    assert any(line == i18n.t("engine.activity_recovered_status") for line in statuses)
    assert statuses[-1] != i18n.t("engine.recovery_status", attempt=5, max=5)
    complete = [payload for name, payload in events if name == "batch_complete"]
    assert complete and complete[-1]["completed"] == 2
    assert controller.running is False


def test_legacy_saved_batch_skips_from_the_result_url():
    """A 3.7.26 batch file has no visited list; last_result still skips the activity."""
    controller = make_controller()
    controller._seed_batch_activity_skips({"last_result": RESULT_101_URL})
    assert controller._batch_skip_ids == {"101"}
    controller._seed_batch_activity_skips(
        {"last_result": "", "visited": ["7", "8"]}
    )
    assert controller._batch_skip_ids == {"7", "8"}
    # A batch saved mid-activity (no result yet) keeps its activity for the resume.
    controller._seed_batch_activity_skips({"last_result": "", "visited": []})
    assert controller._batch_skip_ids == set()
    controller._remember_activity_skip(RESULT_101_URL, "First")
    assert controller._batch_skip_args() == (["101"], ["First"])


def test_pick_dom_activity_skips_counted_rows():
    rows = [
        {"row_id": "ge-flow-item-7-101", "title": "First", "text": "First"},
        {"row_id": "ge-flow-item-7-102", "title": "Second", "text": "Second"},
    ]
    assert globalexam.pick_dom_activity(rows)["title"] == "First"
    assert globalexam.pick_dom_activity(rows, skip_ids=["101"])["title"] == "Second"
    assert globalexam.pick_dom_activity(rows, skip_titles=["first"])["title"] == "Second"
    # 101 is counted (skipped by id). The row titled "Second" is not counted,
    # so a title alone never blocks the last available activity (3.7.38).
    assert (
        globalexam.pick_dom_activity(
            rows, skip_ids=["101"], skip_titles=["Second"]
        )["title"]
        == "Second"
    )
    assert (
        globalexam.pick_dom_activity(
            rows, skip_ids=["101", "102"], skip_titles=["Second"]
        )
        is None
    )


def test_batch_state_keeps_counted_activities(tmp_path):
    path = tmp_path / "batch.json"
    assert state.save_batch(
        str(path),
        5,
        2,
        url=ACTIVITY_102_URL,
        last_result=RESULT_101_URL,
        visited=["101", "102", "101", "bad key", "", "x" * 80],
    ) is True
    saved = state.load_batch(str(path))
    assert saved["visited"] == ["101", "102"]

    # Older saved files without the field still load exactly as before.
    plain = tmp_path / "plain.json"
    assert state.save_batch(str(plain), 5, 1, url=ACTIVITY_101_URL) is True
    assert "visited" not in state.load_batch(str(plain))


def test_release_3735_docs_and_wiring():
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    version = (root / "client" / "VERSION").read_text(encoding="utf-8").strip()
    assert version == "3.7.42"
    notes = (root / "RELEASE_NOTES.md").read_text(encoding="utf-8")
    assert "## 3.7.35" in notes
    section = notes.split("## 3.7.35", 1)[1].split("\n## ", 1)[0]
    assert "### Français" in section
    assert "### English" in section
    assert "Global-Exam-Bot-3.7.35-windows-x64.zip" in section
    assert "Global-Exam-Bot-3.7.35-macOS.dmg" in section
    assert "3.7.34" in section
    security = (root / "SECURITY.md").read_text(encoding="utf-8")
    assert "Current release: 3.7.42" in security
    for name in ("README.md", "README.fr.md", "CONTRACTS.md", "requirements.txt"):
        text = (root / name).read_text(encoding="utf-8")
        assert "3.7.42" in text
        assert "3.7.20" not in text
    migrations = list((root / "supabase" / "migrations").glob("*.sql"))
    assert not any("3735" in item.name for item in migrations)
    engine_source = (root / "client" / "orbit" / "engine.py").read_text(
        encoding="utf-8"
    )
    assert "_batch_skip_ids" in engine_source
    assert "skip_titles" in engine_source
    assert "if result_page or farm_time_up:" in engine_source
    globalexam_source = (root / "client" / "orbit" / "globalexam.py").read_text(
        encoding="utf-8"
    )
    assert "is_activity_page(getattr(page, \"url\", \"\")) and not await page_shows_result(page)" in globalexam_source
    assert "def pick_dom_activity(rows, skip_ids=None, skip_titles=None)" in globalexam_source
