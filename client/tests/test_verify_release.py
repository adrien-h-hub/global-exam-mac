"""Tests for post-release verification: assets, checksums and latest link."""

import hashlib
import io
import json
from pathlib import Path

from scripts import verify_release

ROOT = Path(__file__).resolve().parents[2]
REPOSITORY = "adrien-h-hub/global-exam-mac"
VERSION = "9.8.7"
TAG = "v9.8.7"
WINDOWS_BYTES = b"windows-release-bytes"
MAC_BYTES = b"macos-release-bytes"


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _manifest(version=VERSION, mac=True):
    base = f"https://github.com/{REPOSITORY}/releases/download/{TAG}"
    data = {
        "version": version,
        "macos_url": f"{base}/Global-Exam-Bot-{VERSION}-macOS.dmg" if mac else "",
        "sha256": _sha(MAC_BYTES) if mac else "",
        "windows_url": f"{base}/Global-Exam-Bot-{VERSION}-windows-x64.zip",
        "windows_sha256": _sha(WINDOWS_BYTES),
        "min_macos": "11.0",
        "min_windows": "10",
        "signed": False,
        "notarized": False,
        "notes": "notes",
    }
    return data


def _opener(manifest, *, latest=None, fail=()):
    base = f"https://github.com/{REPOSITORY}/releases/download/{TAG}"
    urls = {
        base + "/manifest.json": json.dumps(manifest).encode("utf-8"),
        base + f"/Global-Exam-Bot-{VERSION}-windows-x64.zip": WINDOWS_BYTES,
        base + f"/Global-Exam-Bot-{VERSION}-macOS.dmg": MAC_BYTES,
        f"https://github.com/{REPOSITORY}/releases/latest/download/manifest.json": json.dumps(
            latest if latest is not None else manifest
        ).encode("utf-8"),
    }

    def opener(request, timeout=0):
        url = getattr(request, "full_url", str(request))
        if any(marker in url for marker in fail):
            raise OSError("network down")
        if url not in urls:
            raise OSError("404 for " + url)
        return io.BytesIO(urls[url])

    return opener


def test_verify_release_passes_for_matching_manifest_and_assets():
    report = verify_release.verify_release(
        VERSION,
        TAG,
        REPOSITORY,
        opener=_opener(_manifest()),
        latest_attempts=1,
        latest_wait=0,
    )
    assert report["ok"] is True
    assert report["errors"] == []
    assert report["checks"]["version"] == VERSION
    assert report["checks"]["windows"]["bytes"] == len(WINDOWS_BYTES)
    assert report["checks"]["macos"]["bytes"] == len(MAC_BYTES)
    assert report["checks"]["latest"] == VERSION


def test_verify_release_fails_on_bad_checksum():
    manifest = _manifest()
    manifest["windows_sha256"] = "0" * 64
    report = verify_release.verify_release(
        VERSION,
        TAG,
        REPOSITORY,
        opener=_opener(manifest),
        latest_attempts=1,
    )
    assert report["ok"] is False
    assert any("windows SHA-256 mismatch" in error for error in report["errors"])


def test_verify_release_fails_on_missing_macos_asset():
    report = verify_release.verify_release(
        VERSION,
        TAG,
        REPOSITORY,
        opener=_opener(_manifest(mac=False)),
        latest_attempts=1,
    )
    assert report["ok"] is False
    assert any("macos asset URL is missing" in error for error in report["errors"])


def test_verify_release_fails_on_tag_version_mismatch():
    report = verify_release.verify_release(
        "9.8.8",
        TAG,
        REPOSITORY,
        opener=_opener(_manifest()),
        latest_attempts=1,
    )
    assert report["ok"] is False
    assert any("does not match version" in error for error in report["errors"])


def test_verify_release_retries_stale_latest_manifest_and_fails():
    stale = _manifest(version="9.8.6")
    report = verify_release.verify_release(
        VERSION,
        TAG,
        REPOSITORY,
        opener=_opener(_manifest(), latest=stale),
        latest_attempts=2,
        latest_wait=0,
        sleep=lambda _seconds: None,
    )
    assert report["ok"] is False
    assert any("latest manifest is not version 9.8.7" in error for error in report["errors"])


def test_verify_release_reports_manifest_download_error():
    report = verify_release.verify_release(
        VERSION,
        TAG,
        REPOSITORY,
        opener=_opener(_manifest(), fail=("manifest.json",)),
        latest_attempts=1,
    )
    assert report["ok"] is False
    assert any("manifest download failed" in error for error in report["errors"])


def test_verify_release_reports_asset_download_error():
    report = verify_release.verify_release(
        VERSION,
        TAG,
        REPOSITORY,
        opener=_opener(_manifest(), fail=("macOS.dmg",)),
        latest_attempts=1,
    )
    assert report["ok"] is False
    assert any("macos download failed" in error for error in report["errors"])
    assert "windows" in report["checks"]


def test_release_workflow_runs_browser_and_real_ui_tests_and_verifies_release():
    workflow = (ROOT / ".github" / "workflows" / "build-releases.yml").read_text(
        encoding="utf-8"
    )
    assert "xvfb-run -a python -m pytest client/tests/test_cadran_ui_real.py -q" in workflow
    assert "python -m pytest client/tests -q" in workflow
    assert "python3-tk xvfb" in workflow
    assert "verify-release:" in workflow
    assert "scripts/verify_release.py" in workflow
    verify_block = workflow.split("verify-release:", 1)[1]
    assert "always()" in verify_block
    assert "needs.publish.result == 'success'" in verify_block
