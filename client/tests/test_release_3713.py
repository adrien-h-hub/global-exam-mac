"""Tests for 3.7.13: Discord alerts, live screen, tray, hidden GlobalExam login,
activity navigation and the shared selector module.
"""

import asyncio
import io
import json
import sys
import types
import urllib.error
from types import SimpleNamespace

import pytest

from client import app
from client.orbit import (
    auth,
    discord_alert,
    engine,
    globalexam,
    i18n,
    liveview,
    preflight,
    support,
    tray,
)

from client.orbit.session import SessionStore
from client.tests.test_dashboard_build import FakeCtk, FakeWidget


# ---------------------------------------------------------------------------
# 1. Discord support alert
# ---------------------------------------------------------------------------


def test_discord_payload_exact_shape_and_200_char_description():
    long_text = "Line one\n" + ("x" * 260)
    payload = discord_alert.build_ticket_payload(
        ticket_number=12,
        username="alice",
        version="3.7.13",
        os_name="Windows",
        description=long_text,
    )
    assert set(payload) == {"username", "content", "allowed_mentions"}
    assert payload["username"] == "Global Exam Bot"
    assert payload["allowed_mentions"] == {
        "users": ["1069960682981826601"]
    }
    assert payload["content"].startswith(
        "<@1069960682981826601> New support ticket #12 from alice (v3.7.13, Windows): Line one "
    )
    description_part = payload["content"].split(": ", 1)[1]
    assert len(description_part) == 200
    assert "\n" not in payload["content"]


def test_discord_message_uses_fallbacks_and_normalises_spaces():
    message = discord_alert.build_ticket_message(
        7, "  bob  ", " 3.7.13 ", "macOS", "  screen   stuck\n since   morning  "
    )
    assert message == (
        "<@1069960682981826601> New support ticket #7 from bob (v3.7.13, macOS): screen stuck since morning"
    )


def test_load_webhook_url_prefers_bundled_secrets_and_rejects_non_https(monkeypatch):
    good = "https://discord.com/api/webhooks/123/token"
    assert discord_alert.load_webhook_url(secrets={"DISCORD_WEBHOOK_URL": good}) == good
    assert (
        discord_alert.load_webhook_url(secrets={"DISCORD_WEBHOOK_URL": "http://bad"})
        == ""
    )
    assert (
        discord_alert.load_webhook_url(secrets={"DISCORD_WEBHOOK_URL": "https://x.test/a"})
        == ""
    )

    monkeypatch.setattr(
        auth, "load_secrets", lambda filename="ge_secrets.json": ({"DISCORD_WEBHOOK_URL": good}, None)
    )
    assert discord_alert.load_webhook_url(environ={}) == good


def test_load_webhook_url_reads_bundled_file_next_to_supabase_keys(tmp_path, monkeypatch):
    path = tmp_path / "ge_secrets.json"
    path.write_text(
        json.dumps(
            {
                "SUPABASE_URL": "https://example.test",
                "SUPABASE_KEY": "anon",
                "DISCORD_WEBHOOK_URL": "https://discord.com/api/webhooks/55/abc",
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(auth, "resolve_resource_path", lambda filename="ge_secrets.json": str(path))
    data, error = auth.load_secrets()
    assert error is None
    assert data["DISCORD_WEBHOOK_URL"] == "https://discord.com/api/webhooks/55/abc"


def test_send_payload_posts_json_and_treats_204_as_success():
    captured = {}

    class Response:
        status = 204

        def read(self):
            return b""

        def close(self):
            captured["closed"] = True

    def opener(request, timeout=None):
        captured["request"] = request
        captured["timeout"] = timeout
        return Response()

    payload = discord_alert.build_ticket_payload(1, "u", "3.7.13", "Windows", "help")
    result = discord_alert.send_payload(
        "https://discord.com/api/webhooks/1/token", payload, timeout=3, opener=opener
    )
    assert result == {"ok": True, "status": 204}
    request = captured["request"]
    assert request.method == "POST"
    assert request.get_header("Content-type") == "application/json"
    assert json.loads(request.data.decode("utf-8")) == payload
    assert captured["timeout"] == 3.0
    assert captured["closed"] is True


def test_send_payload_contains_http_and_network_errors():
    def http_error(request, timeout=None):
        raise urllib.error.HTTPError(request.full_url, 500, "bad", {}, None)

    def network_error(request, timeout=None):
        raise OSError("offline")

    payload = {"username": "Global Exam Bot", "content": "x", "allowed_mentions": {"users": ["1069960682981826601"]}}
    url = "https://discord.com/api/webhooks/1/token"
    assert discord_alert.send_payload(url, payload, opener=http_error)["ok"] is False
    failed = discord_alert.send_payload(url, payload, opener=network_error)
    assert failed == {"ok": False, "error": "OSError"}


def test_notify_ticket_saved_skips_when_no_webhook_or_contains_failures():
    assert (
        discord_alert.notify_ticket_saved(
            ticket_number=1,
            username="u",
            version="3.7.13",
            os_name="Windows",
            description="x",
            secrets={},
            environ={},
            background=False,
        )
        is False
    )
    seen = []

    def opener(request, timeout=None):
        seen.append(json.loads(request.data.decode("utf-8")))
        raise OSError("down")

    result = discord_alert.notify_ticket_saved(
        ticket_number=2,
        username="u",
        version="3.7.13",
        os_name="Windows",
        description="help",
        webhook_url="https://discord.com/api/webhooks/2/token",
        background=False,
        opener=opener,
    )
    assert result is False
    assert seen[0]["allowed_mentions"] == {
        "users": ["1069960682981826601"]
    }
    assert seen[0]["content"].startswith(
        "<@1069960682981826601> New support ticket #2 from u"
    )


def test_discord_ping_user_id_constant_and_secret_override(monkeypatch):
    assert discord_alert.DISCORD_PING_USER_ID == "1069960682981826601"
    assert discord_alert.load_ping_user_id(secrets={}, environ={}) == "1069960682981826601"
    assert (
        discord_alert.load_ping_user_id(
            secrets={"DISCORD_PING_USER_ID": "123456789012345678"}, environ={}
        )
        == "123456789012345678"
    )
    assert (
        discord_alert.load_ping_user_id(
            secrets={"DISCORD_PING_USER_ID": "bad"}, environ={}
        )
        == "1069960682981826601"
    )
    payload = discord_alert.build_ticket_payload(
        3, "u", "3.7.13", "Windows", "help", ping_user_id="123456789012345678"
    )
    assert payload["content"].startswith("<@123456789012345678> ")
    assert payload["allowed_mentions"] == {"users": ["123456789012345678"]}


def test_support_create_ticket_alerts_discord_after_save_and_survives_failure(monkeypatch):
    class Client:
        def __init__(self, response):
            self.response = response
            self.calls = []

        def rpc(self, name, params):
            self.calls.append((name, dict(params)))
            return self

        def execute(self):
            if isinstance(self.response, Exception):
                raise self.response
            return types.SimpleNamespace(data=self.response)

    alerts = []
    monkeypatch.setattr(
        discord_alert,
        "notify_ticket_saved",
        lambda **kwargs: alerts.append(kwargs) or True,
    )
    result = support.create_ticket(
        Client({"ok": True, "ticket_number": 12}),
        username="alice",
        license_key="KEY",
        hwid="HWID",
        version="3.7.13",
        os_name="Windows",
        description="screen stuck",
    )
    assert result == {"ok": True, "ticket_number": 12}
    assert alerts == [
        {
            "ticket_number": 12,
            "username": "alice",
            "version": "3.7.13",
            "os_name": "Windows",
            "description": "screen stuck",
        }
    ]

    # A broken Discord notifier must not change the saved ticket result.
    monkeypatch.setattr(
        discord_alert,
        "notify_ticket_saved",
        lambda **kwargs: (_ for _ in ()).throw(RuntimeError("discord down")),
    )
    assert support.create_ticket(
        Client({"ok": True, "ticket_number": 13}),
        username="alice",
        license_key="KEY",
        hwid="HWID",
        version="3.7.13",
        os_name="Windows",
    ) == {"ok": True, "ticket_number": 13}

    # No Discord call when the database refuses the ticket.
    alerts.clear()
    assert support.create_ticket(
        Client({"ok": False, "error": "rate_limited"}),
        username="alice",
        license_key="KEY",
        hwid="HWID",
        version="3.7.13",
        os_name="Windows",
    ) == {"ok": False, "error": "rate_limited"}
    assert alerts == []


def test_build_secrets_script_writes_discord_webhook_next_to_supabase(tmp_path, monkeypatch):
    sys.path.insert(0, "scripts")
    try:
        import write_build_secrets
    finally:
        sys.path.pop(0)
    env = {
        "GE_SECRETS_JSON": json.dumps({"SUPABASE_URL": "https://x.test", "SUPABASE_KEY": "anon"}),
        "DISCORD_WEBHOOK_URL": "https://discord.com/api/webhooks/9/token",
    }
    output = tmp_path / "ge_secrets.json"
    write_build_secrets.write_secrets(str(output), env)
    data = json.loads(output.read_text(encoding="utf-8"))
    assert data["SUPABASE_URL"] == "https://x.test"
    assert data["DISCORD_WEBHOOK_URL"] == "https://discord.com/api/webhooks/9/token"
    with pytest.raises(ValueError):
        write_build_secrets.build_secrets({"GE_SECRETS_JSON": "{}"})
    workflow = open(".github/workflows/build-releases.yml", encoding="utf-8").read()
    assert "DISCORD_WEBHOOK_URL: ${{ secrets.DISCORD_WEBHOOK_URL }}" in workflow
    assert "scripts/write_build_secrets.py" in workflow


# ---------------------------------------------------------------------------
# 2. Live view
# ---------------------------------------------------------------------------


def test_liveview_action_and_idle_messages():
    assert liveview.clean_action("  hello\n world  ") == "hello world"
    assert liveview.clean_action("x" * 200).endswith("…")
    tr = lambda key, **kwargs: i18n.translate("en", key, **kwargs)
    assert liveview.format_live_status({"action": "Question 3/20"}, tr) == "Question 3/20"
    assert liveview.format_live_status({"running": True}, tr) == tr("live.screen.action_working")
    assert liveview.format_live_status({"running": False, "browser_ready": True}, tr) == tr("live.screen.idle")
    assert liveview.format_live_status({}, tr) == tr("live.screen.waiting")


def test_liveview_decode_frame_handles_valid_and_bad_bytes():
    from PIL import Image

    buffer = io.BytesIO()
    Image.new("RGB", (40, 30), (10, 20, 30)).save(buffer, format="JPEG")
    image = liveview.decode_frame(buffer.getvalue(), max_width=20, max_height=20)
    assert image is not None
    assert max(image.size) <= 20
    assert liveview.decode_frame(b"not an image") is None
    assert liveview.decode_frame(None) is None


def test_bot_controller_captures_last_frame_and_action():
    controller = engine.BotController(*(lambda *a, **k: None,) * 4)
    good = b"jpeg-frame"

    class Page:
        url = "https://app.global-exam.com/activity/1/content/2"

        def __init__(self):
            self.calls = 0
            self.fail = False

        async def screenshot(self, **kwargs):
            self.calls += 1
            assert kwargs.get("type") == "jpeg"
            if self.fail:
                raise RuntimeError("closed")
            return good

    page = Page()
    controller.page = page
    assert asyncio.run(controller.capture_live_frame()) is True
    controller.report_live_action("Question 3/20")
    snapshot = controller.live_view_snapshot()
    assert snapshot["frame"] == good
    assert snapshot["action"] == "Question 3/20"
    assert snapshot["running"] is False
    assert snapshot["browser_ready"] is False

    page.fail = True
    assert asyncio.run(controller.capture_live_frame()) is False
    assert controller.live_view_snapshot()["frame"] == good
    controller.report_live_action("A" * 300)
    assert len(controller.live_view_snapshot()["action"]) == 160


def test_bot_live_view_activation_starts_and_cancels_capture(monkeypatch):
    controller = engine.BotController(*(lambda *a, **k: None,) * 4)
    calls = []

    class Future:
        def __init__(self):
            self.cancelled = False

        def done(self):
            return False

        def cancel(self):
            self.cancelled = True

    future = Future()

    class Loop:
        def is_running(self):
            return True

    def run_coroutine_threadsafe(coroutine, loop):
        calls.append(coroutine)
        coroutine.close()
        return future

    monkeypatch.setattr(engine.asyncio, "run_coroutine_threadsafe", run_coroutine_threadsafe)
    controller.loop = Loop()
    controller.page = object()
    controller.set_live_view_active(True)
    assert controller.live_capture_enabled is True
    assert calls
    assert controller._live_capture_future is future
    controller.set_live_view_active(False)
    assert controller.live_capture_enabled is False
    assert future.cancelled is True
    assert controller._live_capture_future is None


def test_live_screen_popup_polls_updates_and_closes(monkeypatch):
    monkeypatch.setattr(app, "ctk", FakeCtk)
    monkeypatch.setattr(app, "liveview", liveview)

    class Window(FakeWidget):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.destroyed = False

        def destroy(self):
            self.destroyed = True

    events = []
    bot = SimpleNamespace(
        live_view_snapshot=lambda: {
            "frame": None,
            "action": "Question 3/20",
            "running": True,
            "browser_ready": True,
        },
        set_live_view_active=lambda active: events.append(("live", active)),
        engine_alive=False,
        running=False,
    )
    content = FakeWidget()
    footer = FakeWidget()
    window = Window()
    dashboard = SimpleNamespace(
        _closed=False,
        bot=bot,
        appearance="light",
        _live_window=None,
        _live_job=None,
        _live_photo=None,
        _live_frame_data=None,
        _tr=lambda key, **kwargs: i18n.t(key, **kwargs),
        after_calls=[],
        after_cancel_calls=[],
        destroyed=[],
    )

    def open_dialog(attribute, prefix, *args):
        setattr(dashboard, attribute, window)
        return window, (lambda: None), content, footer, app.ui.dashboard_style("light")

    dashboard._open_dialog = open_dialog
    dashboard._dialog_button = lambda *args, **kwargs: FakeWidget()
    dashboard.after = lambda delay, callback: (
        dashboard.after_calls.append((delay, callback))
        or f"job{len(dashboard.after_calls)}"
    )
    dashboard.after_cancel = lambda job: dashboard.after_cancel_calls.append(job)
    for name in (
        "open_live_screen",
        "_paint_live_snapshot",
        "_refresh_live_screen",
        "_close_live_screen",
    ):
        setattr(dashboard, name, types.MethodType(getattr(app.GlobalExamDashboard, name), dashboard))

    app.GlobalExamDashboard.open_live_screen(dashboard)
    assert dashboard._live_window is window
    assert events[0] == ("live", True)
    assert dashboard._live_action_lbl.kwargs["text"] == "Question 3/20"
    assert dashboard.after_calls[-1][0] == liveview.LIVE_REFRESH_MS

    dashboard._close_live_screen()
    assert window.destroyed is True
    assert dashboard._live_window is None
    assert events[-1] == ("live", False)
    assert dashboard.after_cancel_calls


# ---------------------------------------------------------------------------
# 3. Background mode / tray
# ---------------------------------------------------------------------------


class FakeMenuItem:
    def __init__(self, text, callback, default=False):
        self.text = text
        self.callback = callback
        self.default = default


class FakeMenu:
    def __init__(self, *items):
        self.items = list(items)


class FakeIcon:
    last = None

    def __init__(self, icon_id, image, title, menu):
        self.id = icon_id
        self.image = image
        self.title = title
        self.menu = menu
        self.detached = False
        self.stopped = False
        FakeIcon.last = self

    def run_detached(self):
        self.detached = True

    def stop(self):
        self.stopped = True


def test_tray_controller_starts_menu_and_forwards_show_quit():
    shown, quit_calls = [], []
    fake = SimpleNamespace(Menu=FakeMenu, MenuItem=FakeMenuItem, Icon=FakeIcon)
    controller = tray.TrayController(
        lambda: shown.append(True),
        lambda: quit_calls.append(True),
        image_factory=lambda: object(),
        tr=lambda key: i18n.translate("en", key),
    )
    assert controller.start(pystray_module=fake) is True
    assert controller.running is True
    icon = FakeIcon.last
    assert icon.detached is True
    assert [item.text for item in icon.menu.items] == ["Show Global Exam Bot", "Quit"]
    icon.menu.items[0].callback()
    icon.menu.items[1].callback()
    assert shown == [True] and quit_calls == [True]
    assert controller.stop() is True
    assert icon.stopped is True
    assert controller.running is False


def test_tray_controller_reports_missing_backend_without_raising(monkeypatch):
    monkeypatch.setitem(sys.modules, "pystray", None)
    controller = tray.TrayController(lambda: None, lambda: None)
    assert controller.start() is False
    assert controller.running is False
    assert controller.error


def test_tray_french_labels_use_i18n():
    tr = lambda key: i18n.translate("fr", key)
    fake = SimpleNamespace(Menu=FakeMenu, MenuItem=FakeMenuItem, Icon=FakeIcon)
    controller = tray.TrayController(
        lambda: None, lambda: None, image_factory=lambda: object(), tr=tr
    )
    controller.start(pystray_module=fake)
    assert [item.text for item in FakeIcon.last.menu.items] == [
        "Afficher Global Exam Bot",
        "Quitter",
    ]


def _background_dashboard():
    events = []
    tray_stub = SimpleNamespace(stop=lambda: events.append("tray-stop"), running=True)
    dashboard = SimpleNamespace(
        _closed=False,
        _tray_ready=True,
        _tray=tray_stub,
        _hidden_to_tray=False,
        _force_quit=False,
        _licence_invalid=False,
        exit_code=0,
        _update_restart_pending=False,
        _update_restart_job=None,
        _update_poll_job=None,
        _scale_job=None,
        _settings_job=None,
        _multi_bot=None,
        bot=SimpleNamespace(running=True, shutdown_requested=False, browser_ready=True),
        appearance="light",
        version="3.7.13",
        _tr=lambda key, **kwargs: i18n.t(key, **kwargs),
        geometry=lambda: "680x810+10+10",
        withdraw=lambda: events.append("withdraw"),
        deiconify=lambda: events.append("deiconify"),
        lift=lambda: events.append("lift"),
        focus_force=lambda: events.append("focus"),
        destroy=lambda: events.append("destroy"),
        _save_settings_now=lambda: events.append("save-settings"),
        _report_offline_status=lambda: None,
        _live_window=None,
        after=lambda *args: None,
        after_cancel=lambda *args: None,
    )
    for name in ("hide_to_tray", "_show_from_tray", "quit_app", "on_close"):
        setattr(
            dashboard,
            name,
            types.MethodType(getattr(app.GlobalExamDashboard, name), dashboard),
        )
    return dashboard, events


def test_close_window_hides_to_tray_and_keeps_bot_running(monkeypatch):
    monkeypatch.setattr(app.ui, "save_window_geometry", lambda *a, **k: None)
    dashboard, events = _background_dashboard()
    app.GlobalExamDashboard.on_close(dashboard)
    assert events == ["save-settings", "withdraw"]
    assert dashboard._closed is False
    assert dashboard._hidden_to_tray is True
    assert dashboard.bot.running is True
    assert dashboard.bot.shutdown_requested is False

    app.GlobalExamDashboard._show_from_tray(dashboard)
    assert "deiconify" in events and "lift" in events and "focus" in events
    assert dashboard._hidden_to_tray is False


def test_explicit_quit_actually_stops_bot_and_tray(monkeypatch):
    monkeypatch.setattr(app.ui, "save_window_geometry", lambda *a, **k: None)
    dashboard, events = _background_dashboard()
    dashboard.hide_to_tray()
    assert dashboard._hidden_to_tray is True
    app.GlobalExamDashboard.quit_app(dashboard)
    assert dashboard._closed is True
    assert dashboard.bot.running is False
    assert dashboard.bot.shutdown_requested is True
    assert "tray-stop" in events
    assert "destroy" in events
    assert dashboard._tray_ready is False


def test_dashboard_setup_tray_wires_show_and_quit_without_crashing(monkeypatch):
    created = []

    class FakeTray:
        def __init__(self, on_show, on_quit, **kwargs):
            created.append((on_show, on_quit, kwargs))
            self.error = ""

        def start(self):
            return True

    monkeypatch.setattr(app, "IS_MAC", True)
    monkeypatch.setattr(app, "IS_WINDOWS", False)
    monkeypatch.setattr(app.tray_module, "TrayController", FakeTray)
    logs = []
    dashboard = SimpleNamespace(
        _tray=None,
        _tray_ready=False,
        version="3.7.13",
        _tr=lambda key, **kwargs: i18n.t(key, **kwargs),
        append_log=logs.append,
    )
    setattr(
        dashboard,
        "_setup_tray",
        types.MethodType(app.GlobalExamDashboard._setup_tray, dashboard),
    )
    assert dashboard._setup_tray() is True
    assert dashboard._tray_ready is True
    assert created and callable(created[0][0]) and callable(created[0][1])
    assert logs and "Background mode ready" in logs[-1]


def test_24_7_and_update_exits_do_not_hide_to_tray(monkeypatch):
    monkeypatch.setattr(app.ui, "save_window_geometry", lambda *a, **k: None)
    dashboard, events = _background_dashboard()
    dashboard.exit_code = app.keepalive.EXIT_BATCH_DONE
    app.GlobalExamDashboard.on_close(dashboard)
    assert dashboard._closed is True
    assert "destroy" in events and "withdraw" not in events

    dashboard2, events2 = _background_dashboard()
    dashboard2._update_restart_pending = False
    dashboard2._force_quit = True
    app.GlobalExamDashboard.on_close(dashboard2)
    assert dashboard2._closed is True
    assert "destroy" in events2 and "withdraw" not in events2


def test_dashboard_has_live_and_quit_buttons_and_globalexam_fields(monkeypatch):
    # The normal dashboard build test is extended in a focused way here.
    dashboard = app.GlobalExamDashboard.__new__(app.GlobalExamDashboard)
    # Reuse the existing fake-build fixture style without a display.
    monkeypatch.setattr(app, "ctk", FakeCtk)
    monkeypatch.setattr(app, "BrandMark", FakeWidget)
    monkeypatch.setattr(app, "OrbitDial", FakeWidget)
    monkeypatch.setattr(app, "LanguageSwitch", FakeWidget)
    monkeypatch.setattr(app, "StatusBadge", FakeWidget)
    monkeypatch.setattr(app, "detect_installed_browsers", lambda: [])
    monkeypatch.setattr(app, "playwright_chromium_installed", lambda: False)
    # Build on a SimpleNamespace like test_dashboard_build does.
    dashboard = SimpleNamespace(
        appearance="light",
        version="3.7.13",
        platform_name="Windows",
        db_status=True,
        settings=app.orbit_state.normalise_settings({}),
        _full_size=(680, 810),
        _log_box_height=146,
        _static_texts=[],
        _themed_buttons=[],
        _tool_buttons=[],
        bot=SimpleNamespace(authorized_email="test@example.com", running=False),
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
    assert dashboard.live_screen_btn.kwargs["text"] == "Bot screen"
    assert dashboard.quit_btn.kwargs["text"] == "Quit"
    assert dashboard.globalexam_save_btn.kwargs["text"] == "Save account"
    assert dashboard.globalexam_password_entry.kwargs["show"] == "*"


def test_save_globalexam_account_validates_and_restarts_hidden_signin(tmp_path):
    configured = []
    restarted = []
    label = SimpleNamespace(kwargs={})
    label.configure = lambda **kwargs: label.kwargs.update(kwargs)
    bot = SimpleNamespace(
        set_globalexam_credentials=lambda email, password: configured.append((email, password)),
        engine_alive=True,
        browser_ready=True,
        running=False,
    )
    logs = []
    dashboard = SimpleNamespace(
        globalexam_email_entry=SimpleNamespace(get=lambda: "  user@example.com "),
        globalexam_password_entry=SimpleNamespace(get=lambda: " secret "),
        globalexam_status_lbl=label,
        bot=bot,
        appearance="light",
        _tr=lambda key, **kwargs: i18n.t(key, **kwargs),
        append_log=logs.append,
        restart_engine=lambda: restarted.append(True),
        _globalexam_store=SessionStore(
            hwid="test-hwid",
            path=str(tmp_path / "globalexam.bin"),
            is_mac=False,
            keychain=False,
        ),
    )
    assert app.GlobalExamDashboard.save_globalexam_account(dashboard) is True
    assert configured == [("user@example.com", " secret ")]
    assert label.kwargs["text"] == "GlobalExam account saved."
    assert logs == ["[GLOBALEXAM] Account saved for this session."]
    assert restarted == [True]

    dashboard.globalexam_email_entry = SimpleNamespace(get=lambda: "")
    assert app.GlobalExamDashboard.save_globalexam_account(dashboard) is False
    assert label.kwargs["text"] == "Enter the GlobalExam email and password."


# ---------------------------------------------------------------------------
# 4. GlobalExam login, hidden browser and selector module
# ---------------------------------------------------------------------------


class FakeLocator:
    def __init__(self, page, selector, count):
        self.page = page
        self.selector = selector
        self._count = count
        self.is_first = False

    @property
    def first(self):
        clone = FakeLocator(self.page, self.selector, self._count)
        clone.is_first = True
        return clone

    async def count(self):
        return self._count

    async def is_visible(self):
        return self._count > 0

    async def fill(self, value):
        self.page.filled.append((self.selector, value))

    async def click(self):
        self.page.clicked.append(self.selector)
        self.page.on_click(self.selector)

    async def press(self, key):
        self.page.pressed.append(key)
        self.page.on_click("enter")


class FakeLoginPage:
    def __init__(self, url=None, with_form=True, submit_to=None, error=""):
        self.url = url or globalexam.LOGIN_URL
        self.with_form = with_form
        self.submit_to = submit_to
        self.error = error
        self.filled = []
        self.clicked = []
        self.pressed = []
        self.visited = []
        self.wait_calls = 0

    def locator(self, selector):
        if self.with_form and selector in globalexam.LOGIN_EMAIL_SELECTORS:
            count = 1
        elif self.with_form and selector in globalexam.LOGIN_PASSWORD_SELECTORS:
            count = 1
        elif self.with_form and selector in globalexam.LOGIN_SUBMIT_SELECTORS:
            count = 1
        else:
            count = 0
        return FakeLocator(self, selector, count)

    async def goto(self, url, **kwargs):
        self.visited.append(url)
        self.url = url

    async def wait_for_load_state(self, *args, **kwargs):
        self.wait_calls += 1

    def on_click(self, selector):
        if selector in globalexam.LOGIN_SUBMIT_SELECTORS and self.submit_to:
            self.url = self.submit_to

    async def evaluate(self, script, arg=None):
        if script == globalexam._ERROR_TEXT_SCRIPT:
            return self.error
        if script == globalexam._CLICK_CONTROL_SCRIPT:
            if self.submit_to:
                self.url = self.submit_to
                return {"clicked": True, "text": "submit"}
            return {"clicked": False}
        return None


async def _no_sleep(_seconds):
    await asyncio.sleep(0)


def test_globalexam_selector_module_holds_urls_css_and_labels():
    assert globalexam.LOGIN_URL == "https://auth.global-exam.com/login"
    assert globalexam.HOME_URL == "https://general.global-exam.com/"
    assert globalexam.LEVELS_URL == "https://general.global-exam.com/levels/content"
    assert globalexam.SELECTORS["login_url"] == globalexam.LOGIN_URL
    assert globalexam.LOGIN_EMAIL_SELECTORS[0] == 'input[name="email"]'
    assert globalexam.LOGIN_PASSWORD_SELECTORS[0] == 'input[name="password"]'
    assert globalexam.LOGIN_SUBMIT_SELECTORS[0] == 'button[data-testid="login-button"]'
    assert "Se connecter" in globalexam.LOGIN_SUBMIT_LABELS
    assert "#axeptio_btn_acceptAll" in globalexam.POPUP_SELECTORS
    assert 'button[aria-label="Sélectionner un module du parcours"]' in globalexam.SELECTORS["module_selector"]
    assert globalexam.is_login_url(globalexam.LOGIN_URL) is True
    assert globalexam.is_activity_page("https://general.global-exam.com/activity/1/content/2") is True
    assert globalexam.is_activity_page("https://general.global-exam.com/activity/1/result") is False
    assert globalexam.is_levels_page(globalexam.LEVELS_URL) is True
    assert globalexam.is_home_page(globalexam.HOME_URL) is True


def test_globalexam_login_fills_form_submits_and_never_logs_password():
    page = FakeLoginPage(submit_to=globalexam.HOME_URL)
    logs = []
    assert asyncio.run(
        globalexam.login(
            page,
            "user@example.com",
            "TOP-SECRET-PASS",
            log=logs.append,
            sleep=_no_sleep,
            timeout=2,
        )
    ) is True
    filled = dict(page.filled)
    assert "user@example.com" in filled.values()
    assert "TOP-SECRET-PASS" in filled.values()
    assert page.clicked
    assert any("Signed in successfully" in line for line in logs)
    assert "TOP-SECRET-PASS" not in "\n".join(logs)


def test_globalexam_login_reports_refusal_without_leaking_password():
    page = FakeLoginPage(submit_to=None, error="Invalid email or password")
    logs = []
    assert asyncio.run(
        globalexam.login(
            page,
            "user@example.com",
            "SECRET",
            log=logs.append,
            sleep=_no_sleep,
            timeout=0.05,
        )
    ) is False
    joined = "\n".join(logs)
    assert "Sign-in refused: Invalid email or password" in joined
    assert "SECRET" not in joined


def test_globalexam_login_missing_form_fails_cleanly():
    page = FakeLoginPage(url=globalexam.LOGIN_URL, with_form=False)
    logs = []
    assert asyncio.run(
        globalexam.login(
            page,
            "user@example.com",
            "pass",
            log=logs.append,
            sleep=_no_sleep,
            timeout=0.02,
        )
    ) is False
    assert page.filled == []
    assert any("form not found" in line for line in logs)


def test_globalexam_login_skips_when_already_signed_in():
    page = FakeLoginPage(url="https://www.global-exam.com/")
    logs = []
    assert asyncio.run(
        globalexam.login(
            page, "u@example.com", "p", log=logs.append, sleep=_no_sleep, timeout=1
        )
    ) is True
    assert page.filled == []
    assert any("Already signed in" in line for line in logs)


class FakeActivityPage:
    def __init__(self, start_url=None, state="TODO"):
        self.url = start_url or globalexam.HOME_URL
        self.state = state
        self.filled = []
        self.clicked = []
        self.pressed = []
        self.visited = []
        self.home_clicked = False
        self.circle_clicked = False
        self.action_clicked = False
        self.mouse_clicks = []
        self.mouse = SimpleNamespace(click=self._mouse_click)

    async def _mouse_click(self, x, y):
        self.mouse_clicks.append((x, y))
        self.circle_clicked = True

    def locator(self, selector):
        return FakeLocator(self, selector, 0)

    async def goto(self, url, **kwargs):
        self.visited.append(url)
        self.url = url

    async def wait_for_load_state(self, *args, **kwargs):
        return None

    def _props(self):
        return {
            "modeItems": {
                "data": [
                    {
                        "id": 7,
                        "translations": {"title": "Module 1"},
                        "activities": [
                            {
                                "id": 99,
                                "name": "Reading",
                                "translations": {"title": "Reading"},
                                "stats": {"state": self.state},
                            }
                        ],
                    }
                ]
            }
        }

    async def evaluate(self, script, arg=None):
        if script == globalexam._POPUP_CLOSE_SCRIPT:
            return {"closed": False}
        if script == globalexam._PAGE_PROPS_SCRIPT:
            if globalexam.is_levels_page(self.url):
                return json.dumps({"props": self._props()})
            return None
        if script == globalexam._LIST_ACTIVITY_ROWS_SCRIPT:
            return []
        if script == globalexam._CLICK_CONTROL_SCRIPT:
            selectors = (arg or {}).get("selectors") or []
            if any("levels/content" in selector for selector in selectors):
                self.home_clicked = True
                self.url = globalexam.LEVELS_URL
                return {"clicked": True, "text": "continuer"}
            return {"clicked": False}
        if script == globalexam._PREPARE_ACTIVITY_ROW_SCRIPT:
            if globalexam.is_levels_page(self.url):
                return {"found": True, "kind": "button", "label": "reading"}
            return {"found": False}
        if script == globalexam._ACTIVITY_ROW_BOX_SCRIPT:
            if globalexam.is_levels_page(self.url):
                return {"found": True, "x": 100, "y": 200, "kind": "button"}
            return {"found": False}
        if script == globalexam._CLICK_ROW_ACTION_SCRIPT:
            self.action_clicked = True
            self.url = "https://general.global-exam.com/activity/99/content/1"
            return {"clicked": True, "text": "Lancer"}
        return None


def test_globalexam_open_activity_clicks_activities_then_starts_first_activity():
    page = FakeActivityPage()

    def on_click(page_self, selector):
        page_self.url = "https://general.global-exam.com/activity/99/content/1"

    page.on_circle = lambda: on_click(page, "")
    logs = []
    assert asyncio.run(
        globalexam.open_activity(page, log=logs.append, sleep=_no_sleep, timeout=2)
    ) is True
    assert page.home_clicked is True
    assert page.circle_clicked is True
    assert page.action_clicked is True
    assert page.url == "https://general.global-exam.com/activity/99/content/1"
    joined = "\n".join(logs)
    assert "Home 'Continuer' link clicked" in joined
    assert "Selected activity: 'Reading'" in joined
    assert "Clicked the activity circle" in joined
    assert "Activity page opened" in joined


def test_globalexam_open_activity_returns_true_when_already_on_activity():
    page = FakeActivityPage("https://general.global-exam.com/activity/1/content/2")
    assert asyncio.run(globalexam.open_activity(page, sleep=_no_sleep, timeout=0.1)) is True
    assert page.visited == []


def test_globalexam_open_activity_reports_missing_activity_and_login_guard():
    logs = []
    page = FakeActivityPage()
    page.state = "DONE"
    page.url = globalexam.LEVELS_URL
    assert asyncio.run(
        globalexam.open_activity(page, log=logs.append, sleep=_no_sleep, timeout=0.02)
    ) is False
    assert any("already DONE" in line for line in logs)

    login_logs = []
    login_page = FakeActivityPage(globalexam.LOGIN_URL)
    assert asyncio.run(
        globalexam.open_activity(login_page, log=login_logs.append, sleep=_no_sleep, timeout=0.1)
    ) is False
    assert any("not signed in" in line for line in login_logs)


def test_headless_launch_plan_hides_every_browser_and_prefers_chromium():
    installed = [
        engine.BrowserCandidate("Google Chrome", "/chrome", "executable", "chrome"),
        engine.BrowserCandidate("Brave Browser", "/brave", "path", "/brave"),
    ]
    hidden = engine.build_launch_plan(
        "/profile", ["--no-first-run"], installed, chromium_ready=True, headless=True
    )
    assert hidden
    assert all(options["headless"] is True for _label, options, _persistent in hidden)
    assert "Chromium" in hidden[0][0]
    assert any("Chrome" in label for label, _opts, _persistent in hidden)
    visible = engine.build_launch_plan(
        "/profile", [], installed, chromium_ready=True
    )
    assert all(options["headless"] is False for _label, options, _persistent in visible)
    assert visible[0][0].startswith("Google Chrome")


def test_bot_controller_defaults_to_hidden_browser_and_stores_credentials_in_memory():
    controller = engine.BotController(*(lambda *a, **k: None,) * 4)
    assert controller.headless is True
    assert controller.has_globalexam_credentials() is False
    controller.set_globalexam_credentials(" user@example.com ", "pass")
    assert controller.has_globalexam_credentials() is True
    assert controller.globalexam_email == "user@example.com"
    assert controller.globalexam_password == "pass"
    controller.clear_globalexam_credentials()
    assert controller.has_globalexam_credentials() is False


def test_engine_auto_login_helper_sets_clear_status_and_live_action(monkeypatch):
    logs, statuses = [], []
    controller = engine.BotController(
        logs.append, statuses.append, lambda *a: None, lambda *a: None
    )
    controller.set_globalexam_credentials("user@example.com", "SECRET")
    controller.page = FakeLoginPage()

    async def fake_login(page, email, password, log=None):
        log("[GLOBALEXAM] Signed in successfully.")
        return True

    monkeypatch.setattr(globalexam, "login", fake_login)
    assert asyncio.run(controller._login_globalexam()) is True
    assert controller.live_view_snapshot()["action"] == i18n.t("live.screen.action_ready")
    assert "SECRET" not in "\n".join(logs)
    assert i18n.t("globalexam.status.signing_in") in statuses

    async def failed_login(page, email, password, log=None):
        return False

    monkeypatch.setattr(globalexam, "login", failed_login)
    logs.clear()
    statuses.clear()
    assert asyncio.run(controller._login_globalexam()) is False
    assert i18n.t("globalexam.status.login_failed") in statuses
    assert any("Automatic sign-in failed" in line for line in logs)
    assert "SECRET" not in "\n".join(logs)


def test_engine_ensure_activity_page_opens_activity_after_login(monkeypatch):
    logs, statuses = [], []
    controller = engine.BotController(
        logs.append, statuses.append, lambda *a: None, lambda *a: None
    )
    controller.page = FakeActivityPage("https://www.global-exam.com/")

    async def fake_open(page, log=None, sleep=None):
        log("[GLOBALEXAM] Activity page opened.")
        page.url = "https://app.global-exam.com/activity/5/content/1"
        return True

    monkeypatch.setattr(globalexam, "open_activity", fake_open)
    assert asyncio.run(controller._ensure_activity_page()) is True
    assert controller.current_question == 0
    assert controller.live_view_snapshot()["action"] == i18n.t(
        "live.screen.action_activity_ready"
    )
    assert any("Activity opened automatically" in line for line in logs)


def test_engine_without_globalexam_account_pauses_with_clear_message(monkeypatch):
    logs, statuses = [], []
    controller = engine.BotController(
        logs.append, statuses.append, lambda *a: None, lambda *a: None
    )
    controller.page = FakeLoginPage()
    assert asyncio.run(controller._ensure_activity_page()) is False
    assert any("No GlobalExam account" in line for line in logs)
    assert i18n.t("globalexam.status.no_account") in statuses


def test_preflight_can_accept_signed_in_home_page_for_auto_flow():
    state = {
        "url": "https://www.global-exam.com/",
        "host": "www.global-exam.com",
        "path": "/",
        "reachable": True,
        "has_activity": False,
        "has_login_form": False,
    }
    assert preflight.evaluate_page_state(state)["reason"] == "activity_missing"
    relaxed = preflight.evaluate_page_state(state, require_activity=False)
    assert relaxed["status"] == "ok"
    assert relaxed["reason"] == "signed_in"


def test_new_i18n_keys_exist_in_both_languages_with_same_placeholders():
    for key in (
        "common.quit",
        "tray.show",
        "tray.quit",
        "tray.ready",
        "globalexam.section",
        "globalexam.hint",
        "globalexam.email",
        "globalexam.password",
        "globalexam.save",
        "globalexam.saved",
        "globalexam.missing",
        "globalexam.saved_log",
        "globalexam.status.signing_in",
        "globalexam.status.signed_in",
        "globalexam.status.login_failed",
        "globalexam.status.opening_activities",
        "globalexam.status.activities_failed",
        "globalexam.status.no_account",
        "globalexam.log.no_account",
        "live.screen.button",
        "live.screen.eyebrow",
        "live.screen.title",
        "live.screen.subtitle",
        "live.screen.waiting",
        "live.screen.no_frame",
        "live.screen.idle",
        "live.screen.action_working",
        "live.screen.action_login",
        "live.screen.action_activities",
        "live.screen.action_activity_ready",
        "live.screen.action_question",
        "live.screen.action_next_activity",
        "live.screen.action_ready",
    ):
        assert key in i18n.CATALOG["en"], key
        assert key in i18n.CATALOG["fr"], key
        assert i18n.placeholders(i18n.CATALOG["en"][key]) == i18n.placeholders(
            i18n.CATALOG["fr"][key]
        ), key
