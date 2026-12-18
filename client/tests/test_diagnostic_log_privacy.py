"""Privacy and size tests for the hidden diagnostic log sent to Discord."""

import json
import zipfile
from datetime import datetime

from client.orbit import discord_alert, support


def _realistic_log_lines():
    lines = []
    for index in range(2400):
        lines.append(f"2026-12-18 10:00:{index % 60:02d} [SYSTEM] step {index}")
    lines.extend(
        [
            "2026-12-18 10:10:00 [KEYBOARD TYPE] -> 'SECRET-ANSWER-ALPHA'",
            "2026-12-18 10:10:01 [Q#4 | ACCURATE] MCQ -> ['SECRET-ANSWER-BETA']",
            "2026-12-18 10:10:02 [CLICK WORD] click 'SECRET-OPTION-GAMMA'",
            "2026-12-18 10:10:03 [CLICK TEXT] \"SECRET-OPTION-DELTA\"",
            "2026-12-18 10:10:04 [RESOLVE] step validate labels: Secrétariat, Submit answer",
            "2026-12-18 10:10:05 [VALIDATE] clicked 'SECRET-VALIDATE-LABEL'",
            "2026-12-18 10:10:06 [GLOBALEXAM] Signed in successfully.",
            "2026-12-18 10:10:07 [PLANNER] Session completed normally.",
        ]
    )
    return lines


def _write_report(tmp_path):
    log = tmp_path / "orbitautopilot.log"
    log.write_text("\n".join(_realistic_log_lines()) + "\n", encoding="utf-8")
    settings = tmp_path / "settings.json"
    settings.write_text(
        json.dumps(
            {
                "license_key": "LICENCE-PRIVATE-123",
                "email": "adrien.private@example.com",
                "password": "PASSWORD-PRIVATE-456",
                "nested": {"session_token": "TOKEN-PRIVATE-789"},
            }
        ),
        encoding="utf-8",
    )
    archive, report_text = support.write_support_report(
        data_dir=str(tmp_path),
        log_path=str(log),
        settings_path=str(settings),
        batch_path=str(tmp_path / "missing-batch.json"),
        version="3.7.18",
        language="en",
        timestamp=datetime(2026, 12, 18, 10, 0),
        return_text=True,
    )
    return archive, report_text, log


def test_hidden_diagnostic_log_masks_answers_and_settings_before_discord(tmp_path):
    archive, report_text, _log = _write_report(tmp_path)
    report = support.build_ticket_report(archive, report_text, log_limit=200)
    payload = discord_alert.build_ticket_payload(
        501,
        "adrien",
        "3.7.18",
        "Windows 11",
        "Batch stopped",
        report=report,
    )
    content = payload["content"]
    joined = json.dumps(payload, ensure_ascii=False) + json.dumps(report)
    for secret in (
        "SECRET-ANSWER-ALPHA",
        "SECRET-ANSWER-BETA",
        "SECRET-OPTION-GAMMA",
        "SECRET-OPTION-DELTA",
        "SECRET-VALIDATE-LABEL",
        "LICENCE-PRIVATE-123",
        "adrien.private@example.com",
        "PASSWORD-PRIVATE-456",
        "TOKEN-PRIVATE-789",
    ):
        assert secret not in joined
    assert "***" in content
    assert "hidden from user" in content.lower()
    assert "Signed in successfully." in content
    assert report["settings"]["license_key"] == "***"
    assert report["settings"]["email"] == "***"
    assert report["settings"]["password"] == "***"
    assert report["settings"]["nested"]["session_token"] == "***"
    with zipfile.ZipFile(archive) as bundle:
        stored = bundle.read("orbitautopilot.log").decode("utf-8")
    for secret in ("SECRET-ANSWER-ALPHA", "SECRET-ANSWER-BETA", "SECRET-OPTION-GAMMA"):
        assert secret not in stored


def test_discord_message_stays_under_limit_with_realistic_log():
    payload = discord_alert.build_ticket_payload(
        502,
        "adrien",
        "3.7.18",
        "Windows 11",
        "Batch stopped",
        report={"log_tail": _realistic_log_lines()},
    )
    content = payload["content"]
    assert len(content) <= discord_alert.DISCORD_MESSAGE_LIMIT == 1950
    assert len(content) <= 2000
    assert content.startswith("<@1069960682981826601> New support ticket #502")
    assert content.count("```") == 2
    assert content.endswith("```")
    assert payload["allowed_mentions"] == {"users": ["1069960682981826601"]}

    # Very long fields and a huge log line still stay below the Discord cap.
    huge = discord_alert.build_ticket_payload(
        503,
        "u" * 300,
        "v" * 100,
        "p" * 300,
        "d" * 1000,
        diagnostic_log=["[KEYBOARD TYPE] -> '" + "answer" * 1000 + "'", "x" * 5000],
    )
    assert len(huge["content"]) <= 1950
    assert "answeranswer" not in huge["content"]


def test_discord_redacts_direct_diagnostic_log_and_cleans_line_endings():
    raw = (
        "[Q#1 | ACCURATE] MCQ -> ['HIDDEN-ANSWER']\r\n"
        "[KEYBOARD TYPE] -> 'HIDDEN-TYPING'\n"
        "[RESOLVE] labels: HIDDEN-LABEL\n"
        "visible diagnostic line"
    )
    payload = discord_alert.build_ticket_payload(
        504,
        "adrien",
        "3.7.18",
        "macOS",
        "",
        diagnostic_log=raw,
    )
    content = payload["content"]
    assert "HIDDEN-ANSWER" not in content
    assert "HIDDEN-TYPING" not in content
    assert "HIDDEN-LABEL" not in content
    assert "visible diagnostic line" in content
    assert "\r" not in content
    assert len(content) <= 1950


def test_no_diagnostic_block_without_a_log():
    payload = discord_alert.build_ticket_payload(
        505, "adrien", "3.7.18", "Windows 11", "help"
    )
    assert "Diagnostic log" not in payload["content"]
    assert len(payload["content"]) <= 200
