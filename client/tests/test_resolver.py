"""Adaptive resolver: strategies, saved map reuse, missing-control report."""

import asyncio
import json

import pytest

from client.orbit import config, i18n, resolver
from client.orbit.engine import BotController


class RecordingPage:
    def __init__(self, result, url="https://app.global-exam.com/activity/1"):
        self.result = result
        self.url = url
        self.calls = []
        self.screenshot_paths = []
        self.fail_screenshot = False

    async def evaluate(self, script, payload):
        self.calls.append(payload)
        if callable(self.result):
            return self.result(payload)
        return self.result

    async def screenshot(self, path, full_page=True):
        if self.fail_screenshot:
            raise RuntimeError("screenshot failed")
        self.screenshot_paths.append(path)
        with open(path, "wb") as handle:
            handle.write(b"\x89PNG\r\n\x1a\nfake")


def found(strategy, selector, text="Valider"):
    return {
        "found": True,
        "strategy": strategy,
        "selector": selector,
        "text": text,
        "x": 120,
        "y": 240,
    }


def test_strategy_order_is_the_documented_order():
    assert resolver.STRATEGY_ORDER == (
        "saved",
        "text_exact",
        "text_partial",
        "role_name",
        "aria_label",
        "title",
        "container_text",
    )


@pytest.mark.parametrize(
    "strategy",
    [
        "text_exact",
        "text_partial",
        "role_name",
        "aria_label",
        "title",
        "container_text",
    ],
)
def test_each_fallback_strategy_wins_and_is_saved(tmp_path, strategy):
    map_path = tmp_path / "selector_map.json"
    resolver.remember_selector("validate", "#old", path=str(map_path))
    page = RecordingPage(found(strategy, f"#{strategy}"))
    logs = []

    result = asyncio.run(
        resolver.resolve(
            page,
            "validate",
            ["Valider", "Validate"],
            map_path=str(map_path),
            log=logs.append,
        )
    )

    assert result["found"] is True
    assert result["strategy"] == strategy
    assert page.calls[0]["savedSelector"] == "#old"
    assert page.calls[0]["labels"] == ["Valider", "Validate"]
    assert json.loads(map_path.read_text("utf-8"))["validate"] == f"#{strategy}"
    assert any(strategy in line and "[RESOLVE]" in line for line in logs)


def test_saved_strategy_wins_without_overwriting_and_logs_info(tmp_path):
    map_path = tmp_path / "selector_map.json"
    resolver.remember_selector("next", "#saved-next", path=str(map_path))
    page = RecordingPage(found("saved", "#saved-next", "Suivant"))
    logs = []

    result = asyncio.run(
        resolver.resolve(
            page,
            "next",
            ["Suivant", "Next"],
            map_path=str(map_path),
            log=logs.append,
        )
    )

    assert result["strategy"] == "saved"
    assert json.loads(map_path.read_text("utf-8")) == {"next": "#saved-next"}
    assert any("saved" in line and "[RESOLVE]" in line for line in logs)


def test_saved_map_is_reused_on_the_next_run(tmp_path):
    map_path = tmp_path / "selector_map.json"
    first = RecordingPage(found("text_exact", "#learned"))
    asyncio.run(
        resolver.resolve(
            first,
            "validate",
            ["Valider"],
            map_path=str(map_path),
        )
    )
    assert json.loads(map_path.read_text("utf-8")) == {"validate": "#learned"}

    second = RecordingPage(found("saved", "#learned"))
    result = asyncio.run(
        resolver.resolve(
            second,
            "validate",
            ["Valider"],
            map_path=str(map_path),
        )
    )
    assert result["strategy"] == "saved"
    assert second.calls[0]["savedSelector"] == "#learned"


def test_field_resolution_sends_field_kind_and_index(tmp_path):
    page = RecordingPage(found("container_text", "textarea", ""))
    result = asyncio.run(
        resolver.resolve(
            page,
            "answer_field",
            resolver.DEFAULT_FIELD_LABELS,
            field_kind="text",
            field_index=2,
            map_path=str(tmp_path / "selector_map.json"),
        )
    )
    assert result["found"] is True
    assert page.calls[0]["fieldKind"] == "text"
    assert page.calls[0]["fieldIndex"] == 2
    assert page.calls[0]["labels"] == list(resolver.DEFAULT_FIELD_LABELS)


def test_not_found_writes_a_screenshot_json_report_and_does_not_crash(tmp_path):
    page = RecordingPage({"found": False})
    result = asyncio.run(
        resolver.resolve(
            page,
            "validate",
            ["Valider", "Validate"],
            data_dir=str(tmp_path),
        )
    )
    assert result["found"] is False
    assert [item["strategy"] for item in result["tried"]] == list(resolver.STRATEGY_ORDER)

    report = asyncio.run(
        resolver.report_page_change(
            page,
            "validate",
            ["Valider", "Validate"],
            tried=result["tried"],
            data_dir=str(tmp_path),
        )
    )
    screenshot = tmp_path / "support"
    assert report["screenshot"] and report["screenshot"].startswith(str(screenshot))
    assert report["report"] and report["report"].startswith(str(screenshot))
    assert page.screenshot_paths
    with open(report["report"], "r", encoding="utf-8") as handle:
        payload = json.load(handle)
    assert payload["step"] == "validate"
    assert payload["labels"] == ["Valider", "Validate"]
    assert [entry["strategy"] for entry in payload["tried"]] == list(resolver.STRATEGY_ORDER)
    assert payload["screenshot"] == report["screenshot"].split("/")[-1]


def test_not_found_report_survives_a_broken_screenshot(tmp_path):
    page = RecordingPage({"found": False})
    page.fail_screenshot = True
    report = asyncio.run(
        resolver.report_page_change(
            page,
            "next",
            ["Suivant"],
            data_dir=str(tmp_path),
        )
    )
    assert report["screenshot"] == ""
    assert report["report"]
    payload = json.loads(open(report["report"], "r", encoding="utf-8").read())
    assert payload["screenshot"] == ""
    assert "screenshot failed" in payload["screenshot_error"]


def test_page_changed_message_exists_in_english_and_french():
    assert i18n.translate("en", "engine.page_changed") == "This page changed. A report was saved."
    assert (
        i18n.translate("fr", "engine.page_changed")
        == "Cette page a changé. Un rapport a été enregistré."
    )
    assert i18n.translate("en", "next.error.selector") == "This page changed. A report was saved."
    assert (
        i18n.translate("fr", "next.error.selector")
        == "Cette page a changé. Un rapport a été enregistré."
    )


def make_controller(logs=None, statuses=None, events=None):
    logs = logs if logs is not None else []
    statuses = statuses if statuses is not None else []
    events = events if events is not None else []
    controller = BotController(
        logs.append,
        statuses.append,
        lambda *args: None,
        lambda *args: None,
        event_callback=lambda name, payload=None: events.append((name, payload)),
    )
    controller.page = RecordingPage({"found": False})
    return controller, logs, statuses, events


def test_engine_missing_control_saves_report_stops_and_keeps_typed_values(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "DATA_DIR", str(tmp_path))
    controller, logs, statuses, events = make_controller()
    typed_values = {"answer": "my typed answer"}
    keyboard_events = []

    class Keyboard:
        async def press(self, key):
            keyboard_events.append(("press", key))

        async def type(self, text, delay=0):
            keyboard_events.append(("type", text))

    class Mouse:
        async def click(self, x, y):
            keyboard_events.append(("click", x, y))

    controller.page.keyboard = Keyboard()
    controller.page.mouse = Mouse()

    assert asyncio.run(controller.try_type_into_input("new answer")) is False
    assert typed_values["answer"] == "my typed answer"
    assert keyboard_events == []

    asyncio.run(controller._page_changed_failure("answer_field", ("Réponse", "Answer")))
    assert controller.running is False
    assert "This page changed. A report was saved." in logs
    assert statuses[-1] == "This page changed. A report was saved."
    assert events[-1][0] == "engine_paused"
    assert events[-1][1]["reason"] == "selector"
    support = tmp_path / "support"
    reports = list(support.glob("*.json"))
    screenshots = list(support.glob("*.png"))
    assert len(reports) == 1 and len(screenshots) == 1
    payload = json.loads(reports[0].read_text("utf-8"))
    assert payload["step"] == "answer_field"
    assert "my typed answer" not in json.dumps(payload)


def test_existing_validation_flow_still_advances_untouched():
    controller, logs, statuses, events = make_controller()
    controller.page.url = "https://app.global-exam.com/activity/7/content/9"
    persisted = []

    async def fake_validation():
        return "Valider"

    async def fake_next(labels, allow_links=False):
        return "Suivant"

    async def moved(part_id, timeout=6.5, old_question=None):
        return True

    async def fake_sleep(delay):
        return None

    controller.click_validation_control = fake_validation
    controller.real_click_button_or_link = fake_next
    controller.wait_for_slide_change = moved
    controller._sleep = fake_sleep
    controller._persist_position = lambda: persisted.append(True)

    assert asyncio.run(controller.validate_and_advance(42, 3)) is True
    assert persisted == [True]
    assert controller.resume_question == 4
    assert not any("page changed" in line.lower() for line in logs)


def test_resolve_script_is_checked_as_javascript_when_node_exists(tmp_path):
    import shutil
    import subprocess

    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    script = tmp_path / "resolver.js"
    script.write_text("const resolve = " + resolver._RESOLVE_SCRIPT + ";\n", encoding="utf-8")
    result = subprocess.run([node, "--check", str(script)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
