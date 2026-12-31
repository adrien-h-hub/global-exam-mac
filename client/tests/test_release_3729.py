"""Tests for 3.7.29: auto-stop recovery and clear batch-stop logs."""

from pathlib import Path

from client.orbit import engine, globalexam, i18n

ROOT = Path(__file__).resolve().parents[2]


def test_release_3729_docs_and_kept_features():
    version = (ROOT / "client" / "VERSION").read_text(encoding="utf-8").strip()
    assert version == "3.7.40"
    notes = (ROOT / "RELEASE_NOTES.md").read_text(encoding="utf-8")
    assert "## 3.7.29" in notes
    section = notes.split("## 3.7.29", 1)[1].split("\n## ", 1)[0]
    assert "### Français" in section
    assert "### English" in section
    assert "Global-Exam-Bot-3.7.29-windows-x64.zip" in section
    assert "Global-Exam-Bot-3.7.29-macOS.dmg" in section
    assert "3.7.28" in section
    assert "Terminer" in section
    security = (ROOT / "SECURITY.md").read_text(encoding="utf-8")
    assert "Current release: 3.7.40" in security
    for name in ("README.md", "README.fr.md", "CONTRACTS.md", "requirements.txt"):
        text = (ROOT / name).read_text(encoding="utf-8")
        assert "3.7.40" in text
    migrations = list((ROOT / "supabase" / "migrations").glob("*.sql"))
    assert not any("3729" in item.name for item in migrations)


def test_release_3729_recovery_and_logs_are_wired():
    source = (ROOT / "client" / "orbit" / "engine.py").read_text(encoding="utf-8")
    assert "GUARD_RECOVERY_MAX_ATTEMPTS" in source
    assert "ACTIVITY_OPEN_RETRIES" in source
    assert "BATCH_RECOVERY_MAX_ATTEMPTS" in source
    assert "async def _ensure_activity_page_with_retry" in source
    assert "async def _recover_from_guard_alert" in source
    assert "async def _resolve_batch_stop" in source
    assert "async def _recover_page_state" in source
    assert "engine.batch_stopped" in source
    assert "_guard_observe()" in source
    assert "execution context was destroyed" in source
    for marker in (
        "execution context was destroyed",
        "most likely because of a navigation",
        "page crashed",
        "browser disconnected",
    ):
        assert marker in engine.TRANSIENT_ENGINE_MARKERS
    assert callable(engine.BotController._ensure_activity_page_with_retry)
    assert callable(engine.BotController._recover_from_guard_alert)
    assert callable(engine.BotController._resolve_batch_stop)
    # 3.7.28 word-order and Terminer fix stays in place.
    assert "async def solve_word_order_answers" in source
    assert "pool == 0" in source
    assert "Terminer" in engine.LAST_QUESTION_VALIDATION_LABELS
    assert "Terminer" not in engine.INCOMPLETE_ANSWER_NEXT_LABELS
    assert engine.BotController.is_placement_question_type(
        globalexam.QUESTION_TYPE_SORTING
    ) is True
    # Every stop reason has a clear message in both languages.
    for language in ("en", "fr"):
        catalog = i18n.CATALOG[language]
        assert catalog["engine.batch_stopped"]
        assert catalog["engine.recovery_try"]
        assert catalog["engine.recovered"]
        assert catalog["engine.recovery_gave_up"]
        assert catalog["engine.activity_open_retry"]
        assert catalog["live.screen.action_recovering"]
        for reason_key in engine.STOP_REASON_KEYS.values():
            assert catalog[reason_key]
