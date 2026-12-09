"""Self-contained updater for the macOS .app bundle.

Contract (see CONTRACTS.md): the release publishes a JSON manifest with a single
``macos_url`` and the artifact's ``sha256``. The updater downloads that URL,
refuses anything whose digest does not match, stages the bundle in a temporary
directory and hands the replacement of the installed ``.app`` to a detached
``/tmp`` helper so a running bundle can replace itself.
"""

import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

from .orbit import config, net

APP_BUNDLE_NAME = "OrbitAutoPilot"
SYSTEM_APPLICATIONS = "/Applications"
QUARANTINE_ATTR = "com.apple.quarantine"
MANIFEST_URL = os.environ.get(
    "ORBIT_MANIFEST_URL",
    "https://github.com/adrien-h-hub/global-exam-mac/releases/latest/download/manifest.json",
)

_VERSION_RE = re.compile(r"^\d+(\.\d+)*([.-][0-9A-Za-z]+)*$")
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


class UpdateError(Exception):
    """Raised when a manifest, download or install step cannot be trusted."""


def version_key(value):
    numbers = re.findall(r"\d+", str(value) or "")
    return tuple(int(part) for part in numbers) if numbers else (0,)


def is_newer(remote, local):
    return version_key(remote) > version_key(local)


def parse_manifest(raw):
    """Validate the release manifest; returns a normalised dict."""
    if isinstance(raw, (bytes, bytearray)):
        raw = raw.decode("utf-8")
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError as exc:
            raise UpdateError(f"manifest JSON invalide: {exc}") from exc
    if not isinstance(raw, dict):
        raise UpdateError("manifest invalide: objet JSON attendu.")

    version = str(raw.get("version") or "").strip()
    if not _VERSION_RE.match(version):
        raise UpdateError("manifest invalide: 'version' manquante ou mal formée.")

    url = str(raw.get("macos_url") or "").strip()
    if not url.lower().startswith("https://"):
        raise UpdateError("manifest invalide: 'macos_url' doit être une URL https.")

    digest = str(raw.get("sha256") or "").strip().lower()
    if not _SHA256_RE.match(digest):
        raise UpdateError("manifest invalide: 'sha256' doit être un condensat hexadécimal de 64 caractères.")

    return {
        "version": version,
        "macos_url": url,
        "sha256": digest,
        "notes": str(raw.get("notes") or ""),
        "min_macos": str(raw.get("min_macos") or ""),
    }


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
        raise UpdateError(f"condensat invalide pour {os.path.basename(path)} (attendu {expected}, obtenu {actual}).")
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
        raise UpdateError(f"téléchargement impossible: {net.describe_error(exc)}") from exc
    return destination


def current_version():
    return config.CURRENT_VERSION


def check_for_update(
    manifest_url=MANIFEST_URL,
    opener=urllib.request.urlopen,
    current=None,
    attempts=3,
    sleep=time.sleep,
):
    """Return the published manifest when it is newer, else ``None``.

    Raising :class:`UpdateError` for a network/format failure lets the UI say
    "could not check" instead of claiming the app is up to date.
    """
    manifest = fetch_manifest(manifest_url, opener=opener, attempts=attempts, sleep=sleep)
    local = current_version() if current is None else current
    return manifest if is_newer(manifest["version"], local) else None


def install_dir_candidates(home=None):
    home = os.path.expanduser("~") if home is None else home
    return [SYSTEM_APPLICATIONS, os.path.join(home, "Applications")]


def choose_install_dir(candidates=None, isdir=os.path.isdir, iswritable=os.access):
    """``/Applications`` when usable, otherwise the per-user Applications folder."""
    for directory in candidates if candidates is not None else install_dir_candidates():
        if isdir(directory) and iswritable(directory, os.W_OK):
            return directory
    return None


def installed_app_path(base_dir=None):
    base_dir = base_dir or choose_install_dir() or os.path.join(os.path.expanduser("~"), "Applications")
    return os.path.join(base_dir, f"{APP_BUNDLE_NAME}.app")


def build_helper_script(source_app, target_app, parent_pid, quarantine=True, workdir=None, relaunch=True):
    """Shell script that replaces the bundle once the current process exits.

    ``relaunch=False`` is for headless verification (a runner has no GUI session
    to open the replaced bundle in); production always relaunches.
    """
    lines = [
        "#!/bin/sh",
        "set -eu",
        f"while kill -0 {int(parent_pid)} 2>/dev/null; do sleep 1; done",
        "sleep 1",
        f'rm -rf "{target_app}"',
        f'ditto "{source_app}" "{target_app}"',
    ]
    if quarantine:
        lines.append(f'xattr -dr {QUARANTINE_ATTR} "{target_app}" || true')
    if relaunch:
        lines.append(f'open "{target_app}"')
    if workdir:
        lines.append(f'rm -rf "{workdir}"')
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


def stage_archive(archive_path, workdir, runner=subprocess.run):
    """Extract a .dmg or .zip release and return the staged .app path."""
    os.makedirs(workdir, exist_ok=True)
    lower = archive_path.lower()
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
            raise UpdateError(f"montage du DMG impossible: {(attach.stderr or '').strip()[:200]}")
        try:
            bundles = [name for name in os.listdir(mount) if name.endswith(".app")]
            if not bundles:
                raise UpdateError("le DMG ne contient aucune application.")
            source = os.path.join(mount, bundles[0])
            staged = os.path.join(workdir, bundles[0])
            copy = runner(["ditto", source, staged], capture_output=True, text=True, check=False)
            if getattr(copy, "returncode", 1) != 0:
                raise UpdateError(f"copie de l'application impossible: {(copy.stderr or '').strip()[:200]}")
        finally:
            runner(["hdiutil", "detach", mount, "-quiet"], capture_output=True, text=True, check=False)
        return staged

    extract = runner(
        ["ditto", "-x", "-k", archive_path, workdir], capture_output=True, text=True, check=False
    )
    if getattr(extract, "returncode", 1) != 0:
        raise UpdateError(f"extraction de l'archive impossible: {(extract.stderr or '').strip()[:200]}")
    for name in os.listdir(workdir):
        if name.endswith(".app"):
            return os.path.join(workdir, name)
    raise UpdateError("l'archive ne contient aucune application.")


def apply_update(staged_app, target_app, parent_pid=None, workdir=None, spawn=subprocess.Popen):
    """Spawn the detached helper that swaps the bundle and relaunches it."""
    parent_pid = os.getpid() if parent_pid is None else parent_pid
    script = build_helper_script(staged_app, target_app, parent_pid, workdir=workdir)
    path = write_helper(script, workdir=workdir)
    process = spawn(["/bin/sh", path], start_new_session=True, close_fds=True)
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
):
    """Download, verify and apply an update. Returns the manifest that was applied."""
    manifest = fetch_manifest(manifest_url, opener=opener)
    if not force and not is_newer(manifest["version"], current_version()):
        raise UpdateError(
            f"aucune mise à jour disponible (installée {current_version()}, publiée {manifest['version']})."
        )

    workdir = workdir or tempfile.mkdtemp(prefix="orbit-update-")
    # A caller-supplied staging directory may not exist yet; the download writes
    # into it before stage_archive() gets a chance to create its subdirectories.
    os.makedirs(workdir, exist_ok=True)
    archive = os.path.join(workdir, os.path.basename(manifest["macos_url"].split("?")[0]) or "update.dmg")
    download(manifest["macos_url"], archive, opener=opener, progress=progress)
    verify_checksum(archive, manifest["sha256"])
    staged = stage_archive(archive, workdir, runner=runner)
    target = target_app or installed_app_path()
    apply_update(staged, target, parent_pid=parent_pid, workdir=workdir, spawn=spawn)
    return manifest


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    url = MANIFEST_URL
    if "--manifest" in argv:
        url = argv[argv.index("--manifest") + 1]
    try:
        manifest = run(url)
    except (UpdateError, IndexError) as exc:
        config.emit(f"[!] Mise à jour impossible: {exc}")
        return 1
    config.emit(f"Mise à jour {manifest['version']} prête; l'application va redémarrer.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
