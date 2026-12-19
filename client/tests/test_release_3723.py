"""Tests for 3.7.23: live view quality and result-page pop-in handling."""

from pathlib import Path

from client.orbit import globalexam, liveview

ROOT = Path(__file__).resolve().parents[2]


def test_release_3723_docs_and_kept_features():
    version = (ROOT / "client" / "VERSION").read_text(encoding="utf-8").strip()
    assert version == "3.7.26"
    notes = (ROOT / "RELEASE_NOTES.md").read_text(encoding="utf-8")
    assert "## 3.7.23" in notes
    section = notes.split("## 3.7.23", 1)[1].split("\n## ", 1)[0]
    assert "### Français" in section
    assert "### English" in section
    assert "Global-Exam-Bot-3.7.23-windows-x64.zip" in section
    assert "Global-Exam-Bot-3.7.23-macOS.dmg" in section
    assert "3.7.22" in section
    assert "Passer à la suite" in section
    assert "Lanczos" in section or "LANCZOS" in section
    security = (ROOT / "SECURITY.md").read_text(encoding="utf-8")
    assert "Current release: 3.7.26" in security
    for name in ("README.md", "README.fr.md", "CONTRACTS.md", "requirements.txt"):
        text = (ROOT / name).read_text(encoding="utf-8")
        assert "3.7.26" in text
        assert "3.7.23" not in text
    migrations = list((ROOT / "supabase" / "migrations").glob("*.sql"))
    assert not any("3723" in item.name for item in migrations)


def test_release_3723_fixes_are_wired():
    assert callable(liveview.frame_fit_size)
    assert callable(liveview.decode_frame)
    assert callable(globalexam.dismiss_result_popups)
    assert "Passer à la suite" in globalexam.RESULT_POPUP_LABELS
    assert "Retour au parcours" in globalexam.RESULT_RETURN_LABELS
    script = globalexam._POPUP_CLOSE_SCRIPT
    assert "resultPage" in script
    assert "passer a la suite" in script
    app_source = (ROOT / "client" / "app.py").read_text(encoding="utf-8")
    assert "def _live_frame_box" in app_source
    assert "ui.enable_windows_dpi_awareness()" in app_source
    engine_source = (ROOT / "client" / "orbit" / "engine.py").read_text(
        encoding="utf-8"
    )
    assert '"type": "png"' in engine_source
    assert "await self.dismiss_result_popups()" in engine_source
    launcher_source = (ROOT / "launcher.py").read_text(encoding="utf-8")
    assert "SetProcessDpiAwarenessContext" in launcher_source
