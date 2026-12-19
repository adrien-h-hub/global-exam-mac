"""OrbitAutoPilot installer window.

Double-click the launcher: a small window shows the OrbitAutoPilot logo, the
version and a progress bar while the app is downloaded, checked and installed.
The app starts when the bar is full. No terminal window is used.

The launcher uses only the standard library plus Tk, which Python ships with.

    python launcher.py             # installer window
    python launcher.py --console   # plain text output, for a terminal
"""

import hashlib
import json
import locale
import ntpath
import os
import platform
import plistlib
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
import zipfile

def _hidden_kwargs(detached=False):
    """Keep every child process windowless on Windows."""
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
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
    if detached:
        flags |= getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
    return {"creationflags": flags, "startupinfo": startupinfo}


VERSION = "3.5.1"
FALLBACK_VERSION = "3.5.9"


def _read_app_version():
    """Read the app version from client/VERSION, with a safe fallback."""
    here = os.path.dirname(os.path.abspath(__file__))
    candidates = [os.path.join(here, "client", "VERSION")]
    bundle = getattr(sys, "_MEIPASS", None)
    if bundle:
        candidates.append(os.path.join(bundle, "client", "VERSION"))
    for path in candidates:
        try:
            with open(path, "r", encoding="utf-8") as handle:
                value = handle.readline().strip()
        except OSError:
            continue
        if re.fullmatch(r"\d+(?:\.\d+)*(?:[-.][0-9A-Za-z]+)*", value):
            return value
    return FALLBACK_VERSION


APP_VERSION = _read_app_version()
# The Windows install folder and downloadable files now use Global Exam Bot;
# old OrbitAutoPilot installs are removed on upgrade.
APP_NAME = "OrbitAutoPilot"
INSTALL_FOLDER = "Global Exam Bot"
EXE_NAME = "Global Exam Bot.exe"
MAC_APP_NAME = "Global Exam Bot.app"
START_MENU_FOLDER = r"Microsoft\Windows\Start Menu\Programs"
START_MENU_SHORTCUT = "Global Exam Bot.lnk"
UNINSTALL_KEY = r"HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\GlobalExamBot"
LEGACY_EXE_NAME = "OrbitAutoPilot.exe"
LEGACY_MAC_APP_NAME = "OrbitAutoPilot.app"
DOWNLOAD_PREFIX = "Global-Exam-Bot"
REPO = "adrien-h-hub/global-exam-mac"
# The launcher reads the newest release manifest, so it keeps installing the
# current app after a release. The launcher itself has its own release, so the
# list endpoint is used to skip releases that do not carry manifest.json.
# These pinned URLs are the last known good build and are used only when the
# manifest cannot be read.
RELEASES_API = "https://api.github.com/repos/" + REPO + "/releases?per_page=20"
ZIP_URL = (
    "https://github.com/" + REPO + "/releases/download/"
    "v3.5.9/OrbitAutoPilot-3.5.9-windows-x64.zip"
)
ZIP_SHA256 = "5827a096836f596403ac32007ade8dcbe7f93ef4b41d570ebf8ad2246858b321"
MAC_URL = (
    "https://github.com/" + REPO + "/releases/download/"
    "v3.5.9/OrbitAutoPilot-3.5.9-universal2.dmg"
)
MAC_SHA256 = "d84b021d410881d2bbfbb3e6c49d92b50bc6b17715268016cd6521782de9f0fc"

# The automated browser engine needs a Chromium that still runs on the Mac.
# macOS 10.15 and older are refused before anything is downloaded.
MINIMUM_MACOS = (11, 0)

WINDOW_WIDTH = 560
WINDOW_HEIGHT = 300
PADDING = 24
BAR_HEIGHT = 6

# Two calm surfaces, one accent. Light follows the system in daylight, dark at
# night. Contrast of text on surface is 12:1 or better in both.
PALETTE = {
    "light": {
        "bg": "#FFFFFF",
        "text": "#101828",
        "muted": "#667085",
        "faint": "#98A2B3",
        "track": "#EEF1F5",
        "accent": "#1570EF",
        "accent_press": "#175CD3",
        "accent_text": "#FFFFFF",
        "danger": "#B42318",
        "ghost_text": "#344054",
        "ghost_line": "#D0D5DD",
        "ghost_hover": "#F5F7FA",
        "focus": "#9CC2FF",
    },
    "dark": {
        "bg": "#0F1720",
        "text": "#E7EDF3",
        "muted": "#94A3B8",
        "faint": "#64748B",
        "track": "#1B2733",
        "accent": "#4C9AFF",
        "accent_press": "#2F80ED",
        "accent_text": "#08131F",
        "danger": "#F97066",
        "ghost_text": "#CBD5E1",
        "ghost_line": "#334254",
        "ghost_hover": "#16212C",
        "focus": "#7FB4FF",
    },
}

STRINGS = {
    "en": {
        "title": "Global Exam Bot",
        "version": "Version " + VERSION,
        "platform_windows": "Windows",
        "platform_macos": "macOS",
        "stage_download": "Downloading Global Exam Bot " + APP_VERSION,
        "detail_download": "Global Exam Bot is not installed yet. It will install in your user folder.",
        "stage_check": "Checking the download",
        "detail_check": "The SHA-256 digest must match the official build.",
        "stage_install": "Installing Global Exam Bot " + APP_VERSION,
        "detail_install": "Windows: writing Global Exam Bot.exe to your user folder.",
        "stage_copy": "Copying the app to Applications",
        "detail_copy": "macOS: Global Exam Bot.app is copied, then opened.",
        "stage_start": "Global Exam Bot is starting",
        "detail_start": "The window closes by itself.",
        "stopped": "Stopped",
        "installed": "Installed",
        "failed": "Installation failed",
        "cancel": "Cancel",
        "close": "Close",
        "retry": "Try again",
        "footnote": "Official build · SHA-256 checked",
        "network": "The download failed. Check your connection, then try again.",
        "damaged": "The download is damaged. Try again.",
        "not_available": "This release is not available for this platform yet.",
        "close_app": "Close Global Exam Bot, then run Setup again.",
        "no_exe": "The download has no Global Exam Bot.exe.",
        "mount": "macOS could not open the disk image.",
        "no_app": "The disk image has no Global Exam Bot.app.",
        "copy": "macOS could not copy the app to Applications.",
        "start": "The app is installed but did not start. Open it from its folder.",
        "old_macos": "Global Exam Bot needs macOS 11 Big Sur or newer. This Mac runs macOS {version}. The automated browser no longer supports older macOS versions.",
    },
    "fr": {
        "title": "Global Exam Bot",
        "version": "Version " + VERSION,
        "platform_windows": "Windows",
        "platform_macos": "macOS",
        "stage_download": "Téléchargement de Global Exam Bot " + APP_VERSION,
        "detail_download": "Global Exam Bot n’est pas encore installé. Il va s’installer dans votre dossier utilisateur.",
        "stage_check": "Vérification du téléchargement",
        "detail_check": "L’empreinte SHA-256 doit correspondre à la version officielle.",
        "stage_install": "Installation de Global Exam Bot " + APP_VERSION,
        "detail_install": "Windows : écriture de Global Exam Bot.exe dans votre dossier utilisateur.",
        "stage_copy": "Copie de l’application dans Applications",
        "detail_copy": "macOS : Global Exam Bot.app est copiée, puis ouverte.",
        "stage_start": "Global Exam Bot démarre",
        "detail_start": "La fenêtre se ferme toute seule.",
        "stopped": "Arrêté",
        "installed": "Installé",
        "failed": "L’installation a échoué",
        "cancel": "Annuler",
        "close": "Fermer",
        "retry": "Réessayer",
        "footnote": "Version officielle · SHA-256 vérifiée",
        "network": "Le téléchargement a échoué. Vérifiez la connexion, puis réessayez.",
        "damaged": "Le téléchargement est abîmé. Réessayez.",
        "not_available": "Cette version n’est pas encore disponible pour cette plateforme.",
        "close_app": "Fermez Global Exam Bot, puis relancez Setup.",
        "no_exe": "Le téléchargement ne contient pas Global Exam Bot.exe.",
        "mount": "macOS n’a pas pu ouvrir l’image disque.",
        "no_app": "L’image disque ne contient pas Global Exam Bot.app.",
        "copy": "macOS n’a pas pu copier l’application dans Applications.",
        "start": "L’application est installée mais n’a pas démarré. Ouvrez-la depuis son dossier.",
        "old_macos": "Global Exam Bot nécessite macOS 11 Big Sur ou plus récent. Ce Mac utilise macOS {version}. Le navigateur automatisé ne prend plus en charge les versions plus anciennes de macOS.",
    },
}


class InstallError(Exception):
    """A step of the installation cannot be trusted or cannot finish."""


def detect_language(name=None):
    """Return ``fr`` for a French system, ``en`` for anything else."""
    if name is None:
        try:
            name = locale.getlocale()[0] or os.environ.get("LANG") or ""
        except Exception:
            name = os.environ.get("LANG") or ""
    return "fr" if str(name).strip().lower().startswith("fr") else "en"


T = STRINGS[detect_language()]


def _system_appearance(system):
    """Read the light/dark choice of the desktop, or ``None``."""
    try:
        if system == "Darwin":
            result = subprocess.run(
                ["defaults", "read", "-g", "AppleInterfaceStyle"],
                capture_output=True,
                text=True,
                check=False,
                **_hidden_kwargs(),
            )
            return "dark" if "dark" in result.stdout.lower() else "light"
        if system == "Windows":
            import winreg

            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
            ) as key:
                value, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
            return "light" if value else "dark"
    except Exception:
        return None
    return None


def detect_appearance(system=None, environ=None, probe=None):
    """Return ``light`` or ``dark``; ``ORBIT_LAUNCHER_APPEARANCE`` wins."""
    environ = os.environ if environ is None else environ
    override = str(environ.get("ORBIT_LAUNCHER_APPEARANCE") or "").strip().lower()
    if override in ("light", "dark"):
        return override
    system = system or platform.system()
    probe = probe or _system_appearance
    return "dark" if probe(system) == "dark" else "light"


def platform_label(system=None):
    """The platform name shown under the product name."""
    system = system or platform.system()
    if system == "Darwin":
        return T["platform_macos"]
    if system == "Windows":
        return T["platform_windows"]
    return system


def macos_version(value=None):
    """Return ``(major, minor)`` for a macOS version string, or ``(0, 0)``."""
    value = platform.mac_ver()[0] if value is None else str(value)
    match = re.match(r"\s*(\d+)\.(\d+)", value)
    if not match:
        return (0, 0)
    return (int(match.group(1)), int(match.group(2)))


def macos_supported(value=None):
    """Whether this Mac can run the automated Chromium browser.

    An unknown version is allowed: the app bundle and the manifest still enforce
    their own minimum, and a wrong block would be worse than a clear runtime error.
    """
    value = platform.mac_ver()[0] if value is None else str(value)
    if not value.strip():
        return True
    return macos_version(value) >= MINIMUM_MACOS


# --------------------------------------------------------------------------
# Small helpers, no user interface and no network.
# --------------------------------------------------------------------------


def human_size(count):
    """Return ``72.0 MB`` for 75497472, and ``""`` for an unknown size."""
    if not count or count <= 0:
        return ""
    value = float(count)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return "%d %s" % (value, unit) if unit == "B" else "%.1f %s" % (value, unit)
        value /= 1024.0
    return ""


def percent(done, total):
    """Return the share of ``done`` in ``total``, kept between 0 and 100."""
    if not total or total <= 0:
        return 0.0
    return max(0.0, min(100.0, float(done) * 100.0 / float(total)))


def report_range(callback, start, end):
    """Wrap a progress callback so that its 0-100 range becomes start-end."""

    def report(done, total):
        if callback is None:
            return
        span = end - start
        callback(
            start + span * percent(done, total) / 100.0,
            human_size(done) + (" / " + human_size(total) if total else ""),
        )

    return report


def base_directory():
    """Folder of the running launcher, frozen or as a script."""
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


def asset_path(name):
    """Path of a picture: inside the PyInstaller bundle, or next to the script."""
    bundle = getattr(sys, "_MEIPASS", None)
    if bundle:
        candidate = os.path.join(bundle, "assets", name)
        if os.path.isfile(candidate):
            return candidate
    return os.path.join(base_directory(), "assets", name)


def sha256_of(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


# --------------------------------------------------------------------------
# Where the app lives.
# --------------------------------------------------------------------------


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
        os.path.join(base, APP_NAME),
        os.path.join(base, "Programs", APP_NAME),
        os.path.join(base, "Programs", INSTALL_FOLDER),
    ):
        if os.path.normcase(os.path.abspath(directory)) != canonical:
            result.append(directory)
    return result


def windows_exe(folder=None, isfile=os.path.isfile, getsize=os.path.getsize):
    """Path of an existing exe, or ``None``."""
    folders = [base_directory()] if folder is None else [folder]
    if folder is None:
        folders.append(windows_install_dir())
        folders.extend(windows_legacy_install_dirs())
    for candidate in folders:
        for name in (EXE_NAME, LEGACY_EXE_NAME):
            path = os.path.join(candidate, name)
            try:
                if isfile(path) and getsize(path) > 1024:
                    return path
            except OSError:
                continue
    return None


def _is_windows_program_file(name):
    lower = str(name or "").lower()
    if lower == ".version":
        return True
    for exe in (EXE_NAME.lower(), LEGACY_EXE_NAME.lower()):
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
            EXE_NAME.lower() + ".new",
            EXE_NAME.lower() + ".old",
            LEGACY_EXE_NAME.lower() + ".new",
            LEGACY_EXE_NAME.lower() + ".old",
        )
    )


def _ps_quote(value):
    return "'" + str(value).replace("'", "''") + "'"


def build_windows_shell_integration_script(exe_path, version=""):
    """PowerShell script that creates the Start Menu shortcut and Installed apps entry."""
    target = _ps_quote(exe_path)
    target_dir = _ps_quote(ntpath.dirname(str(exe_path)) or ".")
    programs = _ps_quote(START_MENU_FOLDER)
    shortcut = _ps_quote(START_MENU_SHORTCUT)
    uninstall_key = _ps_quote(UNINSTALL_KEY)
    version_value = _ps_quote(version or "")
    lines = [
        "$ErrorActionPreference = 'SilentlyContinue'",
        f"$orbitTarget = {target}",
        f"$orbitTargetDir = {target_dir}",
        f"$orbitPrograms = Join-Path $env:APPDATA {programs}",
        "if (-not (Test-Path -LiteralPath $orbitPrograms)) {",
        "  New-Item -ItemType Directory -Path $orbitPrograms -Force -ErrorAction SilentlyContinue | Out-Null",
        "}",
        f"$orbitShortcutPath = Join-Path $orbitPrograms {shortcut}",
        "try {",
        "  $orbitShell = New-Object -ComObject WScript.Shell",
        "  $orbitShortcut = $orbitShell.CreateShortcut($orbitShortcutPath)",
        "  $orbitShortcut.TargetPath = $orbitTarget",
        "  $orbitShortcut.WorkingDirectory = $orbitTargetDir",
        "  $orbitShortcut.IconLocation = ($orbitTarget + ',0')",
        "  $orbitShortcut.Description = 'Global Exam Bot'",
        "  $orbitShortcut.Save()",
        "} catch { }",
        "try {",
        f"  $orbitUninstallKey = {uninstall_key}",
        "  New-Item -Path $orbitUninstallKey -Force -ErrorAction SilentlyContinue | Out-Null",
        f"  $orbitVersion = {version_value}",
        "  try {",
        "    if (Test-Path -LiteralPath ($orbitTarget + '.version')) {",
        "      $orbitVersion = (Get-Content -LiteralPath ($orbitTarget + '.version') -ErrorAction Stop | Select-Object -First 1).Trim()",
        "    }",
        "  } catch { }",
        "  Set-ItemProperty -Path $orbitUninstallKey -Name 'DisplayName' -Value 'Global Exam Bot'",
        "  if ($orbitVersion) { Set-ItemProperty -Path $orbitUninstallKey -Name 'DisplayVersion' -Value $orbitVersion }",
        "  Set-ItemProperty -Path $orbitUninstallKey -Name 'Publisher' -Value 'Global Exam Bot'",
        "  Set-ItemProperty -Path $orbitUninstallKey -Name 'InstallLocation' -Value $orbitTargetDir",
        "  Set-ItemProperty -Path $orbitUninstallKey -Name 'DisplayIcon' -Value ($orbitTarget + ',0')",
        '  $orbitUninstallCommand = \'"\' + $orbitTarget + \'" --uninstall\'',
        "  Set-ItemProperty -Path $orbitUninstallKey -Name 'UninstallString' -Value $orbitUninstallCommand",
        "  Set-ItemProperty -Path $orbitUninstallKey -Name 'QuietUninstallString' -Value $orbitUninstallCommand",
        "  New-ItemProperty -Path $orbitUninstallKey -Name 'NoModify' -Value 1 -PropertyType DWord -Force | Out-Null",
        "  New-ItemProperty -Path $orbitUninstallKey -Name 'NoRepair' -Value 1 -PropertyType DWord -Force | Out-Null",
        "} catch { }",
    ]
    return "\r\n".join(lines) + "\r\n"


def ensure_windows_shell_integration(
    exe_path, version="", runner=subprocess.run, system=None, environ=None
):
    """Create or refresh the Start Menu shortcut and Installed apps entry."""
    system = platform.system() if system is None else system
    if system != "Windows":
        return False
    try:
        if not exe_path or not os.path.isfile(exe_path):
            return False
    except OSError:
        return False
    script = build_windows_shell_integration_script(exe_path, version)
    workroom = tempfile.mkdtemp(prefix="orbit-shell-")
    path = os.path.join(workroom, "register.ps1")
    try:
        with open(path, "w", encoding="utf-8-sig") as handle:
            handle.write(script)
        completed = runner(
            [
                "powershell",
                "-NoProfile",
                "-NonInteractive",
                "-WindowStyle",
                "Hidden",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                path,
            ],
            capture_output=True,
            text=True,
            check=False,
            env=environ,
            **_hidden_kwargs(),
        )
        return getattr(completed, "returncode", 0) == 0
    except Exception:
        return False
    finally:
        shutil.rmtree(workroom, ignore_errors=True)


def cleanup_windows_install_root(root, keep=()):
    """Remove old program files from one Windows root; keep user data."""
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


def cleanup_windows_installs(keep=(), folder=None, environ=None, extra_dirs=()):
    kept = set(keep or ())
    if isinstance(keep, str):
        kept = {keep}
    roots = [windows_install_dir(environ)]
    if folder:
        roots.append(folder)
    for directory in extra_dirs or ():
        if directory:
            roots.append(directory)
    roots.extend(windows_legacy_install_dirs(environ))
    removed = []
    seen = set()
    for root in roots:
        key = os.path.normcase(os.path.abspath(root))
        if key in seen:
            continue
        seen.add(key)
        removed.extend(cleanup_windows_install_root(root, keep=kept))
    return removed


def cleanup_macos_installs(keep=None, directories=None):
    """Remove old OrbitAutoPilot/duplicate bundles, backups and staging dirs."""
    keep_keys = (
        {os.path.normcase(os.path.abspath(str(keep)))} if keep else set()
    )
    if directories is None:
        directories = [
            "/Applications",
            os.path.expanduser("~/Applications"),
        ]
        if keep:
            parent = os.path.dirname(os.path.normpath(str(keep)))
            if parent not in directories:
                directories.append(parent)
    names = []
    for base in (MAC_APP_NAME[:-4], LEGACY_MAC_APP_NAME[:-4]):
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


def macos_app_path(isdir=os.path.isdir):
    for name in (MAC_APP_NAME, LEGACY_MAC_APP_NAME):
        for candidate in (
            "/Applications/" + name,
            os.path.expanduser("~/Applications/" + name),
        ):
            if isdir(candidate):
                return candidate
    return None


def macos_target_dir(applications="/Applications", iswritable=os.access):
    """Install into ``/Applications`` when it is writable, else ``~/Applications``."""
    if iswritable(applications, os.W_OK):
        return applications
    fallback = os.path.expanduser("~/Applications")
    os.makedirs(fallback, exist_ok=True)
    return fallback


def version_key(value):
    """A numeric tuple for comparing release versions."""
    return tuple(int(part) for part in re.findall(r"\d+", str(value or ""))[:4])


def version_is_newer(candidate, current):
    """True when ``candidate`` is newer than ``current`` (or current is unknown)."""
    candidate_key = version_key(candidate)
    current_key = version_key(current)
    return bool(candidate_key) and (not current_key or candidate_key > current_key)


def windows_installed_version(exe_path):
    """Read the version sidecar written by this or the Gist installer."""
    for sidecar in (exe_path + ".version", os.path.join(os.path.dirname(exe_path), ".version")):
        try:
            with open(sidecar, "r", encoding="utf-8") as handle:
                value = handle.readline().strip()
            if value:
                return value
        except OSError:
            continue
    return ""


def macos_installed_version(app_path):
    """Read CFBundleShortVersionString from an installed app bundle."""
    info = os.path.join(app_path, "Contents", "Info.plist")
    try:
        with open(info, "rb") as handle:
            data = plistlib.load(handle)
    except (OSError, ValueError, plistlib.InvalidFileException):
        return ""
    return str(
        data.get("CFBundleShortVersionString") or data.get("CFBundleVersion") or ""
    ).strip()


def write_version_sidecar(exe_path, version):
    """Remember which release is installed next to a Windows exe."""
    try:
        with open(exe_path + ".version", "w", encoding="utf-8") as handle:
            handle.write(str(version).strip() + "\n")
    except OSError:
        pass


# --------------------------------------------------------------------------
# Download, check and install.
# --------------------------------------------------------------------------


def parse_release_manifest(raw):
    """Validate the fields the installer needs from ``manifest.json``."""
    if isinstance(raw, (bytes, bytearray)):
        raw = raw.decode("utf-8")
    try:
        data = json.loads(raw) if isinstance(raw, str) else raw
    except (TypeError, ValueError):
        raise InstallError(T["network"])
    if not isinstance(data, dict):
        raise InstallError(T["network"])
    version = str(data.get("version") or "").strip()
    if not version:
        raise InstallError(T["network"])
    release = {"version": version, "notes": str(data.get("notes") or "")}
    for key in ("macos_url", "windows_url"):
        value = str(data.get(key) or "").strip()
        if value and not value.lower().startswith("https://"):
            raise InstallError(T["network"])
        release[key] = value
    release["sha256"] = str(data.get("sha256") or "").strip().lower()
    release["windows_sha256"] = str(data.get("windows_sha256") or "").strip().lower()
    if not release["macos_url"] and not release["windows_url"]:
        raise InstallError(T["network"])
    return release


NETWORK_TIMEOUT = 30
DOWNLOAD_TIMEOUT = 180


def _open_url(open_url, request, timeout):
    """Open a request with a timeout; tolerate tiny test stubs without one."""
    try:
        return open_url(request, timeout=timeout)
    except TypeError:
        return open_url(request)


def resolve_release(opener=None):
    """Fetch and validate the manifest of the newest published app release.

    GitHub's ``/releases/latest`` can point at the launcher's own release, which
    has no ``manifest.json``. The list is read in order and the first release
    with a manifest wins; draft and prerelease builds are skipped.
    """
    open_url = opener or urllib.request.urlopen
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "OrbitAutoPilotLauncher/" + VERSION,
    }
    with _open_url(
        open_url,
        urllib.request.Request(RELEASES_API, headers=headers),
        NETWORK_TIMEOUT,
    ) as response:
        releases = json.loads(response.read().decode("utf-8"))
    if not isinstance(releases, list):
        raise InstallError(T["network"])
    for release in releases:
        if not isinstance(release, dict) or release.get("draft") or release.get("prerelease"):
            continue
        assets = {
            str(asset.get("name") or ""): str(asset.get("browser_download_url") or "")
            for asset in release.get("assets") or []
            if isinstance(asset, dict)
        }
        manifest_url = assets.get("manifest.json") or ""
        if not manifest_url.lower().startswith("https://"):
            continue
        with _open_url(
            open_url,
            urllib.request.Request(manifest_url, headers={"User-Agent": headers["User-Agent"]}),
            NETWORK_TIMEOUT,
        ) as response:
            return parse_release_manifest(response.read())
    raise InstallError(T["network"])


def download(url, destination, on_progress=None, opener=None):
    """Download ``url`` into ``destination`` and report the bytes read."""
    open_url = opener or urllib.request.urlopen
    request = urllib.request.Request(
        url, headers={"User-Agent": "OrbitAutoPilotLauncher/" + VERSION}
    )
    folder = os.path.dirname(destination)
    if folder:
        os.makedirs(folder, exist_ok=True)
    with _open_url(open_url, request, DOWNLOAD_TIMEOUT) as response:
        headers = getattr(response, "headers", None)
        total = 0
        if headers is not None:
            total = int(headers.get("Content-Length") or 0)
        done = 0
        with open(destination, "wb") as handle:
            while True:
                block = response.read(256 * 1024)
                if not block:
                    break
                handle.write(block)
                done += len(block)
                if on_progress:
                    on_progress(done, total)
    return destination


def extract_exe(archive, folder, on_progress=None, exe_name=EXE_NAME):
    """Write the app exe from the ZIP into ``folder`` under ``exe_name``."""
    target = os.path.join(folder, exe_name)
    accepted = (EXE_NAME.lower(), LEGACY_EXE_NAME.lower())
    with zipfile.ZipFile(archive) as bundle:
        member = None
        for info in bundle.infolist():
            if info.filename.lower().endswith(accepted):
                member = info
                break
        if member is None:
            raise InstallError(T["no_exe"])
        os.makedirs(folder, exist_ok=True)
        done = 0
        with bundle.open(member) as source, open(target, "wb") as destination:
            while True:
                block = source.read(256 * 1024)
                if not block:
                    break
                destination.write(block)
                done += len(block)
                if on_progress:
                    on_progress(done, member.file_size)
    return target


def install_windows(on_progress=None, on_stage=None, folder=None, opener=None, release=None):
    """Return ``(exe_path, installed_now)``; old installs are upgraded.

    Pinned URLs are used only when no release object exists (manifest couldn't
    be read). A published release without a Windows artifact is refused clearly.
    """
    has_release = bool(release)
    if has_release:
        version = str(release.get("version") or "").strip()
        url = str(release.get("windows_url") or "").strip()
        expected = str(release.get("windows_sha256") or "").strip().lower()
        if not version or not url or not expected:
            raise InstallError(T["not_available"])
    else:
        version = FALLBACK_VERSION
        url = ZIP_URL
        expected = ZIP_SHA256
    exe = windows_exe(folder)
    old_exe_dir = os.path.dirname(exe) if exe else ""
    target = folder or windows_install_dir()
    if exe:
        current = windows_installed_version(exe)
        if not has_release or not version_is_newer(version, current):
            canonical = os.path.join(target, EXE_NAME)
            if os.path.normcase(os.path.abspath(exe)) != os.path.normcase(
                os.path.abspath(canonical)
            ):
                try:
                    os.makedirs(target, exist_ok=True)
                    temp_copy = canonical + ".new"
                    shutil.copy2(exe, temp_copy)
                    os.replace(temp_copy, canonical)
                    write_version_sidecar(canonical, current or version)
                    cleanup_windows_installs(
                        keep={canonical, canonical + ".version"},
                        folder=folder,
                        extra_dirs=(os.path.dirname(exe),),
                    )
                    ensure_windows_shell_integration(
                        canonical, windows_installed_version(canonical) or version
                    )
                    return canonical, True
                except OSError:
                    pass
            ensure_windows_shell_integration(
                exe, windows_installed_version(exe) or version
            )
            return exe, False
    os.makedirs(target, exist_ok=True)
    archive = os.path.join(target, DOWNLOAD_PREFIX + "-" + version + ".zip")

    if on_stage:
        on_stage("download")
    download(url, archive, report_range(on_progress, 6, 80), opener)

    if on_stage:
        on_stage("check")
    if on_progress:
        on_progress(84.0, os.path.basename(archive))
    digest = sha256_of(archive)
    if digest.lower() != expected.lower():
        try:
            os.remove(archive)
        except OSError:
            pass
        raise InstallError(T["damaged"])

    if on_stage:
        on_stage("install")
    temp_exe = os.path.join(target, EXE_NAME + ".new")
    try:
        try:
            extract_exe(
                archive,
                target,
                report_range(on_progress, 86, 99),
                exe_name=os.path.basename(temp_exe),
            )
            os.replace(temp_exe, os.path.join(target, EXE_NAME))
        except PermissionError as error:
            raise InstallError(T["close_app"]) from error
        except OSError as error:
            if isinstance(error, PermissionError):
                raise InstallError(T["close_app"]) from error
            raise
    finally:
        try:
            os.remove(temp_exe)
        except OSError:
            pass
    exe = os.path.join(target, EXE_NAME)
    write_version_sidecar(exe, version)
    cleanup_windows_installs(
        keep={exe, exe + ".version"},
        folder=folder,
        extra_dirs=(old_exe_dir,),
    )
    try:
        os.remove(archive)
    except OSError:
        pass
    ensure_windows_shell_integration(exe, version)
    return exe, True


def copy_app(mount, destination, on_progress=None, on_stage=None, popen=subprocess.Popen):
    """Copy the .app with ``ditto`` and swap it in only after the copy succeeds."""
    source = os.path.join(mount, MAC_APP_NAME)
    if not os.path.isdir(source):
        # An older image carries the old bundle name.
        bundles = [name for name in os.listdir(mount) if name.endswith(".app")]
        if not bundles:
            raise InstallError(T["no_app"])
        source = os.path.join(mount, bundles[0])
    if on_stage:
        on_stage("copy")
    os.makedirs(os.path.dirname(destination), exist_ok=True)
    staging = destination + ".new"
    previous = destination + ".previous"
    shutil.rmtree(staging, ignore_errors=True)
    process = popen(["ditto", source, staging], **_hidden_kwargs())
    step = 0.0
    while process.poll() is None:
        time.sleep(0.25)
        step = min(step + 1.5, 97.0)
        if on_progress:
            on_progress(80.0 + step * 18.0 / 97.0, "")
    if process.returncode != 0:
        shutil.rmtree(staging, ignore_errors=True)
        raise InstallError(T["copy"])
    shutil.rmtree(previous, ignore_errors=True)
    if os.path.isdir(destination):
        os.replace(destination, previous)
    try:
        os.replace(staging, destination)
    except OSError:
        if os.path.isdir(previous) and not os.path.isdir(destination):
            os.replace(previous, destination)
        shutil.rmtree(staging, ignore_errors=True)
        raise InstallError(T["copy"])
    shutil.rmtree(previous, ignore_errors=True)
    cleanup_macos_installs(
        keep=destination, directories=[os.path.dirname(destination)]
    )
    return destination


def install_macos(on_progress=None, on_stage=None, opener=None, target_dir=None, release=None):
    """Return ``(app_path, installed_now)``; old installs are upgraded."""
    has_release = bool(release)
    if has_release:
        version = str(release.get("version") or "").strip()
        url = str(release.get("macos_url") or "").strip()
        expected = str(release.get("sha256") or "").strip().lower()
        if not version or not url or not expected:
            raise InstallError(T["not_available"])
    else:
        version = FALLBACK_VERSION
        url = MAC_URL
        expected = MAC_SHA256
    app = macos_app_path()
    if app:
        current = macos_installed_version(app)
        if not has_release or not version_is_newer(version, current):
            return app, False
    workroom = tempfile.mkdtemp(prefix="orbit-launcher-")
    image = os.path.join(workroom, DOWNLOAD_PREFIX + "-" + version + ".dmg")
    mount = os.path.join(workroom, "dmg")

    if on_stage:
        on_stage("download")
    download(url, image, report_range(on_progress, 6, 74), opener)

    if expected:
        if on_stage:
            on_stage("check")
        if on_progress:
            on_progress(76.0, os.path.basename(image))
        if sha256_of(image).lower() != expected.lower():
            shutil.rmtree(workroom, ignore_errors=True)
            raise InstallError(T["damaged"])

    os.makedirs(mount, exist_ok=True)

    if on_stage:
        on_stage("install")
    if on_progress:
        on_progress(79.0, os.path.basename(image))
    attach = subprocess.run(
        ["hdiutil", "attach", image, "-nobrowse", "-noautoopen", "-quiet", "-mountpoint", mount],
        check=False,
        capture_output=True,
        text=True,
        **_hidden_kwargs(),
    )
    if attach.returncode != 0:
        shutil.rmtree(workroom, ignore_errors=True)
        raise InstallError(T["mount"])

    app_name = MAC_APP_NAME
    destination = os.path.join(target_dir or macos_target_dir(), app_name)
    try:
        try:
            copy_app(mount, destination, on_progress, on_stage)
        except InstallError:
            # /Applications can pass os.access and still refuse ditto (managed
            # Macs, MDM, a read-only disk image). A per-user copy always works.
            if target_dir is not None or not destination.startswith("/Applications/"):
                raise
            fallback = os.path.join(os.path.expanduser("~/Applications"), app_name)
            os.makedirs(os.path.dirname(fallback), exist_ok=True)
            copy_app(mount, fallback, on_progress, on_stage)
            destination = fallback
        cleanup_macos_installs(keep=destination)
    finally:
        subprocess.run(
            ["hdiutil", "detach", mount, "-quiet"],
            check=False,
            capture_output=True,
            text=True,
            **_hidden_kwargs(),
        )
        shutil.rmtree(workroom, ignore_errors=True)
    return destination, True


def start_app(path):
    system = platform.system()
    if system == "Windows":
        subprocess.Popen([path], close_fds=True, **_hidden_kwargs())
    elif system == "Darwin":
        subprocess.Popen(["open", path], **_hidden_kwargs())
    else:
        subprocess.Popen([path], **_hidden_kwargs())


# --------------------------------------------------------------------------
# Installer window.
# --------------------------------------------------------------------------


def enable_dpi_awareness():
    """Keep the installer window sharp on a scaled Windows display.

    Per-monitor v2 is preferred; shcore per-monitor and system awareness are
    fallbacks for older Windows builds.
    """
    if platform.system() != "Windows":
        return
    try:
        import ctypes
    except Exception:
        return
    try:
        user32 = ctypes.windll.user32
        setup = user32.SetProcessDpiAwarenessContext
        try:
            setup.argtypes = [ctypes.c_void_p]
            setup.restype = ctypes.c_bool
        except Exception:
            pass
        if setup(ctypes.c_void_p(-4)):
            return
    except Exception:
        pass
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
        return
    except Exception:
        pass
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass


def run_gui():
    """Show the installer window. Returns 0 when it closes."""
    import tkinter as tk
    from tkinter import font as tkfont

    appearance = detect_appearance()
    palette = PALETTE[appearance]

    def round_rect(canvas, x1, y1, x2, y2, radius, fill):
        """Draw a filled rounded rectangle with ovals and a rectangle."""
        radius = max(1, int(min(radius, (y2 - y1) / 2, (x2 - x1) / 2)))
        diameter = radius * 2
        canvas.create_oval(x1, y1, x1 + diameter, y2, fill=fill, outline=fill)
        canvas.create_oval(x2 - diameter, y1, x2, y2, fill=fill, outline=fill)
        canvas.create_rectangle(
            x1 + radius, y1, x2 - radius, y2, fill=fill, outline=fill
        )

    class ProgressBar(tk.Canvas):
        """A thin rounded bar, drawn by hand so it looks the same on both systems."""

        def __init__(self, master):
            super().__init__(
                master,
                height=BAR_HEIGHT,
                bg=palette["bg"],
                highlightthickness=0,
                bd=0,
            )
            self.value = 0.0
            self.color = palette["accent"]
            self.bind("<Configure>", lambda event: self.redraw())

        def set(self, value, color=None):
            self.value = max(0.0, min(100.0, float(value)))
            if color:
                self.color = color
            self.redraw()

        def redraw(self):
            self.delete("all")
            width = max(self.winfo_width(), 2)
            round_rect(self, 0, 0, width, BAR_HEIGHT, BAR_HEIGHT // 2, palette["track"])
            if self.value > 0:
                filled = max(BAR_HEIGHT, width * self.value / 100.0)
                round_rect(
                    self, 0, 0, filled, BAR_HEIGHT, BAR_HEIGHT // 2, self.color
                )

    class Button(tk.Canvas):
        """One flat rounded button with hover, press and keyboard focus."""

        def __init__(self, master, text, command, kind="primary"):
            self.font = tkfont.Font(family=family, size=11)
            width = self.font.measure(text) + 40
            super().__init__(
                master,
                width=width,
                height=36,
                bg=palette["bg"],
                highlightthickness=0,
                bd=0,
                takefocus=1,
                cursor="hand2",
            )
            self.text = text
            self.command = command
            self.kind = kind
            self.hovered = False
            self.pressed = False
            self.focused = False
            self.bind("<Enter>", lambda event: self.set_hover(True))
            self.bind("<Leave>", lambda event: self.set_hover(False))
            self.bind("<ButtonPress-1>", self.on_press)
            self.bind("<ButtonRelease-1>", self.on_release)
            self.bind("<Return>", self.on_key)
            self.bind("<space>", self.on_key)
            self.bind("<KP_Enter>", self.on_key)
            self.bind("<FocusIn>", lambda event: self.set_focus(True))
            self.bind("<FocusOut>", lambda event: self.set_focus(False))
            self.draw()

        def set_hover(self, value):
            self.hovered = value
            self.draw()

        def set_focus(self, value):
            self.focused = value
            self.draw()

        def on_press(self, event=None):
            self.pressed = True
            self.focus_set()
            self.draw()

        def on_release(self, event=None):
            if not self.pressed:
                return
            self.pressed = False
            self.draw()
            if self.command:
                self.command()

        def on_key(self, event=None):
            if self.command:
                self.command()
            return "break"

        def configure_button(self, text=None, kind=None, command=None):
            if kind:
                self.kind = kind
            if command:
                self.command = command
            if text and text != self.text:
                self.text = text
                self.configure(width=self.font.measure(text) + 40)
            self.draw()

        def draw(self):
            self.delete("all")
            width = int(self["width"])
            height = int(self["height"])
            if self.kind == "primary":
                fill = palette["accent"]
                if self.pressed or self.hovered:
                    fill = palette["accent_press"]
                text_color = palette["accent_text"]
            else:
                fill = palette["ghost_hover"] if (self.hovered or self.pressed) else palette["bg"]
                text_color = palette["ghost_text"]
                round_rect(self, 0, 0, width, height, 8, palette["ghost_line"])
                round_rect(self, 1, 1, width - 1, height - 1, 7, fill)
            if self.kind == "primary":
                round_rect(self, 0, 0, width, height, 8, fill)
            if self.focused:
                round_rect(self, 2, 2, width - 2, height - 2, 7, palette["focus"])
                round_rect(self, 3, 3, width - 3, height - 3, 6, fill)
            self.create_text(
                width / 2,
                height / 2,
                text=self.text,
                fill=text_color,
                font=self.font,
            )

    class InstallerWindow:
        def __init__(self, root):
            self.root = root
            self.events = queue.Queue()
            self.working = False
            self.root.title(T["title"] + " " + VERSION)
            self.root.configure(bg=palette["bg"])
            self.root.resizable(False, False)
            self.root.protocol("WM_DELETE_WINDOW", self.close)
            self.root.bind("<Escape>", lambda event: self.close())

            screen_width = self.root.winfo_screenwidth()
            screen_height = self.root.winfo_screenheight()
            self.root.geometry(
                "%dx%d+%d+%d"
                % (
                    WINDOW_WIDTH,
                    WINDOW_HEIGHT,
                    max(0, (screen_width - WINDOW_WIDTH) // 2),
                    max(0, (screen_height - WINDOW_HEIGHT) // 3),
                )
            )

            self.logo = self.load_logo(tk)
            if self.logo is not None:
                try:
                    self.root.iconphoto(True, self.logo)
                except tk.TclError:
                    pass

            body = tk.Frame(root, bg=palette["bg"])
            body.pack(fill="both", expand=True, padx=PADDING, pady=(PADDING, 20))

            footer = tk.Frame(body, bg=palette["bg"])
            footer.pack(side="bottom", fill="x")
            tk.Label(
                footer,
                text=T["footnote"],
                bg=palette["bg"],
                fg=palette["faint"],
                font=(family, 9),
            ).pack(side="left", pady=(10, 0))
            self.button = Button(footer, T["cancel"], self.close, kind="ghost")
            self.button.pack(side="right")

            head = tk.Frame(body, bg=palette["bg"])
            head.pack(fill="x")
            if self.logo is not None:
                tk.Label(head, bg=palette["bg"], image=self.logo, bd=0).pack(side="left")
            names = tk.Frame(head, bg=palette["bg"])
            names.pack(side="left", padx=(14, 0))
            tk.Label(
                names,
                text=T["title"],
                bg=palette["bg"],
                fg=palette["text"],
                font=(family, 14, "bold"),
                anchor="w",
            ).pack(fill="x")
            tk.Label(
                names,
                text=T["version"] + " · " + platform_label(),
                bg=palette["bg"],
                fg=palette["muted"],
                font=(family, 10),
                anchor="w",
            ).pack(fill="x", pady=(2, 0))

            self.status = tk.Label(
                body,
                text=T["stage_download"],
                bg=palette["bg"],
                fg=palette["text"],
                font=(family, 12, "bold"),
                anchor="w",
            )
            self.status.pack(fill="x", pady=(26, 0))
            self.detail = tk.Label(
                body,
                text=T["detail_download"],
                bg=palette["bg"],
                fg=palette["muted"],
                font=(family, 10),
                anchor="w",
                justify="left",
                wraplength=WINDOW_WIDTH - 2 * PADDING,
            )
            self.detail.pack(fill="x", pady=(6, 0))

            self.bar = ProgressBar(body)
            self.bar.pack(fill="x", pady=(18, 0))

            meta = tk.Frame(body, bg=palette["bg"])
            meta.pack(fill="x", pady=(8, 0))
            self.sizes = tk.Label(
                meta,
                text="",
                bg=palette["bg"],
                fg=palette["muted"],
                font=(family, 9),
                anchor="w",
            )
            self.sizes.pack(side="left")
            self.value = tk.Label(
                meta,
                text="0 %",
                bg=palette["bg"],
                fg=palette["muted"],
                font=(family, 9),
                anchor="e",
                width=5,
            )
            self.value.pack(side="right")

        # -- look ---------------------------------------------------------

        def load_logo(self, tk):
            try:
                image = tk.PhotoImage(file=asset_path("launcher_logo.png"))
            except Exception:
                return None
            return image.subsample(max(1, image.width() // 56))

        # -- state --------------------------------------------------------

        def set_status(self, status, detail=None, danger=False):
            self.status.configure(
                text=status, fg=palette["danger"] if danger else palette["text"]
            )
            if detail is not None:
                self.detail.configure(text=detail)

        def set_progress(self, value, sizes=None, color=None):
            self.bar.set(value, color)
            self.value.configure(text="%d %%" % int(value))
            if sizes is not None:
                self.sizes.configure(text=sizes)

        # -- work ---------------------------------------------------------

        def start(self):
            if platform.system() == "Darwin" and not macos_supported():
                self.show_unsupported()
                return
            self.begin()

        def show_unsupported(self):
            """Explain the macOS requirement instead of starting a broken install."""
            self.working = False
            version = platform.mac_ver()[0] or "?"
            self.set_status(
                T["failed"], T["old_macos"].format(version=version), danger=True
            )
            self.set_progress(0, T["stopped"], palette["danger"])
            self.button.configure_button(T["close"], kind="primary", command=self.close)

        def begin(self):
            self.working = True
            self.set_status(T["stage_download"], T["detail_download"])
            self.sizes.configure(text="")
            self.set_progress(0, color=palette["accent"])
            self.button.configure_button(T["cancel"], kind="ghost", command=self.close)
            threading.Thread(target=self.work, daemon=True).start()
            self.root.after(80, self.pump)

        def retry(self):
            self.begin()

        def work(self):
            def stage(key):
                self.events.put(("stage", key))

            def progress(value, sizes):
                self.events.put(("progress", value, sizes))

            try:
                release = resolve_release()
            except Exception:
                # A rate-limited API or a missing manifest must not block the
                # installer: the pinned build still works when no release exists.
                release = None
            try:
                if platform.system() == "Darwin":
                    path, _ = install_macos(progress, stage, release=release)
                else:
                    path, _ = install_windows(progress, stage, release=release)
            except InstallError as error:
                self.events.put(("error", str(error)))
            except Exception:
                self.events.put(("error", T["network"]))
            else:
                self.events.put(("launch", path))

        def pump(self):
            try:
                while True:
                    self.apply(self.events.get_nowait())
            except queue.Empty:
                pass
            if self.working:
                self.root.after(80, self.pump)

        def apply(self, event):
            kind = event[0]
            if kind == "stage":
                key = event[1]
                self.set_status(T["stage_" + key], T["detail_" + key])
            elif kind == "progress":
                self.set_progress(event[1], event[2])
            elif kind == "launch":
                self.set_progress(100, T["installed"])
                self.set_status(T["stage_start"], event[1])
                self.launch(event[1])
            elif kind == "error":
                self.working = False
                self.set_status(T["failed"], event[1], danger=True)
                self.set_progress(self.bar.value, T["stopped"], palette["danger"])
                self.button.configure_button(T["retry"], kind="primary", command=self.retry)

        def launch(self, path):
            self.working = False
            self.button.configure_button(T["close"], kind="primary", command=self.close)
            try:
                start_app(path)
            except Exception:
                self.set_status(T["failed"], T["start"], danger=True)
                return
            self.root.after(2000, self.close)

        def close(self):
            self.working = False
            try:
                self.root.destroy()
            except tk.TclError:
                pass

    root = tk.Tk()
    family = pick_family(tkfont)
    window = InstallerWindow(root)
    window.start()
    root.mainloop()
    return 0


def pick_family(tkfont):
    """The desktop font of the system, or a safe fallback."""
    available = set(tkfont.families())
    for name in ("SF Pro Text", "Segoe UI Variable Text", "Segoe UI", "Helvetica Neue", "Arial"):
        if name in available:
            return name
    return "TkDefaultFont"


# --------------------------------------------------------------------------
# Terminal mode and entry point.
# --------------------------------------------------------------------------


def say(text):
    try:
        print(text, flush=True)
    except Exception:
        pass


def fail(text):
    say("[!] " + text)
    if platform.system() == "Windows":
        try:
            import ctypes

            ctypes.windll.user32.MessageBoxW(None, text, T["title"], 0x10)
        except Exception:
            pass


def attach_parent_console():
    """Let a windowed Windows exe print into the cmd window that started it."""
    if platform.system() != "Windows" or not getattr(sys, "frozen", False):
        return False
    try:
        import ctypes

        if not ctypes.windll.kernel32.AttachConsole(-1):
            return False
        sys.stdout = open("CONOUT$", "w", encoding="utf-8", buffering=1)
        sys.stderr = open("CONOUT$", "w", encoding="utf-8", buffering=1)
        return True
    except Exception:
        return False


def run_console():
    attach_parent_console()

    def stage(key):
        say("[...] " + T["stage_" + key])

    def progress(value, sizes):
        say("[%3d%%] %s" % (int(value), sizes or ""))

    if platform.system() == "Darwin" and not macos_supported():
        fail(T["old_macos"].format(version=platform.mac_ver()[0] or "?"))
        return 1

    try:
        try:
            release = resolve_release()
        except Exception:
            release = None
        if platform.system() == "Darwin":
            path, _ = install_macos(progress, stage, release=release)
        else:
            path, _ = install_windows(progress, stage, release=release)
        stage("start")
        start_app(path)
    except InstallError as error:
        fail(str(error))
        return 1
    except Exception as error:
        fail(T["network"] + " " + str(error))
        return 1
    return 0


def main(argv=None):
    args = sys.argv[1:] if argv is None else argv
    if "--console" in args:
        return run_console()
    enable_dpi_awareness()
    try:
        return run_gui()
    except ImportError:
        return run_console()
    except Exception as error:
        fail(str(error))
        return 1


if __name__ == "__main__":
    sys.exit(main())
