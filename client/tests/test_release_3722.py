"""Tests for 3.7.22: batch continuation and Farm digit typing fixes."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_release_3722_docs_and_kept_features():
    version = (ROOT / "client" / "VERSION").read_text(encoding="utf-8").strip()
    assert version == "3.7.24"
    notes = (ROOT / "RELEASE_NOTES.md").read_text(encoding="utf-8")
    assert "## 3.7.22" in notes
    section = notes.split("## 3.7.22", 1)[1].split("\n## ", 1)[0]
    assert "### Français" in section
    assert "### English" in section
    assert "Global-Exam-Bot-3.7.22-windows-x64.zip" in section
    assert "Global-Exam-Bot-3.7.22-macOS.dmg" in section
    assert "3.7.21" in section
    assert "Farm" in section
    assert "auto-chain" in section
    security = (ROOT / "SECURITY.md").read_text(encoding="utf-8")
    assert "Current release: 3.7.24" in security
    for name in ("README.md", "README.fr.md", "CONTRACTS.md", "requirements.txt"):
        text = (ROOT / name).read_text(encoding="utf-8")
        assert "3.7.24" in text
        assert "3.7.22" not in text
    migrations = list((ROOT / "supabase" / "migrations").glob("*.sql"))
    assert not any("3722" in item.name for item in migrations)


def test_release_3722_fixes_are_wired():
    source = (ROOT / "client" / "orbit" / "cadran_ui.py").read_text(encoding="utf-8")
    assert "def _normal_activity_target" in source
    assert "def _restore_normal_activity_target" in source
    assert "if self._cadran_text_focus(event):" in source
    app_source = (ROOT / "client" / "app.py").read_text(encoding="utf-8")
    assert "self.bot.auto_chain = True" in app_source
    assert "clearer = getattr(self, \"_clear_farm_batch\", None)" in app_source
