"""Tests for 3.7.31: a batch never stops by itself between questions."""

from pathlib import Path

from client.orbit import engine, globalexam, i18n

ROOT = Path(__file__).resolve().parents[2]


def test_release_3731_docs_and_kept_features():
    version = (ROOT / "client" / "VERSION").read_text(encoding="utf-8").strip()
    assert version == "3.7.31"
    notes = (ROOT / "RELEASE_NOTES.md").read_text(encoding="utf-8")
    assert "## 3.7.31" in notes
    section = notes.split("## 3.7.31", 1)[1].split("\n## ", 1)[0]
    assert "### Français" in section
    assert "### English" in section
    assert "Global-Exam-Bot-3.7.31-windows-x64.zip" in section
    assert "Global-Exam-Bot-3.7.31-macOS.dmg" in section
    assert "3.7.30" in section
    assert "Passer" in section
    assert "[BATCH STOP]" in section
    security = (ROOT / "SECURITY.md").read_text(encoding="utf-8")
    assert "Current release: 3.7.31" in security
    for name in ("README.md", "README.fr.md", "CONTRACTS.md", "requirements.txt"):
        text = (ROOT / name).read_text(encoding="utf-8")
        assert "3.7.31" in text
    migrations = list((ROOT / "supabase" / "migrations").glob("*.sql"))
    assert not any("3731" in item.name for item in migrations)


def test_release_3731_batch_loop_and_stop_log_are_wired():
    source = (ROOT / "client" / "orbit" / "engine.py").read_text(encoding="utf-8")
    assert "async def _log_batch_stop" in source
    assert "async def _page_state_summary" in source
    assert "engine.batch_stop_detail" in source
    assert "async def slide_fingerprint" in source
    assert "_SLIDE_FINGERPRINT_SCRIPT" in source
    assert "def _signature_moved" in source
    assert "_last_solved_slide_key" in source
    assert "engine.slide_stuck_retry" in source
    assert "engine.skip_after_failure" in source
    assert "dom_question" in source
    assert callable(engine.BotController._log_batch_stop)
    assert callable(engine.BotController._page_state_summary)
    assert callable(engine.BotController.slide_fingerprint)
    assert callable(engine.BotController._signature_moved)
    assert "requested" in engine.STOP_REASON_KEYS
    # 3.7.30 matching and Passer fallback stay in place.
    assert "async def solve_matching_answers" in source
    assert "async def _skip_unanswered_question" in source
    assert "_MATCHING_STATE_SCRIPT" in source
    # 3.7.29 recovery and 3.7.28 word-order/Terminer stay in place.
    assert "async def _resolve_batch_stop" in source
    assert "async def _recover_batch" in source
    assert "async def _recover_from_guard_alert" in source
    assert "async def solve_word_order_answers" in source
    assert "Terminer" in engine.LAST_QUESTION_VALIDATION_LABELS
    assert "Terminer" not in engine.INCOMPLETE_ANSWER_NEXT_LABELS
    assert engine.BotController.is_placement_question_type(
        globalexam.QUESTION_TYPE_SORTING
    ) is True
    assert engine.BotController.is_placement_question_type(
        globalexam.QUESTION_TYPE_ASSOCIATE
    ) is True
    for language in ("en", "fr"):
        catalog = i18n.CATALOG[language]
        for key in (
            "engine.batch_stop_detail",
            "engine.page_state",
            "engine.page_state.none",
            "engine.page_state.yes",
            "engine.page_state.no",
            "engine.stop_reason.requested",
            "engine.slide_stuck_retry",
            "engine.skip_after_failure",
        ):
            assert catalog[key]
