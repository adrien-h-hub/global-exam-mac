import csv
import io
from datetime import datetime, timezone
import json
import os
import stat

from client.orbit import history

STAMP = "2026-12-09T11:00:00Z"


def make_record(**overrides):
    record = {
        "finished_at": STAMP,
        "target": 5,
        "completed": 5,
        "minutes": 15,
        "accuracy": 85,
        "status": "completed",
    }
    record.update(overrides)
    return record


def test_normalise_record_accepts_a_valid_record():
    record = history.normalise_record(make_record())
    assert record == make_record()


def test_normalise_record_coerces_numeric_strings():
    record = history.normalise_record(
        make_record(target="5", completed="4", minutes="30", accuracy="90", status="STOPPED")
    )
    assert record["target"] == 5
    assert record["completed"] == 4
    assert record["minutes"] == 30
    assert record["accuracy"] == 90
    assert record["status"] == "stopped"


def test_normalise_record_normalises_timestamps_to_utc():
    record = history.normalise_record(make_record(finished_at="2026-12-09T12:00:00+01:00"))
    assert record["finished_at"] == "2026-12-09T11:00:00Z"


def test_normalise_record_rejects_bad_values():
    assert history.normalise_record(None) is None
    assert history.normalise_record("nope") is None
    assert history.normalise_record(make_record(finished_at="")) is None
    assert history.normalise_record(make_record(finished_at="yesterday")) is None
    assert history.normalise_record(make_record(target=0)) is None
    assert history.normalise_record(make_record(target=26)) is None
    assert history.normalise_record(make_record(completed=6)) is None
    assert history.normalise_record(make_record(completed=-1)) is None
    assert history.normalise_record(make_record(minutes=1)) is None
    assert history.normalise_record(make_record(accuracy=100)) is None
    assert history.normalise_record(make_record(status="failed")) is None
    assert history.normalise_record(make_record(target=True)) is None


def test_filter_entries_by_account_and_totals_per_account():
    entries = [
        {"finished_at": "2026-12-15T10:00:00Z", "target": 5, "activities": 5, "completed": 5, "answers": 40, "minutes": 15, "score": 80, "duration": 900, "account": "1"},
        {"finished_at": "2026-12-15T10:05:00Z", "target": 3, "activities": 3, "completed": 3, "answers": 24, "minutes": 10, "score": 60, "duration": 600, "account": "2"},
        {"finished_at": "2026-12-15T10:10:00Z", "target": 2, "activities": 2, "completed": 2, "answers": 10, "minutes": 5, "duration": 300},
    ]
    assert len(history.filter_entries(entries, "all")) == 3
    assert len(history.filter_entries(entries, "1")) == 1
    assert [e["account"] for e in history.filter_entries(entries, "2")] == ["2"]
    assert history.filter_entries(entries, "3") == []
    totals = history.account_totals(entries)
    assert totals["all"]["batches"] == 3
    assert totals["all"]["activities"] == 10
    assert totals["all"]["answers"] == 74
    assert totals["all"]["duration"] == 1800
    assert totals["all"]["score"] == 70
    assert totals["1"]["batches"] == 1
    assert totals["1"]["answers"] == 40
    assert totals["2"]["batches"] == 1
    assert totals["2"]["answers"] == 24


def test_record_batch_keeps_newest_first_and_permissions(tmp_path):
    path = tmp_path / "history.json"
    assert history.record_batch(
        str(path), 5, 5, 15, 85, finished_at="2026-12-08T10:00:00Z"
    )
    assert history.record_batch(
        str(path), 3, 2, 30, 90, status="stopped", finished_at="2026-12-09T10:00:00Z"
    )

    records = history.load_history(str(path))
    assert [record["finished_at"] for record in records] == [
        "2026-12-09T10:00:00Z",
        "2026-12-08T10:00:00Z",
    ]
    assert records[0]["status"] == "stopped"
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    assert history.record_batch(str(path), 0, 0, 15, 85) is False


def test_record_batch_caps_the_history(tmp_path):
    path = tmp_path / "history.json"
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    for index in range(history.MAX_RECORDS + 5):
        assert history.record_batch(
            str(path),
            5,
            5,
            15,
            85,
            finished_at=f"{today}T00:{index % 60:02d}:{index % 60:02d}Z",
        )
    assert len(history.load_history(str(path))) == history.MAX_RECORDS


def test_load_history_tolerates_missing_corrupt_and_wrong_shapes(tmp_path):
    path = tmp_path / "history.json"
    assert history.load_history(str(path)) == []
    assert history.load_history("") == []
    path.write_text("{not json", encoding="utf-8")
    assert history.load_history(str(path)) == []
    path.write_text(json.dumps({"records": []}), encoding="utf-8")
    assert history.load_history(str(path)) == []
    path.write_text(json.dumps([make_record(), "bad", None, make_record(target=0)]), encoding="utf-8")
    assert history.load_history(str(path)) == [make_record()]


def test_summary_ignores_invalid_entries():
    records = [
        make_record(completed=5, minutes=15),
        make_record(completed=2, minutes=30),
        {"finished_at": "bad"},
    ]
    assert history.summary(records) == {"batches": 2, "activities": 7, "minutes": 135}


def test_recent_returns_only_valid_records_up_to_the_limit():
    records = [make_record(), "bad", make_record(completed=1), make_record(completed=2)]
    assert [record["completed"] for record in history.recent(records, 2)] == [5, 1]
    assert history.recent(records, 0) == []
    assert history.recent(records, "bad") == []
    assert history.recent(None) == []


def test_to_csv_has_a_stable_header_and_quotes_fields():
    records = [make_record(completed=1), make_record(status="stopped")]
    text = history.to_csv(records)
    rows = list(csv.DictReader(io.StringIO(text)))
    assert text.splitlines()[0] == "finished_at,target,completed,minutes,accuracy,status"
    assert [row["status"] for row in rows] == ["completed", "stopped"]
    assert rows[0]["finished_at"] == STAMP

    quoted = history.to_csv([make_record(finished_at="2026-12-09T11:00:00Z")])
    assert '"' not in quoted  # no field needs quoting, but csv stays valid
    assert len(list(csv.DictReader(io.StringIO(quoted)))) == 1


def test_export_csv_creates_the_directory_and_owner_only_file(tmp_path):
    path = tmp_path / "nested" / "history.csv"
    assert history.export_csv(str(path), [make_record()]) is True
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    rows = list(csv.DictReader(io.StringIO(path.read_text(encoding="utf-8"))))
    assert rows[0]["target"] == "5"


def test_export_csv_reports_a_failure(tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("not a directory", encoding="utf-8")
    assert history.export_csv(str(blocker / "history.csv"), [make_record()]) is False
    assert history.export_csv("", [make_record()]) is False


def test_clear_history_handles_missing_files(tmp_path):
    path = tmp_path / "history.json"
    assert history.clear_history(str(path)) is True
    history.record_batch(str(path), 5, 5, 15, 85)
    assert history.clear_history(str(path)) is True
    assert history.load_history(str(path)) == []
