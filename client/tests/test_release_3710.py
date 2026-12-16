"""Regression checks for the macOS login handover fix (v3.7.10)."""

import types

from client import app
from client.orbit import i18n, logging_setup


class FakeMacRoot:
    """Minimal CTk root double that tracks destroy/withdraw/quit calls."""

    def __init__(self):
        self.calls = []
        self.tk = types.SimpleNamespace(call=self._tk_call)
        self.after_jobs = ["after#0"]
        self._closed = False

    def _tk_call(self, *args):
        if args[:2] == ("after", "info"):
            return tuple(self.after_jobs)
        self.calls.append(("tk",) + args)
        return ""

    def withdraw(self):
        self.calls.append("withdraw")

    def quit(self):
        self.calls.append("quit")

    def destroy(self):
        self.calls.append("destroy")

    def deiconify(self):
        self.calls.append("deiconify")

    def lift(self):
        self.calls.append("lift")

    def after(self, delay, callback):
        self.calls.append(("after", delay))
        return "after#1"

    def after_cancel(self, job):
        self.calls.append(("after_cancel", job))

    def configure(self, **kwargs):
        return None

    def focus_set(self):
        return None


def _fake_login():
    root = FakeMacRoot()
    root.session = types.SimpleNamespace(hwid="hwid", save=lambda payload: True)
    root.license_data = {}
    root.authenticated = False
    root.authorized_email = ""
    root.logged_username = ""
    root.licensed_key = ""
    root.supabase = object()
    root.db_connected = True
    root._verify_inflight = False
    root._approval_inflight = False
    root.user_entry = types.SimpleNamespace(focus_set=lambda: None)
    root.login_btn = types.SimpleNamespace(configure=lambda **kwargs: None)
    root.errors = []
    root._show_error = lambda text, role="danger": root.errors.append((text, role))
    root.mainloop_calls = 0
    root.mainloop = lambda: setattr(
        root, "mainloop_calls", root.mainloop_calls + 1
    )
    root._finish_success = types.MethodType(app.LoginWindow._finish_success, root)
    root._close_after_session_warning = types.MethodType(
        app.LoginWindow._close_after_session_warning, root
    )
    root.on_close = types.MethodType(app.LoginWindow.on_close, root)
    root.restore_after_dashboard_failure = types.MethodType(
        app.LoginWindow.restore_after_dashboard_failure, root
    )
    return root


def test_macos_login_success_withdraws_and_retains_root(monkeypatch):
    monkeypatch.setattr(app, "IS_MAC", True)
    monkeypatch.setattr(app, "_MAC_RETAINED_ROOTS", [])
    login = _fake_login()
    login._finish_success(
        {"ge_email": "student@example.com"}, "alice", "KEY-1"
    )
    assert login.authenticated is True
    assert login.authorized_email == "student@example.com"
    assert "withdraw" in login.calls
    assert "quit" in login.calls
    assert "destroy" not in login.calls
    assert ("after_cancel", "after#0") in login.calls
    assert login._closed is True
    assert login in app._MAC_RETAINED_ROOTS


def test_windows_login_success_still_destroys_root(monkeypatch):
    monkeypatch.setattr(app, "IS_MAC", False)
    monkeypatch.setattr(app, "_MAC_RETAINED_ROOTS", [])
    login = _fake_login()
    login._finish_success({"ge_email": "student@example.com"}, "alice", "KEY-1")
    assert login.authenticated is True
    assert "destroy" in login.calls
    assert "withdraw" not in login.calls
    assert "quit" not in login.calls
    assert login not in app._MAC_RETAINED_ROOTS


def test_macos_login_close_and_session_warning_withdraw_instead_of_destroy(monkeypatch):
    monkeypatch.setattr(app, "IS_MAC", True)
    monkeypatch.setattr(app, "_MAC_RETAINED_ROOTS", [])
    login = _fake_login()
    login.on_close()
    assert login._closed is True
    assert "withdraw" in login.calls and "quit" in login.calls
    assert "destroy" not in login.calls
    assert login in app._MAC_RETAINED_ROOTS

    other = _fake_login()
    other._closed = False
    other._close_after_session_warning()
    assert "withdraw" in other.calls and "quit" in other.calls
    assert "destroy" not in other.calls


def test_macos_loading_window_hands_over_without_destroy(monkeypatch):
    monkeypatch.setattr(app, "IS_MAC", True)
    monkeypatch.setattr(app, "_MAC_RETAINED_ROOTS", [])
    loading = FakeMacRoot()
    loading.proceed = False
    loading._finish = types.MethodType(app.LoadingWindow._finish, loading)
    loading._finish()
    assert loading.proceed is True
    assert "withdraw" in loading.calls
    assert "quit" in loading.calls
    assert "destroy" not in loading.calls
    assert loading in app._MAC_RETAINED_ROOTS


def test_windows_loading_window_still_destroys_root(monkeypatch):
    monkeypatch.setattr(app, "IS_MAC", False)
    monkeypatch.setattr(app, "_MAC_RETAINED_ROOTS", [])
    loading = FakeMacRoot()
    loading.proceed = False
    loading._finish = types.MethodType(app.LoadingWindow._finish, loading)
    loading._finish()
    assert loading.proceed is True
    assert "destroy" in loading.calls
    assert "withdraw" not in loading.calls
    assert loading not in app._MAC_RETAINED_ROOTS


def _prepare_main(monkeypatch, events, login_behaviors, dashboard_failures, logins=None):
    original_login = app.LoginWindow
    monkeypatch.setattr(app, "IS_MAC", True)
    monkeypatch.setattr(app, "_MAC_RETAINED_ROOTS", [])
    monkeypatch.setattr(app, "_MAC_POST_LOGIN_ERRORS", [])
    monkeypatch.setattr(
        app.orbit_state,
        "load_settings",
        lambda _path: dict(app.orbit_state.SETTINGS_DEFAULTS),
    )
    monkeypatch.setattr(
        app,
        "load_secrets",
        lambda: (
            {"SUPABASE_URL": "https://example.test", "SUPABASE_KEY": "test-key"},
            "",
        ),
    )
    monkeypatch.setattr(app.ui, "register_bundled_fonts", lambda: None)

    class FakeLoading:
        def __init__(self, **kwargs):
            events.append("loading.create")

        def run(self):
            events.append("loading.run")
            return True

    class FakeLogin(FakeMacRoot):
        def __init__(self, url, key, appearance=None):
            super().__init__()
            self.session = types.SimpleNamespace(
                hwid="hwid", save=lambda payload: True
            )
            self.license_data = {}
            self.authenticated = False
            self.authorized_email = ""
            self.logged_username = ""
            self.licensed_key = ""
            self.supabase = object()
            self.db_connected = True
            self._verify_inflight = False
            self._approval_inflight = False
            self.user_entry = types.SimpleNamespace(focus_set=lambda: None)
            self.login_btn = types.SimpleNamespace(configure=lambda **kwargs: None)
            self.errors = []
            self._show_error = lambda text, role="danger": self.errors.append(
                (text, role)
            )
            self.mainloop_calls = 0
            for name in ("_finish_success", "on_close"):
                setattr(
                    self,
                    name,
                    types.MethodType(getattr(original_login, name), self),
                )
            self.restore_after_dashboard_failure = types.MethodType(
                original_login.restore_after_dashboard_failure, self
            )
            if logins is not None:
                logins.append(self)
            events.append("login.create")

        def mainloop(self):
            self.mainloop_calls += 1
            events.append(("login.mainloop", self.mainloop_calls))
            behavior = login_behaviors.pop(0) if login_behaviors else "close"
            if behavior == "auth":
                self._finish_success(
                    {"ge_email": "student@example.com"}, "alice", "KEY-1"
                )
            else:
                self.on_close()

    class FakeDashboard:
        def __init__(
            self,
            email,
            supabase,
            username,
            db_connected,
            license_key="",
            license_data=None,
        ):
            events.append(("dashboard.create", email, username, license_data))
            failures = dashboard_failures
            if failures:
                raise failures.pop(0)
            self.exit_code = 0

        def _refresh_licence_plan(self):
            events.append("dashboard.refresh")

        def mainloop(self):
            events.append("dashboard.mainloop")

    monkeypatch.setattr(app, "LoadingWindow", FakeLoading)
    monkeypatch.setattr(app, "LoginWindow", FakeLogin)
    monkeypatch.setattr(app, "GlobalExamDashboard", FakeDashboard)
    monkeypatch.setattr(
        app,
        "tk_messagebox",
        types.SimpleNamespace(
            showerror=lambda title, message, **kwargs: events.append(
                ("error_dialog", title, message)
            )
        ),
    )
    return FakeLogin


def test_macos_login_handover_opens_dashboard_without_destroying_login(monkeypatch):
    events = []
    logins = []
    _prepare_main(monkeypatch, events, ["auth"], [], logins)
    assert app.main([]) == 0
    login = logins[0]
    assert "withdraw" in login.calls
    assert "quit" in login.calls
    assert "destroy" not in login.calls
    assert login in app._MAC_RETAINED_ROOTS
    assert login.mainloop_calls == 1
    assert events.count("dashboard.mainloop") == 1
    dashboard_index = next(
        index
        for index, event in enumerate(events)
        if isinstance(event, tuple) and event[0] == "dashboard.create"
    )
    login_index = events.index(("login.mainloop", 1))
    assert dashboard_index > login_index
    # The login root was hidden, never destroyed, when the dashboard was built.
    assert "destroy" not in login.calls


def test_macos_post_login_failure_is_logged_and_returns_to_login(
    monkeypatch, tmp_path
):
    events = []
    logins = []
    logging_setup.configure(directory=str(tmp_path))
    try:
        _prepare_main(
            monkeypatch,
            events,
            ["auth", "auth"],
            [RuntimeError("dashboard exploded")],
            logins,
        )
        assert app.main([]) == 0

        login = logins[0]
        assert login.mainloop_calls == 2
        assert len([e for e in events if e[0] == "dashboard.create"]) == 2
        assert "dashboard.mainloop" in events
        assert "deiconify" in login.calls
        assert "lift" in login.calls
        assert login.errors
        assert "dashboard exploded" in login.errors[-1][0]
        dialogs = [e for e in events if e[0] == "error_dialog"]
        assert dialogs and "dashboard exploded" in dialogs[0][2]
        log_text = (tmp_path / "orbitautopilot.log").read_text(encoding="utf-8")
        assert "Post-login dashboard startup failed" in log_text
        assert "RuntimeError: dashboard exploded" in log_text
        assert "Traceback (most recent call last)" in log_text
    finally:
        logging_setup.shutdown()


def test_macos_post_login_failure_then_close_keeps_app_until_user_exits(
    monkeypatch, tmp_path
):
    events = []
    logging_setup.configure(directory=str(tmp_path / "logs"))
    try:
        _prepare_main(
            monkeypatch,
            events,
            ["auth", "close"],
            [RuntimeError("still broken")],
        )
        assert app.main([]) == 0
        assert events.count(("login.mainloop", 1)) == 1
        assert events.count(("login.mainloop", 2)) == 1
        assert "dashboard.mainloop" not in events
        dialogs = [e for e in events if e[0] == "error_dialog"]
        assert dialogs and "still broken" in dialogs[0][2]
        log_text = (tmp_path / "logs" / "orbitautopilot.log").read_text(
            encoding="utf-8"
        )
        assert "still broken" in log_text
    finally:
        logging_setup.shutdown()


def test_post_login_error_copy_exists_in_both_languages():
    for language in ("en", "fr"):
        for key in ("login.dashboard_failed_title", "login.dashboard_failed"):
            text = i18n.translate(language, key, detail="boom")
            assert text != key
        assert "boom" in i18n.translate(
            language, "login.dashboard_failed", detail="boom"
        )
