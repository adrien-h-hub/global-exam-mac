import json
import os
import stat
from datetime import datetime, timezone

from client.orbit import history

NOW = datetime(2026, 12, 15, 12, 0, tzinfo=timezone.utc)


def make_entry(**overrides):
    entry = {
        "finished_at": "2026-12-15T10:00:00Z",
        "activities": 5,
        "target": 5,
        "completed": 5,
        "answers": 40,
        "score": 80,
        "duration": 900,
        "minutes": 15,
        "accuracy": 85,
        "restarts": 1,
        "licence_state": "valid",
        "status": "completed",
        "batch_id": "batch-1",
        "activity": "Grammar",
    }
    entry.update(overrides)
    return entry


def test_record_entry_writes_one_json_line_with_owner_only_mode(tmp_path):
    path = tmp_path / "history.jsonl"
    assert history.record_entry(str(path), make_entry()) is True
    lines = path.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    assert json.loads(lines[0])["answers"] == 40
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    loaded = history.load_entries(str(path))
    assert loaded[0]["score"] == 80
    assert loaded[0]["duration"] == 900


def test_record_entry_accepts_a_minimal_new_entry(tmp_path):
    path = tmp_path / "history.jsonl"
    assert history.record_entry(
        str(path),
        {
            "finished_at": "2026-12-15T10:00:00Z",
            "activities": 5,
            "completed": 5,
            "answers": 40,
            "score": 0,
            "duration": 900,
            "licence_state": "valid",
        },
    )
    entry = history.load_entries(str(path))[0]
    assert entry["score"] == 0
    assert entry["status"] == "completed"
    assert entry["minutes"] == 3


def test_record_entry_replaces_a_same_batch_with_a_newer_or_completed_row(tmp_path):
    path = tmp_path / "history.jsonl"
    assert history.record_entry(
        str(path),
        make_entry(status="stopped", finished_at="2026-12-15T10:00:00Z", answers=10),
    ) is True
    assert history.record_entry(
        str(path),
        make_entry(status="stopped", finished_at="2026-12-15T10:30:00Z", answers=20),
    ) is True
    assert history.record_entry(
        str(path),
        make_entry(status="completed", finished_at="2026-12-15T11:00:00Z", answers=40),
    ) is True
    entries = history.load_entries(str(path))
    assert len(entries) == 1
    assert entries[0]["status"] == "completed"
    assert entries[0]["answers"] == 40
    assert entries[0]["finished_at"] == "2026-12-15T11:00:00Z"
    # An older stopped row for the same batch does not replace a completed row.
    assert history.record_entry(
        str(path),
        make_entry(status="stopped", finished_at="2026-12-15T09:00:00Z", answers=1),
    ) is False
    assert history.load_entries(str(path))[0]["status"] == "completed"


def test_record_entry_stop_resume_complete_keeps_the_completed_row(tmp_path):
    path = tmp_path / "history.jsonl"
    assert history.record_entry(
        str(path),
        make_entry(status="stopped", finished_at="2026-12-15T10:00:00Z", completed=2, answers=8),
    )
    assert history.record_entry(
        str(path),
        make_entry(status="completed", finished_at="2026-12-15T11:00:00Z", completed=5, answers=40),
    )
    entries = history.load_entries(str(path))
    assert len(entries) == 1
    assert entries[0]["status"] == "completed"
    assert entries[0]["completed"] == 5
    assert entries[0]["answers"] == 40


def test_record_entry_caps_lines_and_drops_old_entries(tmp_path, monkeypatch):
    path = tmp_path / "history.jsonl"
    monkeypatch.setattr(history, "MAX_LINES", 3)
    monkeypatch.setattr(history, "MAX_AGE_DAYS", 1)
    monkeypatch.setattr(history, "_cutoff", lambda now=None: NOW.replace(day=14))
    for index in range(5):
        assert history.record_entry(
            str(path),
            make_entry(
                finished_at=f"2026-12-15T0{index}:00:00Z",
                batch_id=f"batch-{index}",
            ),
        )
    entries = history.load_entries(str(path))
    assert [entry["batch_id"] for entry in entries] == ["batch-4", "batch-3", "batch-2"]


def test_totals_cover_today_and_this_week():
    entries = [
        make_entry(finished_at="2026-12-15T09:00:00Z", answers=10, duration=300),
        make_entry(finished_at="2026-12-14T09:00:00Z", answers=20, duration=600, batch_id="b2"),
        make_entry(finished_at="2026-12-13T09:00:00Z", answers=30, duration=900, batch_id="b3"),
        make_entry(finished_at="2026-12-01T09:00:00Z", answers=40, duration=1200, batch_id="b4"),
    ]
    totals = history.totals(entries, now=NOW)
    assert totals["today"] == {"batches": 1, "answers": 10, "seconds": 300}
    assert totals["week"] == {"batches": 2, "answers": 30, "seconds": 900}


def test_empty_history_has_zero_totals_and_empty_charts():
    assert history.totals([], now=NOW) == {
        "today": {"batches": 0, "answers": 0, "seconds": 0},
        "week": {"batches": 0, "answers": 0, "seconds": 0},
    }
    series = history.daily_series([], days=14, now=NOW)
    assert len(series) == 14
    assert all(entry["seconds"] == 0 and entry["score"] is None for entry in series)
    assert history.chart_points([], 100, 50) == []
    assert history.bar_rects([], 100, 50) == []


def test_daily_series_sums_time_and_averages_available_scores():
    entries = [
        make_entry(finished_at="2026-12-15T09:00:00Z", duration=300, score=70, batch_id="a"),
        make_entry(finished_at="2026-12-15T10:00:00Z", duration=600, score=90, batch_id="b"),
        make_entry(finished_at="2026-12-14T10:00:00Z", duration=120, score=None, batch_id="c"),
    ]
    series = history.daily_series(entries, days=2, now=NOW)
    assert series[0]["date"].isoformat() == "2026-12-14"
    assert series[0]["seconds"] == 120
    assert series[0]["score"] is None
    assert series[1]["seconds"] == 900
    assert series[1]["score"] == 80


def test_chart_points_and_bars_handle_flat_and_missing_values():
    assert history.chart_points([0, 10], 100, 50) == [(0.0, 50.0), (100.0, 0.0)]
    assert history.chart_points([5, 5], 100, 50) == [(0.0, 25.0), (100.0, 25.0)]
    assert history.chart_points([1, None, 3], 100, 50)[1] is None
    bars = history.bar_rects([0, 10], 100, 50, gap=0)
    assert bars[0] == (0.0, 50.0, 50.0, 50.0)
    assert bars[1] == (50.0, 0.0, 100.0, 50.0)


def test_record_batch_keeps_new_fields_and_legacy_shape(tmp_path):
    path = tmp_path / "history.jsonl"
    assert history.record_batch(
        str(path),
        5,
        4,
        15,
        85,
        status="stopped",
        finished_at="2026-12-15T10:00:00Z",
        answers=32,
        score=75,
        duration=800,
        restarts=2,
        licence_state="valid",
        batch_id="batch-x",
        activity="Listening",
    )
    entry = history.load_entries(str(path))[0]
    assert entry["answers"] == 32
    assert entry["score"] == 75
    assert entry["duration"] == 800
    assert entry["restarts"] == 2
    assert entry["licence_state"] == "valid"
    assert entry["activity"] == "Listening"
    legacy = history.load_history(str(path))[0]
    assert legacy["completed"] == 4
    assert legacy["status"] == "stopped"


def test_recent_entries_returns_the_newest_twenty(tmp_path):
    path = tmp_path / "history.jsonl"
    for index in range(25):
        history.record_entry(
            str(path),
            make_entry(
                finished_at=f"2026-12-15T{index % 24:02d}:{index:02d}:00Z",
                batch_id=f"batch-{index}",
            ),
        )
    assert len(history.recent_entries(history.load_entries(str(path)), 20)) == 20
