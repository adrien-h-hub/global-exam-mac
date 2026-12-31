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
import ntpath
import os
import platform
import plistlib
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import zipfile

from .orbit import config, i18n, net, proc

# Public file names come from config; the old names stay accepted so an install
# made before the rename still updates itself in place.
APP_BUNDLE_NAME = config.APP_BUNDLE_NAME
APP_EXE_NAME = config.APP_EXE_NAME
LEGACY_APP_BUNDLE_NAME = config.LEGACY_APP_BUNDLE_NAME
LEGACY_APP_EXE_NAME = config.LEGACY_APP_EXE_NAME
APP_BUNDLE_NAMES = (APP_BUNDLE_NAME, LEGACY_APP_BUNDLE_NAME)
APP_EXE_NAMES = (APP_EXE_NAME, LEGACY_APP_EXE_NAME)
_EXE_NAMES_LOWER = tuple(name.lower() for name in APP_EXE_NAMES)
SYSTEM_APPLICATIONS = "/Applications"
WINDOWS_INSTALL_FOLDER = APP_BUNDLE_NAME
WINDOWS_START_MENU_FOLDER = r"Microsoft\Windows\Start Menu\Programs"
WINDOWS_START_MENU_SHORTCUT = "Global Exam Bot.lnk"
WINDOWS_UNINSTALL_KEY = r"HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\GlobalExamBot"
QUARANTINE_ATTR = "com.apple.quarantine"
PREVIOUS_SUFFIX = ".previous"
OBSOLETE_DIR_PREFIXES = ("global-exam-bot-", "orbitautopilot-")
CHANNELS = ("stable", "beta")
REPO_SLUG = "adrien-h-hub/global-exam-mac"
DEFAULT_MANIFEST_URL = (
    f"https://github.com/{REPO_SLUG}/releases/latest/download/manifest.json"
)
GIST_MANIFEST_URL = (
    "https://gist.githubusercontent.com/adrien-h-hub/"
    "c0333051233f4eb61308631ab2efce0c/raw/manifest.json"
)
RELEASES_API_URL = f"https://api.github.com/repos/{REPO_SLUG}/releases/latest"
RELEASE_PAGE_URL = f"https://github.com/{REPO_SLUG}/releases/latest"
MANIFEST_URL = os.environ.get("ORBIT_MANIFEST_URL", DEFAULT_MANIFEST_URL)
UPDATE_USER_AGENT = "OrbitAutoPilotUpdater/2"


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


def candidate_manifest_urls(is_windows=None, override=""):
    """Every manifest source to compare, newest valid one wins.

    Without a user override we read both the GitHub release manifest and the
    raw Gist manifest. A stale or cached source can then never win over a newer
    published release.
    """
    override = str(override or "").strip()
    if override:
        return [override]
    primary = default_manifest_url(is_windows=is_windows)
    urls = []
    for url in (primary, DEFAULT_MANIFEST_URL, GIST_MANIFEST_URL):
        if url and url not in urls:
            urls.append(url)
    return urls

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

    The request asks caches to revalidate so an old manifest.json cannot be
    served after a release. A manifest read is idempotent, so a dropped
    connection or a 503 during a release rollout is retried with backoff.
    """

    url_text = str(url or "").strip()
    if not url_text.lower().startswith("https://"):
        raise UpdateError("manifest invalide : l'URL doit utiliser https.")
    request = urllib.request.Request(
        url_text,
        headers={
            "User-Agent": UPDATE_USER_AGENT,
            "Cache-Control": "no-cache, no-store, max-age=0",
            "Pragma": "no-cache",
        },
    )

    def fetch_once():
        with opener(request, timeout=timeout) as response:
            return response.read()

    try:
        payload = net.retry_call(fetch_once, attempts=attempts, sleep=sleep, on_retry=on_retry)
    except (urllib.error.URLError, OSError) as exc:
        raise UpdateError(f"manifest inaccessible: {net.describe_error(exc)}") from exc
    return parse_manifest(payload)


def fetch_latest_release_tag(opener=urllib.request.urlopen, timeout=8):
    """Latest published app release tag from the GitHub releases API."""
    request = urllib.request.Request(
        RELEASES_API_URL,
        headers={
            "User-Agent": UPDATE_USER_AGENT,
            "Accept": "application/vnd.github+json",
            "Cache-Control": "no-cache",
        },
    )
    with opener(request, timeout=timeout) as response:
        data = json.loads(response.read().decode("utf-8"))
    if not isinstance(data, dict):
        return ""
    return str(data.get("tag_name") or "").strip()


def resolve_manifest(
    manifest_url=MANIFEST_URL,
    manifest_urls=None,
    opener=urllib.request.urlopen,
    attempts=3,
    sleep=time.sleep,
    channel="stable",
    is_windows=None,
):
    """Read every manifest source and return the newest valid one.

    When the real fetcher is used, the GitHub releases API is also checked: if
    the latest release tag is newer than every manifest, its own manifest asset
    is fetched so a stale cached manifest cannot offer an older build. The
    download itself is verified again after staging.
    """
    urls = list(manifest_urls) if manifest_urls else [manifest_url]
    found = []
    errors = []
    for url in urls:
        try:
            found.append(fetch_manifest(url, opener=opener, attempts=attempts, sleep=sleep))
        except UpdateError as exc:
            errors.append(exc)

    if found and fetch_manifest is _FETCH_MANIFEST_IMPL and opener is urllib.request.urlopen:
        try:
            tag = fetch_latest_release_tag(opener=opener)
            best = max(found, key=lambda item: version_key(item.get("version")))
            tag_version = tag[1:] if tag.lower().startswith("v") else tag
            if tag_version and is_newer(tag_version, best.get("version", "")):
                tag_manifest_url = (
                    f"https://github.com/{REPO_SLUG}/releases/download/"
                    f"{tag}/manifest.json"
                )
                fresh = fetch_manifest(
                    tag_manifest_url, opener=opener, attempts=attempts, sleep=sleep
                )
                if fresh.get("version") == tag_version:
                    found.append(fresh)
        except Exception:
            pass

    if not found:
        if errors:
            raise errors[0]
        raise UpdateError("manifest inaccessible: aucune source n'a répondu.")

    ordered = sorted(found, key=lambda item: version_key(item.get("version")), reverse=True)
    if is_windows is not None:
        for manifest in ordered:
            try:
                artifact_for(select_release(manifest, channel), is_windows=is_windows)
                return manifest
            except UpdateError:
                continue
    return ordered[0]


_FETCH_MANIFEST_IMPL = fetch_manifest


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


def running_executable():
    """Real path of the executable or Python process that is running now."""
    return os.path.realpath(sys.executable)


def update_target_info(is_windows=None, base_dir=None):
    """Running executable and the exact bundle/exe the updater will replace."""
    is_windows = is_windows_platform() if is_windows is None else bool(is_windows)
    return {
        "running": running_executable(),
        "target": update_target_path(base_dir=base_dir, is_windows=is_windows),
        "frozen": bool(getattr(sys, "frozen", False)),
    }


def installed_version_at(path, is_windows=None):
    """Version metadata of a staged or installed app/exe, or None when absent."""
    is_windows = is_windows_platform() if is_windows is None else bool(is_windows)
    path = str(path or "")
    if not path or not os.path.exists(path):
        return None
    if is_windows:
        for sidecar in (path + ".version", os.path.join(os.path.dirname(path), ".version")):
            try:
                with open(sidecar, "r", encoding="utf-8") as handle:
                    value = handle.readline().strip()
                if value:
                    return value
            except OSError:
                continue
        return None
    info = os.path.join(path, "Contents", "Info.plist")
    if not os.path.isfile(info):
        return ""
    try:
        with open(info, "rb") as handle:
            data = plistlib.load(handle)
    except Exception:
        return ""
    return str(data.get("CFBundleShortVersionString") or "").strip()


def verify_staged_version(staged, expected, is_windows=None):
    """Refuse an artifact whose own version is not the manifest version."""
    is_windows = is_windows_platform() if is_windows is None else bool(is_windows)
    actual = installed_version_at(staged, is_windows=is_windows)
    if actual is None:
        if is_windows:
            raise UpdateError(
                "le fichier téléchargé n'a pas de fichier de version "
                f"(version attendue : {expected}).",
                kind="install",
            )
        return True
    if str(actual).strip() != str(expected or "").strip():
        raise UpdateError(
            "le fichier téléchargé n'est pas la version attendue "
            f"{expected} (version détectée : {actual or 'inconnue'}).",
            kind="install",
        )
    return True


def write_update_result(
    path,
    status,
    version,
    target="",
    detail="",
    download_url=RELEASE_PAGE_URL,
):
    """Write the pending/result marker read by the app after a restart."""
    if not path:
        return False
    payload = {
        "status": str(status or "pending"),
        "version": str(version or "").strip(),
        "target": str(target or ""),
        "detail": str(detail or ""),
        "download_url": str(download_url or RELEASE_PAGE_URL),
        "updated_at": int(time.time()),
    }
    try:
        directory = os.path.dirname(os.path.abspath(path)) or "."
        os.makedirs(directory, exist_ok=True)
        temporary = f"{path}.tmp"
        with open(temporary, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2, sort_keys=True)
        os.replace(temporary, path)
    except (OSError, TypeError, ValueError):
        return False
    return True


def read_update_result(path):
    """Return the saved update marker, or None when absent/corrupt."""
    if not path:
        return None
    try:
        with open(path, "r", encoding="utf-8-sig") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    if data.get("status") not in ("pending", "success", "failed"):
        return None
    version = str(data.get("version") or "").strip()
    if not _VERSION_RE.match(version):
        return None
    return {
        "status": data["status"],
        "version": version,
        "target": str(data.get("target") or ""),
        "detail": str(data.get("detail") or ""),
        "download_url": str(data.get("download_url") or RELEASE_PAGE_URL),
        "updated_at": int(data.get("updated_at") or 0),
    }


def clear_update_result(path):
    """Remove the marker after the app has reported it once."""
    if not path:
        return False
    try:
        os.unlink(path)
    except OSError:
        return False
    return True


def evaluate_update_result(result, running_version):
    """Compare the saved update result with the version actually running.

    A successful launch is declared only when the process runs the expected
    version. Otherwise the app reports that the file did not change, including
    the release download page.
    """
    if not isinstance(result, dict):
        return None
    expected = str(result.get("version") or "").strip()
    if not expected or not _VERSION_RE.match(expected):
        return None
    running = str(running_version or "").strip()
    download_url = str(result.get("download_url") or RELEASE_PAGE_URL)
    if running == expected:
        return {
            "ok": True,
            "status": "success",
            "expected": expected,
            "running": running,
            "download_url": download_url,
            "detail": str(result.get("detail") or ""),
        }
    status = str(result.get("status") or "pending")
    reason = "still_old" if status == "success" else "not_applied"
    if status == "failed":
        reason = "failed"
    return {
        "ok": False,
        "status": status,
        "reason": reason,
        "expected": expected,
        "running": running,
        "download_url": download_url,
        "detail": str(result.get("detail") or ""),
    }


def check_for_update(
    manifest_url=MANIFEST_URL,
    opener=urllib.request.urlopen,
    current=None,
    attempts=3,
    sleep=time.sleep,
    channel="stable",
    is_windows=None,
    windows_version=None,
    manifest_urls=None,
):
    """Return the release for a channel when it is newer, else ``None``.

    Raising :class:`UpdateError` for a network/format failure lets the UI say
    "could not check" instead of claiming the app is up to date. A manifest that
    has no artifact for this platform also raises, so a Windows user does not
    confirm an update that cannot be installed.
    """
    manifest = resolve_manifest(
        manifest_url,
        manifest_urls=manifest_urls,
        opener=opener,
        attempts=attempts,
        sleep=sleep,
        channel=channel,
        is_windows=is_windows,
    )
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
    # An install that still carries the old bundle name keeps updating in place.
    for name in APP_BUNDLE_NAMES:
        candidate = os.path.join(base_dir, f"{name}.app")
        if os.path.isdir(candidate):
            return candidate
    return os.path.join(base_dir, f"{APP_BUNDLE_NAME}.app")


def update_target_path(is_windows=None, base_dir=None):
    """Canonical destination replaced by an update (new name, same folder)."""
    is_windows = is_windows_platform() if is_windows is None else bool(is_windows)
    if is_windows:
        if base_dir is not None:
            return os.path.join(base_dir, APP_EXE_NAME)
        return os.path.join(windows_install_dir(), APP_EXE_NAME)
    if base_dir is not None:
        return os.path.join(base_dir, f"{APP_BUNDLE_NAME}.app")
    running = running_app_path()
    if running:
        parent = os.path.dirname(os.path.normpath(running))
    else:
        parent = choose_install_dir() or os.path.join(
            os.path.expanduser("~"), "Applications"
        )
    return os.path.join(parent, f"{APP_BUNDLE_NAME}.app")


def windows_install_dir(environ=None):
    """Canonical per-user Windows folder used by both installers."""
    environ = os.environ if environ is None else environ
    base = environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    return os.path.join(base, WINDOWS_INSTALL_FOLDER)


def windows_legacy_install_dirs(environ=None, extra_dirs=()):
    """Folders used by old OrbitAutoPilot/Global Exam Bot installers."""
    environ = os.environ if environ is None else environ
    base = environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    canonical = os.path.normcase(os.path.abspath(windows_install_dir(environ)))
    candidates = [
        os.path.join(base, LEGACY_APP_BUNDLE_NAME),
        os.path.join(base, "Programs", LEGACY_APP_BUNDLE_NAME),
        os.path.join(base, "Programs", WINDOWS_INSTALL_FOLDER),
    ]
    for directory in extra_dirs or ():
        if directory:
            candidates.append(str(directory))
    result = []
    seen = {canonical}
    for directory in candidates:
        key = os.path.normcase(os.path.abspath(directory))
        if key not in seen:
            seen.add(key)
            result.append(directory)
    return result


def _is_windows_program_file(name):
    lower = str(name or "").lower()
    if lower == ".version":
        return True
    for exe in _EXE_NAMES_LOWER:
        if lower == exe:
            return True
        if lower.startswith(exe + "."):
            suffix = lower[len(exe):]
            if suffix in (
                ".version",
                ".previous",
                ".previous.version",
                ".new",
                ".old",
                ".bak",
            ):
                return True
    if lower.endswith("-windows-x64.zip") and lower.startswith(OBSOLETE_DIR_PREFIXES):
        return True
    if lower.endswith(".zip") and lower.startswith(OBSOLETE_DIR_PREFIXES):
        return True
    return False


def _is_windows_obsolete_dir(name):
    lower = str(name or "").lower()
    if lower.startswith(".orbit-update."):
        return True
    if lower.startswith(OBSOLETE_DIR_PREFIXES):
        return True
    for exe in _EXE_NAMES_LOWER:
        if lower == exe + ".new" or lower == exe + ".old":
            return True
    return False


def _remove_path(path):
    try:
        if os.path.isdir(path) and not os.path.islink(path):
            shutil.rmtree(path, ignore_errors=False)
        else:
            os.remove(path)
        return True
    except OSError:
        return False


def _normalise_paths(paths):
    if not paths:
        return set()
    if isinstance(paths, (str, bytes, os.PathLike)):
        paths = [paths]
    return {os.path.normcase(os.path.abspath(str(path))) for path in paths if path}


def cleanup_windows_install_root(root, keep=()):
    """Remove old program files from one Windows folder, keeping user data."""
    removed = []
    if not root or not os.path.isdir(root):
        return removed
    keep_keys = _normalise_paths(keep)
    try:
        entries = list(os.listdir(root))
    except OSError:
        return removed
    for name in entries:
        path = os.path.join(root, name)
        key = os.path.normcase(os.path.abspath(path))
        if key in keep_keys:
            continue
        try:
            is_dir = os.path.isdir(path) and not os.path.islink(path)
        except OSError:
            continue
        if is_dir:
            remove = _is_windows_obsolete_dir(name)
        else:
            remove = _is_windows_program_file(name)
        if remove and _remove_path(path):
            removed.append(path)
    try:
        if not os.listdir(root):
            os.rmdir(root)
            removed.append(root)
    except OSError:
        pass
    return removed


def cleanup_windows_installs(keep=None, environ=None, extra_dirs=(), protect=None):
    """Clean old Windows copies in canonical and legacy install folders."""
    kept = _normalise_paths(keep) | _normalise_paths(protect)
    roots = [windows_install_dir(environ)]
    roots.extend(windows_legacy_install_dirs(environ, extra_dirs=extra_dirs))
    removed = []
    seen = set()
    for root in roots:
        key = os.path.normcase(os.path.abspath(root))
        if key in seen:
            continue
        seen.add(key)
        removed.extend(cleanup_windows_install_root(root, keep=kept))
    return removed


def windows_install_exists(environ=None):
    """True when an old or canonical Windows install exists on this machine."""
    roots = [windows_install_dir(environ)] + windows_legacy_install_dirs(environ)
    for root in roots:
        for name in APP_EXE_NAMES:
            candidate = os.path.join(root, name)
            try:
                if os.path.isfile(candidate) and os.path.getsize(candidate) > 1024:
                    return True
            except OSError:
                continue
    return False


def copy_running_exe_to_install(source_exe=None, environ=None, version=""):
    """Copy a manually extracted Windows exe over the canonical install."""
    source = os.path.realpath(source_exe or running_executable())
    target_dir = windows_install_dir(environ)
    os.makedirs(target_dir, exist_ok=True)
    target = os.path.join(target_dir, APP_EXE_NAME)
    if os.path.normcase(os.path.abspath(source)) == os.path.normcase(
        os.path.abspath(target)
    ):
        return target
    installed_version = (
        str(version or "").strip()
        or installed_version_at(source, is_windows=True)
        or current_version()
    )
    temp_target = target + ".new"
    try:
        shutil.copy2(source, temp_target)
        os.replace(temp_target, target)
    finally:
        if os.path.exists(temp_target):
            try:
                os.remove(temp_target)
            except OSError:
                pass
    with open(target + ".version", "w", encoding="utf-8") as handle:
        handle.write(installed_version + "\n")
    cleanup_windows_installs(
        keep=[target, target + ".version"],
        environ=environ,
        extra_dirs=[os.path.dirname(source)],
        protect=[source, source + ".version"],
    )
    return target


def macos_cleanup_dirs(target_app=None, applications=None, home=None):
    home = os.path.expanduser("~") if home is None else str(home)
    dirs = []
    seen = set()

    def add(directory):
        if not directory:
            return
        key = os.path.normcase(os.path.abspath(str(directory)))
        if key not in seen:
            seen.add(key)
            dirs.append(str(directory))

    if applications is not None:
        if isinstance(applications, (str, os.PathLike)):
            add(applications)
        else:
            for directory in applications:
                add(directory)
    elif target_app:
        target_dir = os.path.dirname(os.path.normpath(str(target_app))) or "/"
        add(target_dir)
        system = os.path.normcase(os.path.abspath(SYSTEM_APPLICATIONS))
        per_user = os.path.normcase(
            os.path.abspath(os.path.join(home, "Applications"))
        )
        if os.path.normcase(os.path.abspath(target_dir)) == system:
            add(os.path.join(home, "Applications"))
        elif os.path.normcase(os.path.abspath(target_dir)) == per_user:
            add(SYSTEM_APPLICATIONS)
    else:
        add(SYSTEM_APPLICATIONS)
        add(os.path.join(home, "Applications"))
    return dirs


def cleanup_macos_installs(
    running_app=None,
    applications=None,
    home=None,
    extra_dirs=(),
    protect=None,
):
    """Remove old/duplicate macOS app bundles, rollback copies and staging dirs."""
    home = os.path.expanduser("~") if home is None else str(home)
    dirs = macos_cleanup_dirs(
        target_app=running_app, applications=applications, home=home
    )
    for directory in extra_dirs or ():
        if directory and directory not in dirs:
            dirs.append(str(directory))
    if running_app:
        running_dir = os.path.dirname(os.path.normpath(str(running_app)))
        if running_dir and running_dir not in dirs:
            dirs.append(running_dir)
    kept = _normalise_paths([running_app] if running_app else []) | _normalise_paths(
        protect
    )
    known_names = []
    for base in APP_BUNDLE_NAMES:
        known_names.extend(
            [
                f"{base}.app",
                f"{base}.app{PREVIOUS_SUFFIX}",
                f"{base}.app.new",
            ]
        )
    removed = []
    for directory in dirs:
        if not os.path.isdir(directory):
            continue
        try:
            entries = list(os.listdir(directory))
        except OSError:
            continue
        for name in entries:
            is_known = name in known_names or name.startswith(".orbit-update.")
            if not is_known:
                continue
            path = os.path.join(directory, name)
            key = os.path.normcase(os.path.abspath(path))
            if key in kept:
                continue
            if _remove_path(path):
                removed.append(path)
    return removed


def macos_canonical_install_dirs(home=None):
    """Folders that hold a permanent Mac install, best first."""
    home = os.path.expanduser("~") if home is None else str(home)
    return [SYSTEM_APPLICATIONS, os.path.join(home, "Applications")]


def _launch_macos_app(app_path, spawn=subprocess.Popen):
    """Start an installed .app detached, with no terminal window."""
    try:
        spawn(
            ["open", "-n", str(app_path)],
            start_new_session=True,
            close_fds=True,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except OSError:
        return False
    return True


def _clear_macos_quarantine(app_path, runner=subprocess.run):
    """Remove the download quarantine flag so the new copy opens normally."""
    try:
        runner(
            ["xattr", "-dr", QUARANTINE_ATTR, str(app_path)],
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError:
        pass


def relocate_macos_install(
    running_app=None,
    target_dir=None,
    home=None,
    runner=subprocess.run,
    spawn=subprocess.Popen,
    cleanup=True,
):
    """Install a Mac app that runs outside /Applications and start that copy.

    Same role as :func:`relocate_windows_install`: an app opened from the DMG,
    Downloads, the Desktop or a translocated path is copied into
    ``/Applications`` (or ``~/Applications`` when that folder is not writable),
    replaces the old bundle there, removes old bundles and opens the installed
    copy. Returns the installed bundle path when the caller must exit, or
    ``None`` when no move is needed or the copy could not be installed.
    """
    source = os.path.normpath(str(running_app or running_app_path() or ""))
    if not source:
        return None
    home = os.path.expanduser("~") if home is None else str(home)
    canonical = {
        os.path.normcase(os.path.abspath(directory))
        for directory in macos_canonical_install_dirs(home)
    }
    source_parent = os.path.dirname(source)
    if os.path.normcase(os.path.abspath(source_parent)) in canonical:
        return None
    source_version = installed_version_at(source)
    if not source_version:
        return None
    if target_dir is None:
        target_dir = ""
        for directory in macos_canonical_install_dirs(home):
            try:
                if os.path.isdir(directory) and os.access(directory, os.W_OK):
                    target_dir = directory
                    break
            except OSError:
                continue
        if not target_dir:
            target_dir = os.path.join(home, "Applications")
    target = os.path.join(str(target_dir), f"{APP_BUNDLE_NAME}.app")
    if os.path.normcase(os.path.abspath(target)) == os.path.normcase(
        os.path.abspath(source)
    ):
        return None
    target_version = installed_version_at(target) if os.path.isdir(target) else None
    if target_version and is_newer(target_version, source_version):
        # The installed copy is newer: open it and keep it.
        return target if _launch_macos_app(target, spawn=spawn) else None
    staging = target + ".new"
    previous = target + PREVIOUS_SUFFIX
    try:
        os.makedirs(str(target_dir), exist_ok=True)
        _remove_path(staging)
        _remove_path(previous)
        copy = runner(
            ["ditto", source, staging], capture_output=True, text=True, check=False
        )
        if getattr(copy, "returncode", 1) != 0:
            _remove_path(staging)
            return None
        if installed_version_at(staging) != source_version:
            _remove_path(staging)
            return None
        moved_old = False
        if os.path.isdir(target):
            try:
                os.replace(target, previous)
                moved_old = True
            except OSError:
                pass
        try:
            os.replace(staging, target)
        except OSError:
            if moved_old and not os.path.isdir(target):
                try:
                    os.replace(previous, target)
                except OSError:
                    pass
            _remove_path(staging)
            return None
        _clear_macos_quarantine(target, runner=runner)
        _remove_path(previous)
    except OSError:
        return None
    if cleanup:
        cleanup_macos_installs(
            running_app=target, protect=[source], extra_dirs=[source_parent]
        )
    if not _launch_macos_app(target, spawn=spawn):
        return None
    return target


def previous_app_path(target_app=None):
    """Path of a transient backup used while swapping an install."""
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


def _shell_single_quote(value):
    """Single-quote a literal for /bin/sh (JSON payloads, versions)."""
    return "'" + str(value).replace("'", "'\\''") + "'"


def _result_json(status, version, target, detail="", download_url=RELEASE_PAGE_URL):
    return json.dumps(
        {
            "status": status,
            "version": str(version or ""),
            "target": str(target or ""),
            "detail": detail,
            "download_url": download_url,
        },
        separators=(",", ":"),
        sort_keys=True,
    )


def build_helper_script(
    source_app,
    target_app,
    parent_pid,
    quarantine=True,
    workdir=None,
    relaunch=True,
    backup=True,
    expected_version="",
    result_path="",
):
    """Shell script that replaces the bundle once the current process exits.

    The new bundle is copied into a staging folder next to the installed app,
    its version is verified before the installed bundle is touched, then the
    swap is done on the same volume. A transient backup is used only to restore
    a failed swap; old copies, rollback backups and staging folders are removed
    when the helper finishes. ``relaunch=False`` is for headless verification
    (a runner has no GUI session to open the replaced bundle in); production
    always relaunches with ``open``.
    """
    target = _shell_quote(target_app)
    source = _shell_quote(source_app)
    backup_path = previous_app_path(target_app)
    backup_q = _shell_quote(backup_path)
    target_dir = _shell_quote(os.path.dirname(os.path.normpath(target_app)) or "/")
    target_name = _shell_quote(os.path.basename(os.path.normpath(target_app)))
    result = _shell_quote(result_path) if result_path else ""

    def result_line(payload, indent="    "):
        if not result_path:
            return []
        return [
            f"{indent}printf '%s\\n' {_shell_single_quote(payload)} > {result} || true"
        ]

    def restore_lines(indent="    ", only_missing=False):
        if not backup:
            return []
        condition = (
            f"[ ! -d {target} ] && [ -d {backup_q} ]"
            if only_missing
            else f"[ -d {backup_q} ]"
        )
        return [
            f"{indent}if {condition}; then",
            f"{indent}  rm -rf {target} || true",
            f"{indent}  ditto {backup_q} {target} >/dev/null 2>&1 || true",
            f"{indent}fi",
        ]

    cleanup_dirs = macos_cleanup_dirs(target_app=target_app)
    target_norm = _shell_quote(os.path.normpath(target_app))
    cleanup_names = []
    for base in APP_BUNDLE_NAMES:
        cleanup_names.extend(
            [
                f"{base}.app",
                f"{base}.app{PREVIOUS_SUFFIX}",
                f"{base}.app.new",
            ]
        )
    target_base = os.path.basename(os.path.normpath(target_app))
    for name in (target_base, target_base + PREVIOUS_SUFFIX, target_base + ".new"):
        if name and name not in cleanup_names:
            cleanup_names.append(name)
    lines = [
        "#!/bin/sh",
        "set -eu",
        "orbit_finished=0",
        "orbit_stage_dir=''",
        "orbit_version_at() {",
        "  orbit_info=\"$1/Contents/Info.plist\"",
        "  orbit_value=''",
        "  if command -v plutil >/dev/null 2>&1; then",
        "    orbit_value=\"$(plutil -extract CFBundleShortVersionString raw -o - \"$orbit_info\" 2>/dev/null || true)\"",
        "  fi",
        "  if [ -z \"$orbit_value\" ] && [ -x /usr/libexec/PlistBuddy ]; then",
        "    orbit_value=\"$(/usr/libexec/PlistBuddy -c 'Print :CFBundleShortVersionString' \"$orbit_info\" 2>/dev/null || true)\"",
        "  fi",
        "  if [ -z \"$orbit_value\" ] && [ -f \"$orbit_info\" ]; then",
        "    orbit_value=\"$(tr -d '\\n\\r' < \"$orbit_info\" 2>/dev/null | sed -n 's/.*<key>CFBundleShortVersionString<\\/key>[[:space:]]*<string>\\([^<]*\\)<\\/string>.*/\\1/p' | head -n 1 || true)\"",
        "  fi",
        "  printf '%s' \"$orbit_value\"",
        "}",
        "orbit_cleanup_obsolete() {",
        "  for orbit_dir in "
        + " ".join(_shell_quote(directory) for directory in cleanup_dirs)
        + "; do",
        "    [ -d \"$orbit_dir\" ] || continue",
        "    for orbit_name in "
        + " ".join(_shell_quote(name) for name in cleanup_names)
        + "; do",
        "      orbit_path=\"$orbit_dir/$orbit_name\"",
        f"      if [ \"$orbit_path\" != {target_norm} ]; then",
        # Never delete the legacy bundle name when the target app is missing:
        # after a failed first swap that would remove the only working app.
        f"        if [ \"$orbit_name\" = {_shell_quote(target_base)} ] || [ -d {target} ]; then",
        "          rm -rf \"$orbit_path\" >/dev/null 2>&1 || true",
        "        fi",
        "      fi",
        "    done",
        "    for orbit_path in \"$orbit_dir\"/.orbit-update.*; do",
        "      if [ -e \"$orbit_path\" ]; then rm -rf \"$orbit_path\" >/dev/null 2>&1 || true; fi",
        "    done",
        "  done",
        "}",
    ]
    if quarantine:
        lines += [
            "orbit_clear_state() {",
            f"  xattr -dr {QUARANTINE_ATTR} \"$1\" >/dev/null 2>&1 || true",
            "  xattr -dr com.apple.provenance \"$1\" >/dev/null 2>&1 || true",
            "  xattr -dr com.apple.cs.CodeDirectory \"$1\" >/dev/null 2>&1 || true",
            "  xattr -dr com.apple.cs.CodeRequirements \"$1\" >/dev/null 2>&1 || true",
            "  xattr -dr com.apple.cs.CodeSignature \"$1\" >/dev/null 2>&1 || true",
            "  xattr -dr com.apple.cs.Info \"$1\" >/dev/null 2>&1 || true",
            "  xattr -dr com.apple.cs.Requirements \"$1\" >/dev/null 2>&1 || true",
            "  xattr -dr com.apple.cs.ResourceDirectory \"$1\" >/dev/null 2>&1 || true",
            "}",
        ]
    trap_body = []
    trap_body += result_line(
        _result_json(
            "failed",
            expected_version,
            target_app,
            detail="the helper stopped before finishing",
        )
    )
    trap_body += restore_lines(only_missing=True)
    if relaunch:
        trap_body += [
            f"    if [ -d {target} ]; then open {target} >/dev/null 2>&1 || true; fi"
        ]
    if not trap_body:
        trap_body = ["    :"]
    lines += [
        "orbit_exit_trap() {",
        "  orbit_status=$?",
        "  if [ \"$orbit_finished\" -eq 0 ]; then",
        *trap_body,
        "  fi",
        "  if [ -n \"$orbit_stage_dir\" ]; then",
        "    rm -rf \"$orbit_stage_dir\" >/dev/null 2>&1 || true",
        "  fi",
        "  orbit_cleanup_obsolete",
        "  trap - EXIT",
        "  exit \"$orbit_status\"",
        "}",
        "trap orbit_exit_trap EXIT",
        f"while kill -0 {int(parent_pid)} 2>/dev/null; do sleep 1; done",
        "sleep 1",
    ]
    # Copy the new app into a staging folder beside the installed app.  Keeping
    # both on the same volume makes the final mv an atomic rename and leaves
    # the previous version intact until the new one is verified.
    lines += [
        f"mkdir -p {target_dir} >/dev/null 2>&1 || true",
        f"orbit_stage_dir=\"$(mktemp -d {target_dir}/.orbit-update.XXXXXX)\"",
        f"orbit_stage_app=\"$orbit_stage_dir\"/{target_name}",
    ]
    stage_failed = result_line(
        _result_json(
            "failed",
            expected_version,
            target_app,
            detail="could not stage the new version beside the installed app",
        )
    )
    stage_failed += restore_lines(only_missing=True)
    if relaunch:
        stage_failed += [
            f"    if [ -d {target} ]; then open {target} >/dev/null 2>&1 || true; fi"
        ]
    lines += [
        f"if ! ditto {source} \"$orbit_stage_app\"; then",
        *stage_failed,
        "  orbit_finished=1",
        "  exit 1",
        "fi",
    ]
    if expected_version:
        mismatch_stage = result_line(
            _result_json(
                "failed",
                expected_version,
                target_app,
                detail="the staged update is not the expected version",
            )
        )
        mismatch_stage += restore_lines(only_missing=True)
        if relaunch:
            mismatch_stage += [
                f"    if [ -d {target} ]; then open {target} >/dev/null 2>&1 || true; fi"
            ]
        lines += [
            "orbit_staged_version=\"$(orbit_version_at \"$orbit_stage_app\")\"",
            f"if [ \"$orbit_staged_version\" != {_shell_single_quote(expected_version)} ]; then",
            *mismatch_stage,
            "  orbit_finished=1",
            "  exit 1",
            "fi",
        ]
    if backup:
        backup_failed = result_line(
            _result_json(
                "failed",
                expected_version,
                target_app,
                detail="could not save the previous version before replacing it",
            )
        )
        if relaunch:
            backup_failed += [
                f"    if [ -d {target} ]; then open {target} >/dev/null 2>&1 || true; fi"
            ]
        lines += [
            "orbit_backup_ok=1",
            f"if [ -d {target} ]; then",
            f"  if ! rm -rf {backup_q} || ! ditto {target} {backup_q}; then",
            "    orbit_backup_ok=0",
            "  fi",
            "fi",
            "if [ \"$orbit_backup_ok\" -ne 1 ]; then",
            *backup_failed,
            "  orbit_finished=1",
            "  exit 1",
            "fi",
        ]
    swap_failed = result_line(
        _result_json(
            "failed",
            expected_version,
            target_app,
            detail="the new version could not replace the installed app",
        )
    )
    swap_failed += restore_lines("  ")
    if relaunch:
        swap_failed += [
            f"    if [ -d {target} ]; then open {target} >/dev/null 2>&1 || true; fi"
        ]
    lines += [
        "orbit_swap_ok=1",
        f"rm -rf {target} || orbit_swap_ok=0",
        "if [ \"$orbit_swap_ok\" -eq 1 ]; then",
        f"  mv \"$orbit_stage_app\" {target} || orbit_swap_ok=0",
        "fi",
        "if [ \"$orbit_swap_ok\" -ne 1 ]; then",
        *swap_failed,
        "  orbit_finished=1",
        "  exit 1",
        "fi",
    ]
    if expected_version:
        mismatch_installed = result_line(
            _result_json(
                "failed",
                expected_version,
                target_app,
                detail="the installed app is not the expected version",
            )
        )
        mismatch_installed += restore_lines("  ")
        if quarantine:
            mismatch_installed += [f"    orbit_clear_state {target} || true"]
        if relaunch:
            mismatch_installed += [
                f"    if [ -d {target} ]; then open {target} >/dev/null 2>&1 || true; fi"
            ]
        lines += [
            f"orbit_installed_version=\"$(orbit_version_at {target})\"",
            f"if [ \"$orbit_installed_version\" != {_shell_single_quote(expected_version)} ]; then",
            *mismatch_installed,
            "  orbit_finished=1",
            "  exit 1",
            "fi",
        ]
    if quarantine:
        lines.append(f"orbit_clear_state {target} || true")
    lines.append(f"touch {target} >/dev/null 2>&1 || true")
    if relaunch:
        reopen_failed = result_line(
            _result_json(
                "failed",
                expected_version,
                target_app,
                detail="the new version is installed but could not reopen",
                download_url=RELEASE_PAGE_URL,
            )
        )
        reopen_failed += restore_lines("  ")
        if quarantine:
            reopen_failed += [f"    orbit_clear_state {target} || true"]
        reopen_failed += [f"    open {target} >/dev/null 2>&1 || true"]
        startup_failed = result_line(
            _result_json(
                "failed",
                expected_version,
                target_app,
                detail="the new version exited during startup",
                download_url=RELEASE_PAGE_URL,
            )
        )
        startup_failed += restore_lines("  ")
        if quarantine:
            startup_failed += [f"    orbit_clear_state {target} || true"]
        startup_failed += [f"    open {target} >/dev/null 2>&1 || true"]
        # Match the new app process by its bundle executable path, exactly like
        # the Windows helper checks that the new exe stays alive after start.
        exec_marker = _shell_quote(str(target_app) + "/Contents/MacOS/")
        lines += [
            f"if open {target} >/dev/null 2>&1; then",
            "  orbit_started=0",
            "  for orbit_try in 1 2 3 4 5 6 7 8 9 10 11 12; do",
            "    sleep 1",
            f"    if ps -axo command= 2>/dev/null | grep -F {exec_marker} >/dev/null 2>&1; then",
            "      orbit_started=1",
            "      break",
            "    fi",
            "  done",
            '  if [ "$orbit_started" -eq 1 ]; then',
        ]
        if result_path:
            payload = _result_json("success", expected_version, target_app)
            lines.append(
                f"    printf '%s\\n' {_shell_single_quote(payload)} > {result} || true"
            )
        else:
            lines.append("    :")
        lines += [
            "  else",
            *startup_failed,
            "    orbit_finished=1",
            "    exit 1",
            "  fi",
            "else",
            *reopen_failed,
            "  orbit_finished=1",
            "  exit 1",
            "fi",
        ]
    elif result_path:
        payload = _result_json("success", expected_version, target_app)
        lines.append(
            f"printf '%s\\n' {_shell_single_quote(payload)} > {result} || true"
        )
    lines.append("orbit_finished=1")
    lines.append('rm -rf "$orbit_stage_dir" >/dev/null 2>&1 || true')
    if workdir:
        lines.append(f"rm -rf {_shell_quote(workdir)} || true")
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


def windows_relaunch_environment(environ=None):
    """Return an environment that forces a fresh PyInstaller one-file start.

    PyInstaller 6.10+ leaves ``_PYI_ARCHIVE_FILE`` and
    ``_PYI_APPLICATION_HOME_DIR`` in the running app's environment.  A helper
    spawned from that app inherits them, and a relaunched exe at the same path
    then reuses the old, soon-deleted ``_MEI`` directory instead of unpacking
    itself.  Clear those variables and request an explicit reset.
    """
    source = os.environ if environ is None else environ
    cleaned = {
        key: value
        for key, value in source.items()
        if not key.upper().startswith("_PYI_") and key.upper() != "_MEIPASS2"
    }
    cleaned["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    return cleaned


def _windows_reset_environment_lines():
    """PowerShell lines that clear an inherited PyInstaller environment."""
    return [
        "$env:PYINSTALLER_RESET_ENVIRONMENT = '1'",
        "foreach ($orbitEnvName in @('_PYI_ARCHIVE_FILE', "
        "'_PYI_APPLICATION_HOME_DIR', '_PYI_PARENT_PROCESS_LEVEL', "
        "'_PYI_SPLASH_IPC', '_PYI_LINUX_PROCESS_NAME', '_MEIPASS2')) {",
        "  try { [Environment]::SetEnvironmentVariable($orbitEnvName, $null) } catch { }",
        "}",
    ]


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


def _windows_cleanup_function_lines(target_exe, old_exe="", roots=None):
    target = _powershell_quote(target_exe)
    sidecar = _powershell_quote(str(target_exe) + ".version")
    old = _powershell_quote(old_exe or "")
    keep_dir = _powershell_quote(ntpath.dirname(str(target_exe)) or ".")
    keep_name = _powershell_quote(ntpath.basename(str(target_exe)))
    keep_sidecar_name = _powershell_quote(ntpath.basename(str(target_exe) + ".version"))
    root_items = "@(" + ",".join(
        _powershell_quote(root) for root in (roots or [])
    ) + ")"
    return [
        "function Remove-OrbitObsolete {",
        f"  $orbitKeep = {target}",
        f"  $orbitKeepSidecar = {sidecar}",
        f"  $orbitKeepDir = {keep_dir}",
        f"  $orbitKeepName = {keep_name}",
        f"  $orbitKeepSidecarName = {keep_sidecar_name}",
        f"  foreach ($orbitRoot in {root_items}) {{",
        "    if (-not $orbitRoot -or -not (Test-Path -LiteralPath $orbitRoot)) { continue }",
        "    Get-ChildItem -LiteralPath $orbitRoot -Force -ErrorAction SilentlyContinue | ForEach-Object {",
        "      $orbitFull = $_.FullName",
        "      $orbitName = $_.Name",
        "      $orbitInKeepDir = ($orbitRoot -eq $orbitKeepDir)",
        "      if ($orbitInKeepDir -and ($orbitName -eq $orbitKeepName -or $orbitName -eq $orbitKeepSidecarName)) { }",
        "      else {",
        "        $orbitOldDir = $_.PSIsContainer -and ($orbitName -like '.orbit-update.*' -or $orbitName -match '^(Global-Exam-Bot|OrbitAutoPilot)-' -or $orbitName -match '^(Global Exam Bot|OrbitAutoPilot)\\.exe\\.(new|old)$')",
        "        $orbitOldFile = (-not $_.PSIsContainer) -and ($orbitName -eq '.version' -or $orbitName -eq 'Global Exam Bot.exe' -or $orbitName -eq 'OrbitAutoPilot.exe' -or $orbitName -match '^(Global Exam Bot|OrbitAutoPilot)\\.exe\\.(version|previous|previous\\.version|new|old|bak)$' -or $orbitName -match '^(Global-Exam-Bot|OrbitAutoPilot)-.*\\.zip$')",
        "        if ($orbitOldDir -or $orbitOldFile) {",
        "          try { Remove-Item -LiteralPath $orbitFull -Recurse -Force -ErrorAction SilentlyContinue } catch { }",
        "        }",
        "      }",
        "    }",
        "    try {",
        "      if (@(Get-ChildItem -LiteralPath $orbitRoot -Force -ErrorAction SilentlyContinue).Count -eq 0) {",
        "        Remove-Item -LiteralPath $orbitRoot -Force -ErrorAction SilentlyContinue",
        "      }",
        "    } catch { }",
        "  }",
        f"  $orbitOld = {old}",
        "  if ($orbitOld) {",
        "    foreach ($orbitPath in @($orbitOld, ($orbitOld + '.version'), ($orbitOld + '.previous'), ($orbitOld + '.previous.version'), ($orbitOld + '.new'))) {",
        "      if (-not $orbitPath -or $orbitPath -eq $orbitKeep -or $orbitPath -eq $orbitKeepSidecar) { continue }",
        "      try { if (Test-Path -LiteralPath $orbitPath) { Remove-Item -LiteralPath $orbitPath -Recurse -Force -ErrorAction SilentlyContinue } } catch { }",
        "    }",
        "    try {",
        "      $orbitOldDir = Split-Path -Path $orbitOld -Parent",
        "      if ($orbitOldDir -and ($orbitOldDir -ne $orbitKeepDir) -and (Test-Path -LiteralPath $orbitOldDir)) {",
        "        if (@(Get-ChildItem -LiteralPath $orbitOldDir -Force -ErrorAction SilentlyContinue).Count -eq 0) {",
        "          Remove-Item -LiteralPath $orbitOldDir -Force -ErrorAction SilentlyContinue",
        "        }",
        "      }",
        "    } catch { }",
        "  }",
        "}",
    ]


def _windows_start_menu_register_lines():
    """PowerShell lines that create the Start Menu shortcut and Installed apps entry."""
    programs = _powershell_quote(WINDOWS_START_MENU_FOLDER)
    shortcut = _powershell_quote(WINDOWS_START_MENU_SHORTCUT)
    uninstall_key = _powershell_quote(WINDOWS_UNINSTALL_KEY)
    return [
        "  try {",
        f"    $orbitPrograms = Join-Path $env:APPDATA {programs}",
        "    if (-not (Test-Path -LiteralPath $orbitPrograms)) {",
        "      New-Item -ItemType Directory -Path $orbitPrograms -Force -ErrorAction SilentlyContinue | Out-Null",
        "    }",
        f"    $orbitShortcutPath = Join-Path $orbitPrograms {shortcut}",
        "    $orbitShell = New-Object -ComObject WScript.Shell",
        "    $orbitShortcut = $orbitShell.CreateShortcut($orbitShortcutPath)",
        "    $orbitShortcut.TargetPath = $orbitTarget",
        "    $orbitShortcut.WorkingDirectory = $orbitTargetDir",
        "    $orbitShortcut.IconLocation = ($orbitTarget + ',0')",
        "    $orbitShortcut.Description = 'Global Exam Bot'",
        "    $orbitShortcut.Save()",
        "  } catch { }",
        "  try {",
        f"    $orbitUninstallKey = {uninstall_key}",
        "    New-Item -Path $orbitUninstallKey -Force -ErrorAction SilentlyContinue | Out-Null",
        "    $orbitVersion = ''",
        "    try {",
        "      if (Test-Path -LiteralPath ($orbitTarget + '.version')) {",
        "        $orbitVersion = (Get-Content -LiteralPath ($orbitTarget + '.version') -ErrorAction Stop | Select-Object -First 1).Trim()",
        "      }",
        "    } catch { }",
        "    Set-ItemProperty -Path $orbitUninstallKey -Name 'DisplayName' -Value 'Global Exam Bot'",
        "    if ($orbitVersion) { Set-ItemProperty -Path $orbitUninstallKey -Name 'DisplayVersion' -Value $orbitVersion }",
        "    Set-ItemProperty -Path $orbitUninstallKey -Name 'Publisher' -Value 'Global Exam Bot'",
        "    Set-ItemProperty -Path $orbitUninstallKey -Name 'InstallLocation' -Value $orbitTargetDir",
        "    Set-ItemProperty -Path $orbitUninstallKey -Name 'DisplayIcon' -Value ($orbitTarget + ',0')",
        "    $orbitUninstallCommand = '\"' + $orbitTarget + '\" --uninstall'",
        "    Set-ItemProperty -Path $orbitUninstallKey -Name 'UninstallString' -Value $orbitUninstallCommand",
        "    Set-ItemProperty -Path $orbitUninstallKey -Name 'QuietUninstallString' -Value $orbitUninstallCommand",
        "    New-ItemProperty -Path $orbitUninstallKey -Name 'NoModify' -Value 1 -PropertyType DWord -Force | Out-Null",
        "    New-ItemProperty -Path $orbitUninstallKey -Name 'NoRepair' -Value 1 -PropertyType DWord -Force | Out-Null",
        "  } catch { }",
    ]


def _windows_launch_link_function_lines(target_exe):
    """PowerShell helper that repoints old shortcuts and the Run key to target."""
    target = _powershell_quote(target_exe)
    target_dir = _powershell_quote(ntpath.dirname(str(target_exe)) or ".")
    lines = [
        "function Repair-OrbitLaunchLinks {",
        f"  $orbitTarget = {target}",
        f"  $orbitTargetDir = {target_dir}",
        "  try {",
        "    $orbitQuoted = '\"' + $orbitTarget + '\"'",
        "    $orbitRunKey = 'HKCU:\\Software\\Microsoft\\Windows\\CurrentVersion\\Run'",
        "    $orbitRunName = 'OrbitAutoPilot'",
        "    $orbitRun = (Get-ItemProperty -Path $orbitRunKey -Name $orbitRunName -ErrorAction SilentlyContinue).$orbitRunName",
        "    if ($orbitRun -and ($orbitRun -match '(?i)(Global Exam Bot|OrbitAutoPilot)\\.exe')) {",
        "      try { Set-ItemProperty -Path $orbitRunKey -Name $orbitRunName -Value ($orbitQuoted + ' --supervise') -ErrorAction Stop } catch { }",
        "    }",
        "  } catch { }",
        "  $orbitDirs = @()",
        "  foreach ($orbitFolder in @('Desktop', 'CommonDesktopDirectory', 'StartMenu', 'CommonStartMenu')) {",
        "    try {",
        "      $orbitDir = [Environment]::GetFolderPath($orbitFolder)",
        "      if ($orbitDir -and (Test-Path -LiteralPath $orbitDir)) { $orbitDirs += $orbitDir }",
        "    } catch { }",
        "  }",
        "  if ($env:APPDATA) {",
        "    $orbitPinned = Join-Path $env:APPDATA 'Microsoft\\Internet Explorer\\Quick Launch\\User Pinned\\TaskBar'",
        "    if (Test-Path -LiteralPath $orbitPinned) { $orbitDirs += $orbitPinned }",
        "    $orbitPrograms = Join-Path $env:APPDATA 'Microsoft\\Windows\\Start Menu\\Programs'",
        "    if (Test-Path -LiteralPath $orbitPrograms) { $orbitDirs += $orbitPrograms }",
        "  }",
        "  if ($env:ProgramData) {",
        "    $orbitCommonPrograms = Join-Path $env:ProgramData 'Microsoft\\Windows\\Start Menu\\Programs'",
        "    if (Test-Path -LiteralPath $orbitCommonPrograms) { $orbitDirs += $orbitCommonPrograms }",
        "  }",
        "  $orbitDirs = @($orbitDirs | Where-Object { $_ } | Select-Object -Unique)",
        "  if ($orbitDirs.Count -gt 0) {",
        "    try { $orbitShell = New-Object -ComObject WScript.Shell } catch { $orbitShell = $null }",
        "    if ($orbitShell) {",
        "      foreach ($orbitDir in $orbitDirs) {",
        "        try { $orbitLinks = Get-ChildItem -LiteralPath $orbitDir -Filter '*.lnk' -Recurse -ErrorAction SilentlyContinue } catch { $orbitLinks = @() }",
        "        foreach ($orbitLink in $orbitLinks) {",
        "          try {",
        "            $orbitShortcut = $orbitShell.CreateShortcut($orbitLink.FullName)",
        "            $orbitOldTarget = [string]$orbitShortcut.TargetPath",
        "            if (-not $orbitOldTarget) { continue }",
        "            $orbitOldName = [IO.Path]::GetFileName($orbitOldTarget)",
        "            if ($orbitOldName -ine 'Global Exam Bot.exe' -and $orbitOldName -ine 'OrbitAutoPilot.exe') { continue }",
        "            if ($orbitOldTarget -ieq $orbitTarget) { continue }",
        "            try {",
        "              $orbitShortcut.TargetPath = $orbitTarget",
        "              $orbitShortcut.WorkingDirectory = $orbitTargetDir",
        "              $orbitShortcut.Save()",
        "            } catch { }",
        "            if (Test-Path -LiteralPath $orbitOldTarget) {",
        "              try { Remove-Item -LiteralPath $orbitOldTarget -Force -ErrorAction SilentlyContinue } catch { }",
        "              try { Remove-Item -LiteralPath ($orbitOldTarget + '.version') -Force -ErrorAction SilentlyContinue } catch { }",
        "              try {",
        "                $orbitOldDir = Split-Path -Path $orbitOldTarget -Parent",
        "                if ($orbitOldDir -and ($orbitOldDir -ne $orbitTargetDir) -and (Test-Path -LiteralPath $orbitOldDir)) {",
        "                  if (@(Get-ChildItem -LiteralPath $orbitOldDir -Force -ErrorAction SilentlyContinue).Count -eq 0) { Remove-Item -LiteralPath $orbitOldDir -Force -ErrorAction SilentlyContinue }",
        "                }",
        "              } catch { }",
        "            }",
        "          } catch { }",
        "        }",
        "      }",
        "    }",
        "  }",
    ]
    lines += _windows_start_menu_register_lines()
    lines.append("}")
    return lines


def build_windows_helper_script(
    source_exe,
    target_exe,
    parent_pid,
    relaunch=True,
    backup=True,
    workdir=None,
    expected_version="",
    result_path="",
    cleanup_roots=None,
    old_exe="",
):
    """PowerShell script that replaces the exe after the current process exits.

    The helper waits for the app PID and the one-file bootloader, swaps the
    exe, verifies it, removes old copies/rollback/staging files, records the
    result and starts the new exe. Any failure restores the previous exe and
    records a clear error for the restarted app.
    """
    source = _powershell_quote(source_exe)
    target = _powershell_quote(target_exe)
    previous = _powershell_quote(previous_app_path(target_exe))
    sidecar = _powershell_quote(str(target_exe) + ".version")
    previous_sidecar = _powershell_quote(previous_app_path(target_exe) + ".version")
    target_dir = _powershell_quote(ntpath.dirname(str(target_exe)) or ".")
    lines = ["$ErrorActionPreference = 'Stop'"]
    lines += _windows_reset_environment_lines()
    lines += _powershell_unlock_function()
    lines += [
        "function Get-OrbitFileHash {",
        "  param([string]$Path, [int]$Attempts = 20)",
        "  $lastError = ''",
        "  for ($attempt = 0; $attempt -lt $Attempts; $attempt++) {",
        "    try {",
        "      $stream = [System.IO.File]::Open($Path, [System.IO.FileMode]::Open, "
        "[System.IO.FileAccess]::Read, [System.IO.FileShare]::ReadWrite)",
        "      try {",
        "        $sha = [System.Security.Cryptography.SHA256]::Create()",
        "        $digest = $sha.ComputeHash($stream)",
        "      } finally { $stream.Close() }",
        "      return ([BitConverter]::ToString($digest)).Replace('-', '').ToLowerInvariant()",
        "    } catch {",
        "      $lastError = $_.Exception.Message",
        "      Start-Sleep -Milliseconds 250",
        "    }",
        "  }",
        "  throw \"cannot hash $Path : $lastError\"",
        "}",
    ]
    if result_path:
        lines += [
            "function Write-OrbitUpdateResult {",
            "  param([string]$Status, [string]$Detail = '')",
            "  $payload = @{",
            "    status = $Status",
            f"    version = {_powershell_quote(expected_version)}",
            f"    target = {_powershell_quote(target_exe)}",
            "    detail = $Detail",
            f"    download_url = {_powershell_quote(RELEASE_PAGE_URL)}",
            "    updated_at = [DateTimeOffset]::UtcNow.ToUnixTimeSeconds()",
            "  } | ConvertTo-Json -Compress",
            f"  try {{ Set-Content -LiteralPath {_powershell_quote(result_path)} "
            "-Value $payload -Encoding UTF8 -ErrorAction Stop } catch { }",
            "}",
        ]
    if cleanup_roots is None:
        root_dir = ntpath.dirname(str(target_exe)) or "."
        cleanup_roots = [root_dir]
        cleanup_roots.extend(windows_legacy_install_dirs())
    deduped_roots = []
    seen_roots = set()
    for root in cleanup_roots:
        if root and root not in seen_roots:
            seen_roots.add(root)
            deduped_roots.append(str(root))
    lines += _windows_cleanup_function_lines(
        target_exe, old_exe=old_exe, roots=deduped_roots
    )
    lines += _windows_launch_link_function_lines(target_exe)
    lines += [
        f"while (Get-Process -Id {int(parent_pid)} -ErrorAction SilentlyContinue) "
        "{ Start-Sleep -Milliseconds 250 }",
    ]
    lines += [
        f"Wait-OrbitFileUnlocked -Path {target} -Seconds 60",
    ]
    if old_exe:
        old_quoted = _powershell_quote(old_exe)
        lines += [
            f"Wait-OrbitFileUnlocked -Path {old_quoted} -Seconds 60",
        ]
    lines += [
        f"try {{ New-Item -ItemType Directory -Path {target_dir} -Force -ErrorAction SilentlyContinue | Out-Null }} catch {{ }}",
    ]
    if backup:
        lines += [
            f"if (Test-Path -LiteralPath {target}) {{",
            f"  try {{ Copy-Item -LiteralPath {target} -Destination {previous} "
            "-Force -ErrorAction Stop } catch { }",
            f"  if (Test-Path -LiteralPath {sidecar}) {{ try {{ Copy-Item -LiteralPath "
            f"{sidecar} -Destination {previous_sidecar} -Force -ErrorAction Stop }} catch {{ }} }}",
            f"  else {{ try {{ Remove-Item -LiteralPath {previous_sidecar} "
            "-Force -ErrorAction SilentlyContinue } catch { } }",
            "}",
        ]
    lines += [
        "$copied = $false",
        "$copyError = ''",
        "for ($attempt = 0; $attempt -lt 60 -and -not $copied; $attempt++) {",
        "  try {",
        f"    Copy-Item -LiteralPath {source} -Destination {target} -Force -ErrorAction Stop",
        "    $copied = $true",
        "  } catch { $copyError = $_.Exception.Message; Start-Sleep -Seconds 1 }",
        "}",
    ]
    lines += ["if (-not $copied) {"]
    if backup:
        lines += [
            f"  if (Test-Path -LiteralPath {previous}) {{",
            f"    try {{ Copy-Item -LiteralPath {previous} -Destination {target} "
            "-Force -ErrorAction Stop } catch { }",
            f"    if (Test-Path -LiteralPath {previous_sidecar}) {{ try {{ Copy-Item -LiteralPath "
            f"{previous_sidecar} -Destination {sidecar} -Force -ErrorAction Stop }} catch {{ }} }}",
            f"    else {{ try {{ Remove-Item -LiteralPath {sidecar} "
            "-Force -ErrorAction SilentlyContinue } catch { } }",
            "  }",
        ]
    lines.append("  Remove-OrbitObsolete")
    if result_path:
        lines.append(
            "  Write-OrbitUpdateResult 'failed' ('could not replace the installed file: ' + $copyError)"
        )
    if relaunch:
        lines.append(
            f"  try {{ Start-Process -FilePath {target} -WorkingDirectory {target_dir} -ErrorAction Stop }} catch {{ }}"
        )
    lines += ["  exit 1", "}"]
    lines += [
        "$verified = $false",
        "$verifyError = ''",
        "$expectedHash = ''",
        "$actualHash = ''",
        f"if ($copied -and (Test-Path -LiteralPath {target})) {{",
        "  try {",
        f"    $expectedHash = (Get-FileHash -LiteralPath {source} -Algorithm SHA256).Hash",
        f"    $actualHash = (Get-FileHash -LiteralPath {target} -Algorithm SHA256).Hash",
        "    $verified = ($expectedHash -eq $actualHash)",
        "    if (-not $verified) { $verifyError = 'the installed file does not match the download' }",
        "  } catch {",
        "    try {",
        f"      $expectedHash = Get-OrbitFileHash -Path {source}",
        f"      $actualHash = Get-OrbitFileHash -Path {target}",
        "      $verified = ($expectedHash -eq $actualHash)",
        "      if (-not $verified) { $verifyError = 'the installed file does not match the download' }",
        "    } catch {",
        "      $verifyError = 'hash check failed: ' + $_.Exception.Message",
        "      $verified = $false",
        "    }",
        "  }",
        "}",
    ]
    if expected_version:
        sidecar = _powershell_quote(target_exe + ".version")
        version_literal = _powershell_quote(expected_version)
        lines += [
            "if ($verified) {",
            "  try {",
            f"    Set-Content -LiteralPath {sidecar} -Value {version_literal} "
            "-Encoding ASCII -ErrorAction Stop",
            f"    $installedVersion = (Get-Content -LiteralPath {sidecar} "
            "-ErrorAction Stop | Select-Object -First 1).Trim()",
            f"    if ($installedVersion -ne {version_literal}) {{ $verified = $false; $verifyError = 'version check failed' }}",
            "  } catch { $verified = $false; $verifyError = 'version check failed: ' + $_.Exception.Message }",
            "}",
        ]
    lines += ["if (-not $verified) {"]
    if backup:
        lines += [
            f"  if (Test-Path -LiteralPath {previous}) {{",
            f"    try {{ Copy-Item -LiteralPath {previous} -Destination {target} "
            "-Force -ErrorAction Stop } catch { }",
            f"    if (Test-Path -LiteralPath {previous_sidecar}) {{ try {{ Copy-Item -LiteralPath "
            f"{previous_sidecar} -Destination {sidecar} -Force -ErrorAction Stop }} catch {{ }} }}",
            f"    else {{ try {{ Remove-Item -LiteralPath {sidecar} "
            "-Force -ErrorAction SilentlyContinue } catch { } }",
            "  }",
        ]
    lines.append("  Remove-OrbitObsolete")
    if result_path:
        lines.append("  Write-OrbitUpdateResult 'failed' $verifyError")
    if relaunch:
        lines.append(
            f"  try {{ Start-Process -FilePath {target} -WorkingDirectory {target_dir} -ErrorAction Stop }} catch {{ }}"
        )
    lines += ["  exit 1", "}"]
    if result_path:
        lines.append("Write-OrbitUpdateResult 'success'")
    if relaunch:
        lines.append("Repair-OrbitLaunchLinks")
        lines += [
            "$newProcess = $null",
            "try {",
            f"  $newProcess = Start-Process -FilePath {target} -WorkingDirectory {target_dir} -PassThru -ErrorAction Stop",
            "} catch {",
        ]
        if backup:
            lines += [
                f"  if (Test-Path -LiteralPath {previous}) {{",
                f"    try {{ Copy-Item -LiteralPath {previous} -Destination {target} "
                "-Force -ErrorAction Stop } catch { }",
                f"    if (Test-Path -LiteralPath {previous_sidecar}) {{ try {{ Copy-Item -LiteralPath "
                f"{previous_sidecar} -Destination {sidecar} -Force -ErrorAction Stop }} catch {{ }} }}",
                f"    else {{ try {{ Remove-Item -LiteralPath {sidecar} "
                "-Force -ErrorAction SilentlyContinue } catch { } }",
                "  }",
            ]
        lines.append("  Remove-OrbitObsolete")
        if result_path:
            lines.append(
                "  Write-OrbitUpdateResult 'failed' ('could not start the new version: ' + $_.Exception.Message)"
            )
        lines += [
            f"  try {{ Start-Process -FilePath {target} -WorkingDirectory {target_dir} -ErrorAction Stop }} catch {{ }}",
            "  exit 1",
            "}",
        ]
        if backup:
            lines += [
                "$startupFailed = $false",
                "$startupDetail = ''",
                "if ($null -eq $newProcess) {",
                "  $startupFailed = $true",
                "  $startupDetail = 'the new version did not start'",
                "} else {",
                "  try {",
                "    if ($newProcess.WaitForExit(5000)) {",
                "      if ($newProcess.ExitCode -ne 0) {",
                "        $startupFailed = $true",
                "        $startupDetail = 'the new version exited during startup (code ' + $newProcess.ExitCode + ')'",
                "      }",
                "    }",
                "  } catch { }",
                "}",
                "if ($startupFailed) {",
                f"  if (Test-Path -LiteralPath {previous}) {{",
                f"    try {{ Copy-Item -LiteralPath {previous} -Destination {target} "
                "-Force -ErrorAction Stop } catch { }",
                f"    if (Test-Path -LiteralPath {previous_sidecar}) {{ try {{ Copy-Item -LiteralPath "
                f"{previous_sidecar} -Destination {sidecar} -Force -ErrorAction Stop }} catch {{ }} }}",
                f"    else {{ try {{ Remove-Item -LiteralPath {sidecar} "
                "-Force -ErrorAction SilentlyContinue } catch { } }",
                "  }",
                "  Remove-OrbitObsolete",
            ]
            if result_path:
                lines.append("  Write-OrbitUpdateResult 'failed' $startupDetail")
            lines += [
                f"  try {{ Start-Process -FilePath {target} -WorkingDirectory {target_dir} -ErrorAction Stop }} catch {{ }}",
                "  exit 1",
                "}",
            ]
    lines.append("Remove-OrbitObsolete")
    if workdir:
        lines.append(
            "Remove-Item -LiteralPath "
            + _powershell_quote(workdir)
            + " -Recurse -Force -ErrorAction SilentlyContinue"
        )
    return "\r\n".join(lines) + "\r\n"


def build_windows_relocation_script(
    source_exe, target_exe, parent_pid, cleanup_roots=None, workdir=None
):
    """PowerShell helper that removes a manually extracted copy after exit."""
    target = _powershell_quote(target_exe)
    target_dir = _powershell_quote(ntpath.dirname(str(target_exe)) or ".")
    if cleanup_roots is None:
        cleanup_roots = [ntpath.dirname(str(target_exe)) or "."]
        cleanup_roots.extend(windows_legacy_install_dirs())
        source_dir = ntpath.dirname(str(source_exe))
        if source_dir:
            cleanup_roots.append(source_dir)
    roots = []
    for root in cleanup_roots:
        if root and root not in roots:
            roots.append(str(root))
    lines = ["$ErrorActionPreference = 'Continue'"]
    lines += _windows_reset_environment_lines()
    lines += _powershell_unlock_function()
    lines += _windows_cleanup_function_lines(
        target_exe, old_exe=source_exe, roots=roots
    )
    lines += _windows_launch_link_function_lines(target_exe)
    lines += [
        f"while (Get-Process -Id {int(parent_pid)} -ErrorAction SilentlyContinue) "
        "{ Start-Sleep -Milliseconds 250 }",
        f"Wait-OrbitFileUnlocked -Path {_powershell_quote(source_exe)} -Seconds 60",
        "Remove-OrbitObsolete",
        "Repair-OrbitLaunchLinks",
        f"Start-Process -FilePath {target} -WorkingDirectory {target_dir} -ErrorAction SilentlyContinue",
    ]
    if workdir:
        lines.append(
            "Remove-Item -LiteralPath "
            + _powershell_quote(workdir)
            + " -Recurse -Force -ErrorAction SilentlyContinue"
        )
    return "\r\n".join(lines) + "\r\n"


def relocate_windows_install(
    executable=None,
    environ=None,
    spawn=None,
    workdir=None,
    parent_pid=None,
):
    """Move a manually extracted exe over the old install; True if relaunching."""
    source = os.path.realpath(executable or running_executable())
    target = os.path.join(windows_install_dir(environ), APP_EXE_NAME)
    canonical_key = os.path.normcase(os.path.abspath(target))
    source_key = os.path.normcase(os.path.abspath(source))
    if source_key == canonical_key:
        cleanup_windows_installs(
            keep=[target, target + ".version"],
            environ=environ,
            extra_dirs=[os.path.dirname(source)],
            protect=[source, source + ".version"],
        )
        if os.path.isfile(source) and is_windows_platform():
            workdir = workdir or tempfile.mkdtemp(prefix="orbit-install-")
            os.makedirs(workdir, exist_ok=True)
            script = "\r\n".join(
                ["$ErrorActionPreference = 'Continue'"]
                + _windows_launch_link_function_lines(target)
                + ["Repair-OrbitLaunchLinks"]
            ) + "\r\n"
            path = write_windows_helper(script, workdir=workdir)
            try:
                _spawn_windows_helper(path, spawn or subprocess.Popen, environ=environ)
            except OSError:
                pass
        return False
    if not os.path.isfile(source):
        return False
    if not windows_install_exists(environ=environ):
        cleanup_windows_installs(
            keep=[source, source + ".version"],
            environ=environ,
            extra_dirs=[os.path.dirname(source)],
            protect=[source, source + ".version"],
        )
        return False
    try:
        installed = copy_running_exe_to_install(
            source_exe=source, environ=environ
        )
    except OSError:
        return False
    workdir = workdir or tempfile.mkdtemp(prefix="orbit-install-")
    os.makedirs(workdir, exist_ok=True)
    cleanup_roots = [
        os.path.dirname(installed),
        os.path.dirname(source),
    ] + windows_legacy_install_dirs(environ)
    script = build_windows_relocation_script(
        source,
        installed,
        os.getpid() if parent_pid is None else parent_pid,
        cleanup_roots=cleanup_roots,
        workdir=workdir,
    )
    path = write_windows_helper(script, workdir=workdir)
    try:
        _spawn_windows_helper(path, spawn or subprocess.Popen, environ=environ)
    except OSError:
        return False
    return True


def build_windows_uninstall_script(target_exe, parent_pid, workdir=None):
    """PowerShell helper that removes the shortcut, registry entry and install folder."""
    target = _powershell_quote(target_exe)
    target_dir = _powershell_quote(ntpath.dirname(str(target_exe)) or ".")
    folder = _powershell_quote(WINDOWS_START_MENU_FOLDER)
    shortcut = _powershell_quote(WINDOWS_START_MENU_SHORTCUT)
    uninstall_key = _powershell_quote(WINDOWS_UNINSTALL_KEY)
    lines = [
        "$ErrorActionPreference = 'SilentlyContinue'",
        f"  $orbitTarget = {target}",
        f"  $orbitTargetDir = {target_dir}",
        f"while (Get-Process -Id {int(parent_pid)} -ErrorAction SilentlyContinue) {{ Start-Sleep -Milliseconds 250 }}",
        "Start-Sleep -Milliseconds 500",
        f"  $orbitPrograms = Join-Path $env:APPDATA {folder}",
        f"  $orbitShortcutPath = Join-Path $orbitPrograms {shortcut}",
        "Remove-Item -LiteralPath $orbitShortcutPath -Force",
        f"  $orbitUninstallKey = {uninstall_key}",
        "if (Test-Path -LiteralPath $orbitUninstallKey) { Remove-Item -LiteralPath $orbitUninstallKey -Recurse -Force }",
        "$orbitRunKey = 'HKCU:\\Software\\Microsoft\\Windows\\CurrentVersion\\Run'",
        "$orbitRun = (Get-ItemProperty -Path $orbitRunKey -Name 'OrbitAutoPilot' -ErrorAction SilentlyContinue).OrbitAutoPilot",
        "if ($orbitRun -and ($orbitRun -like ('*' + $orbitTarget + '*'))) { Remove-ItemProperty -Path $orbitRunKey -Name 'OrbitAutoPilot' }",
        "for ($attempt = 0; $attempt -lt 40; $attempt++) {",
        "  if (-not (Test-Path -LiteralPath $orbitTargetDir)) { break }",
        "  try { Remove-Item -LiteralPath $orbitTargetDir -Recurse -Force -ErrorAction Stop } catch { Start-Sleep -Milliseconds 500 }",
        "}",
    ]
    if workdir:
        lines.append(
            "Remove-Item -LiteralPath "
            + _powershell_quote(workdir)
            + " -Recurse -Force -ErrorAction SilentlyContinue"
        )
    return "\r\n".join(lines) + "\r\n"


def uninstall_windows(
    executable=None,
    environ=None,
    spawn=None,
    parent_pid=None,
    workdir=None,
    is_windows=None,
):
    """Remove the Windows install after the app exits; True when started."""
    is_windows = is_windows_platform() if is_windows is None else bool(is_windows)
    if not is_windows:
        return False
    target = os.path.realpath(executable or running_executable())
    workdir = workdir or tempfile.mkdtemp(prefix="orbit-uninstall-")
    os.makedirs(workdir, exist_ok=True)
    script = build_windows_uninstall_script(
        target,
        os.getpid() if parent_pid is None else parent_pid,
        workdir=workdir,
    )
    path = write_windows_helper(script, workdir=workdir)
    try:
        _spawn_windows_helper(path, spawn or subprocess.Popen, environ=environ)
    except OSError:
        return False
    return True


def write_windows_helper(script, workdir=None):
    directory = workdir or tempfile.mkdtemp(prefix="orbit-update-")
    os.makedirs(directory, exist_ok=True)
    path = os.path.join(directory, "apply-update.ps1")
    with open(path, "w", encoding="utf-8-sig") as handle:
        handle.write(script)
    return path


def build_windows_rollback_script(backup_exe, target_exe, parent_pid, relaunch=True):
    """PowerShell script that restores the saved previous exe and version sidecar."""
    backup = _powershell_quote(backup_exe)
    target = _powershell_quote(target_exe)
    backup_sidecar = _powershell_quote(str(backup_exe) + ".version")
    target_sidecar = _powershell_quote(str(target_exe) + ".version")
    lines = ["$ErrorActionPreference = 'Stop'"]
    lines += _windows_reset_environment_lines()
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
    lines += [
        f"if (Test-Path -LiteralPath {backup_sidecar}) {{",
        f"  try {{ Copy-Item -LiteralPath {backup_sidecar} -Destination {target_sidecar} "
        "-Force -ErrorAction Stop } catch { }",
        "} else {",
        f"  try {{ Remove-Item -LiteralPath {target_sidecar} -Force -ErrorAction SilentlyContinue }} catch {{ }}",
        "}",
    ]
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
                    if name.lower() in _EXE_NAMES_LOWER:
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


def _windows_helper_command(path):
    """PowerShell command line that never opens a console window."""
    return [
        "powershell",
        "-NoProfile",
        "-NonInteractive",
        "-WindowStyle",
        "Hidden",
        "-ExecutionPolicy",
        "Bypass",
        "-File",
        path,
    ]


def _spawn_windows_helper(path, spawn, environ=None):
    """Start PowerShell fully hidden with no inherited console handles."""
    return spawn(
        _windows_helper_command(path),
        close_fds=True,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        env=windows_relaunch_environment(environ),
        **proc.detached_kwargs(is_windows=True),
    )


def apply_update(
    staged_app,
    target_app,
    parent_pid=None,
    workdir=None,
    spawn=subprocess.Popen,
    is_windows=None,
    expected_version="",
    result_path="",
    old_exe="",
):
    """Spawn the detached helper that swaps the app and relaunches it."""
    parent_pid = os.getpid() if parent_pid is None else parent_pid
    is_windows = is_windows_platform() if is_windows is None else bool(is_windows)
    target_dir = os.path.dirname(os.path.normpath(str(target_app)))
    if target_dir:
        try:
            os.makedirs(target_dir, exist_ok=True)
        except OSError:
            pass
    if is_windows:
        script = build_windows_helper_script(
            staged_app,
            target_app,
            parent_pid,
            workdir=workdir,
            expected_version=expected_version,
            result_path=result_path,
            old_exe=old_exe,
        )
        path = write_windows_helper(script, workdir=workdir)
        try:
            process = _spawn_windows_helper(path, spawn)
        except OSError as exc:
            raise UpdateError(
                f"impossible de lancer le programme d'installation: {exc}",
                kind="install",
            ) from exc
        return path, process
    script = build_helper_script(
        staged_app,
        target_app,
        parent_pid,
        workdir=workdir,
        expected_version=expected_version,
        result_path=result_path,
    )
    path = write_helper(script, workdir=workdir)
    try:
        process = spawn(
            ["/bin/sh", path],
            start_new_session=True,
            close_fds=True,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            **proc.detached_kwargs(is_windows=False),
        )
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
        f"if ! rm -rf {target} || ! ditto {backup} {target}; then",
    ]
    if relaunch:
        lines.append(f"  open {target} >/dev/null 2>&1 || true")
    lines += [
        "  exit 1",
        "fi",
        f"xattr -dr {QUARANTINE_ATTR} {target} || true",
    ]
    if relaunch:
        lines += [
            f"if ! open {target}; then",
            "  exit 1",
            "fi",
        ]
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
        try:
            process = _spawn_windows_helper(path, spawn)
        except OSError as exc:
            raise UpdateError(
                f"impossible de lancer le programme d'installation: {exc}", kind="install"
            ) from exc
        return path, process
    script = build_rollback_script(backup, target, parent_pid)
    path = write_helper(script, workdir=workdir)
    try:
        process = spawn(
            ["/bin/sh", path],
            start_new_session=True,
            close_fds=True,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            **proc.detached_kwargs(is_windows=False),
        )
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
    manifest_urls=None,
    result_path=None,
    on_step=None,
):
    """Download, verify, stage and hand off the channel release.

    The staged build's own version is checked before the helper starts; the
    helper verifies the replaced file after the swap and records the result for
    the app that starts next.
    """
    is_windows = is_windows_platform() if is_windows is None else bool(is_windows)
    manifest = resolve_manifest(
        manifest_url,
        manifest_urls=manifest_urls,
        opener=opener,
        channel=channel,
        is_windows=is_windows,
    )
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

    def _step(step, **details):
        if on_step is None:
            return
        try:
            on_step(step, **details)
        except Exception:
            pass

    download(url, archive, opener=opener, progress=progress)
    verify_checksum(archive, digest)
    _step("verified", version=release.get("version", ""), name=filename)
    # Let stage_archive detect the host when possible; callers may not accept
    # extra keywords, so only pass the Windows flag when it is needed.
    if is_windows:
        staged = stage_archive(archive, workdir, runner=runner, is_windows=True)
    else:
        staged = stage_archive(archive, workdir, runner=runner)
    verify_staged_version(staged, release.get("version", ""), is_windows=is_windows)
    target = target_app or update_target_path(is_windows=is_windows)
    old_running = running_app_path(is_windows=is_windows)
    old_exe = ""
    if is_windows and old_running:
        if os.path.normcase(os.path.abspath(old_running)) != os.path.normcase(
            os.path.abspath(target)
        ):
            old_exe = old_running
    if result_path:
        write_update_result(
            result_path,
            "pending",
            release.get("version", ""),
            target=target,
        )
    try:
        helper_path, _process = apply_update(
            staged,
            target,
            parent_pid=parent_pid,
            workdir=workdir,
            spawn=spawn,
            is_windows=is_windows,
            expected_version=release.get("version", ""),
            result_path=result_path or "",
            old_exe=old_exe,
        )
    except Exception:
        if result_path:
            clear_update_result(result_path)
        raise
    _step("helper_started", version=release.get("version", ""), helper=str(helper_path))
    applied = dict(release)
    applied.update(
        {
            "target": target,
            "staged": staged,
            "workdir": workdir,
            "helper": helper_path,
            "download_url": RELEASE_PAGE_URL,
        }
    )
    return applied


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    url = default_manifest_url()
    if "--manifest" in argv:
        url = argv[argv.index("--manifest") + 1]
    try:
        manifest = run(url, result_path=config.UPDATE_RESULT_PATH)
    except (UpdateError, IndexError) as exc:
        config.emit(i18n.t("update.cli_failed", error=exc))
        return 1
    config.emit(i18n.t("update.cli_ready", version=manifest["version"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
