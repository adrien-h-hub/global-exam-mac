"""Self-contained updater for the macOS .app bundle and the Windows exe.

Contract (see CONTRACTS.md): the release publishes a JSON manifest with a
``macos_url``/``sha256`` pair and, optionally, a ``windows_url``/
``windows_sha256`` pair. The updater downloads the artifact for this platform,
refuses anything whose digest does not match, stages it in a temporary directory
and hands the replacement to a detached helper (``/bin/sh`` on macOS, PowerShell
on Windows) so a running app can replace itself.
"""

import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import zipfile

from .orbit import config, i18n, net

APP_BUNDLE_NAME = "OrbitAutoPilot"
APP_EXE_NAME = "OrbitAutoPilot.exe"
SYSTEM_APPLICATIONS = "/Applications"
QUARANTINE_ATTR = "com.apple.quarantine"
PREVIOUS_SUFFIX = ".previous"
CHANNELS = ("stable", "beta")
DEFAULT_MANIFEST_URL = (
    "https://github.com/adrien-h-hub/global-exam-mac/releases/latest/download/manifest.json"
)
MANIFEST_URL = os.environ.get("ORBIT_MANIFEST_URL", DEFAULT_MANIFEST_URL)


def is_windows_platform():
    return sys.platform.startswith("win")


def default_manifest_url(is_windows=None, override=""):
    """Manifest to read for this platform, with the user's source first.

    macOS reads the newest app release manifest by default. Windows users can
    keep a separate manifest (for example a GitHub Gist) in
    ``ORBIT_WINDOWS_MANIFEST_URL`` or in Preferences; any platform can override
    the default with ``ORBIT_MANIFEST_URL`` or the Preferences source.
    """
    override = str(override or "").strip()
    if override:
        return override
    is_windows = is_windows_platform() if is_windows is None else bool(is_windows)
    if is_windows:
        return (
            os.environ.get("ORBIT_WINDOWS_MANIFEST_URL")
            or os.environ.get("ORBIT_MANIFEST_URL")
            or DEFAULT_MANIFEST_URL
        )
    return os.environ.get("ORBIT_MANIFEST_URL") or DEFAULT_MANIFEST_URL

_VERSION_RE = re.compile(r"^\d+(\.\d+)*([.-][0-9A-Za-z]+)*$")
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


class UpdateError(Exception):
    """Raised when a manifest, download or install step cannot be trusted.

    ``kind`` is ``check``, ``download`` or ``install`` so the UI can show a
    clear English or French message for the step that failed.
    """

    def __init__(self, message="", kind="check"):
        super().__init__(message)
        self.kind = kind


def version_key(value):
    """Sortable key with prereleases below the matching stable release.

    ``3.6.0-beta.1`` is newer than ``3.5.0`` but older than ``3.6.0``.
    """
    text = str(value or "").strip().lower()
    if text.startswith("v"):
        text = text[1:]
    text = text.split("+", 1)[0]
    main, _, prerelease = text.partition("-")
    numbers = re.findall(r"\d+", main)
    core = tuple(int(part) for part in numbers) if numbers else (0,)
    if not prerelease:
        return (core, 1)
    label = prerelease.lower()
    if "alpha" in label:
        rank = 0
    elif "beta" in label:
        rank = 1
    elif "rc" in label:
        rank = 2
    else:
        rank = 0
    number = re.search(r"\d+", label)
    return (core, 0, rank, int(number.group()) if number else 0)


def is_newer(remote, local):
    return version_key(remote) > version_key(local)


def _version_tuple(value):
    match = re.match(r"^\s*(\d+)(?:\.(\d+))?", str(value or ""))
    if not match:
        return None
    return (int(match.group(1)), int(match.group(2) or 0))


def ensure_windows_supported(release, is_windows=None, windows_version=None):
    """Refuse a Windows build that needs a newer Windows release."""
    is_windows = is_windows_platform() if is_windows is None else bool(is_windows)
    if not is_windows:
        return
    minimum = _version_tuple((release or {}).get("min_windows"))
    if not minimum:
        return
    current_text = platform.release() if windows_version is None else windows_version
    current = _version_tuple(current_text)
    if current and current < minimum:
        raise UpdateError(
            f"cette version demande Windows {(release or {}).get('min_windows')} "
            f"ou plus récent (ordinateur : Windows {current_text})."
        )


def normalise_channel(value):
    """Only ``stable`` and ``beta`` are valid update channels."""
    channel = str(value or "").strip().lower()
    return channel if channel in CHANNELS else "stable"


def _parse_release(raw):
    """Validate one release entry (the top level or manifest["beta"]).

    A release may publish a macOS artifact, a Windows artifact or both. Each
    declared URL must use HTTPS. The shared ``sha256`` is the macOS digest (it is
    the original field), and ``windows_sha256`` overrides it for the Windows zip.
    """
    if not isinstance(raw, dict):
        raise UpdateError("manifest invalide: objet JSON attendu.")

    version = str(raw.get("version") or "").strip()
    if not _VERSION_RE.match(version):
        raise UpdateError("manifest invalide: 'version' manquante ou mal formée.")

    macos_url = str(raw.get("macos_url") or "").strip()
    windows_url = str(raw.get("windows_url") or "").strip()
    if macos_url and not macos_url.lower().startswith("https://"):
        raise UpdateError("manifest invalide: 'macos_url' doit être une URL https.")
    if windows_url and not windows_url.lower().startswith("https://"):
        raise UpdateError("manifest invalide: 'windows_url' doit être une URL https.")
    if not macos_url and not windows_url:
        raise UpdateError(
            "manifest invalide: 'macos_url' ou 'windows_url' est nécessaire."
        )

    shared_digest = str(raw.get("sha256") or "").strip().lower()
    macos_digest = shared_digest or str(raw.get("macos_sha256") or "").strip().lower()
    windows_digest = (
        str(raw.get("windows_sha256") or "").strip().lower() or shared_digest
    )
    if macos_url and not _SHA256_RE.match(macos_digest):
        raise UpdateError(
            "manifest invalide: 'sha256' doit être un condensat hexadécimal de 64 caractères."
        )
    if windows_url and not _SHA256_RE.match(windows_digest):
        raise UpdateError(
            "manifest invalide: 'windows_sha256' doit être un condensat hexadécimal de 64 caractères."
        )

    return {
        "version": version,
        "macos_url": macos_url,
        "sha256": macos_digest if macos_url else "",
        "windows_url": windows_url,
        "windows_sha256": windows_digest if windows_url else "",
        "notes": str(raw.get("notes") or ""),
        "min_macos": str(raw.get("min_macos") or ""),
        "min_windows": str(raw.get("min_windows") or ""),
    }


def artifact_for(release, is_windows=None):
    """``(url, sha256)`` for the current platform, or a clear error."""
    is_windows = is_windows_platform() if is_windows is None else bool(is_windows)
    release = release or {}
    if is_windows:
        url = str(release.get("windows_url") or "")
        digest = str(release.get("windows_sha256") or release.get("sha256") or "")
        missing = "windows_url"
    else:
        url = str(release.get("macos_url") or "")
        digest = str(release.get("sha256") or "")
        missing = "macos_url"
    if not url:
        raise UpdateError(
            f"manifest invalide: '{missing}' est absente pour cette plateforme."
        )
    if not _SHA256_RE.match(digest):
        raise UpdateError("manifest invalide: condensat SHA-256 manquant ou mal formé.")
    return url, digest


def parse_manifest(raw):
    """Validate the release manifest; returns a normalised dict.

    A manifest may carry an optional ``beta`` object with the same fields. The
    stable release stays at the top level, so older clients keep working.
    """
    if isinstance(raw, (bytes, bytearray)):
        raw = raw.decode("utf-8")
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError as exc:
            raise UpdateError(f"manifest JSON invalide: {exc}") from exc
    if not isinstance(raw, dict):
        raise UpdateError("manifest invalide: objet JSON attendu.")

    manifest = _parse_release(raw)
    beta = raw.get("beta")
    manifest["beta"] = None
    if isinstance(beta, dict):
        # A broken optional beta entry must never block stable updates.
        try:
            manifest["beta"] = _parse_release(beta)
        except UpdateError:
            manifest["beta"] = None
    manifest["signed"] = bool(raw.get("signed"))
    manifest["notarized"] = bool(raw.get("notarized"))
    return manifest


def select_release(manifest, channel="stable"):
    """The release to install for a channel; beta falls back to stable."""
    if normalise_channel(channel) == "beta":
        beta = (manifest or {}).get("beta")
        if isinstance(beta, dict):
            release = dict(beta)
            if not release.get("notes"):
                release["notes"] = str((manifest or {}).get("notes") or "")
            return release
    return manifest or {}


def fetch_manifest(
    url=MANIFEST_URL,
    opener=urllib.request.urlopen,
    timeout=30,
    attempts=3,
    sleep=time.sleep,
    on_retry=None,
):
    """Fetch and validate the release manifest, retrying transient failures.

    A manifest read is idempotent, so a dropped connection or a 503 during a
    release rollout is retried with backoff instead of failing the update check.
    """

    if not str(url or "").strip().lower().startswith("https://"):
        raise UpdateError("manifest invalide : l'URL doit utiliser https.")

    def fetch_once():
        with opener(url, timeout=timeout) as response:
            return response.read()

    try:
        payload = net.retry_call(fetch_once, attempts=attempts, sleep=sleep, on_retry=on_retry)
    except (urllib.error.URLError, OSError) as exc:
        raise UpdateError(f"manifest inaccessible: {net.describe_error(exc)}") from exc
    return parse_manifest(payload)


def sha256_of(path, chunk_size=1 << 20):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(chunk_size), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify_checksum(path, expected):
    actual = sha256_of(path)
    if actual.lower() != str(expected).lower():
        raise UpdateError(
            f"condensat invalide pour {os.path.basename(path)} (attendu {expected}, obtenu {actual}).",
            kind="download",
        )
    return True


def download(
    url,
    destination,
    opener=urllib.request.urlopen,
    timeout=120,
    attempts=3,
    sleep=time.sleep,
    on_retry=None,
    progress=None,
):
    """Download the artifact, retrying transient failures from the beginning.

    ``progress(received, total)`` is called while the body is read so the
    dashboard can show a real percentage instead of a frozen window. ``total``
    is 0 when the server does not send Content-Length.
    """

    def notify(received, total):
        if progress is None:
            return
        try:
            progress(int(received), int(total or 0))
        except Exception:
            pass

    def download_once():
        with opener(url, timeout=timeout) as response, open(destination, "wb") as handle:
            headers = getattr(response, "headers", None)
            length = 0
            if headers is not None:
                try:
                    length = int(headers.get("Content-Length") or 0)
                except (TypeError, ValueError):
                    length = 0
            received = 0
            notify(0, length)
            while True:
                chunk = response.read(1 << 20)
                if not chunk:
                    break
                handle.write(chunk)
                received += len(chunk)
                notify(received, length)
            notify(received, received if length <= 0 else length)

    try:
        net.retry_call(download_once, attempts=attempts, sleep=sleep, on_retry=on_retry)
    except (urllib.error.URLError, OSError) as exc:
        raise UpdateError(
            f"téléchargement impossible: {net.describe_error(exc)}", kind="download"
        ) from exc
    return destination


def current_version():
    return config.CURRENT_VERSION


def check_for_update(
    manifest_url=MANIFEST_URL,
    opener=urllib.request.urlopen,
    current=None,
    attempts=3,
    sleep=time.sleep,
    channel="stable",
    is_windows=None,
    windows_version=None,
):
    """Return the release for a channel when it is newer, else ``None``.

    Raising :class:`UpdateError` for a network/format failure lets the UI say
    "could not check" instead of claiming the app is up to date. A manifest that
    has no artifact for this platform also raises, so a Windows user does not
    confirm an update that cannot be installed.
    """
    manifest = fetch_manifest(manifest_url, opener=opener, attempts=attempts, sleep=sleep)
    release = select_release(manifest, channel)
    local = current_version() if current is None else current
    if not is_newer(release.get("version", ""), local):
        return None
    ensure_windows_supported(release, is_windows=is_windows, windows_version=windows_version)
    artifact_for(release, is_windows=is_windows)
    return release


def install_dir_candidates(home=None):
    home = os.path.expanduser("~") if home is None else home
    return [SYSTEM_APPLICATIONS, os.path.join(home, "Applications")]


def choose_install_dir(candidates=None, isdir=os.path.isdir, iswritable=os.access):
    """``/Applications`` when usable, otherwise the per-user Applications folder."""
    for directory in candidates if candidates is not None else install_dir_candidates():
        if isdir(directory) and iswritable(directory, os.W_OK):
            return directory
    return None


def running_app_path(executable=None, frozen=None, is_windows=None):
    """Bundle or exe that is currently running, when this process is frozen.

    A per-user install must update and roll back the copy that is running, not
    a different copy in ``/Applications`` or Program Files.
    """
    frozen = bool(getattr(sys, "frozen", False)) if frozen is None else frozen
    if not frozen:
        return None
    is_windows = is_windows_platform() if is_windows is None else bool(is_windows)
    path = os.path.realpath(executable or sys.executable)
    if is_windows:
        return path if path.lower().endswith(".exe") else None
    contents = os.path.dirname(os.path.dirname(path))
    if os.path.basename(contents) != "Contents":
        return None
    bundle = os.path.dirname(contents)
    return bundle if bundle.endswith(".app") else None


def installed_app_path(base_dir=None, is_windows=None):
    is_windows = is_windows_platform() if is_windows is None else bool(is_windows)
    if is_windows:
        running = running_app_path(is_windows=True)
        if running:
            return running
        base_dir = base_dir or config.APP_DIR
        return os.path.join(base_dir, APP_EXE_NAME)
    if base_dir is None:
        running = running_app_path()
        if running:
            return running
        base_dir = choose_install_dir() or os.path.join(os.path.expanduser("~"), "Applications")
    return os.path.join(base_dir, f"{APP_BUNDLE_NAME}.app")


def previous_app_path(target_app=None):
    """Path of the rollback copy kept beside the installed bundle."""
    return (target_app or installed_app_path()) + PREVIOUS_SUFFIX


def has_rollback(target_app=None, exists=os.path.exists):
    """True when a previous bundle is available for a rollback."""
    return bool(exists(previous_app_path(target_app)))


def _shell_quote(value):
    """Double-quote a path for /bin/sh, escaping every special character."""
    text = str(value)
    for char in ("\\", '"', "$", "`"):
        text = text.replace(char, "\\" + char)
    return f'"{text}"'


def build_helper_script(
    source_app,
    target_app,
    parent_pid,
    quarantine=True,
    workdir=None,
    relaunch=True,
    backup=True,
):
    """Shell script that replaces the bundle once the current process exits.

    With ``backup`` the current bundle is copied to ``<target>.previous`` first,
    which is what the Roll Back menu item restores. ``relaunch=False`` is for
    headless verification (a runner has no GUI session to open the replaced
    bundle in); production always relaunches.
    """
    lines = [
        "#!/bin/sh",
        "set -eu",
        f"while kill -0 {int(parent_pid)} 2>/dev/null; do sleep 1; done",
        "sleep 1",
    ]
    target = _shell_quote(target_app)
    source = _shell_quote(source_app)
    if backup:
        backup = _shell_quote(previous_app_path(target_app))
        lines += [
            f"if [ -d {target} ]; then",
            f"  rm -rf {backup}",
            f"  ditto {target} {backup}",
            "fi",
        ]
    lines += [
        f"rm -rf {target}",
        f"ditto {source} {target}",
    ]
    if quarantine:
        lines.append(f"xattr -dr {QUARANTINE_ATTR} {target} || true")
    if relaunch:
        lines.append(f"open {target}")
    if workdir:
        lines.append(f"rm -rf {_shell_quote(workdir)}")
    return "\n".join(lines) + "\n"


def write_helper(script, workdir=None, chmod=os.chmod):
    directory = workdir or tempfile.mkdtemp(prefix="orbit-update-")
    # A caller-supplied staging directory (e.g. the DMG smoke test's) may not exist yet.
    os.makedirs(directory, exist_ok=True)
    path = os.path.join(directory, "apply-update.sh")
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(script)
    chmod(path, 0o700)
    return path


def _powershell_quote(value):
    return "'" + str(value).replace("'", "''") + "'"


def _powershell_unlock_function():
    """PowerShell helper that waits until Windows releases an executable file."""
    return [
        "function Wait-OrbitFileUnlocked {",
        "  param([string]$Path, [int]$Seconds = 60)",
        "  $deadline = (Get-Date).AddSeconds($Seconds)",
        "  while ((Get-Date) -lt $deadline) {",
        "    if (-not (Test-Path -LiteralPath $Path)) { return }",
        "    try {",
        "      $stream = [System.IO.File]::Open($Path, [System.IO.FileMode]::Open, "
        "[System.IO.FileAccess]::ReadWrite, [System.IO.FileShare]::None)",
        "      $stream.Close()",
        "      return",
        "    } catch { Start-Sleep -Milliseconds 500 }",
        "  }",
        "}",
    ]


def _powershell_copy_retry(source, target, attempts=60):
    """PowerShell lines that retry a copy while the one-file bootloader exits."""
    return [
        "$copied = $false",
        f"for ($attempt = 0; $attempt -lt {int(attempts)} -and -not $copied; $attempt++) {{",
        "  try {",
        f"    Copy-Item -LiteralPath {source} -Destination {target} -Force -ErrorAction Stop",
        "    $copied = $true",
        "  } catch { Start-Sleep -Seconds 1 }",
        "}",
    ]


def build_windows_helper_script(
    source_exe,
    target_exe,
    parent_pid,
    relaunch=True,
    backup=True,
    workdir=None,
):
    """PowerShell script that replaces the exe after the current process exits.

    A PyInstaller one-file app is a bootloader parent plus a Python child. The
    child PID exits first, but the bootloader can still hold the exe open. Wait
    for the file lock, retry the copy, and relaunch the current exe if the swap
    still fails, so an update never leaves the user with a closed app.
    """
    source = _powershell_quote(source_exe)
    target = _powershell_quote(target_exe)
    previous = _powershell_quote(previous_app_path(target_exe))
    lines = ["$ErrorActionPreference = 'Stop'"]
    lines += _powershell_unlock_function()
    lines += [
        f"while (Get-Process -Id {int(parent_pid)} -ErrorAction SilentlyContinue) "
        "{ Start-Sleep -Seconds 1 }",
        f"Wait-OrbitFileUnlocked -Path {target} -Seconds 60",
    ]
    if backup:
        lines.append(
            f"if (Test-Path -LiteralPath {target}) {{ try {{ Copy-Item -LiteralPath "
            f"{target} -Destination {previous} -Force -ErrorAction Stop }} catch {{ }} }}"
        )
    lines += _powershell_copy_retry(source, target)
    lines += ["if (-not $copied) {"]
    if backup:
        lines.append(
            f"  if (Test-Path -LiteralPath {previous}) {{ try {{ Copy-Item -LiteralPath "
            f"{previous} -Destination {target} -Force -ErrorAction Stop }} catch {{ }} }}"
        )
    if relaunch:
        lines.append(f"  Start-Process -FilePath {target}")
    lines += ["  exit 1", "}"]
    if relaunch:
        lines.append(f"Start-Process -FilePath {target}")
    if workdir:
        lines.append(
            "Remove-Item -LiteralPath "
            + _powershell_quote(workdir)
            + " -Recurse -Force -ErrorAction SilentlyContinue"
        )
    return "\r\n".join(lines) + "\r\n"


def write_windows_helper(script, workdir=None):
    directory = workdir or tempfile.mkdtemp(prefix="orbit-update-")
    os.makedirs(directory, exist_ok=True)
    path = os.path.join(directory, "apply-update.ps1")
    with open(path, "w", encoding="utf-8-sig") as handle:
        handle.write(script)
    return path


def build_windows_rollback_script(backup_exe, target_exe, parent_pid, relaunch=True):
    """PowerShell script that restores the saved previous exe."""
    backup = _powershell_quote(backup_exe)
    target = _powershell_quote(target_exe)
    lines = ["$ErrorActionPreference = 'Stop'"]
    lines += _powershell_unlock_function()
    lines += [
        f"while (Get-Process -Id {int(parent_pid)} -ErrorAction SilentlyContinue) "
        "{ Start-Sleep -Seconds 1 }",
        f"Wait-OrbitFileUnlocked -Path {target} -Seconds 60",
    ]
    lines += _powershell_copy_retry(backup, target)
    lines += ["if (-not $copied) {"]
    if relaunch:
        lines.append(f"  Start-Process -FilePath {target}")
    lines += ["  exit 1", "}"]
    if relaunch:
        lines.append(f"Start-Process -FilePath {target}")
    return "\r\n".join(lines) + "\r\n"


def stage_archive(archive_path, workdir, runner=subprocess.run, is_windows=None):
    """Extract a release and return the staged .app or .exe path."""
    os.makedirs(workdir, exist_ok=True)
    lower = archive_path.lower()
    is_windows = is_windows_platform() if is_windows is None else bool(is_windows)
    if is_windows:
        if lower.endswith(".exe"):
            staged = os.path.join(workdir, os.path.basename(archive_path))
            # The download may already sit in workdir with the final name.
            if os.path.abspath(staged) == os.path.abspath(archive_path):
                return archive_path
            shutil.copy2(archive_path, staged)
            return staged
        if lower.endswith(".zip"):
            try:
                with zipfile.ZipFile(archive_path) as archive:
                    base = os.path.realpath(workdir)
                    for member in archive.infolist():
                        target = os.path.realpath(os.path.join(workdir, member.filename))
                        if target != base and not target.startswith(base + os.sep):
                            raise UpdateError(
                                "archive invalide: chemin hors du dossier temporaire.",
                                kind="install",
                            )
                    archive.extractall(workdir)
            except (OSError, zipfile.BadZipFile) as exc:
                raise UpdateError(
                    f"extraction de l'archive impossible: {exc}", kind="install"
                ) from exc
            fallback = None
            for root, _dirs, names in os.walk(workdir):
                for name in names:
                    if name.lower() == APP_EXE_NAME.lower():
                        return os.path.join(root, name)
                    if fallback is None and name.lower().endswith(".exe"):
                        fallback = os.path.join(root, name)
            if fallback:
                return fallback
            raise UpdateError(
                "l'archive ne contient aucune application.", kind="install"
            )
        raise UpdateError(
            "format de mise à jour Windows inconnu (attendu .zip ou .exe).",
            kind="install",
        )
    if lower.endswith(".dmg"):
        mount = os.path.join(workdir, "mnt")
        os.makedirs(mount, exist_ok=True)
        attach = runner(
            ["hdiutil", "attach", "-nobrowse", "-readonly", "-mountpoint", mount, archive_path],
            capture_output=True,
            text=True,
            check=False,
        )
        if getattr(attach, "returncode", 1) != 0:
            raise UpdateError(
                f"montage du DMG impossible: {(attach.stderr or '').strip()[:200]}",
                kind="install",
            )
        try:
            bundles = [name for name in os.listdir(mount) if name.endswith(".app")]
            if not bundles:
                raise UpdateError(
                    "le DMG ne contient aucune application.", kind="install"
                )
            source = os.path.join(mount, bundles[0])
            staged = os.path.join(workdir, bundles[0])
            copy = runner(["ditto", source, staged], capture_output=True, text=True, check=False)
            if getattr(copy, "returncode", 1) != 0:
                raise UpdateError(
                    f"copie de l'application impossible: {(copy.stderr or '').strip()[:200]}",
                    kind="install",
                )
        finally:
            runner(["hdiutil", "detach", mount, "-quiet"], capture_output=True, text=True, check=False)
        return staged

    extract = runner(
        ["ditto", "-x", "-k", archive_path, workdir], capture_output=True, text=True, check=False
    )
    if getattr(extract, "returncode", 1) != 0:
        raise UpdateError(
            f"extraction de l'archive impossible: {(extract.stderr or '').strip()[:200]}",
            kind="install",
        )
    for name in os.listdir(workdir):
        if name.endswith(".app"):
            return os.path.join(workdir, name)
    raise UpdateError("l'archive ne contient aucune application.", kind="install")


def apply_update(
    staged_app, target_app, parent_pid=None, workdir=None, spawn=subprocess.Popen, is_windows=None
):
    """Spawn the detached helper that swaps the app and relaunches it."""
    parent_pid = os.getpid() if parent_pid is None else parent_pid
    is_windows = is_windows_platform() if is_windows is None else bool(is_windows)
    if is_windows:
        script = build_windows_helper_script(
            staged_app, target_app, parent_pid, workdir=workdir
        )
        path = write_windows_helper(script, workdir=workdir)
        creationflags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(
            subprocess, "CREATE_NEW_PROCESS_GROUP", 0
        )
        try:
            process = spawn(
                [
                    "powershell",
                    "-NoProfile",
                    "-NonInteractive",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-File",
                    path,
                ],
                creationflags=creationflags,
                close_fds=True,
            )
        except OSError as exc:
            raise UpdateError(
                f"impossible de lancer le programme d'installation: {exc}",
                kind="install",
            ) from exc
        return path, process
    script = build_helper_script(staged_app, target_app, parent_pid, workdir=workdir)
    path = write_helper(script, workdir=workdir)
    try:
        process = spawn(["/bin/sh", path], start_new_session=True, close_fds=True)
    except OSError as exc:
        raise UpdateError(
            f"impossible de lancer le programme d'installation: {exc}", kind="install"
        ) from exc
    return path, process


def build_rollback_script(backup_app, target_app, parent_pid, relaunch=True):
    """Shell script that puts the saved previous bundle back in place."""
    backup = _shell_quote(backup_app)
    target = _shell_quote(target_app)
    lines = [
        "#!/bin/sh",
        "set -eu",
        f"while kill -0 {int(parent_pid)} 2>/dev/null; do sleep 1; done",
        "sleep 1",
        f"rm -rf {target}",
        f"ditto {backup} {target}",
        f"xattr -dr {QUARANTINE_ATTR} {target} || true",
    ]
    if relaunch:
        lines.append(f"open {target}")
    return "\n".join(lines) + "\n"


def rollback(
    target_app=None,
    workdir=None,
    parent_pid=None,
    spawn=subprocess.Popen,
    exists=os.path.exists,
    is_windows=None,
):
    """Restore ``<app>.previous`` with a detached helper; returns its path."""
    is_windows = is_windows_platform() if is_windows is None else bool(is_windows)
    target = target_app or installed_app_path(is_windows=is_windows)
    backup = previous_app_path(target)
    if not exists(backup):
        raise UpdateError("aucune version précédente n'est enregistrée sur cet ordinateur.")
    parent_pid = os.getpid() if parent_pid is None else parent_pid
    if is_windows:
        script = build_windows_rollback_script(backup, target, parent_pid)
        path = write_windows_helper(script, workdir=workdir)
        creationflags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(
            subprocess, "CREATE_NEW_PROCESS_GROUP", 0
        )
        try:
            process = spawn(
                [
                    "powershell",
                    "-NoProfile",
                    "-NonInteractive",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-File",
                    path,
                ],
                creationflags=creationflags,
                close_fds=True,
            )
        except OSError as exc:
            raise UpdateError(
                f"impossible de lancer le programme d'installation: {exc}", kind="install"
            ) from exc
        return path, process
    script = build_rollback_script(backup, target, parent_pid)
    path = write_helper(script, workdir=workdir)
    try:
        process = spawn(["/bin/sh", path], start_new_session=True, close_fds=True)
    except OSError as exc:
        raise UpdateError(
            f"impossible de lancer le programme d'installation: {exc}", kind="install"
        ) from exc
    return path, process


def run(
    manifest_url=MANIFEST_URL,
    target_app=None,
    force=False,
    opener=urllib.request.urlopen,
    runner=subprocess.run,
    workdir=None,
    parent_pid=None,
    spawn=subprocess.Popen,
    progress=None,
    channel="stable",
    is_windows=None,
    windows_version=None,
):
    """Download, verify and apply the channel release. Returns what was applied."""
    is_windows = is_windows_platform() if is_windows is None else bool(is_windows)
    manifest = fetch_manifest(manifest_url, opener=opener)
    release = select_release(manifest, channel)
    if not force and not is_newer(release.get("version", ""), current_version()):
        raise UpdateError(
            f"aucune mise à jour disponible (installée {current_version()}, publiée {release.get('version', '')}).",
            kind="check",
        )
    ensure_windows_supported(release, is_windows=is_windows, windows_version=windows_version)
    url, digest = artifact_for(release, is_windows=is_windows)

    workdir = workdir or tempfile.mkdtemp(prefix="orbit-update-")
    # A caller-supplied staging directory may not exist yet; the download writes
    # into it before stage_archive() gets a chance to create its subdirectories.
    os.makedirs(workdir, exist_ok=True)
    filename = os.path.basename(url.split("?")[0])
    if not filename:
        filename = "update.zip" if is_windows else "update.dmg"
    archive = os.path.join(workdir, filename)
    download(url, archive, opener=opener, progress=progress)
    verify_checksum(archive, digest)
    # Let stage_archive detect the host when possible; callers may not accept
    # extra keywords, so only pass the Windows flag when it is needed.
    if is_windows:
        staged = stage_archive(archive, workdir, runner=runner, is_windows=True)
    else:
        staged = stage_archive(archive, workdir, runner=runner)
    target = target_app or installed_app_path(is_windows=is_windows)
    apply_update(
        staged,
        target,
        parent_pid=parent_pid,
        workdir=workdir,
        spawn=spawn,
        is_windows=is_windows,
    )
    return release


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    url = default_manifest_url()
    if "--manifest" in argv:
        url = argv[argv.index("--manifest") + 1]
    try:
        manifest = run(url)
    except (UpdateError, IndexError) as exc:
        config.emit(i18n.t("update.cli_failed", error=exc))
        return 1
    config.emit(i18n.t("update.cli_ready", version=manifest["version"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
