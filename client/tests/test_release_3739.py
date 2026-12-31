"""Tests for 3.7.39: activity recovery reloads the parcours and Farm survives a reconnect."""

import asyncio
from pathlib import Path

from client import app
from client.orbit import engine, globalexam, i18n, state
from client.tests.test_engine_recovery import make_controller

ROOT = Path(__file__).resolve().parents[2]
LEVELS_URL = globalexam.LEVELS_URL
HOME_URL = "https://www.global-exam.com/"
ACTIVITY_URL = "https://general.global-exam.com/activity/101/content/1"


def test_release_3739_docs_and_kept_fixes():
    version = (ROOT / "client" / "VERSION").read_text(encoding="utf-8").strip()
    assert version == "3.7.41"
    notes = (ROOT / "RELEASE_NOTES.md").read_text(encoding="utf-8")
    assert "## 3.7.39" in notes
    section = notes.split("## 3.7.39", 1)[1].split("\n## ", 1)[0]
    assert "### Français" in section
    assert "### English" in section
    assert "Global-Exam-Bot-3.7.39-windows-x64.zip" in section
    assert "Global-Exam-Bot-3.7.39-macOS.dmg" in section
    assert "3.7.38" in section
    for old in ("## 3.7.38", "## 3.7.37", "## 3.7.36", "## 3.7.35"):
        assert old in notes
    security = (ROOT / "SECURITY.md").read_text(encoding="utf-8")
    assert "Current release: 3.7.41" in security
    for name in ("README.md", "README.fr.md", "CONTRACTS.md", "requirements.txt"):
        text = (ROOT / name).read_text(encoding="utf-8")
        assert "3.7.41" in text
    migrations = list((ROOT / "supabase" / "migrations").glob("*.sql"))
    assert not any("3739" in item.name for item in migrations)


class RetryPage:
    def __init__(self, url=HOME_URL):
        self.url = url
        self.reloads = 0
        self.gotos = []

    async def reload(self, **_kwargs):
        self.reloads += 1

    async def goto(self, url, **_kwargs):
        self.gotos.append(url)
        self.url = url

    async def evaluate(self, script, payload=None):
        return None


def _fake_recovery_env(monkeypatch, controller, page, sleeps):
    async def fake_dismiss(*args, **kwargs):
        return False

    async def fake_looks_logged_out(_page):
        return False

    async def fake_sleep(delay):
        sleeps.append(delay)

    controller.page = page
    controller._sleep = fake_sleep
    monkeypatch.setattr(globalexam, "dismiss_unknown_popup", fake_dismiss)
    monkeypatch.setattr(globalexam, "looks_logged_out", fake_looks_logged_out)


def test_retry_reloads_the_levels_page_before_trying_again(monkeypatch):
    logs, statuses, events, sleeps, attempts = [], [], [], [], []
    controller = make_controller(logs=logs, statuses=statuses, events=events)
    page = RetryPage(LEVELS_URL)
    _fake_recovery_env(monkeypatch, controller, page, sleeps)

    async def fake_ensure():
        attempts.append(True)
        return len(attempts) >= 3

    controller._ensure_activity_page = fake_ensure
    assert asyncio.run(controller._ensure_activity_page_with_retry(attempts=4)) is True
    assert len(attempts) == 3
    # A levels page with a bad JSON or blank body is reloaded, not reused.
    assert page.reloads == 2
    assert page.gotos == []
    assert sleeps == [engine.RECOVERY_WAIT_SECONDS, engine.RECOVERY_WAIT_SECONDS * 2]
    assert any(
        i18n.t("engine.activity_reload_retry", url=LEVELS_URL) == line
        for line in logs
    )
    assert not any("[BATCH STOP]" in line for line in logs)


def test_retry_goes_back_to_the_parcours_from_another_page(monkeypatch):
    logs, statuses, events, sleeps, attempts = [], [], [], [], []
    controller = make_controller(logs=logs, statuses=statuses, events=events)
    page = RetryPage("https://www.global-exam.com/some-other-page")
    _fake_recovery_env(monkeypatch, controller, page, sleeps)

    async def fake_ensure():
        attempts.append(True)
        return len(attempts) >= 2

    controller._ensure_activity_page = fake_ensure
    assert asyncio.run(controller._ensure_activity_page_with_retry(attempts=3)) is True
    assert page.gotos == [LEVELS_URL]
    assert len(attempts) == 2


def test_pause_stops_the_activity_recovery_at_once(monkeypatch):
    logs, statuses, events, sleeps, attempts = [], [], [], [], []
    controller = make_controller(logs=logs, statuses=statuses, events=events)
    page = RetryPage(LEVELS_URL)
    _fake_recovery_env(monkeypatch, controller, page, sleeps)

    async def fake_ensure():
        attempts.append(True)
        return False

    async def paused_sleep(delay):
        sleeps.append(delay)
        return False

    controller._ensure_activity_page = fake_ensure
    controller._sleep = paused_sleep
    assert asyncio.run(controller._ensure_activity_page_with_retry(attempts=5)) is False
    assert len(attempts) == 1
    assert page.reloads == 0


def test_translated_reload_line_exists_in_both_languages():
    en = i18n.CATALOG["en"]["engine.activity_reload_retry"]
    fr = i18n.CATALOG["fr"]["engine.activity_reload_retry"]
    assert "{url}" in en and "{url}" in fr
    assert "RECOVERY" in en and "RECOVERY" in fr


class FarmBot:
    def __init__(self):
        self.running = False
        self.browser_ready = True
        self.target_activities = 25
        self.completed_activities = 24
        self.auto_chain = False
        self.farm_activity_target = 25
        self.farm_score_target = 0.0
        self.farm_time_target_seconds = 1800

    def set_rhythm(self, name):
        return name

    def clear_farm_target(self):
        self.farm_activity_target = 0
        self.farm_score_target = 0.0
        self.farm_time_target_seconds = 0


class FarmDashboard:
    _closed = False
    _preflight_running = False
    _start_when_ready = False
    countdown_active = False
    _batch_paused_recorded = False
    _farm_start_requested = False
    _farm_active = True
    settings = state.normalise_settings({"activities": 5})
    rhythm_name = "normal"
    start_bot = app.GlobalExamDashboard.start_bot
    _start_batch_now = app.GlobalExamDashboard._start_batch_now
    _clear_engine_failure = app.GlobalExamDashboard._clear_engine_failure
    _normal_activity_target = app.GlobalExamDashboard._normal_activity_target
    _restore_normal_activity_target = app.GlobalExamDashboard._restore_normal_activity_target
    _clear_farm_batch = app.GlobalExamDashboard._clear_farm_batch
    _planner_enabled = lambda self: False

    def __init__(self):
        self.bot = FarmBot()
        self.preflights = []
        self.logs = []

    def append_log(self, message):
        self.logs.append(message)

    def update_status(self, message):
        pass

    def set_badge(self, *args):
        pass

    def _sync_action_buttons(self):
        pass

    def _refresh_next_step(self):
        pass

    def _begin_preflight(self):
        self.preflights.append(True)

    def _tick_timer(self):
        pass

    def _tr(self, key, **kwargs):
        return app.i18n.t(key, **kwargs)


def test_farm_limits_survive_a_resume_after_reconnect():
    dashboard = FarmDashboard()
    dashboard.start_bot()
    assert dashboard.preflights == [True]
    assert dashboard.bot.farm_activity_target == 25
    assert dashboard.bot.farm_time_target_seconds == 1800
    assert dashboard.bot.target_activities == 25
    assert dashboard._farm_active is True

    dashboard._start_batch_now()
    assert dashboard.bot.running is True
    assert dashboard.bot.farm_activity_target == 25
    assert dashboard.bot.farm_score_target == 0.0
    assert dashboard.bot.farm_time_target_seconds == 1800
    assert dashboard.bot.target_activities == 25
    assert dashboard._farm_active is True


def test_normal_start_still_clears_the_farm_limits():
    dashboard = FarmDashboard()
    dashboard._farm_active = False
    dashboard.bot.target_activities = 1
    dashboard.start_bot()
    assert dashboard.bot.farm_activity_target == 0
    assert dashboard.bot.farm_time_target_seconds == 0
    assert dashboard.bot.target_activities == 5
    dashboard.bot.running = False
    dashboard._start_batch_now()
    assert dashboard.bot.target_activities == 5
    assert dashboard.bot.farm_activity_target == 0


def test_release_3739_fixes_are_wired():
    source = (ROOT / "client" / "orbit" / "engine.py").read_text(encoding="utf-8")
    assert "async def _recover_activity_page_for_retry" in source
    assert "await self._recover_activity_page_for_retry()" in source
    assert "if globalexam.is_levels_page(url):" in source
    assert "if waited is False or self.shutdown_requested:" in source
    app_source = (ROOT / "client" / "app.py").read_text(encoding="utf-8")
    assert "A resume after a browser reconnect keeps the Farm limits of the" in app_source
    assert "elif getattr(self, \"_farm_active\", False):" in app_source
