"""Tests for 3.7.27: end of activity and multi-activity batches."""

from pathlib import Path

from client.orbit import engine, globalexam

ROOT = Path(__file__).resolve().parents[2]


def test_release_3727_docs_and_kept_features():
    version = (ROOT / "client" / "VERSION").read_text(encoding="utf-8").strip()
    assert version == "3.7.40"
    notes = (ROOT / "RELEASE_NOTES.md").read_text(encoding="utf-8")
    assert "## 3.7.27" in notes
    section = notes.split("## 3.7.27", 1)[1].split("\n## ", 1)[0]
    assert "### Français" in section
    assert "### English" in section
    assert "Global-Exam-Bot-3.7.27-windows-x64.zip" in section
    assert "Global-Exam-Bot-3.7.27-macOS.dmg" in section
    assert "3.7.26" in section
    assert "Bravo pour ce résultat" in section
    security = (ROOT / "SECURITY.md").read_text(encoding="utf-8")
    assert "Current release: 3.7.40" in security
    for name in ("README.md", "README.fr.md", "CONTRACTS.md", "requirements.txt"):
        text = (ROOT / name).read_text(encoding="utf-8")
        assert "3.7.40" in text
        assert "3.7.27" not in text
    migrations = list((ROOT / "supabase" / "migrations").glob("*.sql"))
    assert not any("3727" in item.name for item in migrations)


def test_release_3727_end_of_activity_fix_is_wired():
    source = (ROOT / "client" / "orbit" / "engine.py").read_text(encoding="utf-8")
    assert "END_OF_ACTIVITY_LABELS" in source
    assert '"Activité suivante"' in source
    assert "async def on_result_page" in source
    assert "End of activity reached: result page shown" in source
    assert callable(engine.BotController.on_result_page)
    for label in engine.END_OF_ACTIVITY_LABELS:
        assert label in engine.NEXT_BUTTON_LABELS
    globalexam_source = (ROOT / "client" / "orbit" / "globalexam.py").read_text(
        encoding="utf-8"
    )
    assert "def result_signature_is_result" in globalexam_source
    assert "async def page_shows_result" in globalexam_source
    assert "bravo pour ce" in globalexam_source
    assert "retour au parcours" in globalexam_source
    assert callable(globalexam.page_shows_result)
