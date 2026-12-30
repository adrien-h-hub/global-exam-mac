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
        "questions": 15,
        "minutes": 30,
        "accuracy": 88,
        "rhythm": "prudent",
        "auto_chain": False,
        "language": "fr",
        "appearance": "dark",
        "channel": "beta",
        "notifications": False,
        "reduce_motion": True,
        "stop_on_missing_answer": True,
        "auto_start": True,
        "onboarded": True,
        "update_url": "",
        "update_snooze_version": "3.6.1",
        "update_snooze_until": 1700000000,
        "update_installed_version": "3.6.0",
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
    assert loaded["auto_start"] is False
    assert loaded["onboarded"] is False


def test_non_finite_settings_values_do_not_crash(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(
        '{"settings": {"activities": Infinity, "minutes": -Infinity, '
        '"accuracy": NaN, "update_snooze_until": Infinity}}',
        encoding="utf-8",
    )
    loaded = state.load_settings(str(path))
    assert loaded == state.SETTINGS_DEFAULTS
    for bad in (float("inf"), float("-inf"), float("nan"), "Infinity", "NaN"):
        values = state.normalise_settings(
            {
                "activities": bad,
                "minutes": bad,
                "accuracy": bad,
                "update_snooze_until": bad,
            }
        )
        assert values["activities"] == state.SETTINGS_DEFAULTS["activities"]
        assert values["minutes"] == state.SETTINGS_DEFAULTS["minutes"]
        assert values["accuracy"] == state.SETTINGS_DEFAULTS["accuracy"]
        assert values["update_snooze_until"] == 0
    result = state.resolve_next_step(pause_seconds=float("inf"), questions=20)
    assert isinstance(result["duration_seconds"], int)
    snoozed = state.snooze_update_settings({}, "9.9.9", now=float("inf"), hours=float("nan"))
    assert snoozed["update_snooze_until"] == 0


def test_non_finite_batch_values_are_rejected(tmp_path):
    path = tmp_path / "batch.json"
    for raw in (
        '{"target": Infinity, "completed": 1, "question": 1}',
        '{"target": 5, "completed": NaN, "question": 1}',
        '{"target": 5, "completed": 1, "question": Infinity}',
        '{"target": 5, "completed": 1, "question": -Infinity}',
    ):
        path.write_text(raw, encoding="utf-8")
        assert state.load_batch(str(path)) is None
    path.write_text('{"target": 5, "completed": 1, "question": 1e309}', encoding="utf-8")
    assert state.load_batch(str(path))["question"] == 0
    assert state.save_batch(str(path), float("inf"), 0) is False
    assert state.save_batch(str(path), 5, float("nan")) is False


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


def test_update_popup_is_offered_for_a_newer_version():
    values = state.normalise_settings(None)
    assert state.update_prompt_decision("3.6.0", "3.5.9", values, now=1000) == "offer"
    assert state.update_prompt_decision("3.5.9", "3.5.9", values, now=1000) == "none"
    assert state.update_prompt_decision("3.5.8", "3.5.9", values, now=1000) == "none"


def test_update_popup_is_offered_at_every_launch_until_installed():
    # An old 24-hour snooze or an accepted version in the settings file must
    # not hide the popup: it shows at each launch while the update is missing.
    snoozed = state.snooze_update_settings(state.normalise_settings(None), "3.6.0", now=1000)
    assert snoozed["update_snooze_version"] == "3.6.0"
    assert snoozed["update_snooze_until"] == 1000 + 24 * 3600
    assert state.update_prompt_decision("3.6.0", "3.5.9", snoozed, now=1000) == "offer"
    assert state.update_prompt_decision("3.6.0", "3.5.9", snoozed, now=1000 + 60) == "offer"
    accepted = state.accept_update_settings(snoozed, "3.6.0")
    assert accepted["update_installed_version"] == "3.6.0"
    assert accepted["update_snooze_version"] == ""
    assert accepted["update_snooze_until"] == 0
    # Still on the old build (for example a failed swap): offer again.
    assert state.update_prompt_decision("3.6.0", "3.5.9", accepted, now=1000) == "offer"
    # The update is installed: running version equals the published one.
    assert state.update_prompt_decision("3.6.0", "3.6.0", accepted, now=1000) == "none"
    assert state.update_prompt_decision("3.6.0", "3.6.0", snoozed, now=2000) == "none"
    # A newer version is offered even after an older one was installed.
    assert state.update_prompt_decision("3.7.0", "3.6.0", accepted, now=2000) == "offer"


def test_invalid_update_memory_falls_back_to_defaults():
    values = state.normalise_settings(
        {
            "update_snooze_version": "latest",
            "update_snooze_until": "soon",
            "update_installed_version": "3.6.0-beta.1",
        }
    )
    assert values["update_snooze_version"] == ""
    assert values["update_snooze_until"] == 0
    assert values["update_installed_version"] == "3.6.0-beta.1"


def test_update_url_roundtrips_only_https_values(tmp_path):
    path = tmp_path / "settings.json"
    wanted = {"update_url": "https://gist.example/manifest.json"}
    assert state.save_settings(str(path), wanted) is True
    assert state.load_settings(str(path))["update_url"] == wanted["update_url"]
    assert state.save_settings(str(path), {"update_url": "http://insecure"}) is True
    assert state.load_settings(str(path))["update_url"] == ""


def test_next_step_hides_while_running_or_queued():
    hidden = state.resolve_next_step(running=True, engine_error="boom", saved={"target": 5, "completed": 1})
    assert hidden["kind"] == "hidden"
    assert hidden["actions"] == []
    assert state.resolve_next_step(queued=True, engine_error="boom")["kind"] == "hidden"


def test_next_step_resumes_the_saved_batch_with_slide_and_eta():
    saved = {
        "target": 5,
        "completed": 2,
        "question": 4,
        "url": "https://app.global-exam.com/activity/1/content/2",
    }
    result = state.resolve_next_step(saved=saved, minutes=10)
    assert result["kind"] == "resume"
    assert result["title_key"] == "next.title.resume"
    assert result["body_key"] == "next.resume.body_many_slide"
    assert result["body_params"] == {"left": 3, "total": 5, "slide": 4}
    assert result["left"] == 3
    assert result["total"] == 5
    assert result["duration_seconds"] == 1800
    assert result["primary_action"] == "resume"
    assert result["primary_key"] == "next.action.resume"
    assert result["actions"] == ["resume"]

    singular = state.resolve_next_step(
        saved={"target": 3, "completed": 2, "question": 0}, minutes=15
    )
    assert singular["body_key"] == "next.resume.body_one"
    assert singular["duration_seconds"] == 900

    singular_slide = state.resolve_next_step(
        saved={"target": 3, "completed": 2, "question": 7}, minutes=5
    )
    assert singular_slide["body_key"] == "next.resume.body_one_slide"
    assert singular_slide["body_params"]["slide"] == 7


def test_next_step_retry_uses_paused_validation_and_selected_slide():
    saved = {"target": 5, "completed": 1, "question": 6}
    result = state.resolve_next_step(
        saved=saved,
        paused_error={"reason": "validation", "slide": 6},
        setup_report={"checks": [{"id": "browser", "repair": "install_chromium"}]},
    )
    assert result["kind"] == "error"
    assert result["tone"] == "danger"
    assert result["body_key"] == "next.error.validation"
    assert result["body_params"] == {"slide": 6}
    assert result["primary_action"] == "retry"
    assert result["primary_key"] == "next.action.retry"
    assert result["repair"] == "install_chromium"
    assert result["actions"] == ["retry", "repair", "setup", "support"]

    without_saved = state.resolve_next_step(
        paused_error={"reason": "validation", "slide": 2}
    )
    assert without_saved["primary_key"] == "next.action.retry_plain"
    assert without_saved["repair"] == ""
    assert without_saved["actions"] == ["retry", "setup", "support"]


def test_next_step_classifies_saved_engine_errors():
    cases = {
        "selector": {"message": "waiting for locator('button') timed out"},
        "login": {"first_line": "HTTP 401 unauthorized"},
        "browser": {"message": "No compatible browser could be launched."},
        "generic": {"message": "something odd happened"},
    }
    for expected, error in cases.items():
        result = state.resolve_next_step(engine_error=error)
        assert result["body_key"] == "next.error." + expected, error
        assert result["kind"] == "error"

    missing_anchor = state.resolve_next_step(
        engine_error={"message": "Timeout", "selector_report": {"answers": 0}}
    )
    assert missing_anchor["body_key"] == "next.error.selector"
    assert missing_anchor["error_kind"] == "selector"

    validation_text = state.resolve_next_step(
        engine_error={"message": "Validation stuck on slide 8"},
        saved={"target": 5, "completed": 1, "question": 8},
    )
    assert validation_text["body_key"] == "next.error.validation"
    assert validation_text["body_params"] == {"slide": 8}


def test_next_step_idle_summarises_preset_and_duration():
    result = state.resolve_next_step(
        preset="quick", preset_label="Quick 5", activities=5, minutes=10
    )
    assert result["kind"] == "idle"
    assert result["title_key"] == "next.title.idle"
    assert result["body_key"] == "next.idle.body_many"
    assert result["body_params"] == {"preset": "Quick 5", "activities": 5}
    assert result["duration_seconds"] == 3000
    assert result["primary_action"] == "start"
    assert result["primary_key"] == "next.action.start"
    assert result["actions"] == ["start"]

    one = state.resolve_next_step(activities=1, minutes=5)
    assert one["body_key"] == "next.idle.body_one"
    assert one["duration_seconds"] == 300


def test_next_step_ignores_malformed_saved_batch():
    result = state.resolve_next_step(saved={"target": 5, "completed": 5})
    assert result["kind"] == "idle"
