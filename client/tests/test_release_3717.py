"""Tests for 3.7.17: Pause button, GlobalExam persistence and Windows relaunch."""

import types
from pathlib import Path

import pytest

from client import app, launcher
from client.orbit import config, i18n, keepalive
from client.orbit.session import SessionStore
from client.tests.test_dashboard_build import FakeCtk, FakeWidget

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(autouse=True)
def restore_language():
    previous = i18n.get_language()
    yield
    i18n.set_language(previous)


class Configured:
    def __init__(self):
        self.kwargs = {}

    def configure(self, **kwargs):
        self.kwargs.update(kwargs)

    def get(self):
        return self.kwargs.get("text", "")


def _build_dashboard(monkeypatch):
    monkeypatch.setattr(app, "ctk", FakeCtk)
    monkeypatch.setattr(app, "BrandMark", FakeWidget)
    monkeypatch.setattr(app, "OrbitDial", FakeWidget)
    monkeypatch.setattr(app, "LanguageSwitch", FakeWidget)
    monkeypatch.setattr(app, "StatusBadge", FakeWidget)
    monkeypatch.setattr(app, "detect_installed_browsers", lambda: [])
    monkeypatch.setattr(app, "playwright_chromium_installed", lambda: False)
    dashboard = types.SimpleNamespace(
        appearance="light",
        version="3.7.17",
        platform_name="Windows",
        db_status=True,
        settings=app.orbit_state.normalise_settings({}),
        _full_size=(680, 810),
        _log_box_height=146,
        _static_texts=[],
        _themed_buttons=[],
        _tool_buttons=[],
        bot=types.SimpleNamespace(authorized_email="test@example.com", running=False),
    )
    dashboard.configure = lambda **kwargs: None
    dashboard._tr = lambda key, **kwargs: i18n.t(key, **kwargs)
    for name in (
        "_static",
        "_button",
        "_tool_button",
        "_tool_width",
        "_stable_tool_width",
        "_stable_button_width",
        "_update_button_width",
        "_preset_display",
        "_preset_menu_values",
        "_short_licence",
        "_fit_hero_wraps",
        "open_devices",
        "open_renew_url",
        "_sync_rhythm_buttons",
        "_sync_question_buttons",
        "_reset_update_button",
        "_update_locked",
        "_build_next_step_card",
        "_build_summary_card",
    ):
        setattr(
            dashboard,
            name,
            types.MethodType(getattr(app.GlobalExamDashboard, name), dashboard),
        )
    for name in (
        "on_questions_change",
        "toggle_custom_questions",
        "save_custom_questions",
        "on_settings_change",
        "on_preset_change",
        "on_language_toggle",
        "start_bot",
        "stop_bot",
        "open_history",
        "copy_log",
        "check_for_updates",
        "on_update_press",
        "export_support_bundle",
        "open_setup_check",
        "restart_engine",
        "test_validation_click",
        "open_preferences",
        "_next_step_primary",
        "_next_step_repair",
        "_sync_action_buttons",
    ):
        setattr(dashboard, name, lambda *args, **kwargs: None)
    app.GlobalExamDashboard._build_ui(dashboard)
    return dashboard


# -- 1. Pause button visible beside Start ----------------------------------


def test_pause_button_is_visible_beside_start_in_both_languages(monkeypatch):
    i18n.set_language("en")
    dashboard = _build_dashboard(monkeypatch)
    assert dashboard.stop_btn.kwargs["text"] == "Pause"
    assert dashboard.stop_btn.args[0] is dashboard.start_btn.args[0]
    assert dashboard.stop_btn.winfo_manager() == "pack"
    assert dashboard.stop_btn.kwargs["width"] == app.design_b.STOP_BUTTON_WIDTH
    assert any(
        widget is dashboard.stop_btn and key == "pause"
        for widget, _option, key, _kwargs in dashboard._static_texts
    )
    calls = []
    dashboard.stop_bot = lambda: calls.append("pause")
    dashboard.stop_btn.kwargs["command"]()
    assert calls == ["pause"]

    i18n.set_language("fr")
    assert i18n.t("pause") == "Pause"
    assert i18n.translate("en", "pause") == "Pause"
    assert i18n.translate("fr", "pause") == "Pause"


# -- 2. GlobalExam credentials persist and reload after an update ----------


def _credential_dashboard(store=None):
    tick = Configured()
    status = Configured()
    dashboard = types.SimpleNamespace(
        globalexam_email_entry=types.SimpleNamespace(get=lambda: "user@example.com"),
        globalexam_password_entry=types.SimpleNamespace(get=lambda: "secret"),
        globalexam_status_lbl=status,
        globalexam_password_saved_lbl=tick,
        _globalexam_store=store,
        _globalexam_email="",
        _globalexam_password="",
        _globalexam_password_saved=False,
        bot=types.SimpleNamespace(),
        appearance="light",
        _tr=lambda key, **kwargs: i18n.t(key, **kwargs),
        append_log=lambda _line: None,
    )
    for name in (
        "_create_globalexam_store",
        "_load_globalexam_credentials",
        "save_globalexam_account",
    ):
        setattr(
            dashboard,
            name,
            types.MethodType(getattr(app.GlobalExamDashboard, name), dashboard),
        )
    return dashboard, tick, status


def test_globalexam_credentials_save_and_reload_after_update(tmp_path, monkeypatch):
    path = tmp_path / "globalexam.bin"
    monkeypatch.setattr(config, "GLOBALEXAM_SESSION_PATH", str(path))
    monkeypatch.setattr(app, "candidate_hwids", lambda: ["hwid-primary", "hwid-fallback"])

    dashboard, tick, status = _credential_dashboard()
    assert dashboard.save_globalexam_account() is True
    assert dashboard._globalexam_password_saved is True
    assert tick.kwargs["text"] == i18n.t("globalexam.password_saved")
    assert status.kwargs["text"] == i18n.t("globalexam.saved")
    assert path.is_file()
    raw = path.read_text(encoding="ascii")
    assert "user@example.com" not in raw
    assert "secret" not in raw

    # Simulate a fresh process after the update: same data folder and file.
    restarted, restarted_tick, _status = _credential_dashboard()
    assert restarted._load_globalexam_credentials() is True
    assert restarted._globalexam_email == "user@example.com"
    assert restarted._globalexam_password == "secret"
    assert restarted._globalexam_password_saved is True
    assert restarted._globalexam_store.backend == "file"
    assert restarted_tick.kwargs == {}

    # A changed primary fingerprint still finds the saved account.
    monkeypatch.setattr(app, "candidate_hwids", lambda: ["new-primary", "hwid-primary"])
    changed, _tick, _status = _credential_dashboard()
    assert changed._load_globalexam_credentials() is True
    assert changed._globalexam_email == "user@example.com"


def test_globalexam_save_failure_never_shows_a_false_saved_tick(tmp_path, monkeypatch):
    monkeypatch.setattr(
        config, "GLOBALEXAM_SESSION_PATH", str(tmp_path / "globalexam.bin")
    )
    dashboard, tick, status = _credential_dashboard()
    dashboard._create_globalexam_store = lambda: None
    assert dashboard.save_globalexam_account() is False
    assert dashboard._globalexam_password_saved is False
    assert tick.kwargs["text"] == ""
    assert status.kwargs["text"] == i18n.t("globalexam.save_failed")


def test_session_store_accepts_alternate_hwid_candidates(tmp_path):
    path = tmp_path / "globalexam.bin"
    store = SessionStore(hwid="old-hwid", path=str(path), is_mac=False, keychain=False)
    assert store.save({"email": "user@example.com", "password": "secret"}) is True
    reloaded = SessionStore(
        hwid="new-hwid",
        alternate_hwids=["old-hwid"],
        path=str(path),
        is_mac=False,
        keychain=False,
    )
    assert reloaded.load() == {"email": "user@example.com", "password": "secret"}
    assert reloaded.hwid == "old-hwid"


# -- 3. Windows update removes old copies and repairs shortcuts/Run key ----


def test_windows_update_repairs_shortcuts_and_removes_old_copy():
    target = r"C:\Users\A\AppData\Local\Global Exam Bot\Global Exam Bot.exe"
    old = r"C:\Users\A\Downloads\Global-Exam-Bot-3.7.15-windows-x64\Global Exam Bot.exe"
    helper = launcher.build_windows_helper_script(
        r"C:\tmp\staged\Global Exam Bot.exe",
        target,
        4242,
        result_path=r"C:\tmp\result.json",
        expected_version="3.7.17",
        old_exe=old,
    )
    relocation = launcher.build_windows_relocation_script(
        old,
        target,
        4242,
    )
    for script in (helper, relocation):
        assert "function Repair-OrbitLaunchLinks" in script
        assert "HKCU:\\Software\\Microsoft\\Windows\\CurrentVersion\\Run" in script
        assert "OrbitAutoPilot" in script
        assert "WScript.Shell" in script
        assert "TargetPath = $orbitTarget" in script
        assert "Remove-Item -LiteralPath $orbitOldTarget" in script
        assert "Repair-OrbitLaunchLinks" in script
        assert script.index("$env:PYINSTALLER_RESET_ENVIRONMENT = '1'") < script.index(
            "Start-Process"
        )
    assert "Repair-OrbitLaunchLinks\r\n$newProcess = $null" in helper
    assert helper.index("Write-OrbitUpdateResult 'success'") < helper.index(
        "Repair-OrbitLaunchLinks\r\n$newProcess = $null"
    )
    assert f"Wait-OrbitFileUnlocked -Path '{old}' -Seconds 60" in helper
    assert "Remove-OrbitObsolete\r\nRepair-OrbitLaunchLinks\r\nStart-Process" in relocation


class FakeWinregKey:
    def __init__(self, values):
        self.values = values

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False


def test_windows_run_key_is_repointed_to_current_executable(monkeypatch):
    values = {keepalive.WINDOWS_RUN_VALUE: r'"C:\Old\Global Exam Bot.exe" --supervise'}
    writes = []

    class FakeWinreg:
        HKEY_CURRENT_USER = object()
        KEY_READ = 1
        KEY_SET_VALUE = 2
        REG_SZ = 1

        @staticmethod
        def OpenKey(_root, _path, _reserved, _access):
            return FakeWinregKey(values)

        @staticmethod
        def QueryValueEx(_key, name):
            if name not in values:
                raise FileNotFoundError(name)
            return values[name], 1

        @staticmethod
        def SetValueEx(_key, name, _reserved, _kind, value):
            writes.append((name, value))
            values[name] = value

    command = [r"C:\Users\A\AppData\Local\Global Exam Bot\Global Exam Bot.exe", "--supervise"]
    assert keepalive.refresh_windows_login_command(
        command=command, winreg_module=FakeWinreg
    ) is True
    assert writes == [
        (
            keepalive.WINDOWS_RUN_VALUE,
            r'"C:\Users\A\AppData\Local\Global Exam Bot\Global Exam Bot.exe" --supervise',
        )
    ]
    values.clear()
    assert keepalive.refresh_windows_login_command(
        command=command, winreg_module=FakeWinreg
    ) is False


# -- release metadata ------------------------------------------------------


def test_release_3717_docs_and_kept_fixes():
    version = (ROOT / "client" / "VERSION").read_text(encoding="utf-8").strip()
    assert version == "3.7.19"
    notes = (ROOT / "RELEASE_NOTES.md").read_text(encoding="utf-8")
    assert "## 3.7.17" in notes
    section = notes.split("## 3.7.17", 1)[1].split("\n## ", 1)[0]
    assert "### Français" in section
    assert "### English" in section
    assert "Global-Exam-Bot-3.7.17-windows-x64.zip" in section
    assert "Global-Exam-Bot-3.7.17-macOS.dmg" in section
    for kept in ("3.7.14", "3.7.15", "3.7.16"):
        assert kept in section
    security = (ROOT / "SECURITY.md").read_text(encoding="utf-8")
    assert "Current release: 3.7.19" in security
    workflow = (ROOT / ".github/workflows/build-releases.yml").read_text(
        encoding="utf-8"
    )
    assert workflow.count("pyinstaller==6.9.0") == 2
    launcher_source = (ROOT / "client" / "launcher.py").read_text(encoding="utf-8")
    assert "PYINSTALLER_RESET_ENVIRONMENT" in launcher_source
    for name in ("README.md", "README.fr.md", "CONTRACTS.md", "requirements.txt"):
        text = (ROOT / name).read_text(encoding="utf-8")
        assert "3.7.19" in text
        assert "3.7.18" not in text
    migrations = list((ROOT / "supabase" / "migrations").glob("*.sql"))
    assert not any("3717" in item.name for item in migrations)
