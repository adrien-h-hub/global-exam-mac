"""Tests for 3.7.21: Farm tab and high-DPI rendering."""

from pathlib import Path

from client.orbit import cadran, farm, i18n, ui

ROOT = Path(__file__).resolve().parents[2]


def test_release_3721_docs_and_kept_features():
    version = (ROOT / "client" / "VERSION").read_text(encoding="utf-8").strip()
    assert version == "3.7.23"
    notes = (ROOT / "RELEASE_NOTES.md").read_text(encoding="utf-8")
    assert "## 3.7.21" in notes
    section = notes.split("## 3.7.21", 1)[1].split("\n## ", 1)[0]
    assert "### Français" in section
    assert "### English" in section
    assert "Global-Exam-Bot-3.7.21-windows-x64.zip" in section
    assert "Global-Exam-Bot-3.7.21-macOS.dmg" in section
    assert "3.7.20" in section
    assert "Farm" in section
    assert "DPI" in section
    security = (ROOT / "SECURITY.md").read_text(encoding="utf-8")
    assert "Current release: 3.7.23" in security
    for name in ("README.md", "README.fr.md", "CONTRACTS.md", "requirements.txt"):
        text = (ROOT / name).read_text(encoding="utf-8")
        assert "3.7.23" in text
        assert "3.7.21" not in text
    migrations = list((ROOT / "supabase" / "migrations").glob("*.sql"))
    assert not any("3721" in item.name for item in migrations)


def test_release_3721_farm_and_dpi_are_wired():
    assert callable(farm.parse_target)
    assert callable(farm.progress)
    assert callable(farm.activity_limit)
    assert "farm" in cadran.TAB_IDS
    assert "farm" in cadran.RAIL_NAV_IDS
    assert cadran.TAB_IDS.index("planner") == 1
    assert callable(ui.enable_windows_dpi_awareness)
    assert callable(ui.window_scale)
    assert callable(ui.scale_geometry_origin)
    assert callable(ui.unscale_geometry_origin)
    for language in ("en", "fr"):
        for key in (
            "cadran.tab.farm",
            "cadran.farm.start",
            "cadran.farm.error.empty",
            "cadran.farm.status.reached",
            "farm.log.reached",
            "farm.log.limit",
        ):
            assert i18n.CATALOG[language][key]
    source = (ROOT / "client" / "orbit" / "engine.py").read_text(encoding="utf-8")
    assert "def _farm_batch_decision" in source
    assert "farm.log.reached" in source
    assert "farm.log.limit" in source
    app_source = (ROOT / "client" / "app.py").read_text(encoding="utf-8")
    assert "scale=ui.window_scale(self)" in app_source
    assert "def _logical_window_geometry" in app_source
    assert "SetProcessDpiAwarenessContext" in (ROOT / "client" / "orbit" / "ui.py").read_text(
        encoding="utf-8"
    )
