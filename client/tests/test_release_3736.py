"""Tests for 3.7.36: second-copy message, old saved batch, Chrome fallback."""

import asyncio
from pathlib import Path
from types import SimpleNamespace

from client import app
from client.orbit import engine, i18n, state
from client.tests.test_engine_recovery import make_controller

ROOT = Path(__file__).resolve().parents[2]
ACTIVITY_101_URL = "https://general.global-exam.com/activity/101/content/1"
RESULT_101_URL = "https://general.global-exam.com/activity/101/result"


def test_release_3736_docs_and_kept_fixes():
    version = (ROOT / "client" / "VERSION").read_text(encoding="utf-8").strip()
    assert version == "3.7.37"
    notes = (ROOT / "RELEASE_NOTES.md").read_text(encoding="utf-8")
    assert "## 3.7.36" in notes
    section = notes.split("## 3.7.36", 1)[1].split("\n## ", 1)[0]
    assert "### Français" in section
    assert "### English" in section
    assert "Global-Exam-Bot-3.7.36-windows-x64.zip" in section
    assert "Global-Exam-Bot-3.7.36-macOS.dmg" in section
    assert "3.7.35" in section
    assert "3.7.26" in section
    assert "## 3.7.35" in notes
    security = (ROOT / "SECURITY.md").read_text(encoding="utf-8")
    assert "Current release: 3.7.37" in security
    for name in ("README.md", "README.fr.md", "CONTRACTS.md", "requirements.txt"):
        text = (ROOT / name).read_text(encoding="utf-8")
        assert "3.7.37" in text
        assert "3.7.20" not in text
    migrations = list((ROOT / "supabase" / "migrations").glob("*.sql"))
    assert not any("3736" in item.name for item in migrations)


def test_second_copy_shows_a_clear_message_in_the_app(capsys, monkeypatch):
    shown = []

    class BusyLock:
        def acquire(self):
            return False

        def release(self):
            raise AssertionError("a lock that was not taken must not be released")

    monkeypatch.setattr(app.keepalive, "SingleInstanceLock", lambda: BusyLock())
    monkeypatch.setattr(
        app, "show_info", lambda message, title=None: shown.append((title, message))
    )
    assert app.main([]) == 0
    output = capsys.readouterr().out
    assert "Global Exam Bot" in output
    assert "already running" in output.lower()
    assert shown == [
        (
            i18n.t("keepalive.already_running.title"),
            i18n.t("keepalive.already_running.body"),
        )
    ]
    for lang in ("en", "fr"):
        title = i18n.translate(lang, "keepalive.already_running.title")
        body = i18n.translate(lang, "keepalive.already_running.body")
        log = i18n.translate(lang, "keepalive.log.already_running")
        assert "Global Exam Bot" in title
        assert "Global Exam Bot" in body
        assert "Global Exam Bot" in log
        assert "OrbitAutoPilot" not in log
    source = (ROOT / "client" / "app.py").read_text(encoding="utf-8")
    assert "def show_info(message, title=None)" in source
    assert "tk_messagebox.showinfo" in source
    assert "MessageBoxW" in source
    start = source.index("lock = keepalive.SingleInstanceLock()")
    block = source[start : start + 520]
    assert "show_info(" in block
    assert "keepalive.already_running.body" in block


def test_old_saved_batch_reopens_the_next_activity(monkeypatch):
    """A 3.7.26 batch (no visited list) skips the finished activity and moves on."""
    from client.tests.test_release_3735 import (
        FakeSite,
        EngineSitePage,
        _run_engine,
        _wire_engine,
    )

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
        "batch_id": "legacy-batch",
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

    # Activity 101 was already counted: it is skipped, activity 102 opens.
    assert site.opened[0] == (("101",), ())
    assert site.visited == [102]
    assert site.solve_calls == [
        ("https://general.global-exam.com/activity/102/content/1", False)
    ]


def test_chrome_fallback_launch_plan_is_supported(tmp_path):
    """Installed Google Chrome runs without Playwright Chromium, as on Thomas's PC."""
    chrome_exe = tmp_path / "Google" / "Chrome" / "Application" / "chrome.exe"
    chrome_exe.parent.mkdir(parents=True)
    chrome_exe.write_text("", encoding="utf-8")
    chrome = engine.BrowserCandidate("Google Chrome", str(chrome_exe), "path", None)
    plan = engine.build_launch_plan(
        r"C:\profile", ["--flag"], [chrome], chromium_ready=False, headless=True
    )
    assert [label for label, _o, _p in plan] == ["Google Chrome (persistent)"]
    options = plan[0][1]
    assert options["executable_path"] == str(chrome_exe)
    assert options["user_data_dir"] == r"C:\profile"
    assert options["headless"] is True
    assert options["timeout"] == 15000
    # With Chromium ready, a visible window still tries Chrome first.
    plan2 = engine.build_launch_plan(
        r"C:\profile", [], [chrome], chromium_ready=True, headless=False
    )
    labels2 = [label for label, _o, _p in plan2]
    assert labels2[0] == "Google Chrome (persistent)"
    assert labels2[-1] == "Playwright Chromium (clean)"


def test_legacy_batch_file_loads_and_seeds_the_skip_list(tmp_path):
    path = tmp_path / "batch.json"
    assert state.save_batch(
        str(path),
        5,
        1,
        url=ACTIVITY_101_URL,
        last_result=RESULT_101_URL,
        batch_id="legacy-batch",
    ) is True
    saved = state.load_batch(str(path))
    assert saved["completed"] == 1 and saved["target"] == 5
    assert saved["last_result"] == RESULT_101_URL
    assert "visited" not in saved
    controller = make_controller()
    controller._seed_batch_activity_skips(saved)
    assert controller._batch_skip_ids == {"101"}


def test_engine_launches_installed_chrome_when_chromium_is_missing(monkeypatch, tmp_path):
    """The engine really opens the Chrome (persistent) path when Chromium is absent."""
    chrome = engine.BrowserCandidate(
        "Google Chrome", r"C:\Chrome\Application\chrome.exe", "path", None
    )
    monkeypatch.setattr(
        engine, "ensure_browser", lambda log, status=None: ([chrome], False)
    )
    monkeypatch.setattr(engine, "restrict_permissions", lambda path, mode: None)
    context = SimpleNamespace(pages=[])
    calls = []

    class FakeChromium:
        async def launch_persistent_context(self, **options):
            calls.append(options)
            return context

        async def launch(self, **options):
            raise AssertionError("Plain Chromium must not be used when Chrome exists")

    logs = []
    controller = make_controller(logs=logs)
    controller.profile_dir = str(tmp_path / "profile")
    controller.headless = True
    playwright = SimpleNamespace(chromium=FakeChromium())

    got_context, browser = asyncio.run(
        controller._launch_browser_context(playwright, ["--flag"])
    )

    assert got_context is context and browser is None
    assert calls and calls[0]["executable_path"] == r"C:\Chrome\Application\chrome.exe"
    assert calls[0]["user_data_dir"] == str(tmp_path / "profile")
    assert calls[0]["headless"] is True
    assert "--flag" in calls[0]["args"]
    assert any("Launching Google Chrome (persistent)" in line for line in logs)
