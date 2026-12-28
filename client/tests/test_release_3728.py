"""Tests for 3.7.28: word-ordering questions and last-question Terminer."""

from pathlib import Path

from client.orbit import engine, globalexam

ROOT = Path(__file__).resolve().parents[2]


def test_release_3728_docs_and_kept_features():
    version = (ROOT / "client" / "VERSION").read_text(encoding="utf-8").strip()
    assert version == "3.7.30"
    notes = (ROOT / "RELEASE_NOTES.md").read_text(encoding="utf-8")
    assert "## 3.7.28" in notes
    section = notes.split("## 3.7.28", 1)[1].split("\n## ", 1)[0]
    assert "### Français" in section
    assert "### English" in section
    assert "Global-Exam-Bot-3.7.28-windows-x64.zip" in section
    assert "Global-Exam-Bot-3.7.28-macOS.dmg" in section
    assert "Terminer" in section
    assert "pool" in section
    security = (ROOT / "SECURITY.md").read_text(encoding="utf-8")
    assert "Current release: 3.7.30" in security
    for name in ("README.md", "README.fr.md", "CONTRACTS.md", "requirements.txt"):
        text = (ROOT / name).read_text(encoding="utf-8")
        assert "3.7.30" in text
        assert "3.7.28" not in text
    migrations = list((ROOT / "supabase" / "migrations").glob("*.sql"))
    assert not any("3728" in item.name for item in migrations)


def test_release_3728_word_order_fix_is_wired():
    source = (ROOT / "client" / "orbit" / "engine.py").read_text(encoding="utf-8")
    assert "_WORD_ORDER_STATE_SCRIPT" in source
    assert "_WORD_ORDER_CLICK_SCRIPT" in source
    assert "async def word_order_state" in source
    assert "async def click_word_order_tile" in source
    assert "async def solve_word_order_answers" in source
    assert "LAST_QUESTION_VALIDATION_LABELS" in source
    assert "INCOMPLETE_ANSWER_NEXT_LABELS" in source
    assert "pool == 0" in source
    assert callable(engine.BotController.word_order_state)
    assert callable(engine.BotController.solve_word_order_answers)
    assert "Terminer" in engine.LAST_QUESTION_VALIDATION_LABELS
    assert "Terminer" not in engine.INCOMPLETE_ANSWER_NEXT_LABELS
    assert engine.BotController.is_placement_question_type(
        globalexam.QUESTION_TYPE_SORTING
    ) is True
    # 3.7.26 fill-in-the-blank guards stay in place.
    assert "PLACEMENT_FILL_MAX_ATTEMPTS" in source
    assert "def placement_fill_complete(" in source
    assert "async def confirm_placement_fill" in source
