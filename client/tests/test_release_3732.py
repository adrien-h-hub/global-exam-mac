"""Tests for 3.7.32: a skipped question counts as a wrong answer."""

from pathlib import Path

from client.orbit import engine, globalexam, i18n

ROOT = Path(__file__).resolve().parents[2]


def test_release_3732_docs_and_kept_features():
    version = (ROOT / "client" / "VERSION").read_text(encoding="utf-8").strip()
    assert version == "3.7.42"
    notes = (ROOT / "RELEASE_NOTES.md").read_text(encoding="utf-8")
    assert "## 3.7.32" in notes
    section = notes.split("## 3.7.32", 1)[1].split("\n## ", 1)[0]
    assert "### Français" in section
    assert "### English" in section
    assert "Global-Exam-Bot-3.7.32-windows-x64.zip" in section
    assert "Global-Exam-Bot-3.7.32-macOS.dmg" in section
    assert "3.7.31" in section
    assert "mauvaise réponse" in section
    assert "wrong answer" in section
    assert "## 3.7.31" in notes
    security = (ROOT / "SECURITY.md").read_text(encoding="utf-8")
    assert "Current release: 3.7.42" in security
    for name in ("README.md", "README.fr.md", "CONTRACTS.md", "requirements.txt"):
        text = (ROOT / name).read_text(encoding="utf-8")
        assert "3.7.42" in text
    migrations = list((ROOT / "supabase" / "migrations").glob("*.sql"))
    assert not any("3732" in item.name for item in migrations)


def test_release_3732_skip_counts_as_wrong_and_plan_reads_it():
    source = (ROOT / "client" / "orbit" / "engine.py").read_text(encoding="utf-8")
    assert "def note_wrong_answer" in source
    assert "def accuracy_plan_allows_wrong" in source
    assert "engine.skip_counted_wrong" in source
    assert "engine.sabotage_cancelled_quota" in source
    assert "_activity_wrong_answers" in source
    assert callable(engine.BotController.note_wrong_answer)
    assert callable(engine.BotController.accuracy_plan_allows_wrong)
    # The 3.7.31 no-self-stop loop and stop log stay in place.
    assert "async def _log_batch_stop" in source
    assert "async def _skip_unanswered_question" in source
    assert "_last_solved_slide_key" in source
    # The 3.7.30 matching support stays in place.
    assert "async def solve_matching_answers" in source
    assert "_MATCHING_STATE_SCRIPT" in source
    # The accuracy plan still comes from the target accuracy.
    assert "def build_sabotage_set" in source
    assert engine.BotController.is_placement_question_type(
        globalexam.QUESTION_TYPE_ASSOCIATE
    ) is True
    for language in ("en", "fr"):
        catalog = i18n.CATALOG[language]
        for key in ("engine.skip_counted_wrong", "engine.sabotage_cancelled_quota"):
            assert catalog[key]
