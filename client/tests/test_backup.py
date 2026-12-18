"""Backup and restore tests for Planner, History and Settings."""

import json
import os
import stat
from datetime import datetime, timezone

import pytest

from client.orbit import backup, history, planner, state


def _paths(tmp_path):
    return {
        "settings_path": str(tmp_path / "settings.json"),
        "planner_path": str(tmp_path / "planner.json"),
        "history_path": str(tmp_path / "history.jsonl"),
    }


def _seed_files(tmp_path):
    paths = _paths(tmp_path)
    state.save_settings(
        paths["settings_path"],
        {
            "activities": 7,
            "minutes": 25,
            "language": "fr",
            "appearance": "light",
            "update_url": "https://example.com/manifest.json",
        },
    )
    # Legacy or hand-edited files can hold secrets. They must not enter a backup.
    raw = json.loads(open(paths["settings_path"], encoding="utf-8").read())
    raw["settings"].update(
        {
            "password": "SECRET-PASSWORD",
            "license_key": "SECRET-LICENSE",
            "globalexam_password": "SECRET-GLOBALEXAM",
        }
    )
    with open(paths["settings_path"], "w", encoding="utf-8") as handle:
        json.dump(raw, handle)
    planner.save_state(
        paths["planner_path"],
        {
            "enabled": True,
            "deadline": "2026-12-31",
            "needed_minutes": 600,
            "goal_activities": 20,
            "target_score_percent": 80,
            "slots": {
                "0": [{"start": "09:00", "end": "10:00"}],
                "2": [{"start": "14:00", "end": "16:00"}],
            },
            "catchup": {"count": 1, "minutes": 60},
            "catchup_slots": [
                {
                    "id": "catchup:2026-12-19T09:00-10:00",
                    "date": "2026-12-19",
                    "start": "09:00",
                    "end": "10:00",
                }
            ],
            "sessions": [
                {
                    "id": "2026-12-16T09:00-10:00",
                    "date": "2026-12-16",
                    "start": "09:00",
                    "end": "10:00",
                    "planned_minutes": 60,
                    "actual_minutes": 55.0,
                    "status": "completed",
                    "at": 1.0,
                }
            ],
        },
    )
    history.record_batch(
        paths["history_path"],
        target=4,
        completed=3,
        minutes=10,
        accuracy=85,
        status="completed",
        finished_at="2026-12-17T10:00:00Z",
        score=80,
        batch_id="older",
    )
    history.record_batch(
        paths["history_path"],
        target=5,
        completed=5,
        minutes=5,
        accuracy=90,
        status="completed",
        finished_at="2026-12-18T10:00:00Z",
        score=95,
        batch_id="newer",
    )
    return paths


def test_export_preview_and_restore_round_trip(tmp_path):
    paths = _seed_files(tmp_path)
    original_settings = state.load_settings(paths["settings_path"])
    original_planner = planner.load_state(paths["planner_path"])
    original_history = history.load_entries(paths["history_path"])
    assert len(original_history) == 2
    export_path = str(tmp_path / "backup.json")
    payload = backup.export_backup(
        export_path,
        now=datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc),
        version="3.7.19",
        **paths,
    )
    assert payload["format"] == backup.BACKUP_FORMAT
    assert payload["created_at"] == "2026-12-18T12:00:00Z"
    assert payload["app_version"] == "3.7.19"
    raw = open(export_path, encoding="utf-8").read()
    for secret in ("SECRET-PASSWORD", "SECRET-LICENSE", "SECRET-GLOBALEXAM"):
        assert secret not in raw
    if os.name == "posix":
        assert stat.S_IMODE(os.stat(export_path).st_mode) == 0o600

    loaded = backup.load_backup(export_path)
    info = backup.preview(loaded)
    assert info["created_at"] == "2026-12-18T12:00:00Z"
    assert info["app_version"] == "3.7.19"
    assert info["history"] == 2
    assert info["planner_sessions"] == 1
    assert info["weekly_slots"] == 2
    assert info["deadline"] == "2026-12-31"

    state.save_settings(paths["settings_path"], {"activities": 1})
    planner.save_state(paths["planner_path"], {})
    history.clear_history(paths["history_path"])
    restored = backup.restore_backup(loaded, **paths)
    assert restored["settings"]["activities"] == 7
    assert state.load_settings(paths["settings_path"]) == original_settings
    restored_planner = planner.load_state(paths["planner_path"])
    assert restored_planner["deadline"] == original_planner["deadline"]
    assert restored_planner["sessions"] == original_planner["sessions"]
    assert restored_planner["catchup_slots"] == original_planner["catchup_slots"]
    assert history.load_entries(paths["history_path"]) == original_history


def test_restore_puts_previous_files_back_when_a_write_fails(tmp_path, monkeypatch):
    paths = _seed_files(tmp_path)
    payload = backup.build_backup(**paths, version="3.7.19")
    payload["settings"]["activities"] = 9
    payload["planner"]["deadline"] = "2026-12-30"
    old_settings = state.load_settings(paths["settings_path"])
    old_planner = planner.load_state(paths["planner_path"])
    old_history = history.load_entries(paths["history_path"])
    monkeypatch.setattr(planner, "save_state", lambda *_args, **_kwargs: False)
    with pytest.raises(backup.BackupError) as caught:
        backup.restore_backup(payload, **paths)
    assert caught.value.key == "cadran.backup.error.write"
    assert state.load_settings(paths["settings_path"]) == old_settings
    assert planner.load_state(paths["planner_path"]) == old_planner
    assert history.load_entries(paths["history_path"]) == old_history


def test_load_backup_rejects_bad_files_with_clear_keys(tmp_path, monkeypatch):
    def write(name, value):
        path = tmp_path / name
        path.write_text(
            value if isinstance(value, str) else json.dumps(value), encoding="utf-8"
        )
        return str(path)

    bad_json = write("bad.json", "{not json")
    with pytest.raises(backup.BackupError) as caught:
        backup.load_backup(bad_json)
    assert caught.value.key == "cadran.backup.error.read"

    wrong_format = write(
        "wrong.json",
        {"format": "other", "format_version": 1, "settings": {}, "planner": {}, "history": []},
    )
    with pytest.raises(backup.BackupError) as caught:
        backup.load_backup(wrong_format)
    assert caught.value.key == "cadran.backup.error.format"

    wrong_version = write(
        "v99.json",
        {
            "format": backup.BACKUP_FORMAT,
            "format_version": 99,
            "settings": {},
            "planner": {},
            "history": [],
        },
    )
    with pytest.raises(backup.BackupError) as caught:
        backup.load_backup(wrong_version)
    assert caught.value.key == "cadran.backup.error.version"

    missing = write(
        "missing.json",
        {
            "format": backup.BACKUP_FORMAT,
            "format_version": 1,
            "settings": {},
            "planner": {},
        },
    )
    with pytest.raises(backup.BackupError) as caught:
        backup.load_backup(missing)
    assert caught.value.key == "cadran.backup.error.missing"

    damaged = write(
        "damaged.json",
        {
            "format": backup.BACKUP_FORMAT,
            "format_version": 1,
            "settings": {},
            "planner": {},
            "history": [{"finished_at": "missing required fields"}],
        },
    )
    with pytest.raises(backup.BackupError) as caught:
        backup.load_backup(damaged)
    assert caught.value.key == "cadran.backup.error.history"

    valid = write(
        "valid.json",
        {
            "format": backup.BACKUP_FORMAT,
            "format_version": 1,
            "settings": {},
            "planner": {},
            "history": [],
        },
    )
    monkeypatch.setattr(backup, "MAX_BACKUP_BYTES", 5)
    with pytest.raises(backup.BackupError) as caught:
        backup.load_backup(valid)
    assert caught.value.key == "cadran.backup.error.too_large"


def test_replace_entries_keeps_order_and_drops_invalid_rows(tmp_path):
    path = str(tmp_path / "history.jsonl")
    entries = [
        {
            "finished_at": "2026-12-18T10:00:00Z",
            "target": 2,
            "completed": 2,
            "minutes": 5,
            "accuracy": 80,
            "status": "completed",
        },
        {"bad": True},
        {
            "finished_at": "2026-12-17T10:00:00Z",
            "target": 1,
            "completed": 1,
            "minutes": 5,
            "accuracy": 80,
            "status": "completed",
        },
    ]
    assert history.replace_entries(path, entries) is True
    loaded = history.load_entries(path)
    assert [row["finished_at"] for row in loaded] == [
        "2026-12-18T10:00:00Z",
        "2026-12-17T10:00:00Z",
    ]
    lines = open(path, encoding="utf-8").read().splitlines()
    assert len(lines) == 2
    assert json.loads(lines[0])["finished_at"] == "2026-12-17T10:00:00Z"
