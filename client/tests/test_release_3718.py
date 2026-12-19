"""Tests for 3.7.18: Cadran, Oeil de garde, planner catch-up and hidden log."""

from pathlib import Path

from client.orbit import discord_alert, guard, i18n, planner, support

ROOT = Path(__file__).resolve().parents[2]


def test_release_3718_docs_and_kept_fixes():
    version = (ROOT / "client" / "VERSION").read_text(encoding="utf-8").strip()
    assert version == "3.7.23"
    notes = (ROOT / "RELEASE_NOTES.md").read_text(encoding="utf-8")
    assert "## 3.7.18" in notes
    section = notes.split("## 3.7.18", 1)[1].split("\n## ", 1)[0]
    assert "### Français" in section
    assert "### English" in section
    assert "Global-Exam-Bot-3.7.18-windows-x64.zip" in section
    assert "Global-Exam-Bot-3.7.18-macOS.dmg" in section
    for kept in ("3.7.14", "3.7.15", "3.7.16", "3.7.17"):
        assert kept in section
    security = (ROOT / "SECURITY.md").read_text(encoding="utf-8")
    assert "Current release: 3.7.23" in security
    workflow = (ROOT / ".github/workflows/build-releases.yml").read_text(
        encoding="utf-8"
    )
    assert workflow.count("pyinstaller==6.9.0") == 2
    for name in ("README.md", "README.fr.md", "CONTRACTS.md", "requirements.txt"):
        text = (ROOT / name).read_text(encoding="utf-8")
        assert "3.7.23" in text
        assert "3.7.20" not in text
    migrations = list((ROOT / "supabase" / "migrations").glob("*.sql"))
    assert not any("3718" in item.name for item in migrations)


def test_release_3718_keeps_all_three_features_wired():
    assert guard.action_for(guard.LOGGED_OUT) == "reconnect"
    assert guard.action_for(guard.STUCK) == "retry"
    assert guard.action_for(guard.UNKNOWN_POPUP) == "close"
    state = planner.normalise_state(
        {
            "deadline": "2026-12-20",
            "needed_minutes": 60,
            "slots": {"2": [{"start": "09:00", "end": "10:00"}]},
            "catchup": {"count": 1, "minutes": 60},
        }
    )
    assert state["catchup"]["count"] == 1
    payload = discord_alert.build_ticket_payload(
        90,
        "alice",
        "3.7.18",
        "Windows",
        "help",
        report={"log_tail": ["RELEASE-3718-LOG-MARKER"]},
    )
    assert "RELEASE-3718-LOG-MARKER" in payload["content"]
    assert len(payload["content"]) <= 2000
    source = (ROOT / "client" / "orbit" / "support.py").read_text(encoding="utf-8")
    assert "alert_kwargs[\"report\"] = report" in source
    assert callable(support.create_ticket)
    assert i18n.t("cadran.guard.logged_out.action")
    assert i18n.translate("fr", "cadran.catchup.move")
    assert "def close_popups" in (
        ROOT / "client" / "orbit" / "globalexam.py"
    ).read_text(encoding="utf-8")
