"""Install or update Global Exam Bot on Windows and macOS.

The script reads the release manifest, downloads the build for this computer,
checks its SHA-256 digest, replaces the old install and starts the app.
"""

import hashlib
import json
import os
import plistlib
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile


def _hidden_kwargs():
    """Keep a Windows child process windowless."""
    if platform.system() != "Windows":
        return {}
    try:
        startupinfo = subprocess.STARTUPINFO()
    except AttributeError:
        startupinfo = type(
            "StartupInfo", (), {"dwFlags": 0, "wShowWindow": 0}
        )()
    startupinfo.dwFlags |= getattr(subprocess, "STARTF_USESHOWWINDOW", 1)
    startupinfo.wShowWindow = getattr(subprocess, "SW_HIDE", 0)
    return {
        "creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000),
        "startupinfo": startupinfo,
    }


MANIFEST_URLS = (
    "https://gist.githubusercontent.com/adrien-h-hub/c0333051233f4eb61308631ab2efce0c/raw/manifest.json",
    "https://github.com/adrien-h-hub/global-exam-mac/releases/latest/download/manifest.json",
)
EXE = "Global Exam Bot.exe"
APP_NAME = "Global Exam Bot.app"
INSTALL_FOLDER = "Global Exam Bot"
# Installs made before the rename keep working and are removed on upgrade.
LEGACY_EXE = "OrbitAutoPilot.exe"
LEGACY_APP_NAME = "OrbitAutoPilot.app"
DOWNLOAD_PREFIX = "Global-Exam-Bot"
USER_AGENT = "OrbitAutoPilotInstaller/2"


def fail(text):
    try:
        print("[!] " + text, flush=True)
    except Exception:
        pass
    if platform.system() == "Windows":
        try:
            import ctypes

            ctypes.windll.user32.MessageBoxW(None, text, "Global Exam Bot", 0x10)
        except Exception:
            pass


def version_key(value):
    return tuple(int(part) for part in re.findall(r"\d+", str(value or ""))[:4])


def version_is_newer(candidate, current):
    candidate_key = version_key(candidate)
    current_key = version_key(current)
    return bool(candidate_key) and (not current_key or candidate_key > current_key)


def _has_artifact(manifest, platform_key):
    try:
        _validate_release(manifest, platform_key)
        return True
    except RuntimeError:
        return False


def fetch_manifest(opener=urllib.request.urlopen, platform_key=None):
    """Read every manifest source and return the newest valid one.

    The Gist can lag behind a release. Reading both sources means a stale Gist
    can never make the installer download an older build. When two sources
    carry the same version, the one with the build for this computer wins:
    the Gist is refreshed before the macOS DMG is attached to the release.
    """
    manifests = []
    last_error = None
    for url in MANIFEST_URLS:
        try:
            request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with opener(request, timeout=30) as response:
                data = json.loads(response.read().decode("utf-8"))
            if isinstance(data, dict) and str(data.get("version") or "").strip():
                manifests.append(data)
        except Exception as error:
            last_error = error
    if not manifests:
        raise RuntimeError(
            "Cannot read the update manifest. Check your connection: " + str(last_error)
        )
    platform_key = platform_key or (
        "windows" if platform.system() == "Windows" else "macos"
    )
    return max(
        manifests,
        key=lambda item: (
            version_key(item.get("version")),
            _has_artifact(item, platform_key),
        ),
    )


def sha256_of(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def download(url, destination, opener=urllib.request.urlopen):
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with opener(request, timeout=180) as response, open(destination, "wb") as handle:
        shutil.copyfileobj(response, handle)
    return destination


def _release_digest(manifest, platform_key):
    if platform_key == "windows":
        return str(manifest.get("windows_sha256") or "").strip().lower()
    return (
        str(manifest.get("macos_sha256") or manifest.get("sha256") or "")
        .strip()
        .lower()
    )


def _validate_release(manifest, platform_key):
    version = str(manifest.get("version") or "").strip()
    url = str(manifest.get(platform_key + "_url") or "").strip()
    expected = _release_digest(manifest, platform_key)
    if not version or not url.lower().startswith("https://") or len(expected) != 64:
        raise RuntimeError("This release is not available for this platform yet.")
    return version, url, expected


def _write_windows_version(exe, version):
    try:
        with open(exe + ".version", "w", encoding="utf-8") as handle:
            handle.write(version + "\n")
    except OSError:
        pass


def windows_install_dir(environ=None):
    environ = os.environ if environ is None else environ
    base = environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    return os.path.join(base, INSTALL_FOLDER)


def windows_legacy_install_dirs(environ=None):
    environ = os.environ if environ is None else environ
    base = environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    canonical = os.path.normcase(os.path.abspath(windows_install_dir(environ)))
    result = []
    for directory in (
        os.path.join(base, "OrbitAutoPilot"),
        os.path.join(base, "Programs", "OrbitAutoPilot"),
        os.path.join(base, "Programs", INSTALL_FOLDER),
    ):
        if os.path.normcase(os.path.abspath(directory)) != canonical:
            result.append(directory)
    return result


def _is_windows_program_file(name):
    lower = str(name or "").lower()
    if lower == ".version":
        return True
    for exe in (EXE.lower(), LEGACY_EXE.lower()):
        if lower == exe:
            return True
        if lower.startswith(exe + ".") and lower[len(exe):] in (
            ".version",
            ".previous",
            ".previous.version",
            ".new",
            ".old",
            ".bak",
        ):
            return True
    return lower.endswith(".zip") and lower.startswith(
        ("global-exam-bot-", "orbitautopilot-")
    )


def _is_windows_obsolete_dir(name):
    lower = str(name or "").lower()
    return (
        lower.startswith(".orbit-update.")
        or lower.startswith(("global-exam-bot-", "orbitautopilot-"))
        or lower in (
            EXE.lower() + ".new",
            EXE.lower() + ".old",
            LEGACY_EXE.lower() + ".new",
            LEGACY_EXE.lower() + ".old",
        )
    )


def cleanup_windows_install_root(root, keep=()):
    removed = []
    if not root or not os.path.isdir(root):
        return removed
    kept = {os.path.normcase(os.path.abspath(str(path))) for path in keep if path}
    try:
        entries = list(os.listdir(root))
    except OSError:
        return removed
    for name in entries:
        path = os.path.join(root, name)
        if os.path.normcase(os.path.abspath(path)) in kept:
            continue
        is_dir = os.path.isdir(path) and not os.path.islink(path)
        remove = _is_windows_obsolete_dir(name) if is_dir else _is_windows_program_file(name)
        if not remove:
            continue
        try:
            if is_dir:
                shutil.rmtree(path)
            else:
                os.remove(path)
            removed.append(path)
        except OSError:
            continue
    try:
        if not os.listdir(root):
            os.rmdir(root)
            removed.append(root)
    except OSError:
        pass
    return removed


def cleanup_windows_installs(keep=(), extra_dirs=()):
    kept = {keep} if isinstance(keep, str) else set(keep or ())
    roots = [windows_install_dir()] + windows_legacy_install_dirs()
    roots.extend(directory for directory in extra_dirs if directory)
    removed = []
    seen = set()
    for root in roots:
        key = os.path.normcase(os.path.abspath(root))
        if key in seen:
            continue
        seen.add(key)
        removed.extend(cleanup_windows_install_root(root, keep=kept))
    return removed


def windows_exe(here):
    canonical = os.path.join(windows_install_dir(), EXE)
    folders = [windows_install_dir()] + windows_legacy_install_dirs() + [here]
    for folder in folders:
        for name in (EXE, LEGACY_EXE):
            candidate = os.path.join(folder, name)
            try:
                if os.path.isfile(candidate) and os.path.getsize(candidate) > 1024:
                    return candidate
            except OSError:
                continue
    return canonical


def windows_installed_version(exe):
    for sidecar in (exe + ".version", os.path.join(os.path.dirname(exe), ".version")):
        try:
            with open(sidecar, "r", encoding="utf-8") as handle:
                value = handle.readline().strip()
            if value:
                return value
        except OSError:
            continue
    return ""


def _replace_with_retry(source, target, attempts=30):
    last_error = None
    for _ in range(attempts):
        try:
            os.replace(source, target)
            return
        except PermissionError as error:
            last_error = error
            time.sleep(1)
    raise RuntimeError(
        "Close Global Exam Bot and run Setup again: " + str(last_error)
    )


def install_windows(manifest, here, opener=urllib.request.urlopen):
    version, url, expected = _validate_release(manifest, "windows")
    existing = windows_exe(here)
    exe = os.path.join(windows_install_dir(), EXE)
    current = windows_installed_version(existing)
    if not version_is_newer(version, current):
        if os.path.normcase(os.path.abspath(existing)) != os.path.normcase(
            os.path.abspath(exe)
        ):
            try:
                os.makedirs(os.path.dirname(exe), exist_ok=True)
                temp_copy = exe + ".new"
                shutil.copy2(existing, temp_copy)
                os.replace(temp_copy, exe)
                _write_windows_version(exe, current or version)
                cleanup_windows_installs(
                    keep={exe, exe + ".version"},
                    extra_dirs=(os.path.dirname(existing), here),
                )
                return exe, True
            except OSError:
                pass
        return existing, False
    destination_dir = os.path.dirname(exe)
    os.makedirs(destination_dir, exist_ok=True)
    workroom = tempfile.mkdtemp(prefix="orbit-install-")
    archive = os.path.join(workroom, DOWNLOAD_PREFIX + "-" + version + ".zip")
    new_exe = exe + ".new"
    try:
        print("Downloading Global Exam Bot " + version + " ...", flush=True)
        download(url, archive, opener)
        if sha256_of(archive) != expected:
            raise RuntimeError("The download is damaged. Try again.")
        accepted = (EXE.lower(), LEGACY_EXE.lower())
        with zipfile.ZipFile(archive) as bundle:
            for name in bundle.namelist():
                if name.lower().endswith(accepted):
                    with bundle.open(name) as source, open(new_exe, "wb") as target:
                        shutil.copyfileobj(source, target)
                    break
            else:
                raise RuntimeError("The download has no Global Exam Bot.exe.")
        _replace_with_retry(new_exe, exe)
        _write_windows_version(exe, version)
        cleanup_windows_installs(
            keep={exe, exe + ".version"},
            extra_dirs=(os.path.dirname(existing), here),
        )
        print("Global Exam Bot " + version + " is installed.", flush=True)
    finally:
        shutil.rmtree(workroom, ignore_errors=True)
        try:
            os.remove(new_exe)
        except OSError:
            pass
    return exe, True


def macos_installed_version(app_path):
    info = os.path.join(app_path, "Contents", "Info.plist")
    try:
        with open(info, "rb") as handle:
            data = plistlib.load(handle)
    except (OSError, ValueError, plistlib.InvalidFileException):
        return ""
    return (
        str(data.get("CFBundleShortVersionString") or data.get("CFBundleVersion") or "")
        .strip()
    )


def macos_app_path():
    for name in (APP_NAME, LEGACY_APP_NAME):
        for candidate in (
            "/Applications/" + name,
            os.path.expanduser("~/Applications/" + name),
        ):
            if os.path.isdir(candidate):
                return candidate
    return None


def cleanup_macos_installs(keep=None, directories=None):
    keep_keys = (
        {os.path.normcase(os.path.abspath(str(keep)))} if keep else set()
    )
    if directories is None:
        directories = ["/Applications", os.path.expanduser("~/Applications")]
        if keep:
            parent = os.path.dirname(os.path.normpath(str(keep)))
            if parent not in directories:
                directories.append(parent)
    names = []
    for base in ("Global Exam Bot", "OrbitAutoPilot"):
        names.extend(
            [
                base + ".app",
                base + ".app.previous",
                base + ".app.new",
            ]
        )
    removed = []
    for directory in directories:
        if not os.path.isdir(directory):
            continue
        try:
            entries = list(os.listdir(directory))
        except OSError:
            continue
        for name in entries:
            if name not in names and not name.startswith(".orbit-update."):
                continue
            path = os.path.join(directory, name)
            if os.path.normcase(os.path.abspath(path)) in keep_keys:
                continue
            try:
                if os.path.isdir(path) and not os.path.islink(path):
                    shutil.rmtree(path)
                else:
                    os.remove(path)
                removed.append(path)
            except OSError:
                continue
    return removed


def _macos_copy(source_app, target_app):
    os.makedirs(os.path.dirname(target_app), exist_ok=True)
    staging = target_app + ".new"
    previous = target_app + ".previous"
    shutil.rmtree(staging, ignore_errors=True)
    subprocess.run(["ditto", source_app, staging], check=True)
    shutil.rmtree(previous, ignore_errors=True)
    if os.path.isdir(target_app):
        os.replace(target_app, previous)
    try:
        os.replace(staging, target_app)
    except Exception:
        if os.path.isdir(previous) and not os.path.isdir(target_app):
            os.replace(previous, target_app)
        raise
    shutil.rmtree(previous, ignore_errors=True)
    subprocess.run(
        ["xattr", "-dr", "com.apple.quarantine", target_app],
        check=False,
        capture_output=True,
    )
    cleanup_macos_installs(
        keep=target_app, directories=[os.path.dirname(target_app)]
    )


def install_macos(manifest, opener=urllib.request.urlopen):
    version, url, expected = _validate_release(manifest, "macos")
    existing = macos_app_path()
    if existing and not version_is_newer(version, macos_installed_version(existing)):
        return existing, False

    workroom = tempfile.mkdtemp(prefix="orbit-install-")
    image = os.path.join(workroom, DOWNLOAD_PREFIX + "-" + version + ".dmg")
    mount = os.path.join(workroom, "mounted")
    os.makedirs(mount, exist_ok=True)
    attached = False
    try:
        print("Downloading Global Exam Bot " + version + " ...", flush=True)
        download(url, image, opener)
        if sha256_of(image) != expected:
            raise RuntimeError("The download is damaged. Try again.")
        os.makedirs(mount, exist_ok=True)
        result = subprocess.run(
            [
                "hdiutil",
                "attach",
                image,
                "-nobrowse",
                "-noautoopen",
                "-quiet",
                "-mountpoint",
                mount,
            ],
            check=False,
            capture_output=True,
        )
        if result.returncode != 0:
            raise RuntimeError("macOS could not open the disk image.")
        attached = True
        source = os.path.join(mount, APP_NAME)
        if not os.path.isdir(source):
            # An older image carries the old bundle name.
            bundles = [name for name in os.listdir(mount) if name.endswith(".app")]
            if not bundles:
                raise RuntimeError("The disk image has no Global Exam Bot.app.")
            source = os.path.join(mount, bundles[0])
        app_name = APP_NAME
        target_dir = (
            "/Applications"
            if os.access("/Applications", os.W_OK)
            else os.path.expanduser("~/Applications")
        )
        target = os.path.join(target_dir, app_name)
        try:
            _macos_copy(source, target)
        except Exception:
            if target_dir != "/Applications":
                raise RuntimeError(
                    "macOS could not copy the app. Close Global Exam Bot and try again."
                )
            target = os.path.join(os.path.expanduser("~/Applications"), app_name)
            _macos_copy(source, target)
        cleanup_macos_installs(keep=target)
        print("Global Exam Bot " + version + " is installed.", flush=True)
        return target, True
    finally:
        if attached:
            subprocess.run(
                ["hdiutil", "detach", mount, "-quiet"], check=False, capture_output=True
            )
        shutil.rmtree(workroom, ignore_errors=True)


def start_app(path, system=None):
    system = system or platform.system()
    if system == "Windows":
        subprocess.Popen([path], close_fds=True, **_hidden_kwargs())
    elif system == "Darwin":
        subprocess.Popen(["open", path], **_hidden_kwargs())
    else:
        raise RuntimeError("This installer supports Windows and macOS only.")


def main():
    system = platform.system()
    if system not in ("Windows", "Darwin"):
        raise RuntimeError("This installer supports Windows and macOS only.")
    manifest = fetch_manifest()
    if system == "Windows":
        here = os.path.dirname(os.path.abspath(__file__))
        path, changed = install_windows(manifest, here)
    else:
        path, changed = install_macos(manifest)
    if not changed:
        print("Global Exam Bot is already up to date.", flush=True)
    start_app(path, system)
    return path


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        fail(str(error))
        sys.exit(1)
