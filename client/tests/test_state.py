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
    assert values == dict(
        state.SETTINGS_DEFAULTS,
        activities=25,
        minutes=5,
        accuracy=90,
        auto_chain=False,
    )


def test_broken_settings_values_fall_back_to_defaults():
    values = state.normalise_settings(
        {"activities": "many", "minutes": None, "accuracy": [85], "auto_chain": "yes"}
    )
    assert values == state.SETTINGS_DEFAULTS


def test_settings_roundtrip_and_owner_permissions(tmp_path):
    path = tmp_path / "settings.json"
    wanted = {
        "activities": 12,
        "minutes": 30,
        "accuracy": 88,
        "auto_chain": False,
        "language": "fr",
        "appearance": "dark",
        "channel": "beta",
        "notifications": False,
                    "reduce_motion": True,
            "onboarded": True,
            "update_url": "",
        }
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


def test_appearance_choice_falls_back_to_system():
    assert state.normalise_settings({"appearance": "DARK"})["appearance"] == "dark"
    assert state.normalise_settings({"appearance": "sepia"})["appearance"] == "system"


def test_nested_settings_file_is_accepted(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"settings": {"activities": 9}}), encoding="utf-8")
    assert state.load_settings(str(path)) == dict(state.SETTINGS_DEFAULTS, activities=9)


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
        "question": 0,
        "part_id": None,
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


def test_presets_apply_and_match():
    quick = state.apply_preset(state.SETTINGS_DEFAULTS, "quick")
    assert quick["activities"] == 5
    assert quick["minutes"] == 10
    assert state.match_preset(quick) == "quick"

    focus = state.apply_preset(quick, "focus")
    assert focus["activities"] == 10
    assert focus["minutes"] == 25
    assert state.match_preset(focus) == "focus"

    custom = dict(focus, minutes=17)
    assert state.match_preset(custom) == "custom"
    assert state.apply_preset(custom, "missing")["minutes"] == 17
    assert state.apply_preset(None, "marathon")["activities"] == 25


def test_new_preferences_are_normalised():
    values = state.normalise_settings(
        {
            "language": "FR",
            "channel": "beta",
            "notifications": 0,
            "reduce_motion": "yes",
            "onboarded": True,
        }
    )
    assert values["language"] == "fr"
    assert values["channel"] == "beta"
    assert values["notifications"] is True  # non-bool keeps the default
    assert values["reduce_motion"] is False
    assert values["onboarded"] is True

    invalid = state.normalise_settings(
        {"language": "de", "channel": "nightly", "notifications": False}
    )
    assert invalid["language"] == "auto"
    assert invalid["channel"] == "stable"
    assert invalid["notifications"] is False


def test_an_old_settings_file_gets_the_new_defaults(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"settings": {"activities": 7}}), encoding="utf-8")
    loaded = state.load_settings(str(path))
    assert loaded["activities"] == 7
    assert loaded["language"] == "auto"
    assert loaded["channel"] == "stable"
    assert loaded["notifications"] is True
    assert loaded["reduce_motion"] is False
    assert loaded["onboarded"] is False


def test_batch_remembers_the_exact_slide(tmp_path):
    path = tmp_path / "batch.json"
    assert state.save_batch(
        str(path),
        5,
        1,
        url="https://app.global-exam.com/activity/7/content/9",
        question=4,
        part_id=42,
    ) is True
    saved = state.load_batch(str(path))
    assert saved["question"] == 4
    assert saved["part_id"] == 42

    state.save_batch(str(path), 5, 1, question=9999, part_id="42")
    saved = state.load_batch(str(path))
    assert saved["question"] == state.MAX_QUESTION
    assert saved["part_id"] == 42

    state.save_batch(str(path), 5, 1, question=-3, part_id="not-a-number")
    saved = state.load_batch(str(path))
    assert saved["question"] == 0
    assert saved["part_id"] is None


def test_update_url_roundtrips_only_https_values(tmp_path):
    path = tmp_path / "settings.json"
    wanted = {"update_url": "https://gist.example/manifest.json"}
    assert state.save_settings(str(path), wanted) is True
    assert state.load_settings(str(path))["update_url"] == wanted["update_url"]
    assert state.save_settings(str(path), {"update_url": "http://insecure"}) is True
    assert state.load_settings(str(path))["update_url"] == ""
