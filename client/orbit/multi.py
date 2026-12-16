"""Multi mode: two GlobalExam accounts on one PC.

Each account gets its own browser, profile folder and debugging port.  Account
1 uses Microsoft Edge when it is installed, else Google Chrome.  Account 2
uses the other browser.  The rules live here so the screen and the tests use
the same code.
"""

import json
import os
import socket
import stat
import subprocess
import sys
import time
import urllib.request
from types import SimpleNamespace

from . import config

ACCOUNT_1 = 1
ACCOUNT_2 = 2
ACCOUNTS = (ACCOUNT_1, ACCOUNT_2)

EDGE = "Microsoft Edge"
CHROME = "Google Chrome"
SUPPORTED_BROWSERS = (EDGE, CHROME)

DOWNLOADS = {
    EDGE: "https://www.microsoft.com/edge",
    CHROME: "https://www.google.com/chrome/",
}
LOGIN_URL = "https://auth.global-exam.com/login"

PROFILE_ROOT = "profiles"
PROFILE_FOLDERS = {
    ACCOUNT_1: "compte-1",
    ACCOUNT_2: "compte-2",
}
# Each account has its own fixed port so the two sessions never touch.
DEBUG_PORTS = {
    ACCOUNT_1: 9222,
    ACCOUNT_2: 9223,
}
DEVICE_SLOTS = {
    ACCOUNT_1: 1,
    ACCOUNT_2: 2,
}
BASE_BROWSER_ARGS = (
    "--disable-background-timer-throttling",
    "--disable-backgrounding-occluded-windows",
    "--disable-renderer-backgrounding",
    "--no-first-run",
    "--no-default-browser-check",
    "--disable-extensions",
)


def _account_number(account):
    try:
        number = int(account)
    except (TypeError, ValueError):
        raise ValueError(f"unknown account: {account!r}") from None
    if number not in ACCOUNTS:
        raise ValueError(f"unknown account: {account!r}")
    return number


def browser_name(browser):
    """Return the display name for a browser candidate or a name string."""
    if browser is None:
        return ""
    if isinstance(browser, str):
        return browser
    return str(getattr(browser, "name", "") or browser.__class__.__name__)


def _supported_installed(installed):
    """Keep only supported browser candidates, one per name."""
    found = {}
    for candidate in installed or ():
        name = browser_name(candidate)
        if name in SUPPORTED_BROWSERS and name not in found:
            found[name] = candidate
    return found


def choose_browsers(installed=None):
    """Assign one browser to each account.

    Account 1 takes Edge if installed, else Chrome.  Account 2 takes the other
    browser, or ``None`` when only one supported browser is present.
    """
    if installed is None:
        from .engine import detect_installed_browsers

        installed = detect_installed_browsers()
    found = _supported_installed(installed)
    if EDGE in found:
        first = found[EDGE]
        second = found.get(CHROME)
    elif CHROME in found:
        first = found[CHROME]
        second = None
    else:
        first = None
        second = None
    return {ACCOUNT_1: first, ACCOUNT_2: second}


def missing_browsers(installed=None):
    """Names of the browsers needed to run the second account."""
    assigned = choose_browsers(installed)
    missing = []
    if assigned[ACCOUNT_1] is None:
        missing.extend(SUPPORTED_BROWSERS)
    elif assigned[ACCOUNT_2] is None:
        first_name = browser_name(assigned[ACCOUNT_1])
        missing.append(CHROME if first_name == EDGE else EDGE)
    return missing


def missing_browser(installed=None):
    """The one browser to download, or an empty string when both exist."""
    missing = missing_browsers(installed)
    return missing[0] if missing else ""


def download_url(browser):
    return DOWNLOADS.get(browser_name(browser), "")


def profile_dir(account, base=None):
    """Persistent profile folder: <app data>/profiles/compte-N."""
    number = _account_number(account)
    root = config.DATA_DIR if base is None else base
    return os.path.join(root, PROFILE_ROOT, PROFILE_FOLDERS[number])


def debug_port(account):
    return DEBUG_PORTS[_account_number(account)]


def device_slot(account):
    return DEVICE_SLOTS[_account_number(account)]


def browser_args(account, base_args=None):
    """Browser flags for one account, including its own debugging port."""
    number = _account_number(account)
    args = list(base_args if base_args is not None else BASE_BROWSER_ARGS)
    port_flag = f"--remote-debugging-port={DEBUG_PORTS[number]}"
    if port_flag not in args:
        args.append(port_flag)
    return args


def account_config(account, installed=None, base=None):
    """Everything one account needs to open its own session."""
    number = _account_number(account)
    assigned = choose_browsers(installed)
    candidate = assigned[number]
    return {
        "account": number,
        "browser": browser_name(candidate),
        "browser_candidate": candidate,
        "profile_dir": profile_dir(number, base=base),
        "debug_port": debug_port(number),
        "device_slot": device_slot(number),
        "login_url": LOGIN_URL,
        "args": browser_args(number),
        "batch_state_path": os.path.join(
            config.DATA_DIR if base is None else base,
            f"batch-compte-{number}.json",
        ),
    }


def _browser_command(account, browser, url=None, base=None, is_mac=None):
    number = _account_number(account)
    name = browser_name(browser)
    if not name:
        raise ValueError("a browser is required for multi mode")
    url = url or LOGIN_URL
    profile = profile_dir(number, base=base)
    args = [
        f"--user-data-dir={profile}",
        f"--remote-debugging-port={DEBUG_PORTS[number]}",
        *BASE_BROWSER_ARGS,
        url,
    ]
    candidate = browser
    executable = None
    kind = ""
    if not isinstance(candidate, str):
        executable = getattr(candidate, "executable_path", None)
        kind = str(getattr(candidate, "kind", "") or "")
        if not executable and kind == "path":
            executable = getattr(candidate, "app_path", None)
    is_mac = (sys.platform == "darwin") if is_mac is None else bool(is_mac)
    if executable:
        return [str(executable), *args]
    if is_mac or kind == "channel":
        # On macOS the channel browsers are launched through `open -na`.
        return ["open", "-na", name, "--args", *args]
    return [name, *args]


def browser_command(account, browser, url=None, base=None, is_mac=None):
    return _browser_command(account, browser, url=url, base=base, is_mac=is_mac)


def port_available(port, host="127.0.0.1"):
    """True when the local debugging port is free for a new browser."""
    try:
        number = int(port)
    except (TypeError, ValueError):
        return False
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.settimeout(0.4)
            if probe.connect_ex((host, number)) == 0:
                return False
    except OSError:
        pass
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            probe.bind((host, number))
        return True
    except OSError:
        return False


def check_debug_ports():
    """Availability of both fixed multi-mode ports, for the self-test."""
    return {int(port): port_available(port) for port in DEBUG_PORTS.values()}


def visible_browser_kwargs(is_windows=None):
    """Launch a visible browser without hidden-window flags or inherited stdio."""
    if is_windows is None:
        is_windows = sys.platform.startswith("win")
    kwargs = {
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
        "close_fds": True,
    }
    if is_windows:
        kwargs["creationflags"] = getattr(
            subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200
        )
    else:
        kwargs["start_new_session"] = True
    return kwargs


def debug_endpoint_ready(port, opener=urllib.request.urlopen, timeout=0.5):
    """True once the browser's CDP debugging endpoint answers HTTP."""
    url = f"http://127.0.0.1:{int(port)}/json/version"
    try:
        request = urllib.request.Request(
            url, headers={"User-Agent": "OrbitAutoPilot/2"}
        )
        with opener(request, timeout=timeout) as response:
            status = int(getattr(response, "status", 200) or 200)
            return 200 <= status < 300
    except Exception:
        return False


def _stop_process(process):
    for method in ("terminate", "kill"):
        action = getattr(process, method, None)
        if not callable(action):
            continue
        try:
            action()
        except Exception:
            pass
        break


def launch_login_browser(
    account,
    browser,
    url=None,
    base=None,
    popen=None,
    is_windows=None,
    is_mac=None,
    ready_timeout=10.0,
    poll_interval=0.2,
    sleep=time.sleep,
    clock=time.monotonic,
    endpoint_ready=None,
    port_checker=port_available,
):
    """Open one account's own visible browser on the GlobalExam login page.

    The browser uses the account's persistent profile folder and debugging
    port. It is detached and gets DEVNULL stdio. The function waits until the
    process is alive and its debugging endpoint answers before reporting it as
    ready.
    """
    number = _account_number(account)
    name = browser_name(browser)
    profile = profile_dir(number, base=base)
    port = DEBUG_PORTS[number]
    if not port_checker(port):
        raise RuntimeError(
            f"Debug port {port} is already in use; close the browser using it and try again."
        )
    try:
        os.makedirs(profile, mode=0o700, exist_ok=True)
        if os.name == "posix":
            try:
                os.chmod(profile, stat.S_IRWXU)
            except OSError:
                pass
    except OSError:
        pass
    command = _browser_command(
        number, browser, url=url, base=base, is_mac=is_mac
    )
    kwargs = visible_browser_kwargs(is_windows=is_windows)
    spawn = popen or subprocess.Popen
    process = spawn(command, **kwargs)
    checker = endpoint_ready or debug_endpoint_ready
    deadline = clock() + max(0.0, float(ready_timeout))
    while True:
        poll = getattr(process, "poll", None)
        code = poll() if callable(poll) else None
        if code is not None:
            raise RuntimeError(
                f"Browser exited before opening debug port {port} (code {code})."
            )
        if checker(port):
            break
        if clock() >= deadline:
            _stop_process(process)
            raise RuntimeError(
                f"Browser did not open debug port {port} in time."
            )
        sleep(poll_interval)
    return SimpleNamespace(
        account=number,
        browser=name,
        profile_dir=profile,
        port=port,
        url=url or LOGIN_URL,
        command=command,
        process=process,
        endpoint=f"http://127.0.0.1:{port}",
    )


def state_path(base=None):
    root = config.DATA_DIR if base is None else base
    return os.path.join(root, "multi.json")


def load_state(base=None):
    """Read the small multi-mode state file; bad files are ignored."""
    path = state_path(base)
    try:
        with open(path, "r", encoding="utf-8") as handle:
            raw = json.load(handle)
    except (OSError, ValueError, TypeError):
        raw = {}
    if not isinstance(raw, dict):
        raw = {}
    return {
        "enabled": raw.get("enabled") is True,
        "account_2_connected": raw.get("account_2_connected") is True,
    }


def save_state(state, base=None):
    path = state_path(base)
    data = {
        "enabled": bool((state or {}).get("enabled")),
        "account_2_connected": bool((state or {}).get("account_2_connected")),
    }
    try:
        directory = os.path.dirname(os.path.abspath(path)) or "."
        os.makedirs(directory, mode=0o700, exist_ok=True)
        temporary = f"{path}.tmp"
        with open(temporary, "w", encoding="utf-8") as handle:
            json.dump(data, handle, separators=(",", ":"))
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
        if os.name == "posix":
            try:
                os.chmod(path, 0o600)
            except OSError:
                pass
    except (OSError, ValueError, TypeError):
        return False
    return True


def set_enabled(enabled, base=None):
    state = load_state(base)
    state["enabled"] = bool(enabled)
    if not state["enabled"]:
        state["account_2_connected"] = False
    save_state(state, base)
    return state


def set_connected(account, connected, base=None):
    number = _account_number(account)
    state = load_state(base)
    if number == ACCOUNT_2:
        state["account_2_connected"] = bool(connected)
    save_state(state, base)
    return state


def account_status(
    installed=None,
    enabled=None,
    connected=None,
    base=None,
):
    """Return the browser, connection and storage data for both accounts."""
    assigned = choose_browsers(installed)
    stored = load_state(base)
    if enabled is None:
        enabled = stored["enabled"]
    if connected is None:
        connected = {
            ACCOUNT_1: True,
            ACCOUNT_2: stored["account_2_connected"],
        }
    accounts = {}
    for number in ACCOUNTS:
        candidate = assigned[number]
        accounts[number] = {
            "account": number,
            "browser": browser_name(candidate),
            "browser_candidate": candidate,
            "connected": bool(connected.get(number, number == ACCOUNT_1)),
            "profile_dir": profile_dir(number, base=base),
            "debug_port": debug_port(number),
            "device_slot": device_slot(number),
        }
    missing = missing_browsers(installed)
    return {
        "enabled": bool(enabled),
        "accounts": accounts,
        "missing_browsers": missing,
        "missing_browser": missing[0] if missing else "",
        "download_url": download_url(missing[0]) if missing else "",
    }


def status_text(number, browser, connected, tr):
    """Build the line shown in the Mode multi card.

    ``tr`` is the translation function.  The account and browser are always
    named; the connection state is a translated word.
    """
    number = _account_number(number)
    account_label = tr("multi.account", number=number)
    browser_label = browser or tr("multi.no_browser")
    state_label = tr("multi.connected" if connected else "multi.not_connected")
    return tr(
        "multi.account_line",
        account=account_label,
        browser=browser_label,
        status=state_label,
    )
