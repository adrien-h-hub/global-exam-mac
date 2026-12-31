"""Tests for 3.7.39: the update popup shows at every launch until installed."""

from pathlib import Path
from types import SimpleNamespace

import pytest

from client import app
from client.orbit import i18n, state

ROOT = Path(__file__).resolve().parents[2]

MANIFEST = {
    "version": "9.9.9",
    "notes": "Automatic update",
    "macos_url": "https://example.invalid/Global-Exam-Bot-9.9.9.dmg",
    "sha256": "a" * 64,
}


def test_release_3737_docs_and_kept_fixes():
    version = (ROOT / "client" / "VERSION").read_text(encoding="utf-8").strip()
    assert version == "3.7.39"
    notes = (ROOT / "RELEASE_NOTES.md").read_text(encoding="utf-8")
    assert "## 3.7.37" in notes
    section = notes.split("## 3.7.37", 1)[1].split("\n## ", 1)[0]
    assert "### Français" in section
    assert "### English" in section
    assert "Global-Exam-Bot-3.7.37-windows-x64.zip" in section
    assert "Global-Exam-Bot-3.7.37-macOS.dmg" in section
    assert "3.7.36" in section
    assert "## 3.7.36" in notes
    assert "## 3.7.35" in notes
    security = (ROOT / "SECURITY.md").read_text(encoding="utf-8")
    assert "Current release: 3.7.39" in security
    for name in ("README.md", "README.fr.md", "CONTRACTS.md", "requirements.txt"):
        text = (ROOT / name).read_text(encoding="utf-8")
        assert "3.7.39" in text
        assert "3.7.20" not in text
    migrations = list((ROOT / "supabase" / "migrations").glob("*.sql"))
    assert not any("3737" in item.name for item in migrations)
    for name in ("README.md", "README.fr.md"):
        text = (ROOT / name).read_text(encoding="utf-8")
        assert "this launch only" in text or "ce lancement seulement" in text


def _launch():
    """Return a fresh dashboard wired for the update flow, like a new launch."""
    from client.tests.test_app import _bind_update_flow, update_dashboard

    dashboard = _bind_update_flow(update_dashboard())
    prompts = []

    def choose(version, notes=""):
        prompts.append(version)
        return "later"

    dashboard._update_prompt_choice = choose
    return dashboard, prompts


def test_popup_offers_the_same_version_on_every_launch_until_installed(monkeypatch):
    started = []
    monkeypatch.setattr(
        app.threading,
        "Thread",
        lambda *a, **k: SimpleNamespace(start=lambda: started.append(1), daemon=True),
    )
    settings = None
    for _launch_number in range(3):
        dashboard, prompts = _launch()
        if settings is not None:
            dashboard.settings = dict(settings)
        app.GlobalExamDashboard._update_checked(dashboard, dict(MANIFEST), silent=True)
        assert prompts == ["9.9.9"]
        assert started == []
        # "Later" persists no snooze, so the next launch starts the same way.
        assert dashboard.settings.get("update_snooze_version", "") == ""
        assert dashboard.settings.get("update_snooze_until", 0) == 0
        settings = dict(dashboard.settings)

    # Once installed, published and running versions are equal: no popup.
    installed, prompts2 = _launch()
    current = dict(MANIFEST, version=app.CURRENT_VERSION)
    app.GlobalExamDashboard._update_checked(installed, current, silent=True)
    assert prompts2 == []
    assert started == []


def test_old_snooze_and_accepted_marker_no_longer_hide_the_popup():
    settings = state.normalise_settings(None)
    settings = state.snooze_update_settings(settings, "9.9.9", now=1000)
    assert state.update_prompt_decision("9.9.9", "1.0.0", settings, now=1001) == "offer"
    settings = state.accept_update_settings(settings, "9.9.9")
    assert settings["update_snooze_until"] == 0
    assert state.update_prompt_decision("9.9.9", "1.0.0", settings, now=1001) == "offer"
    # Running the published version hides the popup on both platforms.
    assert state.update_prompt_decision("9.9.9", "9.9.9", settings, now=1001) == "none"
    assert state.update_prompt_decision("9.9.9", "9.9.10", settings, now=1001) == "none"


def test_later_writes_nothing_and_only_closes_the_popup_for_this_launch(monkeypatch):
    prompts = []
    dashboard, _ = _launch()
    dashboard._update_prompt_choice = lambda version, notes="": prompts.append(version) or "later"
    app.GlobalExamDashboard._update_checked(dashboard, dict(MANIFEST), silent=True)
    assert prompts == ["9.9.9"]
    assert dashboard.saved_update_settings == []
    assert dashboard._update_installing is False
    assert dashboard._update_prompt_dismissed == "9.9.9"
    assert any("closed for this launch" in line for line in dashboard.logs)
    # A second check in the same launch keeps the popup closed.
    app.GlobalExamDashboard._update_checked(dashboard, dict(MANIFEST), silent=True)
    assert prompts == ["9.9.9"]


def test_startup_check_is_background_and_offline_does_not_block():
    source = (ROOT / "client" / "app.py").read_text(encoding="utf-8")
    # The check runs 3 s after the window opens, never inline in startup.
    assert "self.after(3000, self._run_startup_update_check)" in source
    startup = source.split("def _run_startup_update_check", 1)[1].split(
        "\n    def ", 1
    )[0]
    assert "check_for_updates(silent=True)" in startup
    check = source.split("def check_for_updates", 1)[1].split("\n    def ", 1)[0]
    assert "threading.Thread(target=worker, daemon=True).start()" in check

    warnings = []
    monkeypatch_setattr = pytest.MonkeyPatch()
    monkeypatch_setattr.setattr(
        app.tk_messagebox, "showwarning", lambda *a, **k: warnings.append(a)
    )
    try:
        dashboard = SimpleNamespace(
            _update_checking=True,
            _update_installing=False,
            _update_restart_pending=False,
            _silent_update_check=True,
            _hide_update_progress=lambda: None,
            set_badge=lambda *a, **k: None,
            _reset_update_button=lambda: None,
            append_log=lambda line: None,
            _tr=lambda key, **kw: key,
            settings={"channel": "stable"},
        )
        app.GlobalExamDashboard._update_failed(dashboard, "offline", silent=True)
    finally:
        monkeypatch_setattr.undo()
    assert warnings == []
    assert dashboard._update_checking is False
    # Same popup code for Windows and macOS: no OS branch in the decision path.
    checked = source.split("def _update_checked", 1)[1].split("\n    def ", 1)[0]
    assert "IS_WINDOWS" not in checked
    assert "update_prompt_decision(" in checked


def test_update_popup_copy_tells_the_truth_in_both_languages():
    for lang in ("en", "fr"):
        detail = i18n.translate(lang, "update.prompt.detail")
        later = i18n.translate(lang, "update.log_later")
        assert "24" not in detail
        assert "24" not in later
    assert "next launch" in i18n.translate("en", "update.prompt.detail")
    assert "prochain lancement" in i18n.translate("fr", "update.prompt.detail")
    assert i18n.translate("en", "update.prompt.now") == "Update now"
    assert i18n.translate("en", "update.prompt.later") == "Later"
    assert i18n.translate("fr", "update.prompt.now") == "Mettre à jour maintenant"
    assert i18n.translate("fr", "update.prompt.later") == "Plus tard"
    source = (ROOT / "client" / "app.py").read_text(encoding="utf-8")
    assert "snooze_update_settings" not in source
    assert "update.log_snoozed" not in source
