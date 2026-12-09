import os

import pytest

from client.orbit import engine


def make_app(root, name, executable=None):
    bundle = root / f"{name}.app"
    if executable:
        target = bundle / "Contents" / "MacOS" / executable
        target.parent.mkdir(parents=True)
        target.write_text("#!/bin/sh\n")
    else:
        bundle.mkdir(parents=True)
    return bundle


def test_candidate_order_is_chrome_edge_brave():
    names = [candidate.name for candidate in engine.mac_browser_candidates("/Applications")]
    assert names == ["Google Chrome", "Microsoft Edge", "Brave Browser"]
    assert all(candidate.app_path.startswith("/Applications/") for candidate in engine.mac_browser_candidates("/Applications"))


def test_detects_each_installed_browser(tmp_path):
    for name, executable in (
        ("Google Chrome", None),
        ("Microsoft Edge", None),
        ("Brave Browser", "Brave Browser"),
    ):
        make_app(tmp_path, name, executable)
    installed = engine.detect_installed_browsers(
        candidates=engine.mac_browser_candidates(str(tmp_path))
    )
    assert [candidate.name for candidate in installed] == [
        "Google Chrome",
        "Microsoft Edge",
        "Brave Browser",
    ]


def test_detection_skips_absent_browsers(tmp_path):
    make_app(tmp_path, "Microsoft Edge")
    installed = engine.detect_installed_browsers(
        candidates=engine.mac_browser_candidates(str(tmp_path))
    )
    assert [candidate.name for candidate in installed] == ["Microsoft Edge"]


def test_brave_without_its_binary_is_not_offered(tmp_path):
    (tmp_path / "Brave Browser.app").mkdir()
    installed = engine.detect_installed_browsers(
        candidates=engine.mac_browser_candidates(str(tmp_path))
    )
    assert installed == []


def test_chromium_cache_dirs_on_mac_and_linux():
    assert engine.chromium_cache_dirs(environ={}, home="/home/u", is_mac=True) == [
        "/home/u/Library/Caches/ms-playwright"
    ]
    assert engine.chromium_cache_dirs(environ={}, home="/home/u", is_mac=False) == [
        "/home/u/.cache/ms-playwright"
    ]


def test_chromium_cache_dir_honours_playwright_override():
    assert engine.chromium_cache_dirs(
        environ={"PLAYWRIGHT_BROWSERS_PATH": "/custom/browsers"}, home="/home/u", is_mac=True
    ) == ["/custom/browsers"]
    local = engine.chromium_cache_dirs(
        environ={"PLAYWRIGHT_BROWSERS_PATH": "0"}, home="/home/u", is_mac=True
    )
    assert local and local[0].endswith(".local-browsers")


@pytest.mark.parametrize(
    "entries, expected",
    [
        (["chromium-1091"], True),
        (["chromium_headless_shell-1091"], True),
        (["firefox-1400", "webkit-1900"], False),
        ([], False),
    ],
)
def test_playwright_chromium_installed(entries, expected):
    assert (
        engine.playwright_chromium_installed(
            directories=["/cache"], listdir=lambda path: entries, isdir=lambda path: True
        )
        is expected
    )


def test_playwright_chromium_installed_ignores_unreadable_caches():
    def boom(path):
        raise OSError("permission denied")

    assert engine.playwright_chromium_installed(directories=["/cache"], listdir=boom) is False


def test_playwright_chromium_installed_requires_a_directory():
    assert (
        engine.playwright_chromium_installed(
            directories=["/cache"], listdir=lambda path: ["chromium-1"], isdir=lambda path: False
        )
        is False
    )


def test_status_message_prefers_a_real_browser():
    candidates = engine.mac_browser_candidates("/Applications")[:1]
    assert engine.browser_status_message(candidates, False) == "Browser detected: Google Chrome"
    assert engine.browser_status_message([], True) == "Chromium engine installed"
    assert "No compatible browser" in engine.browser_status_message([], False)


def test_launch_plan_tries_installed_browsers_first():
    candidates = engine.mac_browser_candidates("/Applications")
    plan = engine.build_launch_plan("/profile", ["--flag"], candidates, chromium_ready=True)
    labels = [label for label, _options, _persistent in plan]
    assert labels[0].startswith("Google Chrome")
    assert labels[-1] == "Playwright Chromium (clean)"
    assert all(persistent for _label, _options, persistent in plan[:-1])
    assert plan[0][1]["channel"] == "chrome"
    assert plan[0][1]["user_data_dir"] == "/profile"
    assert plan[-1][1].get("user_data_dir") is None


def test_launch_plan_uses_executable_path_for_brave():
    brave = engine.mac_browser_candidates("/Applications")[2]
    plan = engine.build_launch_plan("/profile", [], [brave], chromium_ready=False)
    assert "channel" not in plan[0][1]
    assert plan[0][1]["executable_path"] == "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser"


def test_launch_plan_is_empty_without_any_browser():
    assert engine.build_launch_plan("/profile", [], [], chromium_ready=False) == []


def test_install_chromium_runs_the_driver(monkeypatch, completed):
    calls = []
    monkeypatch.setattr(engine, "playwright_driver_command", lambda: ["/node", "/cli.js"])

    def runner(argv, **kwargs):
        calls.append(argv)
        return completed()

    messages = []
    assert engine.install_playwright_chromium(messages.append, runner=runner) is True
    assert calls == [["/node", "/cli.js", "install", "chromium"]]
    assert any("Chromium" in message for message in messages)


def test_install_chromium_reports_a_failure(monkeypatch, completed):
    monkeypatch.setattr(engine, "playwright_driver_command", lambda: ["/node", "/cli.js"])

    def runner(argv, **kwargs):
        return completed(returncode=1, stderr="network unreachable\nretry later\n")

    messages = []
    assert engine.install_playwright_chromium(messages.append, runner=runner) is False
    joined = " ".join(messages)
    assert "failed" in joined
    assert "retry later" in joined


def test_install_chromium_without_a_driver_logs_a_hint(monkeypatch):
    monkeypatch.setattr(engine, "playwright_driver_command", lambda: None)
    messages = []
    assert engine.install_playwright_chromium(messages.append) is False
    assert "python -m playwright install chromium" in " ".join(messages)


def test_install_chromium_survives_an_os_error(monkeypatch):
    monkeypatch.setattr(engine, "playwright_driver_command", lambda: ["/node", "/cli.js"])

    def runner(argv, **kwargs):
        raise OSError("node vanished")

    messages = []
    assert engine.install_playwright_chromium(messages.append, runner=runner) is False
    assert "impossible" in " ".join(messages)


def test_ensure_browser_does_not_install_when_a_browser_exists(monkeypatch):
    monkeypatch.setattr(engine, "detect_installed_browsers", lambda: ["chrome"])
    monkeypatch.setattr(engine, "playwright_chromium_installed", lambda: False)
    installed_calls = []
    monkeypatch.setattr(
        engine, "install_playwright_chromium", lambda log: installed_calls.append(log)
    )
    installed, chromium = engine.ensure_browser(lambda line: None, is_mac=True)
    assert installed == ["chrome"]
    assert installed_calls == []
    assert chromium is False


def test_ensure_browser_bootstraps_chromium_on_first_run(monkeypatch):
    monkeypatch.setattr(engine, "detect_installed_browsers", lambda: [])
    readiness = iter([False, True])
    monkeypatch.setattr(engine, "playwright_chromium_installed", lambda: next(readiness))
    installed_calls = []
    monkeypatch.setattr(
        engine, "install_playwright_chromium", lambda log: installed_calls.append(log) or True
    )
    statuses = []
    installed, chromium = engine.ensure_browser(
        lambda line: None, statuses.append, is_mac=True
    )
    assert installed == []
    assert chromium is True
    assert len(installed_calls) == 1
    assert statuses == ["Installing Chromium..."]


def test_ensure_browser_reports_when_install_fails(monkeypatch):
    monkeypatch.setattr(engine, "detect_installed_browsers", lambda: [])
    monkeypatch.setattr(engine, "playwright_chromium_installed", lambda: False)
    monkeypatch.setattr(engine, "install_playwright_chromium", lambda log: False)
    installed, chromium = engine.ensure_browser(lambda line: None, is_mac=True)
    assert (installed, chromium) == ([], False)


def test_clear_singleton_locks_removes_dangling_symlinks(tmp_path):
    lock = tmp_path / "SingletonLock"
    os.symlink("some-other-host-999999", str(lock))
    removed = engine.clear_singleton_locks(str(tmp_path))
    assert "SingletonLock" in removed
    assert not os.path.lexists(lock)


def test_clear_singleton_locks_keeps_a_live_owner(tmp_path):
    import socket

    lock = tmp_path / "SingletonLock"
    os.symlink(f"{socket.gethostname()}-{os.getpid()}", str(lock))
    removed = engine.clear_singleton_locks(str(tmp_path))
    assert "SingletonLock" not in removed
    assert os.path.lexists(lock)


def test_clear_singleton_locks_removes_plain_files(tmp_path):
    (tmp_path / "lockfile").write_text("stale")
    assert engine.clear_singleton_locks(str(tmp_path)) == ["lockfile"]
    assert not (tmp_path / "lockfile").exists()


def test_clear_singleton_locks_on_a_clean_profile(tmp_path):
    assert engine.clear_singleton_locks(str(tmp_path)) == []


def test_browser_candidate_repr_and_executable_path():
    brave = engine.mac_browser_candidates("/Applications")[2]
    assert "Brave Browser" in repr(brave)
    assert engine.mac_browser_candidates("/Applications")[0].executable_path is None


def test_clean_text_strips_tags_and_normalises_spaces():
    controller = engine.BotController(*(lambda *a, **k: None,) * 4)
    assert controller.clean_text("<p>Hello\u00a0  <b>world</b></p>") == "Hello world"
    assert controller.clean_text(None) == ""


@pytest.mark.parametrize(
    "value, expected",
    [(True, True), (1, True), ("true", True), ("True", True), (False, False), (0, False), (None, False)],
)
def test_is_right_flag(value, expected):
    assert engine.BotController.is_right_flag({"is_right_answer": value}) is expected


def test_extract_image_slug_from_html_and_dicts():
    controller = engine.BotController(*(lambda *a, **k: None,) * 4)
    assert controller.extract_image_slug({"name": '<img src="https://cdn/x/answer-1.png">'}) == "answer-1.png"
    assert controller.extract_image_slug({"image": {"url": "https://cdn/y/pic.jpg"}}) == "pic.jpg"
    assert controller.extract_image_slug({"text": "no image"}) is None


def test_extract_answer_objects_prefers_right_answers():
    controller = engine.BotController(*(lambda *a, **k: None,) * 4)
    question = {
        "exam_answers": [
            {"id": 1, "name": "wrong", "is_right_answer": False},
            {"id": 2, "name": "right", "is_right_answer": True},
        ]
    }
    answers = controller.extract_answer_objects(question)
    assert [answer["text"] for answer in answers] == ["right"]


def test_extract_answer_objects_sabotage_picks_a_wrong_answer():
    controller = engine.BotController(*(lambda *a, **k: None,) * 4)
    question = {
        "exam_answers": [
            {"id": 1, "name": "wrong", "is_right_answer": False},
            {"id": 2, "name": "right", "is_right_answer": True},
        ]
    }
    answers = controller.extract_answer_objects(question, sabotage=True)
    assert [answer["text"] for answer in answers] == ["wrong"]


def test_build_sabotage_set_matches_the_accuracy_target():
    import random

    random.seed(7)
    controller = engine.BotController(*(lambda *a, **k: None,) * 4)
    controller.target_accuracy = 100
    assert controller.build_sabotage_set(10) == set()
    controller.target_accuracy = 80
    chosen = controller.build_sabotage_set(10)
    assert len(chosen) == 2
    assert chosen <= set(range(1, 11))


def test_build_sabotage_set_is_bounded():
    import random

    random.seed(1)
    controller = engine.BotController(*(lambda *a, **k: None,) * 4)
    controller.target_accuracy = 0
    assert controller.build_sabotage_set(5) == {1, 2, 3, 4, 5}


def test_ensure_browser_detects_installed_browsers_on_windows(monkeypatch):
    monkeypatch.setattr(engine, "detect_installed_browsers", lambda: ["chrome"])
    monkeypatch.setattr(engine, "playwright_chromium_installed", lambda: False)

    def should_not_install(log):
        raise AssertionError("Chromium must not be downloaded when Chrome exists")

    monkeypatch.setattr(engine, "install_playwright_chromium", should_not_install)
    installed, chromium = engine.ensure_browser(lambda line: None, is_mac=False)
    assert installed == ["chrome"]
    assert chromium is False
