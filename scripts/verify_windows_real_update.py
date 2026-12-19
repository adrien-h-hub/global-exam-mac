"""Exercise the hidden Windows updater with the current and previous releases.

Windows CI only: download the previous published Windows release ZIP, extract
its real exe, take the freshly built current exe, run the generated hidden
PowerShell helper through ``launcher.apply_update`` and verify that it swaps
the file, removes the old copy, writes the sidecar and result marker, never
shows a window, and starts the new exe automatically. The relaunched app is
stopped after its process is seen so the CI runner does not keep a GUI app open.
"""

import ctypes
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import zipfile
from ctypes import wintypes
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from client import launcher  # noqa: E402
from client.orbit import proc  # noqa: E402

REPOSITORY = "adrien-h-hub/global-exam-mac"
RELEASES_URL = f"https://api.github.com/repos/{REPOSITORY}/releases?per_page=100"
VERSION_FILE = Path(__file__).resolve().parents[1] / "client" / "VERSION"


def current_version():
    """Read the version of the build under test from client/VERSION."""
    return VERSION_FILE.read_text(encoding="utf-8").strip()


def _version_key(version):
    numbers = []
    for part in str(version or "").lstrip("v").split("."):
        digits = "".join(ch for ch in part if ch.isdigit())
        numbers.append(int(digits) if digits else 0)
    return tuple(numbers)


def select_previous_release(current, releases):
    """Pick the newest published release older than ``current`` with Windows files."""
    choices = []
    for release in releases or ():
        if not isinstance(release, dict) or release.get("draft"):
            continue
        tag = str(release.get("tag_name") or "").strip()
        version = tag[1:] if tag.startswith("v") else tag
        if not version or version == current:
            continue
        if _version_key(version) >= _version_key(current):
            continue
        assets = {
            str(asset.get("name") or "")
            for asset in release.get("assets") or ()
            if isinstance(asset, dict)
        }
        zip_name = f"Global-Exam-Bot-{version}-windows-x64.zip"
        if zip_name not in assets or "manifest.json" not in assets:
            continue
        choices.append((_version_key(version), version))
    if not choices:
        return None
    return max(choices)[1]


def previous_release_version(current):
    """Ask GitHub for the latest published Windows release before ``current``."""
    request = urllib.request.Request(
        RELEASES_URL,
        headers={
            "User-Agent": "OrbitAutoPilotUpdater/3",
            "Accept": "application/vnd.github+json",
        },
    )
    with urllib.request.urlopen(request, timeout=60) as response:
        releases = json.loads(response.read().decode("utf-8"))
    return select_previous_release(current, releases)


def release_download_url(version, filename):
    return (
        f"https://github.com/{REPOSITORY}/releases/download/"
        f"v{version}/{filename}"
    )


def sha256_of(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def download(url, destination):
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": "OrbitAutoPilotUpdater/3",
            "Cache-Control": "no-cache",
        },
    )
    print(f"Downloading {url} -> {destination}")
    with urllib.request.urlopen(request, timeout=120) as response, open(destination, "wb") as output:
        while True:
            chunk = response.read(1024 * 1024)
            if not chunk:
                break
            output.write(chunk)


def lock_file(path):
    kernel32 = ctypes.windll.kernel32
    kernel32.CreateFileW.restype = wintypes.HANDLE
    kernel32.CreateFileW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.HANDLE,
    ]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel32.CreateFileW(
        str(path),
        0xC0000000,
        0,
        None,
        3,
        0x80,
        None,
    )
    if handle == wintypes.HANDLE(-1).value:
        raise SystemExit("could not lock the installed exe")
    return kernel32, handle


def visible_windows_for_pid(pid):
    user32 = ctypes.windll.user32
    hits = []
    callback_type = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)

    def callback(hwnd, _lparam):
        owner = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if owner.value == int(pid) and user32.IsWindowVisible(hwnd):
            length = user32.GetWindowTextLengthW(hwnd)
            buffer = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buffer, length + 1)
            hits.append(buffer.value)
        return True

    user32.EnumWindows(callback_type(callback), 0)
    return hits


def _run_powershell(command, timeout=30):
    completed = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", command],
        capture_output=True,
        text=True,
        timeout=timeout,
        **proc.hidden_kwargs(is_windows=True),
    )
    return (completed.stdout or "").strip()


UNINSTALL_KEY = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\GlobalExamBot"
START_MENU_SHORTCUT = (
    r"Microsoft\Windows\Start Menu\Programs\Global Exam Bot.lnk"
)


def start_menu_shortcut_path():
    return Path(os.environ.get("APPDATA", "")) / START_MENU_SHORTCUT


def read_start_menu_shortcut_target():
    """Return the target of the per-user Global Exam Bot shortcut, or an empty string."""
    if not start_menu_shortcut_path().is_file():
        return ""
    command = (
        "$p = Join-Path $env:APPDATA 'Microsoft\\Windows\\Start Menu\\Programs\\Global Exam Bot.lnk'; "
        "if (Test-Path -LiteralPath $p) { "
        "  $wsh = New-Object -ComObject WScript.Shell; "
        "  $lnk = $wsh.CreateShortcut($p); "
        "  Write-Output ([string]$lnk.TargetPath) "
        "}"
    )
    return _run_powershell(command)


def read_uninstall_entry():
    """Return the Windows Installed apps values, or None when the key is missing."""
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, UNINSTALL_KEY) as key:
            values = {}
            for name in ("DisplayName", "InstallLocation", "DisplayIcon", "DisplayVersion"):
                try:
                    values[name] = str(winreg.QueryValueEx(key, name)[0])
                except FileNotFoundError:
                    values[name] = ""
            return values
    except FileNotFoundError:
        return None


def same_path(left, right):
    """True when two Windows paths name the same file or folder."""
    left = os.path.normcase(os.path.normpath(str(left or "").strip().strip('"')))
    right = os.path.normcase(os.path.normpath(str(right or "").strip().strip('"')))
    if left == right:
        return True
    try:
        return os.path.samefile(left, right)
    except OSError:
        return False


def cleanup_test_shell_entries(target):
    """Remove the CI test shortcut and uninstall entry only when they point at target."""
    shortcut = start_menu_shortcut_path()
    if shortcut.is_file():
        try:
            if same_path(read_start_menu_shortcut_target(), target):
                shortcut.unlink()
        except OSError:
            pass
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, UNINSTALL_KEY) as key:
            icon = str(winreg.QueryValueEx(key, "DisplayIcon")[0])
        icon_path = icon.rsplit(",", 1)[0] if "," in icon else icon
        if same_path(icon_path, target):
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, UNINSTALL_KEY)
    except (FileNotFoundError, OSError):
        pass


def processes_for_exe(executable):
    """Return PIDs of processes whose executable path matches ``executable``."""
    escaped = str(executable).replace("'", "''")
    command = (
        "Get-CimInstance Win32_Process | "
        f"Where-Object {{ $_.ExecutablePath -ieq '{escaped}' }} | "
        "Select-Object -ExpandProperty ProcessId"
    )
    completed = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", command],
        capture_output=True,
        text=True,
        timeout=30,
        **proc.hidden_kwargs(is_windows=True),
    )
    pids = []
    for line in (completed.stdout or "").splitlines():
        try:
            pids.append(int(line.strip()))
        except ValueError:
            continue
    return pids


def stop_processes(pids):
    for pid in pids:
        subprocess.run(
            ["taskkill", "/PID", str(pid), "/F", "/T"],
            capture_output=True,
            text=True,
            timeout=30,
            **proc.hidden_kwargs(is_windows=True),
        )


def main():
    if not sys.platform.startswith("win"):
        print("Windows real-update check skipped on this platform.")
        return 0
    new_version = current_version()
    try:
        old_version = previous_release_version(new_version)
    except Exception as exc:
        print(
            f"Skipping Windows real-update check: could not look up the previous "
            f"published release before {new_version}: {exc}"
        )
        return 0
    if not old_version:
        print(
            f"No previous published Windows release before {new_version}; "
            "skipping the real-update check."
        )
        return 0
    new_exe_source = Path(sys.argv[1] if len(sys.argv) > 1 else "dist/Global Exam Bot.exe")
    if not new_exe_source.is_file():
        raise SystemExit(f"built {new_version} exe not found: {new_exe_source}")

    with tempfile.TemporaryDirectory(prefix="orbit-real-update-") as temporary:
        root = Path(temporary)
        old_manifest_path = root / "old-manifest.json"
        try:
            download(
                release_download_url(old_version, "manifest.json"),
                old_manifest_path,
            )
            old_manifest = json.loads(
                old_manifest_path.read_text(encoding="utf-8")
            )
        except (OSError, ValueError, TimeoutError, urllib.error.URLError) as exc:
            print(
                f"Skipping Windows real-update check: could not download the "
                f"previous published {old_version} manifest: {exc}"
            )
            return 0
        old_zip = root / f"Global-Exam-Bot-{old_version}-windows-x64.zip"
        old_zip_override = os.environ.get("ORBIT_OLD_ZIP", "").strip()
        if old_zip_override:
            old_zip = Path(old_zip_override)
            if not old_zip.is_file():
                raise SystemExit(f"ORBIT_OLD_ZIP not found: {old_zip}")
        else:
            try:
                download(
                    release_download_url(
                        old_version, f"Global-Exam-Bot-{old_version}-windows-x64.zip"
                    ),
                    old_zip,
                )
            except (OSError, TimeoutError, urllib.error.URLError) as exc:
                print(
                    f"Skipping Windows real-update check: could not download the "
                    f"previous published {old_version} ZIP: {exc}"
                )
                return 0
        old_zip_hash = sha256_of(old_zip)
        expected_old_hash = str(old_manifest.get("windows_sha256") or "").lower()
        if not expected_old_hash or old_zip_hash != expected_old_hash:
            raise SystemExit(
                f"{old_version} ZIP sha256 mismatch: "
                f"got {old_zip_hash}, manifest has {expected_old_hash}"
            )

        install_dir = root / "install"
        install_dir.mkdir()
        target = install_dir / launcher.APP_EXE_NAME
        old_sidecar = Path(str(target) + ".version")
        with zipfile.ZipFile(old_zip) as archive:
            member = next(
                (
                    name
                    for name in archive.namelist()
                    if Path(name).name.lower() == launcher.APP_EXE_NAME.lower()
                ),
                None,
            )
            if member is None:
                raise SystemExit(f"the {old_version} ZIP contains no Global Exam Bot.exe")
            target.write_bytes(archive.read(member))
            sidecar_member = next(
                (
                    name
                    for name in archive.namelist()
                    if Path(name).name.lower()
                    == (launcher.APP_EXE_NAME + ".version").lower()
                ),
                None,
            )
            if sidecar_member is None:
                raise SystemExit(
                    f"the {old_version} ZIP contains no Global Exam Bot.exe.version"
                )
            old_sidecar_version = (
                archive.read(sidecar_member).decode("ascii", errors="replace").strip()
            )
            if old_sidecar_version != old_version:
                raise SystemExit(
                    f"the {old_version} ZIP sidecar says {old_sidecar_version!r}"
                )
            old_sidecar.write_text(old_sidecar_version + "\n", encoding="ascii")
        old_hash = sha256_of(target)

        staged_dir = root / "staged"
        staged_dir.mkdir()
        staged = staged_dir / launcher.APP_EXE_NAME
        staged.write_bytes(new_exe_source.read_bytes())
        new_hash = sha256_of(staged)
        if old_hash == new_hash:
            raise SystemExit(f"the {old_version} and {new_version} exes are identical")

        result_path = root / "update-result.json"
        workdir = root / "helper"
        workdir.mkdir()

        # A dummy parent stands in for the running app; the helper must wait
        # for it to exit before touching the locked exe.
        parent = subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(2.5)"],
            **proc.hidden_kwargs(is_windows=True),
        )
        kernel32, lock_handle = lock_file(target)
        lock_closed = False
        helper_proc = None
        try:
            helper_path, helper_proc = launcher.apply_update(
                str(staged),
                str(target),
                parent_pid=parent.pid,
                workdir=str(workdir),
                spawn=subprocess.Popen,
                is_windows=True,
                expected_version=new_version,
                result_path=str(result_path),
            )
            visible = []
            result_snapshot = None
            started_at = time.time()
            deadline = started_at + 120
            lock_released = False
            while helper_proc.poll() is None and time.time() < deadline:
                visible.extend(visible_windows_for_pid(helper_proc.pid))
                if result_snapshot is None and result_path.is_file():
                    try:
                        result_snapshot = json.loads(
                            result_path.read_text(encoding="utf-8-sig")
                        )
                    except (OSError, ValueError):
                        pass
                # Hold the exe locked for one second while the dummy app is
                # still running, then let the helper wait for the parent PID
                # and the unlocked file before swapping.
                if not lock_released and time.time() - started_at >= 1.0:
                    kernel32.CloseHandle(lock_handle)
                    lock_closed = True
                    lock_released = True
                time.sleep(0.2)
            if not lock_released:
                kernel32.CloseHandle(lock_handle)
                lock_closed = True
                lock_released = True
            if visible:
                raise SystemExit(f"the helper showed a visible window: {visible}")
            parent.wait(timeout=10)
            helper_proc.wait(timeout=30)
            if helper_proc.returncode != 0:
                raise SystemExit(f"the hidden helper failed with exit code {helper_proc.returncode}")
        finally:
            if not lock_closed:
                try:
                    kernel32.CloseHandle(lock_handle)
                except Exception:
                    pass
            if parent.poll() is None:
                parent.kill()
            if helper_proc is not None and helper_proc.poll() is None:
                helper_proc.kill()

        installed_hash = sha256_of(target)
        if installed_hash != new_hash:
            raise SystemExit(
                f"the hidden helper did not install the {new_version} exe"
            )
        previous = Path(str(target) + launcher.PREVIOUS_SUFFIX)
        if previous.exists():
            raise SystemExit(
                f"the helper left the old {old_version} copy behind"
            )
        if Path(str(previous) + ".version").exists():
            raise SystemExit("the helper left the old version sidecar behind")
        sidecar = Path(str(target) + ".version")
        if not sidecar.is_file() or sidecar.read_text(encoding="utf-8").strip() != new_version:
            raise SystemExit(
                f"the helper did not write the {new_version} version sidecar"
            )
        if result_path.is_file():
            result = json.loads(result_path.read_text(encoding="utf-8-sig"))
        elif result_snapshot is not None:
            result = result_snapshot
        else:
            raise SystemExit("the helper did not write an update result marker")
        if result.get("status") != "success" or result.get("version") != new_version:
            raise SystemExit(f"unexpected update result marker: {result}")
        if result.get("detail"):
            raise SystemExit(f"success result should have no error detail: {result}")

        # The helper starts the new exe itself with its own working directory.
        launched = []
        relaunch_deadline = time.time() + 30
        while time.time() < relaunch_deadline and not launched:
            launched = [pid for pid in processes_for_exe(target) if pid != os.getpid()]
            if not launched:
                time.sleep(0.5)
        if not launched:
            raise SystemExit(
                f"the helper did not start the new {new_version} exe automatically"
            )
        print(f"Relaunched {new_version} exe process(es): {launched}")
        stop_processes(launched)
        time.sleep(1)

        if (
            not sidecar.is_file()
            or sidecar.read_text(encoding="utf-8").strip() != new_version
        ):
            raise SystemExit(
                f"the {new_version} version sidecar is wrong after restart"
            )
        version_run = subprocess.run(
            [str(target), "--version"],
            capture_output=True,
            text=True,
            timeout=120,
            **proc.hidden_kwargs(is_windows=True),
        )
        version_output = (
            (version_run.stdout or "") + (version_run.stderr or "")
        ).strip()
        if version_run.returncode != 0 or new_version not in version_output:
            raise SystemExit(
                f"the restarted {new_version} exe reported {version_output!r} "
                f"(exit {version_run.returncode})"
            )
        print(f"Restarted version verified: {version_output}")

        # Old 3.7.12/3.7.13 helpers pass their own PyInstaller variables into
        # the new exe. It must ignore them and unpack itself into a fresh temp
        # directory instead of reusing the old, deleted _MEI folder.
        inherited_env = dict(os.environ)
        inherited_env.update(
            {
                "_PYI_ARCHIVE_FILE": str(target),
                "_PYI_APPLICATION_HOME_DIR": str(root / "_MEI_old_deleted"),
                "_PYI_PARENT_PROCESS_LEVEL": "1",
            }
        )
        inherited_env.pop("PYINSTALLER_RESET_ENVIRONMENT", None)
        inherited_run = subprocess.run(
            [str(target), "--version"],
            capture_output=True,
            text=True,
            timeout=120,
            env=inherited_env,
            **proc.hidden_kwargs(is_windows=True),
        )
        inherited_output = (
            (inherited_run.stdout or "") + (inherited_run.stderr or "")
        ).strip()
        if inherited_run.returncode != 0 or new_version not in inherited_output:
            raise SystemExit(
                f"the {new_version} exe did not start with inherited PyInstaller "
                f"variables (exit {inherited_run.returncode}): {inherited_output!r}"
            )

        smoke = subprocess.run(
            [str(target), "--self-test"],
            capture_output=True,
            text=True,
            timeout=120,
            **proc.hidden_kwargs(is_windows=True),
        )
        if smoke.returncode != 0:
            raise SystemExit(
                f"the installed {new_version} exe self-test failed ({smoke.returncode}): "
                f"{smoke.stdout} {smoke.stderr}"
            )
        try:
            shortcut_target = read_start_menu_shortcut_target()
            if not same_path(shortcut_target, target):
                raise SystemExit(
                    "the updater did not create the Global Exam Bot Start Menu shortcut: "
                    f"shortcut={shortcut_target!r} ({len(shortcut_target)}) "
                    f"expected={str(target)!r} ({len(str(target))})"
                )
            entry = read_uninstall_entry()
            if not entry:
                raise SystemExit(
                    "the updater did not register the Global Exam Bot Installed apps entry"
                )
            if entry.get("DisplayName") != "Global Exam Bot":
                raise SystemExit(
                    "the updater registered the wrong Installed apps name: "
                    f"{entry.get('DisplayName')!r}"
                )
            install_location = str(entry.get("InstallLocation") or "")
            if not same_path(install_location, install_dir):
                raise SystemExit(
                    "the Installed apps entry has the wrong InstallLocation: "
                    f"{install_location!r} expected={str(install_dir)!r}"
                )
            print("Start Menu shortcut and Installed apps entry verified.")
        finally:
            cleanup_test_shell_entries(target)
        print(
            f"Windows real update OK: {old_version} -> {new_version} hidden swap, "
            "hash, old-copy cleanup, sidecar, result marker, automatic relaunch "
            f"and inherited-environment startup verified ({new_hash})."
        )
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SystemExit as error:
        if error.code:
            print(f"::error title=Windows real update::{error}", flush=True)
        raise
