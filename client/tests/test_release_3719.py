"""Tests for 3.7.19: live check, flexible catch-up and release checks."""

from pathlib import Path

from client.orbit import backup, cadran, live_check, notify, planner

ROOT = Path(__file__).resolve().parents[2]


def test_release_3719_docs_and_kept_fixes():
    version = (ROOT / "client" / "VERSION").read_text(encoding="utf-8").strip()
    assert version == "3.7.26"
    notes = (ROOT / "RELEASE_NOTES.md").read_text(encoding="utf-8")
    assert "## 3.7.19" in notes
    section = notes.split("## 3.7.19", 1)[1].split("\n## ", 1)[0]
    assert "### Français" in section
    assert "### English" in section
    assert "Global-Exam-Bot-3.7.19-windows-x64.zip" in section
    assert "Global-Exam-Bot-3.7.19-macOS.dmg" in section
    assert "3.7.18" in section
    assert "Sauvegarde et restauration" in section
    assert "Backup and restore" in section
    assert "Clavier et accessibilité" in section
    assert "Keyboard and accessibility" in section
    assert "orbitautopilot:" in section
    security = (ROOT / "SECURITY.md").read_text(encoding="utf-8")
    assert "Current release: 3.7.26" in security
    for name in ("README.md", "README.fr.md", "CONTRACTS.md", "requirements.txt"):
        text = (ROOT / name).read_text(encoding="utf-8")
        assert "3.7.26" in text
        assert "3.7.20" not in text
    migrations = list((ROOT / "supabase" / "migrations").glob("*.sql"))
    assert not any("3719" in item.name for item in migrations)


def test_release_3719_features_are_wired():
    assert callable(live_check.check_page)
    assert callable(live_check.run_cli)
    assert callable(live_check.check_saved_account)
    assert callable(live_check.save_last_result)
    assert callable(live_check.load_last_result)
    assert callable(planner.move_catchup)
    assert callable(planner.catchup_summary)
    assert callable(backup.export_backup)
    assert callable(backup.restore_backup)
    assert callable(notify.send_guard_notification)
    assert callable(notify.write_focus_request)
    assert callable(cadran.contrast_ratio)
    assert (ROOT / "scripts" / "verify_release.py").is_file()
    assert (ROOT / "client" / "tests" / "test_cadran_ui_real.py").is_file()
    assert (ROOT / "client" / "tests" / "test_diagnostic_log_privacy.py").is_file()
