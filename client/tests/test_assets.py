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


def test_bundled_night_orbit_fonts_are_present_licensed_and_packaged():
    from client.orbit import ui as orbit_ui

    paths = orbit_ui.bundled_font_paths()
    assert len(paths) == 6
    for path in paths:
        header = Path(path).read_bytes()[:4]
        assert header in (b"\x00\x01\x00\x00", b"true", b"ttcf")
    fonts = ROOT / "client" / "assets" / "fonts"
    for licence in (
        "OFL-BricolageGrotesque.txt",
        "OFL-AtkinsonHyperlegible.txt",
        "OFL-JetBrainsMono.txt",
    ):
        assert "SIL OPEN FONT LICENSE" in read(fonts / licence).upper()
    assert 'client/assets/fonts:client/assets/fonts' in read(WORKFLOW)
    assert "client/assets/fonts" in read(SCRIPTS / "build_windows.py")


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
    assert "runs-on: macos-15-intel" in body and "macos-26" in body
    assert "python-3.11.9-macos11.pkg" in body
    assert "--target-arch universal2" in body
    assert "lipo -archs" in read(SCRIPTS / "verify_bundle.sh")
    assert "--icon \"assets/OrbitAutoPilot.icns\"" in body
    assert "xcrun notarytool submit" in body
    assert "xcrun stapler staple" in body
    assert "manifest.json" in body
    assert '"sha256"' in body
    assert "macos-15-intel" in body and "macos-15" in body


def test_workflow_builds_and_publishes_the_windows_zip_for_the_updater():
    body = read(WORKFLOW)
    assert "Build Windows exe" in body
    assert "python scripts/build_windows.py" in body
    assert 'Compress-Archive -Path "dist/Global Exam Bot.exe"' in body
    assert "Global-Exam-Bot-$version-windows-x64.zip" in body
    assert '"windows_url"' in body
    assert '"windows_sha256"' in body
    assert 'name: windows-exe' in body
    assert '"$WINDOWS_ZIP"' in body or "$WINDOWS_ZIP" in body
    assert "python scripts/verify_windows_helper.py" in body


def test_workflow_publishes_the_global_exam_bot_file_names():
    body = read(WORKFLOW)
    assert "--name \"Global Exam Bot\"" in body
    assert "Global-Exam-Bot-${VERSION}-macOS.dmg" in body
    assert "Global-Exam-Bot-$version-windows-x64.zip" in body
    assert "Global Exam Bot.app" in body
    assert "manifest.json" in body
    # The old names stay accepted by the updater, not by the build.
    assert "OrbitAutoPilot-${VERSION}" not in body


def test_workflow_publishes_windows_without_waiting_for_macos():
    body = read(WORKFLOW)
    assert "startsWith(github.ref, 'refs/tags/v')" in body
    assert 'if [ "$TAG" != "v$VERSION" ]' in body
    assert 'gh release view "$TAG"' in body
    assert 'gh release edit "$TAG"' in body
    assert 'gh release create "$TAG"' in body
    assert "--clobber" in body
    assert "force" not in body.split("Publish release assets")[1]
    assert "needs.publish.result == 'success'" in body
    assert "needs.macos.result == 'success'" in body
    assert "continue-on-error: true" in body


def test_release_notes_cover_the_current_version():
    version = read(ROOT / "client" / "VERSION").strip()
    notes = read(ROOT / "RELEASE_NOTES.md")
    assert f"## {version}" in notes
    assert "--notes-file" in read(WORKFLOW)
    assert '"notes"' in read(WORKFLOW)


def test_workflow_runs_a_live_dmg_smoke_test_on_a_macos_runner():
    body = read(WORKFLOW)
    assert "Live DMG smoke test" in body
    smoke = body.split("Live DMG smoke test")[1]
    assert "runs-on: ${{ matrix.runner }}" in smoke
    assert "macos-26" in smoke and "macos-15-intel" in smoke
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


def test_set_bundle_version_stamps_native_retina_metadata(tmp_path):
    from scripts.set_bundle_version import set_bundle_version

    bundle = tmp_path / "OrbitAutoPilot.app"
    (bundle / "Contents").mkdir(parents=True)
    (bundle / "Contents" / "Info.plist").write_bytes(
        plistlib.dumps(
            {
                "CFBundleIdentifier": "com.custom.build",
                "LSMinimumSystemVersion": "12.0",
                "CFBundleIconFile": "OrbitAutoPilot",
            }
        )
    )
    info = set_bundle_version(str(bundle), "3.4.8")
    assert info["NSHighResolutionCapable"] is True
    assert info["NSRequiresAquaSystemAppearance"] is False
    assert info["CFBundleDisplayName"] == "Global Exam Bot"
    assert info["CFBundleName"] == "Global Exam Bot"
    assert info["LSApplicationCategoryType"] == "public.app-category.education"
    # An explicit, stronger identity/min-OS is preserved rather than downgraded.
    assert info["CFBundleIdentifier"] == "com.custom.build"
    assert info["LSMinimumSystemVersion"] == "12.0"
    assert info["CFBundleIconFile"] == "OrbitAutoPilot"


def test_set_bundle_version_raises_a_low_minimum_macos(tmp_path):
    from scripts.set_bundle_version import set_bundle_version

    bundle = tmp_path / "OrbitAutoPilot.app"
    (bundle / "Contents").mkdir(parents=True)
    (bundle / "Contents" / "Info.plist").write_bytes(
        plistlib.dumps({"LSMinimumSystemVersion": "10.13"})
    )
    info = set_bundle_version(str(bundle), "3.4.8")
    assert info["LSMinimumSystemVersion"] == "11.0"


def test_verify_bundle_requires_retina_and_minimum_macos():
    body = read(SCRIPTS / "verify_bundle.sh")
    assert "NSHighResolutionCapable" in body
    assert "LSMinimumSystemVersion" in body
    assert "Retina" in body


def test_workflow_lints_python_shell_and_workflow_yaml():
    body = read(WORKFLOW)
    assert "ruff check" in body
    assert "bash -n" in body
    assert "yaml.safe_load" in body
    assert "python -m pip install" in body


def test_workflow_exports_diagnostics_and_a_support_bundle():
    body = read(WORKFLOW)
    assert "--diagnostics" in body
    assert "--export-support-bundle" in body
    assert "macos-support-bundle-${{ matrix.arch }}" in body


def test_workflow_is_valid_yaml_with_the_expected_jobs():
    yaml = pytest.importorskip("yaml")
    workflow = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    jobs = workflow["jobs"]
    assert set(jobs) >= {"tests", "windows", "macos", "smoke", "publish", "publish-macos"}
    assert "build" not in jobs and "universal" not in jobs
    assert all(job.get("timeout-minutes") == 30 for job in jobs.values())
    assert jobs["publish"]["needs"] == ["tests", "windows"]
    assert "startsWith(github.ref, 'refs/tags/v')" in jobs["publish"]["if"]
    assert jobs["macos"]["needs"] == "tests"
    assert jobs["macos"]["continue-on-error"] is True
    assert jobs["macos"]["runs-on"] == "macos-15-intel"
    assert set(jobs["publish-macos"]["needs"]) == {"publish", "macos"}
    publish_macos_if = jobs["publish-macos"]["if"]
    assert "needs.macos.result == 'success'" in publish_macos_if
    assert "needs.publish.result == 'success'" in publish_macos_if
    smoke_runners = {entry["runner"] for entry in jobs["smoke"]["strategy"]["matrix"]["include"]}
    assert smoke_runners == {"macos-26", "macos-15-intel"}
    assert jobs["smoke"]["needs"] == "macos"
    macos_steps = str(jobs["macos"]["steps"])
    assert "--target-arch universal2" in macos_steps
    assert "retry" not in macos_steps.lower()
    assert "--windowed" in str(jobs["windows"]["steps"]) or "--windowed" in macos_steps


def test_workflow_never_contains_a_literal_credential():
    body = read(WORKFLOW)
    assert "GE_SECRETS_JSON" in body
    assert "secrets.GE_SECRETS_JSON" in body
    for marker in ("service_role", "SUPABASE_KEY=", "BEGIN PRIVATE KEY"):
        assert marker not in body


def test_no_credentials_are_tracked_in_git():
    completed = subprocess.run(
        ["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, text=True, check=False
    )
    if completed.returncode != 0:
        pytest.skip("git metadata unavailable")
    tracked = [name for name in completed.stdout.split("\0") if name]
    assert "ge_secrets.json" not in tracked
    assert "ge_secrets.json" in read(ROOT / ".gitignore")

    markers = (b"service_role", b"BEGIN PRIVATE KEY", b"SUPABASE_KEY=")
    for name in tracked:
        # These files contain role names as SQL, code, tests or documentation
        # markers; they ship no credentials.
        allowed = {
            "client/tests/test_assets.py",
                            "client/tests/test_auth.py",
                "client/tests/test_devices.py",
                "client/tests/test_renewal.py",
                "client/tests/test_migration_376.py",
                "client/orbit/auth.py",
            "SECURITY.md",
            "RELEASE_NOTES.md",
        }
        if name in allowed or (
            name.startswith("supabase/migrations/") and name.endswith(".sql")
        ):
            continue
        path = ROOT / name
        if not path.is_file() or path.stat().st_size > 1_000_000:
            continue
        data = path.read_bytes()
        for marker in markers:
            assert marker not in data, f"possible credential in {name}"
