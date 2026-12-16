"""Tests for the 3.7.6 analyzer and multi-mode check backends."""

import asyncio
from pathlib import Path
from types import SimpleNamespace

from client.orbit import analyzer, multi, multi_check


PROPS = {
    "activityPagination": {"meta": {"current_question_number": 1}},
    "examQuestions": {
        "data": [
            {
                "exam_question_type_code": "MCQ",
                "exam_answers": [
                    {"name": "First <b>answer</b>", "is_right_answer": True},
                    {"content": "Second answer", "is_correct": False},
                ],
            }
        ]
    },
}

DOM_OK = {
    "url": "https://app.global-exam.com/activity/1/content/2",
    "validation": {
        "found": True,
        "visible": True,
        "enabled": True,
        "disabled": False,
        "text": "Valider",
        "selector": "button#validate",
        "count": 1,
    },
    "question_area_selector": "main form",
    "dom_options": [
        {"text": "First answer", "selector": "label:nth-of-type(1)"},
        {"text": "Second answer", "selector": "label:nth-of-type(2)"},
    ],
}


class FakePage:
    def __init__(self, result):
        self.url = "https://app.global-exam.com/activity/1/content/2"
        self.result = result
        self.evaluate_calls = []
        self.clicks = []

    async def evaluate(self, script, payload=None):
        self.evaluate_calls.append((script, payload))
        return dict(self.result)

    async def click(self, *args, **kwargs):
        self.clicks.append((args, kwargs))
        raise AssertionError("the analyzer must not click")

    async def mouse_click(self, *args, **kwargs):
        self.clicks.append((args, kwargs))
        raise AssertionError("the analyzer must not click")


def test_analyzer_reads_props_and_page_without_clicking():
    page = FakePage(DOM_OK)
    result = asyncio.run(
        analyzer.analyze_page(
            page, props=PROPS, saved_selectors={"validate": "button#saved"}
        )
    )
    assert result["ok"] is True
    assert result["question_type"] == "MCQ"
    assert result["question_number"] == 1
    assert result["options_source"] == "props"
    assert [item["text"] for item in result["options"]] == [
        "First answer",
        "Second answer",
    ]
    assert result["options"][0]["is_right"] is True
    assert result["validation"]["found"] is True
    assert result["validation"]["enabled"] is True
    assert result["validation"]["disabled"] is False
    assert result["validation"]["text"] == "Valider"
    assert result["selectors"]["saved"] == {"validate": "button#saved"}
    assert result["selectors"]["matched"]["question_area"] == "main form"
    assert result["selectors"]["matched"]["validation"] == "button#validate"
    assert result["missing"] == []
    assert len(page.evaluate_calls) == 1
    assert page.clicks == []
    assert "Valider" in page.evaluate_calls[0][1]["labels"]


def test_analyzer_falls_back_to_dom_options_and_reports_missing():
    page = FakePage(
        {
            "url": "https://app.global-exam.com/activity/1/content/2",
            "validation": {
                "found": True,
                "visible": True,
                "enabled": False,
                "disabled": True,
                "text": "Valider",
                "selector": "button#validate",
                "count": 1,
            },
            "question_area_selector": "main",
            "dom_options": [{"text": "DOM answer", "selector": "label#a"}],
        }
    )
    result = asyncio.run(
        analyzer.analyze_page(page, props=None, saved_selectors={})
    )
    assert result["ok"] is False
    assert result["question_type"] == ""
    assert result["options_source"] == "dom"
    assert result["options"][0]["text"] == "DOM answer"
    assert result["options"][0]["is_right"] is None
    assert result["validation"]["disabled"] is True
    assert "question_type" in result["missing"]
    assert "validation_disabled" in result["missing"]

    empty = asyncio.run(
        analyzer.analyze_page(
            FakePage(
                {
                    "url": "",
                    "validation": {"found": False},
                    "question_area_selector": "",
                    "dom_options": [],
                }
            ),
            props={},
            saved_selectors={},
        )
    )
    assert set(empty["missing"]) >= {
        "question_type",
        "answer_options",
        "validation_button",
    }
    report = analyzer.format_analysis_report(empty)
    assert "PAGE ANALYSIS" in report
    assert "Valider: not found" in report


def test_analyzer_sync_wrapper_runs_for_bot_without_loop():
    page = FakePage(DOM_OK)
    bot = SimpleNamespace(page=page, current_props=PROPS, loop=None)
    result = analyzer.analyze_bot_page(bot)
    assert result["ok"] is True
    assert result["question_type"] == "MCQ"
    assert page.clicks == []

    report = analyzer.format_analysis_report(result)
    assert "Question type: MCQ" in report
    assert "Valider: Valider (enabled)" in report
    assert "Missing:\n  (none)" in report


def _run_checks(tmp_path, installed, endpoints, ports, profiles=True):
    if profiles:
        for account in multi.ACCOUNTS:
            Path(multi.profile_dir(account, base=str(tmp_path))).mkdir(parents=True, exist_ok=True)
    return multi_check.run_multi_checks(
        base=str(tmp_path),
        installed=installed,
        port_checker=lambda port: port in ports,
        endpoint_getter=lambda port: endpoints.get(
            port, {"ok": False, "detail": "down", "browser": ""}
        ),
    )


def test_multi_checks_cover_browsers_profiles_ports_locks_and_endpoints(tmp_path):
    installed = [
        SimpleNamespace(name="Microsoft Edge"),
        SimpleNamespace(name="Google Chrome"),
    ]
    endpoints = {
        9222: {"ok": True, "detail": "Edg/1", "browser": "Edg/1"},
        9223: {"ok": False, "detail": "down", "browser": ""},
    }
    result = _run_checks(tmp_path, installed, endpoints, ports={9222})
    checks = {item["id"]: item for item in result["checks"]}
    assert len(result["checks"]) == 10
    assert result["ok"] is False
    assert checks["browser_1"]["ok"] is True
    assert checks["browser_2"]["ok"] is True
    assert checks["profile_1"]["ok"] is True
    assert checks["profile_2"]["ok"] is True
    assert checks["port_9222"]["ok"] is True
    assert checks["port_9222"]["detail"] == "debug endpoint"
    assert checks["port_9223"]["ok"] is True
    assert checks["port_9223"]["detail"] == "free"
    assert checks["locks_1"]["ok"] is True
    assert checks["locks_2"]["ok"] is True
    assert checks["endpoint_1"]["ok"] is True
    assert checks["endpoint_2"]["ok"] is False
    report = multi_check.format_report(result["checks"])
    assert "MULTI MODE SELF-TEST" in report
    assert "Result: FAIL" in report
    assert "[PASS] browser_1" in report
    assert "[FAIL] endpoint_2" in report


def test_multi_checks_detect_port_conflict_missing_browser_and_stale_locks(tmp_path):
    installed = [SimpleNamespace(name="Microsoft Edge")]
    endpoints = {}
    result = _run_checks(tmp_path, installed, endpoints, ports={9222, 9223})
    checks = {item["id"]: item for item in result["checks"]}
    assert checks["browser_2"]["ok"] is False
    assert checks["port_9222"]["ok"] is False
    assert checks["port_9222"]["detail"] == "conflict"
    assert checks["port_9223"]["ok"] is False
    assert checks["endpoint_1"]["ok"] is False
    assert checks["endpoint_2"]["ok"] is False

    # Missing profiles and a stale lock are reported, then repaired.
    missing = multi_check.run_multi_checks(
        base=str(tmp_path / "empty"),
        installed=installed,
        port_checker=lambda port: False,
        endpoint_getter=lambda port: {"ok": False},
    )
    checks = {item["id"]: item for item in missing["checks"]}
    assert checks["profile_1"]["ok"] is False
    assert checks["profile_2"]["ok"] is False

    profile = Path(multi.profile_dir(1, base=str(tmp_path)))
    (profile / "SingletonLock").write_text("stale")
    before = _run_checks(tmp_path, installed, endpoints, ports=set())
    assert {item["id"]: item for item in before["checks"]}["locks_1"]["ok"] is False
    repaired = multi_check.repair_multi(base=str(tmp_path))
    assert repaired["ok"] is True
    assert not (profile / "SingletonLock").exists()
    assert (profile / "SingletonCookie").exists() is False
    after = _run_checks(tmp_path, installed, endpoints, ports=set())
    assert {item["id"]: item for item in after["checks"]}["locks_1"]["ok"] is True


def test_probe_debug_endpoint_parses_version_json_and_failures():
    class Response:
        def __init__(self, payload):
            self.payload = payload

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self, limit=-1):
            return self.payload

    ok = multi_check.probe_debug_endpoint(
        9222,
        opener=lambda url, timeout=1.0: Response(
            b'{"Browser": "Chrome/130", "webSocketDebuggerUrl": "ws://x"}'
        ),
    )
    assert ok["ok"] is True
    assert ok["browser"] == "Chrome/130"

    def boom(url, timeout=1.0):
        raise OSError("refused")

    bad = multi_check.probe_debug_endpoint(9223, opener=boom)
    assert bad["ok"] is False
    assert bad["detail"] == "OSError"
