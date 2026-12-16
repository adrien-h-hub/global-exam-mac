"""Regression checks for the four v3.7.9 fixes."""

import importlib.util
import types
from pathlib import Path

from client import app
from client.orbit import i18n
from client.tests.test_dashboard_build import FakeCtk, FakeWidget, _bind
from client.tests.test_owner_panel import _owner_dashboard, _sync_action


def _bind_owner_conflict(dashboard):
    _bind(dashboard, "_owner_conflict_username")


def test_owner_overwrite_cancel_does_not_send_overwrite_flag(monkeypatch):
    dashboard = _owner_dashboard(monkeypatch)
    _bind_owner_conflict(dashboard)
    _sync_action(dashboard)
    calls = []
    confirmations = []

    def fake_decide(client, request_id, decision, **kwargs):
        calls.append((request_id, decision, kwargs))
        return {
            "ok": False,
            "error": "licence_belongs_to_other",
            "existing_username": "bob",
        }

    monkeypatch.setattr(app.owner, "decide_account", fake_decide)
    answers = iter([True, False])
    dashboard._owner_confirm = (
        lambda title, message: confirmations.append((title, message)) or next(answers)
    )
    app.GlobalExamDashboard._owner_accept_request(
        dashboard,
        {
            "id": 7,
            "username": "alice",
            "license_key": "KEY-A",
            "desired_plan": "month",
        },
    )
    assert len(calls) == 1
    assert calls[0][2] == {"license_key": "KEY-A", "plan": "month"}
    assert "overwrite" not in calls[0][2]
    assert len(confirmations) == 2
    assert "bob" in confirmations[1][1]
    assert "bob" in dashboard._owner_status_lbl.kwargs["text"]
    assert "blob" not in dashboard._owner_status_lbl.kwargs["text"]


def test_owner_overwrite_confirmation_retries_with_flag(monkeypatch):
    dashboard = _owner_dashboard(monkeypatch)
    _bind_owner_conflict(dashboard)
    _sync_action(dashboard)
    calls = []
    confirmations = []

    def fake_decide(client, request_id, decision, **kwargs):
        calls.append((request_id, decision, kwargs))
        if kwargs.get("overwrite"):
            return {"ok": True}
        return {
            "ok": False,
            "error": "licence_belongs_to_other",
            "existing_username": "bob",
        }

    monkeypatch.setattr(app.owner, "decide_account", fake_decide)
    dashboard._owner_confirm = (
        lambda title, message: confirmations.append((title, message)) or True
    )
    app.GlobalExamDashboard._owner_accept_request(
        dashboard,
        {
            "id": 7,
            "username": "alice",
            "license_key": "KEY-A",
            "desired_plan": "exam",
        },
    )
    assert calls[0][2] == {"license_key": "KEY-A", "plan": "exam"}
    assert calls[1][2] == {
        "license_key": "KEY-A",
        "plan": "exam",
        "overwrite": True,
    }
    assert len(confirmations) == 2
    assert "bob" in confirmations[1][1]
    assert dashboard._owner_status_lbl.kwargs["text"] == i18n.t(
        "owner.success.accepted"
    )


def test_owner_overwrite_copy_exists_in_both_languages():
    for language in ("en", "fr"):
        for key in (
            "owner.confirm.overwrite_title",
            "owner.confirm.overwrite_body",
            "owner.error.licence_belongs_to_other",
        ):
            text = i18n.translate(
                language,
                key,
                username="alice",
                existing_username="bob",
            )
            assert text != key
            if key == "owner.confirm.overwrite_body":
                assert "bob" in text and "alice" in text
            elif key == "owner.error.licence_belongs_to_other":
                assert "bob" in text


def test_login_build_ui_keeps_the_fitted_geometry(monkeypatch):
    monkeypatch.setattr(app, "ctk", FakeCtk)
    monkeypatch.setattr(app, "BrandMark", FakeWidget)
    monkeypatch.setattr(app, "LanguageSwitch", FakeWidget)
    calls = []

    class LoginFake(FakeWidget):
        def geometry(self, value):
            calls.append(("geometry", value))

        def minsize(self, *args):
            calls.append(("minsize", args))

    login = LoginFake()
    login.appearance = "light"
    login.version = "3.7.9"
    login.platform_name = "macOS"
    login.session = types.SimpleNamespace(load=lambda: {})
    for name in (
        "toggle_password_visibility",
        "verify_license",
        "open_account_request",
        "activate_device",
        "open_renew_url",
        "on_language_toggle",
    ):
        setattr(login, name, lambda *args, **kwargs: None)
    _bind(login, "_build_ui", app.LoginWindow)
    app.LoginWindow._build_ui(login)
    assert calls == []
    assert login.login_card.kwargs["width"] == 520
    source = Path("client/app.py").read_text(encoding="utf-8")
    assert 'self.geometry("960x700")' not in source


def test_owner_licence_actions_wrap_in_two_columns(monkeypatch):
    monkeypatch.setattr(app, "ctk", FakeCtk)
    dashboard = types.SimpleNamespace(
        _owner_colors=app.ui.dashboard_style("light"),
        _owner_licences_box=FakeWidget(),
        _owner_licence_cards=[],
        _owner_licence_filter_cards=[],
        _owner_licence_filter="all",
        _owner_licence_rows=[],
        _owner_can_admin=True,
        _tr=lambda key, **kwargs: i18n.t(key, **kwargs),
        append_log=lambda *args: None,
    )
    buttons = []

    class GridButton(FakeWidget):
        def grid(self, *args, **kwargs):
            self.manager = "grid"
            self.grid_kwargs = kwargs
            return None

    def action_button(parent, key, command, role="outline"):
        button = GridButton()
        button.kwargs["text"] = i18n.t(key)
        button.kwargs["width"] = 150
        buttons.append(button)
        return button

    for name in (
        "_owner_extend_licence",
        "_owner_change_plan",
        "_owner_set_device_slots",
        "_owner_set_renewal",
        "_owner_block_licence",
        "_owner_unblock_licence",
        "_owner_extend_licence_days",
    ):
        setattr(dashboard, name, lambda *args, **kwargs: None)
    dashboard._owner_action_button = action_button
    for name in (
        "_owner_is_expiring_soon",
        "_owner_set_licence_filter",
        "_owner_plan_label",
        "_owner_status_label",
        "_owner_clear_cards",
        "_owner_render_licences",
    ):
        _bind(dashboard, name)
    dashboard._owner_render_licences(
        [
            {
                "license_key": "KEY-A",
                "username": "alice",
                "plan": "month",
                "end_date": "2027-01-01",
                "status": "active",
            }
        ]
    )
    assert len(buttons) >= 5
    assert all(button.manager == "grid" for button in buttons)
    assert [button.grid_kwargs["column"] for button in buttons[:4]] == [0, 1, 0, 1]
    assert [button.grid_kwargs["row"] for button in buttons[:4]] == [0, 0, 1, 1]
    assert all(button.kwargs["width"] == 150 for button in buttons)


def _load_windows_script():
    path = (
        Path(__file__).resolve().parents[2] / "scripts" / "verify_windows_real_update.py"
    )
    spec = importlib.util.spec_from_file_location("verify_windows_real_update_379", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_windows_smoke_skips_when_previous_zip_download_fails(
    tmp_path, monkeypatch, capsys
):
    script = _load_windows_script()
    exe = tmp_path / "Global Exam Bot.exe"
    exe.write_bytes(b"new")
    monkeypatch.setattr(script.sys, "platform", "win32")
    monkeypatch.setattr(script.sys, "argv", ["script", str(exe)])
    monkeypatch.setattr(script, "current_version", lambda: "3.7.8")
    monkeypatch.setattr(script, "previous_release_version", lambda current: "3.7.7")

    def failing_download(url, destination):
        if url.endswith("manifest.json"):
            destination.write_text(
                '{"version":"3.7.7","windows_sha256":"abc"}', encoding="utf-8"
            )
            return
        raise OSError("network unavailable")

    monkeypatch.setattr(script, "download", failing_download)
    assert script.main() == 0
    output = capsys.readouterr().out
    assert "Skipping Windows real-update check" in output
    assert "3.7.7" in output


def test_windows_smoke_skips_when_previous_lookup_fails(monkeypatch, capsys):
    script = _load_windows_script()
    monkeypatch.setattr(script.sys, "platform", "win32")
    monkeypatch.setattr(script, "current_version", lambda: "3.7.8")

    def fail_lookup(current):
        raise OSError("api unavailable")

    monkeypatch.setattr(script, "previous_release_version", fail_lookup)
    assert script.main() == 0
    output = capsys.readouterr().out
    assert "Skipping Windows real-update check" in output


def test_windows_smoke_downloads_the_previous_release_zip_and_checks_version():
    source = Path("scripts/verify_windows_real_update.py").read_text(encoding="utf-8")
    assert "Global Exam Bot.exe.version" in source
    assert '"--version"' in source
    assert "version sidecar is wrong after restart" in source
    assert "Skipping Windows real-update check" in source


def test_security_document_matches_current_release():
    security = Path("SECURITY.md").read_text(encoding="utf-8")
    version = Path("client/VERSION").read_text(encoding="utf-8").strip()
    assert f"Current release: {version}" in security
    assert "licence_cache.json" in security
    assert "session.bin" in security
    assert "create_support_ticket" in security
    assert "3.5.8" not in security
