"""Tests for 3.7.25: Cadran rail clears the previous tab background."""

from pathlib import Path

from client.orbit import cadran, cadran_widgets

ROOT = Path(__file__).resolve().parents[2]


def test_release_3725_docs_and_kept_features():
    version = (ROOT / "client" / "VERSION").read_text(encoding="utf-8").strip()
    assert version == "3.7.26"
    notes = (ROOT / "RELEASE_NOTES.md").read_text(encoding="utf-8")
    assert "## 3.7.25" in notes
    section = notes.split("## 3.7.25", 1)[1].split("\n## ", 1)[0]
    assert "### Français" in section
    assert "### English" in section
    assert "Global-Exam-Bot-3.7.25-windows-x64.zip" in section
    assert "Global-Exam-Bot-3.7.25-macOS.dmg" in section
    assert "3.7.24" in section
    assert "rail" in section.lower() or "rail" in section
    security = (ROOT / "SECURITY.md").read_text(encoding="utf-8")
    assert "Current release: 3.7.26" in security
    for name in ("README.md", "README.fr.md", "CONTRACTS.md", "requirements.txt"):
        text = (ROOT / name).read_text(encoding="utf-8")
        assert "3.7.26" in text
        assert "3.7.24" not in text
    migrations = list((ROOT / "supabase" / "migrations").glob("*.sql"))
    assert not any("3725" in item.name for item in migrations)


def test_release_3725_rail_fix_is_wired():
    source = (ROOT / "client" / "orbit" / "cadran_ui.py").read_text(encoding="utf-8")
    assert "clear_state = getattr(button, \"clear_state\", None)" in source
    assert "clear_state()" in source
    widget = (ROOT / "client" / "orbit" / "cadran_widgets.py").read_text(
        encoding="utf-8"
    )
    assert "def clear_state(self):" in widget
    assert "self._anim_tokens = {}" in widget
    assert "self._ripple_token += 1" in widget
    assert "def button_fill(" in widget
    assert cadran.ACCENT_YELLOW == "#f2c46a"
    assert cadran.palette("dark")["rail"] == "#141614"
    assert cadran_widgets.button_fill(
        cadran.palette("dark")["rail"], cadran.palette("dark")["surface_2"], 0.0, 0.0
    ) == cadran.palette("dark")["rail"]
