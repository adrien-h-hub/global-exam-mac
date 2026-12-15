"""The Gist installer must not install an older build when the Gist lags."""

import json

import pytest

from scripts import gist_installer


class Response:
    def __init__(self, payload):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return json.dumps(self.payload).encode("utf-8")


def manifest(version):
    return {
        "version": version,
        "macos_url": "https://example.test/OrbitAutoPilot.dmg",
        "sha256": "a" * 64,
        "windows_url": "https://example.test/OrbitAutoPilot.zip",
        "windows_sha256": "b" * 64,
    }


def test_fetch_manifest_chooses_the_newest_source():
    def opener(request, timeout=None):
        if "gist" in request.full_url:
            return Response(manifest("3.5.8"))
        return Response(manifest("3.5.9"))

    assert gist_installer.fetch_manifest(opener=opener)["version"] == "3.5.9"


def test_fetch_manifest_uses_the_remaining_source_when_one_fails():
    def opener(request, timeout=None):
        if "gist" in request.full_url:
            raise OSError("offline")
        return Response(manifest("3.5.9"))

    assert gist_installer.fetch_manifest(opener=opener)["version"] == "3.5.9"


def test_fetch_manifest_reports_when_both_sources_fail():
    def opener(request, timeout=None):
        raise OSError("offline")

    with pytest.raises(RuntimeError, match="Cannot read the update manifest"):
        gist_installer.fetch_manifest(opener=opener)
