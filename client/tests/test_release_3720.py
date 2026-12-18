"""Tests for 3.7.20: fill-in-the-blank answer placement fix."""

from pathlib import Path

from client.orbit import engine, i18n

ROOT = Path(__file__).resolve().parents[2]


def test_release_3720_docs_and_kept_features():
    version = (ROOT / "client" / "VERSION").read_text(encoding="utf-8").strip()
    assert version == "3.7.20"
    notes = (ROOT / "RELEASE_NOTES.md").read_text(encoding="utf-8")
    assert "## 3.7.20" in notes
    section = notes.split("## 3.7.20", 1)[1].split("\n## ", 1)[0]
    assert "### Français" in section
    assert "### English" in section
    assert "Global-Exam-Bot-3.7.20-windows-x64.zip" in section
    assert "Global-Exam-Bot-3.7.20-macOS.dmg" in section
    assert "3.7.19" in section
    assert "Valider" in section
    security = (ROOT / "SECURITY.md").read_text(encoding="utf-8")
    assert "Current release: 3.7.20" in security
    for name in ("README.md", "README.fr.md", "CONTRACTS.md", "requirements.txt"):
        text = (ROOT / name).read_text(encoding="utf-8")
        assert "3.7.20" in text
        assert "3.7.19" not in text
    migrations = list((ROOT / "supabase" / "migrations").glob("*.sql"))
    assert not any("3720" in item.name for item in migrations)


def test_release_3720_placement_fix_is_wired():
    assert engine.BotController.is_placement_question_type("FILL_BLANK_SELECT") is True
    assert engine.BotController.is_placement_question_type("SORTING") is True
    assert engine.BotController.is_placement_question_type("SINGLE_CHOICE") is False
    for name in (
        "filled_blank_state",
        "solve_placement_answers",
        "_advance_past_missing_answer",
        "_try_skip_to_next_slide",
    ):
        assert callable(getattr(engine.BotController, name))
    for language in ("en", "fr"):
        for key in (
            "engine.placement_placed",
            "engine.placement_retry",
            "engine.placement_failed",
            "engine.answer_skipped_after_retry",
            "engine.placement_advanced",
        ):
            assert i18n.CATALOG[language][key]
