"""One-file support report: contents, masking, empty log and copy text."""

import json
import zipfile
from datetime import datetime
from types import SimpleNamespace

from client.app import GlobalExamDashboard
from client.orbit import state, support


def _settings(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(
        json.dumps(
            {
                "format": 2,
                "settings": {
                    "activities": 5,
                    "language": "fr",
                    "license_key": "LICENCE-SECRET-123",
                    "email": "user@example.com",
                    "password": "PASSWORD-SECRET",
                    "nested": {"licence": "NESTED-SECRET"},
                },
            }
        ),
        encoding="utf-8",
    )
    return path


def _batch(tmp_path):
    path = tmp_path / "batch.json"
    assert state.save_batch(
        str(path), 5, 2, url="https://app.global-exam.com/activity/7", question=3, part_id=42
    )
    return path


def test_support_report_zip_has_log_settings_repairs_and_short_report(tmp_path):
    log = tmp_path / "orbitautopilot.log"
    lines = [f"line {index}" for index in range(2500)]
    lines[2490] = "[KEYBOARD TYPE] -> 'secret answer'"
    lines[2491] = "[Q#3 | ACCURATE] MCQ -> ['secret answer']"
    lines[2492] = "[24-7] Automatic restart 1/3 in 2s"
    log.write_text("\n".join(lines) + "\n", encoding="utf-8")
    settings = _settings(tmp_path)
    batch = _batch(tmp_path)
    support_dir = tmp_path / "support"
    support_dir.mkdir()
    (support_dir / "page-change-20261215-120000-validate.png").write_bytes(b"png")
    (support_dir / "page-change-20261215-120000-validate.json").write_text(
        '{"step": "validate"}', encoding="utf-8"
    )

    archive, report_text = support.write_support_report(
        data_dir=str(tmp_path),
        log_path=str(log),
        settings_path=str(settings),
        batch_path=str(batch),
        version="3.6.0",
        language="fr",
        timestamp=datetime(2026, 12, 15, 12, 0, 0),
        now=datetime(2026, 12, 15, 12, 0, 0),
        return_text=True,
    )

    assert archive.endswith("OrbitAutoPilot-support-20261215-120000-v3.6.0.zip")
    with zipfile.ZipFile(archive) as bundle:
        names = set(bundle.namelist())
        stored_settings = json.loads(bundle.read("settings.json").decode("utf-8"))
        stored_log = bundle.read("orbitautopilot.log").decode("utf-8")
        stored_report = bundle.read("report.txt").decode("utf-8")
        all_bytes = b"".join(bundle.read(name) for name in names)

    assert {"settings.json", "report.txt", "orbitautopilot.log"} <= names
    assert "repair/page-change-20261215-120000-validate.png" in names
    assert "repair/page-change-20261215-120000-validate.json" in names
    assert len(stored_log.splitlines()) == 2000
    assert stored_log.splitlines()[-1] == "line 2499"
    assert "secret answer" not in stored_log
    assert "secret answer" not in stored_report
    assert b"secret answer" not in all_bytes

    assert stored_settings["settings"]["license_key"] == "***"
    assert stored_settings["settings"]["email"] == "***"
    assert stored_settings["settings"]["password"] == "***"
    assert stored_settings["settings"]["nested"]["licence"] == "***"
    assert "LICENCE-SECRET-123" not in json.dumps(stored_settings)
    assert "PASSWORD-SECRET" not in json.dumps(stored_settings)
    assert "user@example.com" not in json.dumps(stored_settings)

    assert "App version: 3.6.0" in stored_report
    assert "Language: fr" in stored_report
    assert "Batch state: target=5 completed=2 question=3 part_id=42" in stored_report
    assert "24-7 restarts: 1" in stored_report
    assert "Last 20 activity lines:" in stored_report
    assert stored_report == report_text
    assert len(stored_report.splitlines()) >= 20


def test_support_report_masks_a_licence_key_in_settings(tmp_path):
    settings = tmp_path / "settings.json"
    settings.write_text(
        json.dumps({"license_key": "TOP-SECRET", "activities": 5}), encoding="utf-8"
    )
    archive = support.write_support_report(
        data_dir=str(tmp_path),
        log_path=str(tmp_path / "missing.log"),
        settings_path=str(settings),
        batch_path=str(tmp_path / "missing-batch.json"),
        version="3.6.0",
        timestamp=datetime(2026, 12, 15, 12, 0, 0),
    )
    with zipfile.ZipFile(archive) as bundle:
        stored = json.loads(bundle.read("settings.json").decode("utf-8"))
    assert stored["license_key"] == "***"
    assert "TOP-SECRET" not in json.dumps(stored)


def test_support_report_handles_an_empty_log(tmp_path):
    archive = support.write_support_report(
        data_dir=str(tmp_path),
        log_path=str(tmp_path / "missing.log"),
        settings_path=str(tmp_path / "missing-settings.json"),
        batch_path=str(tmp_path / "missing-batch.json"),
        version="3.6.0",
        timestamp=datetime(2026, 12, 15, 12, 0, 0),
    )
    with zipfile.ZipFile(archive) as bundle:
        names = set(bundle.namelist())
        report = bundle.read("report.txt").decode("utf-8")
    assert "orbitautopilot.log" not in names
    assert "settings.json" in names
    assert "report.txt" in names
    assert "Batch state: none" in report
    assert "24-7 restarts: 0" in report
    assert "(none)" in report


def test_copy_summary_copies_report_text():
    copied = []
    logs = []
    dashboard = SimpleNamespace(
        _support_report_text="OrbitAutoPilot support report\nApp version: 3.6.0\n",
        _tr=lambda key, **kwargs: key,
        append_log=logs.append,
        clipboard_clear=lambda: copied.clear(),
        clipboard_append=copied.append,
        update_idletasks=lambda: None,
    )
    GlobalExamDashboard.copy_support_summary(dashboard)
    assert copied == ["OrbitAutoPilot support report\nApp version: 3.6.0\n"]
    assert logs == ["support.summary_copied"]
    assert support.report_summary_text("hello") == "hello\n"
