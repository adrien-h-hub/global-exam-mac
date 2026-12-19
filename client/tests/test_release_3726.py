"""Tests for 3.7.26: fill every blank before clicking Valider."""

from pathlib import Path

from client.orbit import engine, i18n

ROOT = Path(__file__).resolve().parents[2]


def test_release_3726_docs_and_kept_features():
    version = (ROOT / "client" / "VERSION").read_text(encoding="utf-8").strip()
    assert version == "3.7.26"
    notes = (ROOT / "RELEASE_NOTES.md").read_text(encoding="utf-8")
    assert "## 3.7.26" in notes
    section = notes.split("## 3.7.26", 1)[1].split("\n## ", 1)[0]
    assert "### Français" in section
    assert "### English" in section
    assert "Global-Exam-Bot-3.7.26-windows-x64.zip" in section
    assert "Global-Exam-Bot-3.7.26-macOS.dmg" in section
    assert "3.7.25" in section
    assert "Valider" in section
    security = (ROOT / "SECURITY.md").read_text(encoding="utf-8")
    assert "Current release: 3.7.26" in security
    for name in ("README.md", "README.fr.md", "CONTRACTS.md", "requirements.txt"):
        text = (ROOT / name).read_text(encoding="utf-8")
        assert "3.7.26" in text
        assert "3.7.25" not in text
    migrations = list((ROOT / "supabase" / "migrations").glob("*.sql"))
    assert not any("3726" in item.name for item in migrations)


def test_release_3726_fill_check_is_wired():
    source = (ROOT / "client" / "orbit" / "engine.py").read_text(encoding="utf-8")
    assert "PLACEMENT_FILL_MAX_ATTEMPTS = 2" in source
    assert "def placement_fill_complete(" in source
    assert "def confirm_placement_fill(" in source
    assert "filled_words" in source
    assert callable(engine.BotController.placement_fill_complete)
    assert callable(engine.BotController.confirm_placement_fill)
    for language in ("en", "fr"):
        assert i18n.CATALOG[language]["engine.placement_confirmed"]
