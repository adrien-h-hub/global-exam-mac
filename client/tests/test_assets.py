import os
import plistlib
import struct
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent.parent
ASSETS = ROOT / "assets"
SCRIPTS = ROOT / "scripts"
WORKFLOW = ROOT / ".github" / "workflows" / "build-releases.yml"


def read(path):
    return path.read_text(encoding="utf-8")


def test_icns_is_a_valid_multi_size_container():
    data = (ASSETS / "OrbitAutoPilot.icns").read_bytes()
    assert data[:4] == b"icns"
    declared = struct.unpack(">I", data[4:8])[0]
    assert declared == len(data)

    types = set()
    offset = 8
    while offset < len(data):
        element_type = data[offset : offset + 4].decode("ascii")
        length = struct.unpack(">I", data[offset + 4 : offset + 8])[0]
        assert length >= 8
        payload = data[offset + 8 : offset + length]
        assert payload[:8] == b"\x89PNG\r\n\x1a\n"
        types.add(element_type)
        offset += length
    assert {"ic07", "ic08", "ic09", "ic10"} <= types
    assert len(types) >= 6


def test_entitlements_enable_the_jit_and_network():
    with open(ASSETS / "entitlements.plist", "rb") as handle:
        entitlements = plistlib.load(handle)
    assert entitlements["com.apple.security.cs.allow-jit"] is True
    assert entitlements["com.apple.security.cs.disable-library-validation"] is True
    assert entitlements["com.apple.security.network.client"] is True


def test_icon_generator_is_deterministic(tmp_path):
    from scripts.make_icons import ICNS_ENTRIES, draw_icon

    first = draw_icon(128).tobytes()
    second = draw_icon(128).tobytes()
    assert first == second
    assert {entry[0] for entry in ICNS_ENTRIES} >= {"ic07", "ic08", "ic09", "ic10"}


@pytest.mark.parametrize(
    "script", ["merge_universal2.sh", "sign_app.sh", "make_dmg.sh", "verify_bundle.sh"]
)
def test_scripts_exist_and_are_executable(script):
    path = SCRIPTS / script
    assert path.is_file()
    assert os.access(path, os.X_OK)
    assert read(path).startswith("#!/bin/bash")


@pytest.mark.parametrize(
    "script", ["merge_universal2.sh", "sign_app.sh", "make_dmg.sh", "verify_bundle.sh"]
)
def test_scripts_parse(script):
    completed = subprocess.run(
        ["bash", "-n", str(SCRIPTS / script)], capture_output=True, text=True
    )
    assert completed.returncode == 0, completed.stderr


def test_merge_script_lipo_merges_and_verifies_both_slices():
    body = read(SCRIPTS / "merge_universal2.sh")
    assert "lipo -create" in body
    assert "arm64" in body and "x86_64" in body
    assert "lipo -archs" in body
    assert "exit 1" in body


def test_sign_script_uses_the_hardened_runtime_and_entitlements():
    body = read(SCRIPTS / "sign_app.sh")
    assert "--options runtime" in body
    assert "--entitlements" in body
    assert "--timestamp" in body
    assert "codesign --verify --deep --strict" in body


def test_sign_script_supports_ad_hoc_after_lipo_and_plist_edits():
    body = read(SCRIPTS / "sign_app.sh")
    assert '--deep --sign -' in body
    assert body.index('--deep --sign -') < body.index("signing with $IDENTITY")


def test_make_dmg_script_creates_an_applications_shortcut():
    body = read(SCRIPTS / "make_dmg.sh")
    assert "hdiutil create" in body
    assert "UDZO" in body
    assert "/Applications" in body


def test_workflow_gates_signing_behind_all_five_secrets():
    body = read(WORKFLOW)
    for secret in (
        "APPLE_CERTIFICATE_P12",
        "APPLE_CERTIFICATE_PASSWORD",
        "APPLE_ID",
        "APPLE_APP_SPECIFIC_PASSWORD",
        "APPLE_TEAM_ID",
    ):
        assert f"secrets.{secret}" in body
    assert "if: steps.signing.outputs.enabled == 'true'" in body
    assert "publishing unsigned artifacts" in body


def test_workflow_builds_tests_universal2_dmg_and_manifest():
    body = read(WORKFLOW)
    assert "python -m pytest client/tests -q" in body
    assert "merge_universal2.sh" in body
    assert "lipo -archs" in read(SCRIPTS / "verify_bundle.sh")
    assert "--icon \"assets/OrbitAutoPilot.icns\"" in body
    assert "xcrun notarytool submit" in body
    assert "xcrun stapler staple" in body
    assert "manifest.json" in body
    assert '"sha256"' in body
    assert "macos-15-intel" in body and "macos-15" in body


def test_workflow_only_releases_when_the_tag_matches_the_version():
    body = read(WORKFLOW)
    assert "startsWith(github.ref, 'refs/tags/v')" in body
    assert 'client/VERSION' in body
    assert "--clobber" in body
    assert "force" not in body.split("Publish release assets")[1]


def test_workflow_runs_a_live_dmg_smoke_test_on_a_macos_runner():
    body = read(WORKFLOW)
    assert "Live DMG smoke test" in body
    assert "runs-on: macos-15" in body.split("Live DMG smoke test")[1]
    assert "hdiutil attach" in body
    assert "--smoke-test" in body
    assert "dmg_smoke_test.py" in body
    assert "scripts/verify_bundle.sh" in body
    assert "set_bundle_version.py" in body


def test_set_bundle_version_stamps_the_info_plist(tmp_path):
    from scripts.set_bundle_version import set_bundle_version

    bundle = tmp_path / "OrbitAutoPilot.app"
    (bundle / "Contents").mkdir(parents=True)
    info_path = bundle / "Contents" / "Info.plist"
    info_path.write_bytes(
        plistlib.dumps(
            {
                "CFBundleShortVersionString": "0.0.0",
                "CFBundleIdentifier": "com.orbitautopilot.app",
            }
        )
    )
    returned = set_bundle_version(str(bundle), "3.4.8")
    assert returned["CFBundleShortVersionString"] == "3.4.8"
    assert returned["CFBundleIdentifier"] == "com.orbitautopilot.app"
    with open(info_path, "rb") as handle:
        stored = plistlib.load(handle)
    assert stored["CFBundleShortVersionString"] == "3.4.8"
    assert stored["CFBundleVersion"] == "3.4.8"


def test_set_bundle_version_refuses_a_placeholder_version(tmp_path):
    from scripts.set_bundle_version import set_bundle_version

    bundle = tmp_path / "OrbitAutoPilot.app"
    (bundle / "Contents").mkdir(parents=True)
    (bundle / "Contents" / "Info.plist").write_bytes(plistlib.dumps({}))
    with pytest.raises(ValueError, match="empty version"):
        set_bundle_version(str(bundle), "0.0.0")


def test_contract_keeps_a_single_macos_url_and_digest():
    body = read(ROOT / "CONTRACTS.md")
    assert '"macos_url"' in body
    assert '"sha256"' in body
    assert "universal2" in body
    assert "apply-update.sh" in body
