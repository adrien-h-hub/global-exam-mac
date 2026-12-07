"""Regression tests for the macOS-specific behaviour of the 3.4.8 client.

The suite is headless. customtkinter requires a real Tk installation, so when
customtkinter or tkinter is unavailable the bootstrap installs minimal stand-ins;
the code under test (paths, locks, HWID, licensing, window sizing, UI marshalling)
never touches a display.
"""
import os
import sys
import types
import shutil
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)


def _install_headless_stubs():
    try:
        import tkinter  # noqa: F401
    except ImportError:
        tkinter = types.ModuleType("tkinter")

        class TclError(Exception):
            pass

        class Tcl:
            def eval(self, script):
                return "8.6.0"

        tkinter.TclError = TclError
        tkinter.Tcl = Tcl
        messagebox = types.ModuleType("tkinter.messagebox")
        messagebox.showerror = lambda *args, **kwargs: None
        tkinter.messagebox = messagebox
        sys.modules["tkinter"] = tkinter
        sys.modules["tkinter.messagebox"] = messagebox

    try:
        import customtkinter  # noqa: F401
    except Exception:
        ctk = types.ModuleType("customtkinter")

        class _Widget:
            def __init__(self, *args, **kwargs):
                pass

        for name in (
            "CTk CTkFrame CTkLabel CTkEntry CTkButton CTkSlider CTkSwitch "
            "CTkTextbox CTkProgressBar CTkFont"
        ).split():
            setattr(ctk, name, type(name, (_Widget,), {}))
        ctk.set_appearance_mode = lambda *args, **kwargs: None
        ctk.set_default_color_theme = lambda *args, **kwargs: None
        sys.modules["customtkinter"] = ctk


_install_headless_stubs()

import test_solver7 as app  # noqa: E402


class TempDirTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="orbit-tests-")
        self.addCleanup(shutil.rmtree, self.tmp, True)


class ResourcePathTests(TempDirTestCase):
    def test_finds_file_beside_the_bundle_root(self):
        target = os.path.join(self.tmp, "ge_secrets.json")
        with open(target, "w", encoding="utf-8") as handle:
            handle.write("{}")
        with mock.patch.object(sys, "_MEIPASS", self.tmp, create=True):
            self.assertEqual(app.resolve_resource_path("ge_secrets.json"), target)

    def test_finds_file_in_contents_resources(self):
        frameworks = os.path.join(self.tmp, "Contents", "Frameworks")
        resources = os.path.join(self.tmp, "Contents", "Resources")
        os.makedirs(frameworks)
        os.makedirs(resources)
        target = os.path.join(resources, "ge_secrets.json")
        with open(target, "w", encoding="utf-8") as handle:
            handle.write("{}")
        with mock.patch.object(sys, "_MEIPASS", frameworks, create=True):
            self.assertEqual(app.resolve_resource_path("ge_secrets.json"), target)

    def test_missing_resource_returns_none(self):
        with mock.patch.object(sys, "_MEIPASS", self.tmp, create=True):
            self.assertIsNone(app.resolve_resource_path("not-bundled-anywhere.json"))


class DataDirTests(TempDirTestCase):
    def test_picks_first_writable_candidate(self):
        first = os.path.join(self.tmp, "a")
        second = os.path.join(self.tmp, "b")
        self.assertEqual(app.pick_writable_dir([first, second]), first)
        self.assertTrue(os.path.isdir(first))

    def test_skips_candidate_that_cannot_be_created(self):
        blocker = os.path.join(self.tmp, "blocker")
        with open(blocker, "w", encoding="utf-8") as handle:
            handle.write("file, not a directory")
        writable = os.path.join(self.tmp, "ok")
        self.assertEqual(app.pick_writable_dir([os.path.join(blocker, "child"), writable]), writable)

    def test_returns_none_when_nothing_is_writable(self):
        blocker = os.path.join(self.tmp, "blocker")
        with open(blocker, "w", encoding="utf-8") as handle:
            handle.write("file")
        self.assertIsNone(app.pick_writable_dir([os.path.join(blocker, "child")]))

    def test_leaves_no_probe_file_behind(self):
        chosen = app.pick_writable_dir([os.path.join(self.tmp, "data")])
        self.assertEqual(os.listdir(chosen), [])

    def test_macos_candidates_are_user_scoped_and_temp_is_last_resort(self):
        with mock.patch.object(app, "IS_MAC", True), mock.patch.dict(
            os.environ, {"HOME": self.tmp}, clear=False
        ):
            candidates = app.candidate_data_dirs()
        self.assertTrue(
            candidates[0].startswith(os.path.join(self.tmp, "Library", "Application Support"))
        )
        self.assertNotIn(app.APP_DIR, candidates)
        self.assertTrue(candidates[-1].startswith(tempfile.gettempdir()))


class KeystoreTests(TempDirTestCase):
    def setUp(self):
        super().setUp()
        self.path = os.path.join(self.tmp, "ge_keystore.json")
        patcher = mock.patch.object(app, "KEYSTORE_PATH", self.path)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_round_trip(self):
        self.assertTrue(app.save_keystore("bob", "KEY-123"))
        self.assertEqual(app.load_keystore(), ("bob", "KEY-123"))

    @unittest.skipUnless(os.name == "posix", "POSIX permissions only")
    def test_keystore_is_owner_only(self):
        app.save_keystore("bob", "KEY-123")
        self.assertEqual(os.stat(self.path).st_mode & 0o777, 0o600)

    def test_atomic_write_leaves_no_temp_file(self):
        app.save_keystore("bob", "KEY-123")
        self.assertFalse(os.path.exists(self.path + ".tmp"))

    def test_corrupt_keystore_is_discarded(self):
        with open(self.path, "w", encoding="utf-8") as handle:
            handle.write("{not json")
        self.assertEqual(app.load_keystore(), ("", ""))
        self.assertFalse(os.path.exists(self.path))

    def test_failed_write_is_reported_instead_of_silently_ignored(self):
        with mock.patch("builtins.open", side_effect=OSError("read-only volume")):
            self.assertFalse(app.save_keystore("bob", "KEY-123"))


class HwidTests(unittest.TestCase):
    def test_hardware_address_is_kept_when_available(self):
        with mock.patch.object(app, "IS_MAC", True), mock.patch.object(
            app.uuid, "getnode", return_value=0x001122334455
        ):
            self.assertEqual(app.compute_hwid(), str(0x001122334455))

    def test_randomized_node_uses_stable_platform_uuid(self):
        platform_uuid = "D8B0F1A2-0000-1111-2222-334455667788"
        with (
            mock.patch.object(app, "IS_MAC", True),
            mock.patch.object(app.uuid, "getnode", return_value=0x010000000001),
            mock.patch.object(app, "read_macos_platform_uuid", return_value=platform_uuid),
        ):
            first = app.compute_hwid()
        with (
            mock.patch.object(app, "IS_MAC", True),
            mock.patch.object(app.uuid, "getnode", return_value=0x01000000ABCD),
            mock.patch.object(app, "read_macos_platform_uuid", return_value=platform_uuid),
        ):
            second = app.compute_hwid()
        self.assertEqual(first, second)
        self.assertTrue(first.startswith("mac-"))

    def test_falls_back_to_node_without_platform_uuid(self):
        with (
            mock.patch.object(app, "IS_MAC", True),
            mock.patch.object(app.uuid, "getnode", return_value=0x010000000001),
            mock.patch.object(app, "read_macos_platform_uuid", return_value=None),
        ):
            self.assertEqual(app.compute_hwid(), str(0x010000000001))

    def test_non_macos_behaviour_is_unchanged(self):
        with mock.patch.object(app, "IS_MAC", False), mock.patch.object(
            app.uuid, "getnode", return_value=123
        ):
            self.assertEqual(app.compute_hwid(), "123")


class SingletonLockTests(TempDirTestCase):
    def setUp(self):
        super().setUp()
        self.profile = os.path.join(self.tmp, "profile")
        os.makedirs(self.profile)

    def _lock(self):
        return os.path.join(self.profile, "SingletonLock")

    def test_dangling_symlink_is_removed(self):
        os.symlink("some-other-host-999999", self._lock())
        removed = app.clear_singleton_locks(self.profile)
        self.assertIn("SingletonLock", removed)
        self.assertFalse(os.path.lexists(self._lock()))

    def test_live_lock_on_this_host_is_kept(self):
        os.symlink(f"{app.socket.gethostname()}-{os.getpid()}", self._lock())
        removed = app.clear_singleton_locks(self.profile)
        self.assertNotIn("SingletonLock", removed)
        self.assertTrue(os.path.lexists(self._lock()))

    def test_lock_of_dead_local_process_is_removed(self):
        os.symlink(f"{app.socket.gethostname()}-999999", self._lock())
        self.assertIn("SingletonLock", app.clear_singleton_locks(self.profile))

    def test_plain_lockfile_is_removed(self):
        with open(os.path.join(self.profile, "lockfile"), "w", encoding="utf-8"):
            pass
        self.assertIn("lockfile", app.clear_singleton_locks(self.profile))

    def test_missing_locks_are_ignored(self):
        self.assertEqual(app.clear_singleton_locks(self.profile), [])


class WindowSizeTests(unittest.TestCase):
    def test_clamps_to_a_thirteen_inch_macbook(self):
        width, height = app.fit_window_size(680, 780, 1280, 800)
        self.assertEqual(width, 680)
        self.assertLessEqual(height, 800 - 28 - 90)
        self.assertGreaterEqual(height, 420)

    def test_keeps_requested_size_on_a_large_display(self):
        self.assertEqual(app.fit_window_size(680, 780, 2560, 1440), (680, 780))

    def test_clamps_width_on_a_narrow_display(self):
        width, _ = app.fit_window_size(680, 780, 800, 600)
        self.assertLessEqual(width, 760)


class ScheduleUiTests(unittest.TestCase):
    class _Widget:
        def __init__(self, closed=False, raises=None):
            self._closed = closed
            self._raises = raises
            self.calls = []

        def after(self, delay, callback):
            if self._raises:
                raise self._raises
            self.calls.append(callback)

    def test_closed_window_never_schedules(self):
        widget = self._Widget(closed=True)
        app.schedule_ui(widget, lambda: None)
        self.assertEqual(widget.calls, [])

    def test_destroyed_window_error_is_tolerated(self):
        widget = self._Widget(raises=app.tk.TclError("application has been destroyed"))
        app.schedule_ui(widget, lambda: None)

    def test_callback_reaches_the_ui_with_its_arguments(self):
        seen = []
        widget = self._Widget()
        app.schedule_ui(widget, lambda value: seen.append(value), 42)
        widget.calls[0]()
        self.assertEqual(seen, [42])

    def test_callback_is_skipped_when_the_window_closes_before_it_runs(self):
        seen = []
        widget = self._Widget()
        app.schedule_ui(widget, lambda: seen.append("ran"))
        widget._closed = True
        widget.calls[0]()
        self.assertEqual(seen, [])


class PlaywrightInstallTests(unittest.TestCase):
    def test_installs_chromium_through_the_driver_cli(self):
        completed = mock.Mock(returncode=0, stdout="", stderr="")
        with mock.patch.object(
            app, "playwright_driver_command", return_value=["/node", "/cli.js"]
        ), mock.patch.object(app.subprocess, "run", return_value=completed) as run:
            self.assertTrue(app.install_playwright_chromium(lambda message: None))
        self.assertEqual(run.call_args[0][0], ["/node", "/cli.js", "install", "chromium"])

    def test_missing_driver_is_reported(self):
        messages = []
        with mock.patch.object(app, "playwright_driver_command", return_value=None):
            self.assertFalse(app.install_playwright_chromium(messages.append))
        self.assertTrue(any("Chrome" in message for message in messages))

    def test_bundled_driver_is_made_executable(self):
        with (
            mock.patch.object(app.os.path, "isfile", return_value=True),
            mock.patch.object(app.os, "access", return_value=False),
            mock.patch.object(app.os, "chmod") as chmod,
        ):
            app.playwright_driver_command()
        chmod.assert_called_once()

    def test_failed_download_is_reported(self):
        messages = []
        completed = mock.Mock(returncode=1, stdout="", stderr="network unreachable")
        with mock.patch.object(
            app, "playwright_driver_command", return_value=["/node", "/cli.js"]
        ), mock.patch.object(app.subprocess, "run", return_value=completed):
            self.assertFalse(app.install_playwright_chromium(messages.append))
        self.assertTrue(any("network unreachable" in message for message in messages))


class FontTests(unittest.TestCase):
    def test_consolas_is_only_used_off_macos(self):
        if app.IS_MAC:
            self.assertNotEqual(app.MONOSPACE_FONT_FAMILY, "Consolas")
        else:
            self.assertEqual(app.MONOSPACE_FONT_FAMILY, "Consolas")


class FakeResponse:
    def __init__(self, data):
        self.data = data


class FakeQuery:
    def __init__(self, name, rows, recorder):
        self._name = name
        self._rows = rows
        self._recorder = recorder
        self._filters = {}

    def select(self, *args, **kwargs):
        return self

    def eq(self, column, value):
        self._filters[column] = value
        return self

    def update(self, payload):
        self._recorder.append(("update", self._name, payload))
        return self

    def execute(self):
        self._recorder.append(("select", self._name, dict(self._filters)))
        rows = self._rows.get(self._name, [])
        if self._filters:
            rows = [
                row
                for row in rows
                if all(row.get(column) == value for column, value in self._filters.items())
            ]
        return FakeResponse(rows)


class FakeClient:
    def __init__(self, rows):
        self._rows = rows
        self.recorder = []

    def table(self, name):
        return FakeQuery(name, self._rows, self.recorder)


FUTURE = "2099-01-01T00:00:00+00:00"


def _license(**overrides):
    row = {
        "license_key": "KEY",
        "app_username": "user",
        "app_password": "pass",
        "expires_at": FUTURE,
        "hwid": "MAC-HWID",
        "ge_email": "user@example.com",
    }
    row.update(overrides)
    return row


class AuthTests(unittest.TestCase):
    def _client(self, rows):
        return FakeClient(rows)

    def test_successful_login_returns_the_licence_row(self):
        client = self._client({"licenses": [_license()]})
        row = app.authenticate_license(client, "user", "pass", "KEY", "MAC-HWID")
        self.assertEqual(row["ge_email"], "user@example.com")

    def test_free_licence_is_bound_to_this_machine(self):
        client = self._client({"licenses": [_license(hwid=None)]})
        app.authenticate_license(client, "user", "pass", "KEY", "MAC-HWID")
        self.assertIn(("update", "licenses", {"hwid": "MAC-HWID"}), client.recorder)

    def test_licence_locked_to_another_machine_is_rejected(self):
        client = self._client({"licenses": [_license(hwid="OTHER")]})
        with self.assertRaises(app.AuthError) as raised:
            app.authenticate_license(client, "user", "pass", "KEY", "MAC-HWID")
        self.assertIn("autre ordinateur", str(raised.exception))

    def test_expired_licence_is_rejected(self):
        client = self._client({"licenses": [_license(expires_at="2000-01-01T00:00:00+00:00")]})
        with self.assertRaises(app.AuthError) as raised:
            app.authenticate_license(client, "user", "pass", "KEY", "MAC-HWID")
        self.assertIn("expiré", str(raised.exception))

    def test_naive_timestamp_is_treated_as_utc(self):
        client = self._client({"licenses": [_license(expires_at="2099-01-01T00:00:00")]})
        row = app.authenticate_license(client, "user", "pass", "KEY", "MAC-HWID")
        self.assertEqual(row["license_key"], "KEY")

    def test_unparsable_expiry_is_reported(self):
        client = self._client({"licenses": [_license(expires_at="not-a-date")]})
        with self.assertRaises(app.AuthError) as raised:
            app.authenticate_license(client, "user", "pass", "KEY", "MAC-HWID")
        self.assertIn("expiration", str(raised.exception))

    def test_blacklisted_machine_is_rejected(self):
        client = self._client(
            {"hwid_blacklist": [{"hwid": "MAC-HWID"}], "licenses": [_license()]}
        )
        with self.assertRaises(app.AuthError) as raised:
            app.authenticate_license(client, "user", "pass", "KEY", "MAC-HWID")
        self.assertIn("RÉVOQUÉ", str(raised.exception))

    def test_unknown_credentials_are_rejected(self):
        client = self._client({"licenses": [_license()]})
        with self.assertRaises(app.AuthError) as raised:
            app.authenticate_license(client, "user", "wrong", "KEY", "MAC-HWID")
        self.assertIn("invalides", str(raised.exception))


class SecretsTests(TempDirTestCase):
    def test_missing_file_is_reported(self):
        with mock.patch.object(app, "resolve_resource_path", return_value=None):
            data, error = app.load_secrets()
        self.assertIsNone(data)
        self.assertIn("introuvable", error)

    def test_invalid_json_is_reported(self):
        path = os.path.join(self.tmp, "ge_secrets.json")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("{oops")
        with mock.patch.object(app, "resolve_resource_path", return_value=path):
            data, error = app.load_secrets()
        self.assertIsNone(data)
        self.assertIn("illisible", error)

    def test_missing_keys_are_reported(self):
        path = os.path.join(self.tmp, "ge_secrets.json")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write('{"SUPABASE_URL": "https://example.supabase.co"}')
        with mock.patch.object(app, "resolve_resource_path", return_value=path):
            data, error = app.load_secrets()
        self.assertIsNone(data)
        self.assertIn("SUPABASE_KEY", error)

    def test_valid_secrets_are_returned(self):
        path = os.path.join(self.tmp, "ge_secrets.json")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write('{"SUPABASE_URL": "u", "SUPABASE_KEY": "k"}')
        with mock.patch.object(app, "resolve_resource_path", return_value=path):
            data, error = app.load_secrets()
        self.assertIsNone(error)
        self.assertEqual(data, {"SUPABASE_URL": "u", "SUPABASE_KEY": "k"})


class EntryPointTests(unittest.TestCase):
    def test_missing_secrets_exits_with_an_error_dialog(self):
        shown = []
        with (
            mock.patch.object(app, "load_secrets", return_value=(None, "ge_secrets.json introuvable")),
            mock.patch.object(app, "show_fatal_error", shown.append),
        ):
            self.assertEqual(app.main([]), 1)
        self.assertEqual(shown, ["ge_secrets.json introuvable"])

    def test_version_flag_does_not_start_the_ui(self):
        with mock.patch.object(app, "emit", lambda line="": None):
            self.assertEqual(app.main(["--version"]), 0)


if __name__ == "__main__":
    unittest.main()
