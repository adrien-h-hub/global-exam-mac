"""Tests for 3.7.30: match-the-phrases questions and Passer fallback."""

from pathlib import Path

from client.orbit import engine, globalexam, i18n

ROOT = Path(__file__).resolve().parents[2]


def test_release_3730_docs_and_kept_features():
    version = (ROOT / "client" / "VERSION").read_text(encoding="utf-8").strip()
    assert version == "3.7.34"
    notes = (ROOT / "RELEASE_NOTES.md").read_text(encoding="utf-8")
    assert "## 3.7.30" in notes
    section = notes.split("## 3.7.30", 1)[1].split("\n## ", 1)[0]
    assert "### Français" in section
    assert "### English" in section
    assert "Global-Exam-Bot-3.7.30-windows-x64.zip" in section
    assert "Global-Exam-Bot-3.7.30-macOS.dmg" in section
    assert "3.7.29" in section
    assert "Passer" in section
    assert "Look up" not in section
    security = (ROOT / "SECURITY.md").read_text(encoding="utf-8")
    assert "Current release: 3.7.34" in security
    for name in ("README.md", "README.fr.md", "CONTRACTS.md", "requirements.txt"):
        text = (ROOT / name).read_text(encoding="utf-8")
        assert "3.7.34" in text
    migrations = list((ROOT / "supabase" / "migrations").glob("*.sql"))
    assert not any("3730" in item.name for item in migrations)


def test_release_3730_matching_and_passer_fallback_are_wired():
    source = (ROOT / "client" / "orbit" / "engine.py").read_text(encoding="utf-8")
    assert "_MATCHING_STATE_SCRIPT" in source
    assert "_MATCHING_POINT_SCRIPT" in source
    assert "async def matching_state" in source
    assert "async def matching_click" in source
    assert "async def matching_drag" in source
    assert "def matching_pairs" in source
    assert "async def solve_matching_answers" in source
    assert "async def _skip_unanswered_question" in source
    assert "MATCHING_INTERACTION_MODES" in source
    assert "left_then_tile" in source
    assert "tile_then_box" in source
    assert "box_then_tile" in source
    assert "drag_tile_box" in source
    assert "_unsupported_question" in source
    assert "matching_auto_validated" in source
    assert callable(engine.BotController.matching_state)
    assert callable(engine.BotController.solve_matching_answers)
    assert callable(engine.BotController.matching_pairs)
    assert callable(engine.BotController._skip_unanswered_question)
    # 3.7.29 recovery and stop logs stay in place.
    assert "async def _resolve_batch_stop" in source
    assert "async def _recover_batch" in source
    assert "engine.batch_stopped" in source
    # 3.7.28 word-order and Terminer fix stays in place.
    assert "async def solve_word_order_answers" in source
    assert "pool == 0" in source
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
            "engine.matching_start",
            "engine.matching_pair",
            "engine.matching_placed",
            "engine.matching_failed",
            "engine.matching_retry",
            "engine.matching_auto_validated",
            "engine.matching_pair_fallback",
            "engine.unknown_question_skip",
            "live.screen.action_matching",
            "live.screen.action_skipping",
        ):
            assert catalog[key]
