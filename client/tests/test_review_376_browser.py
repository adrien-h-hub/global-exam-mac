"""Regression tests for v3.7.6 browser automation review items 18-21."""

import asyncio
import subprocess
from types import SimpleNamespace

import pytest

from client.orbit import engine, multi, resolver


def make_controller(logs=None, statuses=None):
    return engine.BotController(
        (logs if logs is not None else []).append,
        (statuses if statuses is not None else []).append,
        lambda *args: None,
        lambda *args: None,
    )


def test_18_field_detection_is_scoped_to_question_area_and_choice_types_skip_it(monkeypatch):
    assert "questionScope" in resolver._RESOLVE_SCRIPT
    assert "chromeSelector" in resolver._RESOLVE_SCRIPT
    assert "!inChrome(el)" in resolver._RESOLVE_SCRIPT

    class Page:
        def __init__(self):
            self.script = ""

        async def evaluate(self, script, selector):
            self.script = script
            return False

    page = Page()
    assert asyncio.run(resolver.has_visible(page, "select")) is False
    assert "questionScope" in page.script or "roots" in page.script
    assert "header, nav, footer" in page.script
    assert "scope.querySelectorAll(selector)" in page.script
    assert "document.querySelectorAll(selector)).some" not in page.script

    controller = make_controller()
    controller.dismiss_cookie_popup = lambda: asyncio.sleep(0)
    controller.page = object()

    async def wait_options(*args, **kwargs):
        return True

    async def click(text):
        return True

    async def selected_state(ans):
        return True

    async def selected_count():
        return 1

    controller.wait_for_answer_options = wait_options
    controller.real_click_word_on_screen = click
    controller.answer_selected_state = selected_state
    controller.selected_answer_count = selected_count
    calls = []

    async def fake_has_visible(page_arg, kind):
        calls.append(kind)
        return False

    monkeypatch.setattr(engine.resolver, "has_visible", fake_has_visible)
    question = {
        "exam_question_type_code": "SINGLE_CHOICE",
        "exam_answers": [{"id": 1, "name": "A", "is_right_answer": True}],
    }
    assert asyncio.run(controller.solve_question(question)) is True
    assert calls == []

    field_question = {
        "exam_question_type_code": "OPEN_TEXT",
        "exam_answers": [{"id": 1, "name": "A", "is_right_answer": True}],
    }
    assert asyncio.run(controller.solve_question(field_question)) is True
    assert calls == ["select", "text"]


def test_19_text_click_is_scoped_to_answer_options_and_checks_are_not_word_split():
    controller = make_controller()
    captured = []

    class Mouse:
        def __init__(self):
            self.moves = []
            self.downs = 0
            self.ups = 0

        async def move(self, x, y):
            self.moves.append((x, y))

        async def down(self):
            self.downs += 1

        async def up(self):
            self.ups += 1

    mouse = Mouse()

    class Page:
        async def evaluate(self, script, word):
            captured.append((script, word))
            return {"x": 12.0, "y": 34.0, "container": True}

    controller.page = Page()
    controller.page.mouse = mouse
    assert asyncio.run(controller.real_click_word_on_screen("Option A")) is True
    script, word = captured[0]
    assert word == "Option A"
    assert "chromeSelector" in script
    assert "optionCandidates" in script
    assert "container: true" in script
    assert "document.querySelectorAll('#app *')" not in script
    assert "const clickTarget = best.el" in script
    assert mouse.downs == 1 and mouse.ups == 1 and len(mouse.moves) == 1

    calls = []
    checkbox_controller = make_controller()

    async def fake_click(text):
        calls.append(text)
        return False

    async def fake_option(ans, total, q_idx=0):
        return True

    async def fake_ensure(ans, total, q_idx=0):
        return True

    async def fake_selected_count():
        return 1

    checkbox_controller.dismiss_cookie_popup = lambda: asyncio.sleep(0)
    checkbox_controller.real_click_word_on_screen = fake_click
    checkbox_controller.click_image_or_indexed_option = fake_option
    checkbox_controller.ensure_answer_selected = fake_ensure
    checkbox_controller.selected_answer_count = fake_selected_count
    checkbox_controller.wait_for_answer_options = lambda *a, **k: asyncio.sleep(0, True)
    checkbox_controller.try_open_blank_slot = lambda *a, **k: asyncio.sleep(0, False)
    checkbox_question = {
        "exam_question_type_code": "MULTIPLE_CHOICE",
        "exam_answers": [
            {"id": 1, "name": "Alpha beta", "is_right_answer": True},
        ],
    }
    assert asyncio.run(checkbox_controller.solve_question(checkbox_question)) is True
    assert calls == ["Alpha beta"]


def test_20_cdp_attach_retries_while_browser_is_alive_and_selects_matching_page(monkeypatch):
    login = "https://auth.global-exam.com/login"
    blank = SimpleNamespace(url="about:blank", title="")
    login_page = SimpleNamespace(url=login, title="Login")
    other = SimpleNamespace(url="https://example.test/other", title="Other")
    assert engine.select_browser_page([blank, login_page, other], login) is login_page
    assert engine.select_browser_page([blank, other], login) is other
    assert engine.select_browser_page([], login) is None

    controller = make_controller()
    controller.cdp_port = 9223
    sleeps = []

    async def fake_sleep(delay):
        sleeps.append(delay)

    controller._sleep = fake_sleep
    context = SimpleNamespace(pages=[blank, login_page])
    attempts = []

    class Chromium:
        async def connect_over_cdp(self, endpoint, timeout):
            attempts.append((endpoint, timeout))
            if len(attempts) < 3:
                raise RuntimeError("connection refused")
            return SimpleNamespace(contexts=[context])

    playwright = SimpleNamespace(chromium=Chromium())
    got_context, browser = asyncio.run(
        controller._launch_browser_context(playwright, [])
    )
    assert got_context is context and browser is not None
    assert len(attempts) == 3
    assert attempts[0][0] == "http://127.0.0.1:9223"
    assert len(sleeps) == 2

    # Timeout while the process is alive is transient, not a fatal launch stop.
    monkeypatch.setattr(engine, "CDP_ATTACH_TIMEOUT", 0.0)
    timeout_controller = make_controller()
    timeout_controller.cdp_port = 9223
    timeout_controller.browser_process = SimpleNamespace(poll=lambda: None)
    timeout_controller._sleep = fake_sleep

    class AlwaysFail:
        async def connect_over_cdp(self, endpoint, timeout):
            raise RuntimeError("connection refused")

    with pytest.raises(RuntimeError) as error:
        asyncio.run(
            timeout_controller._launch_browser_context(
                SimpleNamespace(chromium=AlwaysFail()), []
            )
        )
    assert "CDP endpoint" in str(error.value)
    assert engine.engine_error_is_transient(str(error.value)) is True

    # A dead browser process is not retried as transient.
    dead_controller = make_controller()
    dead_controller.cdp_port = 9223
    dead_controller.browser_process = SimpleNamespace(poll=lambda: 1)
    dead_controller._sleep = fake_sleep
    assert asyncio.run(
        dead_controller._launch_browser_context(
            SimpleNamespace(chromium=AlwaysFail()), []
        )
    ) == (None, None)


def test_21_windows_multi_launch_is_visible_polled_and_checks_ports(monkeypatch, tmp_path):
    monkeypatch.setattr(multi.config, "DATA_DIR", str(tmp_path))
    kwargs_windows = multi.visible_browser_kwargs(is_windows=True)
    assert kwargs_windows["stdin"] == subprocess.DEVNULL
    assert kwargs_windows["stdout"] == subprocess.DEVNULL
    assert kwargs_windows["stderr"] == subprocess.DEVNULL
    assert kwargs_windows["close_fds"] is True
    assert "startupinfo" not in kwargs_windows
    assert not (kwargs_windows["creationflags"] & getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000))
    kwargs_posix = multi.visible_browser_kwargs(is_windows=False)
    assert kwargs_posix["start_new_session"] is True
    assert "creationflags" not in kwargs_posix

    spawned = []
    processes = []

    class Process:
        def __init__(self):
            self.terminated = False

        def poll(self):
            return None

        def terminate(self):
            self.terminated = True

    def fake_popen(command, **kwargs):
        spawned.append((command, kwargs))
        process = Process()
        processes.append(process)
        return process

    result = multi.launch_login_browser(
        1,
        "Google Chrome",
        base=tmp_path,
        popen=fake_popen,
        is_windows=True,
        is_mac=False,
        port_checker=lambda port: True,
        endpoint_ready=lambda port: True,
    )
    command, kwargs = spawned[0]
    assert any("--remote-debugging-port=9222" in part for part in command)
    assert "startupinfo" not in kwargs
    assert not (kwargs["creationflags"] & getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000))
    assert kwargs["stdin"] == subprocess.DEVNULL
    assert kwargs["stdout"] == subprocess.DEVNULL
    assert kwargs["stderr"] == subprocess.DEVNULL
    assert kwargs["close_fds"] is True
    assert result.process is processes[0]
    assert result.port == 9222

    # Port conflict is refused before spawning anything.
    with pytest.raises(RuntimeError) as busy:
        multi.launch_login_browser(
            1,
            "Google Chrome",
            base=tmp_path,
            popen=fake_popen,
            is_windows=True,
            is_mac=False,
            port_checker=lambda port: False,
        )
    assert "9222" in str(busy.value)
    assert len(spawned) == 1

    # Process alive but endpoint never answers: terminate and fail clearly.
    now = [0.0]

    def fake_clock():
        return now[0]

    def fake_sleep(seconds):
        now[0] += seconds

    failed = []
    with pytest.raises(RuntimeError) as timeout_error:
        multi.launch_login_browser(
            1,
            "Google Chrome",
            base=tmp_path,
            popen=lambda command, **kwargs: failed.append(True) or Process(),
            is_windows=True,
            is_mac=False,
            ready_timeout=0.4,
            poll_interval=0.2,
            clock=fake_clock,
            sleep=fake_sleep,
            endpoint_ready=lambda port: False,
            port_checker=lambda port: True,
        )
    assert "did not open debug port 9222" in str(timeout_error.value)
    assert failed == [True]

    # Endpoint answers on the second poll, so the launch is reported ready.
    checks = iter([False, True])
    now[0] = 0.0
    ready = multi.launch_login_browser(
        2,
        "Microsoft Edge",
        base=tmp_path,
        popen=lambda command, **kwargs: Process(),
        is_windows=True,
        is_mac=False,
        ready_timeout=1.0,
        poll_interval=0.1,
        clock=fake_clock,
        sleep=fake_sleep,
        endpoint_ready=lambda port: next(checks),
        port_checker=lambda port: True,
    )
    assert ready.port == 9223
    assert now[0] > 0

    monkeypatch.setattr(multi, "port_available", lambda port: int(port) != 9223)
    assert multi.check_debug_ports() == {9222: True, 9223: False}
