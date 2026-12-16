"""24-7 durability: single-instance lock, start-at-login hooks and supervisor.

The app can run a saved batch unattended. This module holds the small pieces
that make that safe: one running copy per user, a normal login hook (macOS
launchd LaunchAgent, Windows per-user Run key) and a supervisor loop that
restarts a crashed app with a delay, but stops when the batch is finished or
the licence is invalid.

Nothing here opens a Tk window, so every rule is testable on any platform.
"""

import os
import plistlib
import subprocess
import sys

from . import config, i18n, proc

LABEL = config.BUNDLE_IDENTIFIER
LAUNCH_AGENT_NAME = LABEL + ".plist"
WINDOWS_RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
WINDOWS_RUN_VALUE = config.APP_NAME

EXIT_OK = 0
EXIT_CRASH = 1
EXIT_TRANSIENT = 2
EXIT_LICENCE_INVALID = 3
EXIT_BATCH_DONE = 4

RESTART_BASE_DELAY = 5.0
RESTART_MAX_DELAY = 300.0
MAX_RESTART_ATTEMPTS = 8
STABLE_RUN_SECONDS = 60.0


class SingleInstanceLock:
    """One running copy per data folder, released by the OS even after a crash."""

    def __init__(self, path=None):
        self.path = path or config.INSTANCE_LOCK_PATH
        self._handle = None
        self.acquired = False

    def acquire(self):
        if self.acquired:
            return True
        directory = os.path.dirname(os.path.abspath(self.path)) or "."
        try:
            os.makedirs(directory, exist_ok=True)
            handle = open(self.path, "a+")
        except OSError:
            return False
        try:
            if os.name == "nt":
                import msvcrt

                handle.seek(0, os.SEEK_END)
                if handle.tell() == 0:
                    handle.write("0")
                    handle.flush()
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            try:
                handle.close()
            except OSError:
                pass
            return False
        try:
            handle.seek(0)
            handle.truncate()
            handle.write(str(os.getpid()))
            handle.flush()
        except OSError:
            pass
        self._handle = handle
        self.acquired = True
        return True

    def release(self):
        if self._handle is None:
            return
        try:
            if os.name == "nt":
                import msvcrt

                self._handle.seek(0)
                msvcrt.locking(self._handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(self._handle.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass
        try:
            self._handle.close()
        except OSError:
            pass
        self._handle = None
        self.acquired = False

    def __enter__(self):
        self.acquire()
        return self

    def __exit__(self, *exc_info):
        self.release()
        return False


# ---------------------------------------------------------------------------
# Start at login (no administrator rights)
# ---------------------------------------------------------------------------


def _main_script():
    """Path to the repository entry point when running from source."""
    return os.path.join(
        os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
        "main.py",
    )


def default_supervisor_command(executable=None, frozen=None):
    """Command run at login: the app itself, in supervisor mode."""
    executable = executable or sys.executable
    frozen = getattr(sys, "frozen", False) if frozen is None else bool(frozen)
    if frozen:
        return [executable, "--supervise"]
    return [executable, _main_script(), "--supervise"]


def child_command(executable=None, frozen=None):
    """Command the supervisor runs for the real app window."""
    executable = executable or sys.executable
    frozen = getattr(sys, "frozen", False) if frozen is None else bool(frozen)
    if frozen:
        return [executable]
    return [executable, _main_script()]


def launch_agent_path(home=None):
    home = os.path.expanduser("~") if home is None else str(home)
    return os.path.join(home, "Library", "LaunchAgents", LAUNCH_AGENT_NAME)


def build_launch_agent_plist(command, label=LABEL):
    """macOS LaunchAgent plist bytes: RunAtLoad opens the app at login."""
    payload = {
        "Label": label,
        "ProgramArguments": list(command),
        "RunAtLoad": True,
    }
    return plistlib.dumps(payload, fmt=plistlib.FMT_XML)


def windows_run_value(command):
    """The command line stored in the per-user Run key."""
    return subprocess.list2cmdline(list(command))


def _run_launchctl(argv, runner=None):
    runner = runner or subprocess.run
    try:
        runner(
            argv,
            capture_output=True,
            text=True,
            check=False,
            timeout=10,
            **proc.hidden_kwargs(),
        )
    except (OSError, subprocess.SubprocessError):
        pass


def install_windows_run_key(command, key_path=WINDOWS_RUN_KEY, value_name=WINDOWS_RUN_VALUE, winreg_module=None):
    if winreg_module is None:
        import winreg as winreg_module

    with winreg_module.CreateKeyEx(
        winreg_module.HKEY_CURRENT_USER, key_path, 0, winreg_module.KEY_SET_VALUE
    ) as key:
        winreg_module.SetValueEx(
            key, value_name, 0, winreg_module.REG_SZ, windows_run_value(command)
        )
    return True


def refresh_windows_login_command(
    command=None,
    key_path=WINDOWS_RUN_KEY,
    value_name=WINDOWS_RUN_VALUE,
    winreg_module=None,
):
    """Point an existing Windows login hook at this app executable."""
    if winreg_module is None:
        try:
            import winreg as winreg_module
        except ImportError:
            return False
    command = (
        list(command) if command is not None else default_supervisor_command()
    )
    try:
        with winreg_module.OpenKey(
            winreg_module.HKEY_CURRENT_USER,
            key_path,
            0,
            winreg_module.KEY_READ | winreg_module.KEY_SET_VALUE,
        ) as key:
            try:
                existing, _kind = winreg_module.QueryValueEx(key, value_name)
            except FileNotFoundError:
                return False
            if not str(existing or "").strip():
                return False
            winreg_module.SetValueEx(
                key, value_name, 0, winreg_module.REG_SZ, windows_run_value(command)
            )
            return True
    except OSError:
        return False


def remove_windows_run_key(key_path=WINDOWS_RUN_KEY, value_name=WINDOWS_RUN_VALUE, winreg_module=None):
    if winreg_module is None:
        import winreg as winreg_module

    try:
        with winreg_module.OpenKey(
            winreg_module.HKEY_CURRENT_USER, key_path, 0, winreg_module.KEY_SET_VALUE
        ) as key:
            winreg_module.DeleteValue(key, value_name)
    except FileNotFoundError:
        return False
    except OSError:
        return False
    return True


def apply_start_at_login(
    enabled,
    *,
    is_mac=None,
    is_windows=None,
    command=None,
    home=None,
    runner=None,
    winreg_module=None,
):
    """Install or remove the login hook; returns ``(ok, detail)``."""
    is_mac = config.IS_MAC if is_mac is None else bool(is_mac)
    is_windows = config.IS_WINDOWS if is_windows is None else bool(is_windows)
    command = (
        list(command) if command is not None else default_supervisor_command()
    )
    if is_mac:
        path = launch_agent_path(home)
        if enabled:
            try:
                os.makedirs(os.path.dirname(path), exist_ok=True)
                temporary = path + ".tmp"
                with open(temporary, "wb") as handle:
                    handle.write(build_launch_agent_plist(command))
                os.replace(temporary, path)
            except OSError as exc:
                return False, str(exc)
            _run_launchctl(["launchctl", "load", "-w", path], runner)
            return True, path
        _run_launchctl(["launchctl", "unload", path], runner)
        try:
            os.remove(path)
        except FileNotFoundError:
            pass
        except OSError as exc:
            return False, str(exc)
        return True, path
    if is_windows:
        try:
            if enabled:
                install_windows_run_key(command, winreg_module=winreg_module)
                return True, windows_run_value(command)
            remove_windows_run_key(winreg_module=winreg_module)
            return True, ""
        except Exception as exc:
            return False, str(exc)
    return False, "start at login is supported on macOS and Windows only"


# ---------------------------------------------------------------------------
# Restart policy and supervisor loop
# ---------------------------------------------------------------------------


def restart_delay(attempt):
    """Bounded backoff before automatic restart number ``attempt`` (1-based)."""
    try:
        attempt = max(1, int(attempt))
    except (TypeError, ValueError):
        attempt = 1
    return min(RESTART_MAX_DELAY, RESTART_BASE_DELAY * (2 ** (attempt - 1)))


def restart_decision(*, exit_code, batch_saved, attempt=1, max_attempts=MAX_RESTART_ATTEMPTS):
    """Decide whether the supervisor starts the app again after it exited."""
    code = int(exit_code or 0)
    if code == EXIT_LICENCE_INVALID:
        return {"restart": False, "reason": "licence_invalid", "delay": 0.0}
    if code == EXIT_BATCH_DONE or not batch_saved:
        return {"restart": False, "reason": "batch_done", "delay": 0.0}
    if code == EXIT_OK:
        return {"restart": False, "reason": "clean_exit", "delay": 0.0}
    attempt = max(1, int(attempt))
    if attempt > max(1, int(max_attempts)):
        return {"restart": False, "reason": "too_many_attempts", "delay": 0.0}
    return {"restart": True, "reason": "transient_crash", "delay": restart_delay(attempt)}


def _batch_is_saved():
    from . import state as orbit_state

    try:
        return bool(orbit_state.load_batch(config.BATCH_STATE_PATH))
    except Exception:
        return False


def spawn_child(command=None):
    """Run one supervised child process and return its exit code."""
    argv = list(command) if command is not None else child_command()
    environment = dict(os.environ)
    environment["ORBIT_SUPERVISED"] = "1"
    environment["ORBIT_INSTANCE_LOCK_HELD"] = "1"
    try:
        completed = subprocess.run(
            argv, env=environment, **proc.hidden_kwargs()
        )
        return int(completed.returncode)
    except Exception as exc:
        config.emit(f"[24-7] Could not start the app: {exc}")
        return EXIT_CRASH


def run_supervisor(
    spawn=None,
    *,
    lock=None,
    log=None,
    sleep=None,
    batch_saved=None,
    max_attempts=MAX_RESTART_ATTEMPTS,
    clock=None,
    stable_seconds=STABLE_RUN_SECONDS,
):
    """Keep one app copy alive while a saved batch needs it.

    Returns the exit code of the last child. Each automatic restart writes one
    log line and waits with bounded backoff, so a crash never spins tightly.
    """
    import time

    spawn = spawn or spawn_child
    log = log or config.emit
    sleep = sleep or time.sleep
    batch_saved = batch_saved or _batch_is_saved
    clock = clock or time.monotonic
    owns_lock = lock is None
    lock = lock or SingleInstanceLock()
    if not lock.acquire():
        log(i18n.t("keepalive.log.already_running"))
        return EXIT_OK
    attempt = 0
    try:
        while True:
            started = clock()
            exit_code = int(spawn() or 0)
            if clock() - started >= stable_seconds:
                attempt = 0
            attempt += 1
            decision = restart_decision(
                exit_code=exit_code,
                batch_saved=bool(batch_saved()),
                attempt=attempt,
                max_attempts=max_attempts,
            )
            if not decision["restart"]:
                log(
                    i18n.t(
                        "keepalive.log." + decision["reason"],
                        attempt=attempt,
                        max=max_attempts,
                    )
                )
                return exit_code
            log(
                i18n.t(
                    "keepalive.log.restarting",
                    attempt=attempt,
                    max=max_attempts,
                    delay=decision["delay"],
                )
            )
            sleep(decision["delay"])
    finally:
        if owns_lock or lock is not None:
            lock.release()
