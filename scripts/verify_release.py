"""Verify a published release: manifest, both assets, checksums and latest link."""

import argparse
import hashlib
import json
import os
import sys
import time
import urllib.request

DEFAULT_REPOSITORY = "adrien-h-hub/global-exam-mac"
DEFAULT_TIMEOUT = 120
USER_AGENT = "GlobalExamBot-release-verifier"


def _open(url, opener=None, timeout=DEFAULT_TIMEOUT):
    opener = opener or urllib.request.urlopen
    request = urllib.request.Request(
        url, headers={"User-Agent": USER_AGENT, "Cache-Control": "no-cache"}
    )
    return opener(request, timeout=float(timeout))


def fetch_json(url, opener=None, timeout=DEFAULT_TIMEOUT):
    with _open(url, opener=opener, timeout=timeout) as response:
        data = response.read()
    return json.loads(data.decode("utf-8"))


def sha256_url(url, opener=None, timeout=DEFAULT_TIMEOUT, chunk_size=1024 * 1024):
    digest = hashlib.sha256()
    size = 0
    with _open(url, opener=opener, timeout=timeout) as response:
        while True:
            chunk = response.read(int(chunk_size))
            if not chunk:
                break
            digest.update(chunk)
            size += len(chunk)
    return digest.hexdigest(), size


def _release_urls(repository, tag):
    base = f"https://github.com/{repository}/releases/download/{tag}"
    return (
        base + "/manifest.json",
        f"https://github.com/{repository}/releases/latest/download/manifest.json",
    )


def verify_release(
    version,
    tag,
    repository=DEFAULT_REPOSITORY,
    *,
    opener=None,
    timeout=DEFAULT_TIMEOUT,
    latest_attempts=5,
    latest_wait=3.0,
    sleep=time.sleep,
):
    """Return ``{"ok", "errors", "checks"}`` for one published release."""
    errors = []
    checks = {}
    manifest_url, latest_url = _release_urls(repository, tag)
    version = str(version or "").strip()
    tag = str(tag or "").strip()
    if not version or tag != "v" + version:
        errors.append(f"tag {tag or '(missing)'} does not match version {version or '(missing)'}")

    manifest = None
    try:
        manifest = fetch_json(manifest_url, opener=opener, timeout=timeout)
    except Exception as exc:
        errors.append(f"manifest download failed: {exc.__class__.__name__}: {exc}")
    if not isinstance(manifest, dict):
        if manifest is not None:
            errors.append("manifest is not a JSON object")
        return {"ok": False, "errors": errors, "checks": checks}

    checks["manifest_url"] = manifest_url
    if str(manifest.get("version") or "") != version:
        errors.append(
            f"manifest version {manifest.get('version')!r} does not match {version!r}"
        )
    else:
        checks["version"] = version

    assets = (
        (
            "windows",
            "windows_url",
            "windows_sha256",
            f"Global-Exam-Bot-{version}-windows-x64.zip",
        ),
        ("macos", "macos_url", "sha256", f"Global-Exam-Bot-{version}-macOS.dmg"),
    )
    for platform_name, url_key, sha_key, name in assets:
        asset_url = str(manifest.get(url_key) or "").strip()
        expected_sha = str(manifest.get(sha_key) or "").strip().lower()
        if not asset_url:
            errors.append(f"{platform_name} asset URL is missing from manifest")
            continue
        basename = os.path.basename(asset_url.split("?", 1)[0])
        if basename != name:
            errors.append(
                f"{platform_name} asset name {basename!r} does not match {name!r}"
            )
        if len(expected_sha) != 64:
            errors.append(f"{platform_name} SHA-256 is missing or malformed")
            continue
        try:
            actual_sha, size = sha256_url(
                asset_url, opener=opener, timeout=timeout
            )
        except Exception as exc:
            errors.append(
                f"{platform_name} download failed: {exc.__class__.__name__}: {exc}"
            )
            continue
        if actual_sha != expected_sha:
            errors.append(
                f"{platform_name} SHA-256 mismatch: manifest={expected_sha} actual={actual_sha}"
            )
        else:
            checks[platform_name] = {"bytes": size, "sha256": actual_sha}

    attempts = max(1, int(latest_attempts))
    latest = None
    for attempt in range(attempts):
        try:
            latest = fetch_json(latest_url, opener=opener, timeout=timeout)
        except Exception as exc:
            latest = {"_error": f"{exc.__class__.__name__}: {exc}"}
        if isinstance(latest, dict) and str(latest.get("version") or "") == version:
            checks["latest"] = version
            break
        if attempt + 1 < attempts:
            sleep(float(latest_wait))
    if not isinstance(latest, dict) or str(latest.get("version") or "") != version:
        detail = (
            latest.get("_error")
            if isinstance(latest, dict) and latest.get("_error")
            else repr(latest.get("version") if isinstance(latest, dict) else latest)
        )
        errors.append(f"latest manifest is not version {version}: {detail}")
    return {"ok": not errors, "errors": errors, "checks": checks}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", required=True)
    parser.add_argument("--tag", required=True)
    parser.add_argument("--repository", default=DEFAULT_REPOSITORY)
    parser.add_argument("--latest-attempts", type=int, default=5)
    parser.add_argument("--latest-wait", type=float, default=3.0)
    args = parser.parse_args(argv)
    report = verify_release(
        args.version,
        args.tag,
        repository=args.repository,
        latest_attempts=args.latest_attempts,
        latest_wait=args.latest_wait,
    )
    print(json.dumps(report, indent=2, sort_keys=True))
    if not report["ok"]:
        for error in report["errors"]:
            print(f"RELEASE VERIFY FAILED: {error}", file=sys.stderr)
        return 1
    print("RELEASE VERIFY PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
