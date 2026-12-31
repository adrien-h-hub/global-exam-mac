"""Tests for 3.7.40: defects found in the code review."""

import asyncio
import json
import zipfile
from datetime import date, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from client import app
from client.orbit import engine, globalexam, plans, progress, renewal, support
from client.tests.test_engine_recovery import make_controller

ROOT = Path(__file__).resolve().parents[2]
LEVELS_URL = globalexam.LEVELS_URL
ACTIVITY_URL = "https://general.global-exam.com/activity/101/content/1"


def test_release_3740_docs_and_kept_fixes():
    version = (ROOT / "client" / "VERSION").read_text(encoding="utf-8").strip()
    assert version == "3.7.40"
    notes = (ROOT / "RELEASE_NOTES.md").read_text(encoding="utf-8")
    assert "## 3.7.40" in notes
    section = notes.split("## 3.7.40", 1)[1].split("\n## ", 1)[0]
    assert "### Français" in section
    assert "### English" in section
    assert "Global-Exam-Bot-3.7.40-windows-x64.zip" in section
    assert "Global-Exam-Bot-3.7.40-macOS.dmg" in section
    assert "3.7.39" in section
    for old in ("## 3.7.39", "## 3.7.38", "## 3.7.37", "## 3.7.36"):
        assert old in notes
    security = (ROOT / "SECURITY.md").read_text(encoding="utf-8")
    assert "Current release: 3.7.40" in security
    for name in ("README.md", "README.fr.md", "CONTRACTS.md", "requirements.txt"):
        text = (ROOT / name).read_text(encoding="utf-8")
        assert "3.7.40" in text
    migrations = list((ROOT / "supabase" / "migrations").glob("*.sql"))
    assert not any("3740" in item.name for item in migrations)


# -- open_activity: a finished parcours reports why at once ------------------

def _parcours_props(state):
    return {
        "modeItems": {
            "data": [
                {
                    "id": 7,
                    "activities": [
                        {
                            "id": 101,
                            "translations": {"title": "Compréhension écrite"},
                            "stats": {"state": state},
                        }
                    ],
                }
            ]
        }
    }


class LevelsPage:
    """A parcours page whose JSON says DONE and whose rows look live."""

    def __init__(self, props):
        self.url = LEVELS_URL
        self.props = json.dumps({"props": props})
        self.row_reads = 0
        self.clicks = 0

    async def goto(self, url, **_kwargs):
        self.url = url

    async def evaluate(self, script, payload=None):
        if script == globalexam._LIST_ACTIVITY_ROWS_SCRIPT:
            self.row_reads += 1
            return [{"title": "Compréhension écrite", "row_id": "ge-flow-item-7-101"}]
        if script == globalexam._PAGE_PROPS_SCRIPT:
            return self.props
        return None

    async def content(self):
        return ""

    def locator(self, *_args, **_kwargs):
        raise RuntimeError("no DOM locator")

    async def wait_for_load_state(self, *_args, **_kwargs):
        return None

    async def wait_for_url(self, *_args, **_kwargs):
        return None

    async def reload(self, **_kwargs):
        return None


def test_finished_parcours_reports_done_without_clicking_rows():
    async def _no_sleep(_delay):
        return None

    page = LevelsPage(_parcours_props("DONE"))
    logs = []
    opened = asyncio.run(
        globalexam.open_activity(page, log=logs.append, sleep=_no_sleep, timeout=1.0)
    )
    assert opened is False
    assert page.row_reads == 0
    assert page.clicks == 0
    assert any("already DONE" in line for line in logs)


def test_missing_parcours_json_still_uses_the_page_rows():
    async def _no_sleep(_delay):
        return None

    page = LevelsPage({})
    logs = []
    opened = asyncio.run(
        globalexam.open_activity(page, log=logs.append, sleep=_no_sleep, timeout=0.1)
    )
    assert page.row_reads >= 1
    assert any("Page JSON was missing" in line for line in logs)
    assert opened is False


# -- dismiss_result_popups works when the result text is on an activity URL --

class TextResultPage:
    def __init__(self, url=ACTIVITY_URL):
        self.url = url
        self.payloads = []
        self.dismissed = False

    async def evaluate(self, script, payload=None):
        if script == globalexam._RESULT_PAGE_TEXT_SCRIPT:
            return {"bravo": True, "back": True, "answer_controls": False, "active_control": False}
        if script == globalexam._POPUP_CLOSE_SCRIPT:
            self.payloads.append(dict(payload or {}))
            if payload and payload.get("resultPage") and not self.dismissed:
                self.dismissed = True
                return {"closed": True, "selector": "result-skip", "label": "passer a la suite"}
            return {"closed": False}
        return None


def test_dismiss_result_popups_sets_result_flag_when_detected_by_text():
    async def _no_sleep(_delay):
        return None

    page = TextResultPage(ACTIVITY_URL)
    closed = asyncio.run(
        globalexam.dismiss_result_popups(page, sleep=_no_sleep)
    )
    assert closed == 1
    assert page.dismissed is True
    assert page.payloads[0].get("resultPage") is True


def test_regular_close_popups_never_uses_the_result_flag():
    async def _no_sleep(_delay):
        return None

    page = TextResultPage(ACTIVITY_URL)
    asyncio.run(globalexam.close_popups(page, sleep=_no_sleep))
    assert page.payloads
    assert page.payloads[0].get("resultPage") is None


# -- batch resume keeps score, answers and start time ------------------------

def _batch_file(tmp_path, target=25, completed=12, batch_id="batch-1"):
    path = tmp_path / "batch.json"
    path.write_text(
        json.dumps(
            {
                "target": target,
                "completed": completed,
                "url": "",
                "last_result": "",
                "question": 0,
                "part_id": None,
                "batch_id": batch_id,
                "visited": [],
            }
        ),
        encoding="utf-8",
    )
    return path


def _score_controller():
    controller = make_controller()
    controller.batch_id = "batch-1"
    controller.completed_activities = 12
    controller.answers_given = 7
    controller.score_correct = 6
    controller.score_total = 8
    controller.score_available = True
    controller._progress_started_at = 100.0
    return controller


def test_resume_of_the_same_batch_keeps_score_and_start_time(tmp_path):
    saved = engine.orbit_state.load_batch(_batch_file(tmp_path))
    controller = _score_controller()
    assert controller._same_saved_batch(saved, 25) is True
    # The batch-start code only resets the score when this check is false.
    source = (ROOT / "client" / "orbit" / "engine.py").read_text(encoding="utf-8")
    block = source.split("resumed_same_batch = self._same_saved_batch", 1)[1]
    block = block.split("self._last_progress_signature = None", 1)[0]
    assert "if not resumed_same_batch:" in block
    assert "self._reset_batch_score()" in block


def test_new_batch_resets_score_and_start_time(tmp_path):
    controller = _score_controller()
    saved = engine.orbit_state.load_batch(
        _batch_file(tmp_path, completed=0, batch_id="old-batch")
    )
    assert controller._same_saved_batch(saved, 25) is False
    controller._reset_batch_score()
    assert controller.answers_given == 0
    assert controller.score_total == 0
    assert controller.score_available is False
    assert controller._progress_started_at != 100.0


def test_other_batch_ids_and_targets_are_not_the_same_batch(tmp_path):
    controller = _score_controller()
    saved = engine.orbit_state.load_batch(_batch_file(tmp_path, batch_id="other"))
    assert controller._same_saved_batch(saved, 25) is False
    saved = engine.orbit_state.load_batch(_batch_file(tmp_path))
    assert controller._same_saved_batch(saved, 30) is False
    controller.completed_activities = 13
    assert controller._same_saved_batch(saved, 25) is False


# -- finished progress carries the final numbers -----------------------------

def test_finished_progress_keeps_completed_and_target():
    logs, statuses, events = [], [], []
    controller = make_controller(logs=logs, statuses=statuses, events=events)
    controller.completed_activities = 25
    controller.batch_target = 25
    controller.target_activities = 25
    controller.current_total_questions = 20
    controller.current_props = {"activity": {"name": "Lecture"}}
    payload = controller._progress_payload(state="finished")
    assert payload["completed"] == 25
    assert payload["target"] == 25
    assert payload["questions"] == 20
    assert payload["activity"] == "Lecture"


def test_batch_complete_resets_counters_after_the_finished_progress():
    source = (ROOT / "client" / "orbit" / "engine.py").read_text(encoding="utf-8")
    block = source.split(
        'self.log("[BATCH DONE] All requested activities completed!")', 1
    )[1]
    finished = block.index('self._emit_progress("finished", force=True)')
    complete = block.index('"batch_complete"')
    reset = block.index("self.completed_activities = 0")
    assert finished < complete < reset


# -- fast-forward cap follows the activity length ----------------------------

def test_fast_forward_limit_allows_a_saved_slide_past_60():
    source = (ROOT / "client" / "orbit" / "engine.py").read_text(encoding="utf-8")
    assert "min(60, saved_slide + 1)" not in source
    assert "slide_cap = max(1, int(total_q or 0)) + 2" in source
    assert "min(saved_slide + 1, slide_cap)" in source


# -- ETA counts the pause for each question of an activity -------------------

def test_eta_scales_the_question_pause_by_the_question_count():
    payload = {
        "target": 2,
        "completed": 0,
        "question": 0,
        "questions": 20,
        "pause_seconds": 3,
    }
    snapshot = progress.build_snapshot(payload)
    # 2 activities x 20 questions x 3 s = 120 s of pauses.
    assert snapshot["remaining_seconds"] == pytest.approx(120)
    tracker = progress.ProgressTracker()
    tracker.update(payload, now=0)
    assert tracker.remaining(now=0) == pytest.approx(120)


def test_eta_without_questions_stays_per_activity():
    assert progress.estimate_remaining(0, 0, 4, pause_seconds=3) == 12
    snapshot = progress.build_snapshot(
        {"target": 4, "completed": 1, "pause_seconds": 3}
    )
    assert snapshot["remaining_seconds"] == 9


# -- support bundle masks answer text ----------------------------------------

def test_support_bundle_log_masks_answer_text(tmp_path):
    log = tmp_path / "orbitautopilot.log"
    log.write_text(
        "[ANSWER] selected option 'the quick brown fox'\n"
        "2026-12-08 INFO browser launched\n",
        encoding="utf-8",
    )
    archive = support.write_support_bundle(
        str(tmp_path),
        report={"ok": True},
        log_path=str(log),
        timestamp=datetime(2026, 12, 31, 12, 0, 0),
    )
    with zipfile.ZipFile(archive) as bundle:
        text = bundle.read("orbitautopilot.log").decode("utf-8")
    assert "the quick brown fox" not in text
    assert "browser launched" in text


# -- session survives a login on an alternate machine fingerprint ------------

def test_session_store_decodes_with_alternate_hwids(tmp_path):
    from client.orbit.session import SessionStore

    path = tmp_path / "session.bin"
    store = SessionStore(hwid="MAC-A", path=str(path), is_mac=False, keychain=False)
    assert store.save({"username": "u", "license_key": "K"}) is True
    primary_only = SessionStore(
        hwid="MAC-B", path=str(path), is_mac=False, keychain=False
    )
    assert primary_only.load() is None
    with_alternate = SessionStore(
        hwid="MAC-B",
        alternate_hwids=["MAC-A"],
        path=str(path),
        is_mac=False,
        keychain=False,
    )
    assert with_alternate.load() == {"username": "u", "license_key": "K"}


def test_login_window_and_resume_pass_alternate_hwids():
    source = (ROOT / "client" / "app.py").read_text(encoding="utf-8")
    assert "SessionStore(\n            hwid=self.hwids[0], alternate_hwids=self.hwids[1:]\n        )" in source
    assert "SessionStore(hwid=hwids[0], alternate_hwids=hwids[1:]).load()" in source


# -- renewal banner and licence column show the same days --------------------

def test_renewal_banner_uses_the_end_date_over_a_stale_days_left():
    licence = {"end_date": "2026-12-20", "days_left": 5, "renew_url": "https://example.com/r"}
    info = renewal.banner(licence, today=date(2026, 12, 19))
    column = plans.evaluate_licence(licence, today=date(2026, 12, 19))
    assert info["days_left"] == 1
    assert column["days_left"] == 1


def test_renewal_banner_keeps_days_left_when_no_end_date():
    info = renewal.banner({"days_left": 4}, today=date(2026, 12, 19))
    assert info["show"] is True
    assert info["days_left"] == 4


# -- licence states ----------------------------------------------------------

def test_unknown_licence_status_is_not_active():
    today = date(2026, 12, 19)
    assert plans.licence_status({"status": "suspended"}, today) == "expired"
    assert plans.licence_status({"status": "pending"}, today) == "expired"
    assert plans.licence_status({"status": "active", "end_date": "2026-12-31"}, today) == "active"


def test_every_refused_preflight_licence_sets_the_lic_badge_error():
    dashboard = SimpleNamespace(
        license_data={},
        _licence_invalid=False,
        _refresh_licence_plan=lambda: None,
        _tr=lambda key, **kw: key,
        badges=[],
    )

    def set_badge(*args):
        dashboard.badges.append(args)

    dashboard.set_badge = set_badge
    for reason in ("invalid", "blocked", "expired", "pending", "refused", "too_many_running"):
        dashboard._licence_invalid = False
        dashboard.badges = []
        app.GlobalExamDashboard._apply_preflight_licence(
            dashboard,
            {"ok": False, "checks": [{"id": "licence", "status": "fail", "reason": reason}]},
        )
        assert dashboard._licence_invalid is True
        assert dashboard.badges[-1][0] == "LIC"
        assert dashboard.badges[-1][1] == "error"


def test_247_auto_start_handles_too_many_running_and_device_not_registered():
    source = (ROOT / "client" / "app.py").read_text(encoding="utf-8")
    block = source.split("status, resumed = resume_saved_session(secrets)", 1)[1]
    block = block.split("login = LoginWindow(", 1)[0]
    assert '"too_many_running"' in block
    assert '"device_not_registered"' in block
    assert 'i18n.t("auth.too_many_running")' in block
    assert '"auth.device_not_registered"' in block


# -- update installer tie-break and launcher cleanup -------------------------

def _manifest(version, platform_key, digest="a" * 64):
    data = {"version": version}
    if platform_key == "macos":
        data.update(macos_url=f"https://example.invalid/Global-Exam-Bot-{version}.dmg", sha256=digest)
    else:
        data.update(
            windows_url=f"https://example.invalid/Global-Exam-Bot-{version}.zip",
            windows_sha256=digest,
        )
    return data


def test_gist_installer_prefers_the_manifest_with_the_platform_artifact(monkeypatch):
    from scripts import gist_installer

    gist = _manifest("3.7.40", "windows")
    release = _manifest("3.7.40", "macos")

    class Response:
        def __init__(self, payload):
            self._body = json.dumps(payload).encode("utf-8")

        def read(self):
            return self._body

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    def opener(request, timeout=30):
        url = request.full_url if hasattr(request, "full_url") else str(request)
        return Response(gist if "gist" in url else release)

    chosen_macos = gist_installer.fetch_manifest(opener=opener, platform_key="macos")
    chosen_windows = gist_installer.fetch_manifest(opener=opener, platform_key="windows")
    assert chosen_macos.get("macos_url")
    assert chosen_windows.get("windows_url")
    assert gist_installer._validate_release(chosen_macos, "macos")[0] == "3.7.40"


def test_launcher_build_bundles_the_version_file():
    workflow = (ROOT / ".github" / "workflows" / "build-launcher.yml").read_text(encoding="utf-8")
    assert '--add-data "client/VERSION;client"' in workflow
    assert '--add-data "client/VERSION:client"' in workflow


def test_release_workflow_fixes():
    body = (ROOT / ".github" / "workflows" / "build-releases.yml").read_text(encoding="utf-8")
    assert "notarized: ${{ steps.notarize.outcome == 'success' }}" in body
    assert "id: notarize" in body
    # The arm64 smoke test runs on a standard runner that GitHub keeps online.
    smoke = body.split("Live DMG smoke test", 1)[1]
    assert "runner: macos-15\n" in smoke
    # The Gist gets the final manifest, with the macOS DMG, not the Windows-only one.
    gist = body.index("Refresh the update Gist")
    assert gist > body.index("publish-macos:")
    assert body.index("gh release upload \"$TAG\" \"$DMG\"") < gist


def test_macos_helper_keeps_the_legacy_app_when_the_target_is_missing():
    from client import launcher

    script = launcher.build_helper_script(
        source_app="/tmp/src/Global Exam Bot.app",
        target_app="/Applications/Global Exam Bot.app",
        parent_pid=4242,
        expected_version="3.7.40",
    )
    assert (
        'if [ "$orbit_name" = "Global Exam Bot.app" ] || '
        '[ -d "/Applications/Global Exam Bot.app" ]; then'
    ) in script
