import json
import os
import stat

from client.orbit import state


def test_defaults_are_complete_and_sane():
    values = state.normalise_settings(None)
    assert values == state.SETTINGS_DEFAULTS


def test_settings_are_clamped_to_slider_ranges():
    values = state.normalise_settings(
        {"activities": 99, "minutes": 1, "accuracy": "90", "auto_chain": False}
    )
    assert values == {"activities": 25, "minutes": 5, "accuracy": 90, "auto_chain": False}


def test_broken_settings_values_fall_back_to_defaults():
    values = state.normalise_settings(
        {"activities": "many", "minutes": None, "accuracy": [85], "auto_chain": "yes"}
    )
    assert values == state.SETTINGS_DEFAULTS


def test_settings_roundtrip_and_owner_permissions(tmp_path):
    path = tmp_path / "settings.json"
    wanted = {"activities": 12, "minutes": 30, "accuracy": 88, "auto_chain": False}
    assert state.save_settings(str(path), wanted) is True
    assert state.load_settings(str(path)) == wanted
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600


def test_missing_and_corrupt_settings_use_defaults(tmp_path):
    path = tmp_path / "settings.json"
    assert state.load_settings(str(path)) == state.SETTINGS_DEFAULTS
    path.write_text("{not json", encoding="utf-8")
    assert state.load_settings(str(path)) == state.SETTINGS_DEFAULTS
    path.write_text(json.dumps({"settings": {"activities": 7}}), encoding="utf-8")
    assert state.load_settings(str(path))["activities"] == 7


def test_nested_settings_file_is_accepted(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"settings": {"activities": 9}}), encoding="utf-8")
    assert state.load_settings(str(path)) == {
        "activities": 9,
        "minutes": 15,
        "accuracy": 85,
        "auto_chain": True,
    }


def test_batch_roundtrip_and_clear(tmp_path):
    path = tmp_path / "batch.json"
    assert state.load_batch(str(path)) is None
    assert state.save_batch(
        str(path),
        25,
        4,
        url="https://app.global-exam.com/activity/42/content/7",
        last_result="https://app.global-exam.com/activity/42/result",
    ) is True
    assert state.load_batch(str(path)) == {
        "target": 25,
        "completed": 4,
        "url": "https://app.global-exam.com/activity/42/content/7",
        "last_result": "https://app.global-exam.com/activity/42/result",
    }
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    assert state.clear_batch(str(path)) is True
    assert state.load_batch(str(path)) is None
    assert state.clear_batch(str(path)) is True


def test_batch_refuses_foreign_or_insecure_resume_urls(tmp_path):
    path = tmp_path / "batch.json"
    assert state.save_batch(str(path), 5, 1, url="javascript:alert(1)") is True
    saved = state.load_batch(str(path))
    assert saved["url"] == ""
    assert saved["last_result"] == ""
    state.save_batch(str(path), 5, 1, url="https://evil.example/activity")
    assert state.load_batch(str(path))["url"] == ""


def test_invalid_batch_values_are_rejected(tmp_path):
    path = tmp_path / "batch.json"
    assert state.save_batch(str(path), 0, 0) is False
    assert state.save_batch(str(path), 5, 5) is False
    assert state.save_batch(str(path), 5, -1) is False
    assert state.save_batch(str(path), "x", 1) is False

    path.write_text(json.dumps({"target": 5, "completed": 5}), encoding="utf-8")
    assert state.load_batch(str(path)) is None
    path.write_text(json.dumps({"target": "five", "completed": 1}), encoding="utf-8")
    assert state.load_batch(str(path)) is None
    path.write_text("[1, 2]", encoding="utf-8")
    assert state.load_batch(str(path)) is None


def test_save_failure_is_reported_not_raised(tmp_path):
    directory = tmp_path / "file"
    directory.write_text("not a directory", encoding="utf-8")
    assert state.save_settings(str(directory / "settings.json"), {}) is False
    assert state.save_batch(str(directory / "batch.json"), 5, 1) is False
