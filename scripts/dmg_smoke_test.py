"""Live macOS smoke test for the built DMG: mount, verify, and swap a bundle.

Runs only on macOS (it uses the real hdiutil/ditto), so the release workflow can
prove that the artifact it publishes actually installs:

1. hash the DMG and refuse a tampered digest;
2. mount the DMG with `hdiutil attach` and stage `OrbitAutoPilot.app` out of it;
3. run the generated `apply-update.sh` helper against a simulated installed copy
   in a temporary folder, exactly as a real update would replace it;
4. confirm the replaced bundle is the new one and its Info.plist version matches
   `client/VERSION`.

    python scripts/dmg_smoke_test.py dist/OrbitAutoPilot-3.4.8-universal2.dmg
"""

import os
import plistlib
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from client import launcher  # noqa: E402

VERSION_FILE = os.path.join(ROOT, "client", "VERSION")


def read_version():
    with open(VERSION_FILE, "r", encoding="utf-8") as handle:
        return handle.read().strip()


def dead_pid():
    """A PID that is guaranteed to be gone, so the helper does not wait on us."""
    process = subprocess.Popen(["/usr/bin/true"])
    process.wait()
    return process.pid


def make_installed_app(base, version="0.0.0"):
    app = os.path.join(base, f"{launcher.APP_BUNDLE_NAME}.app")
    binary = os.path.join(app, "Contents", "MacOS", launcher.APP_BUNDLE_NAME)
    os.makedirs(os.path.dirname(binary), exist_ok=True)
    with open(binary, "w", encoding="utf-8") as handle:
        handle.write("#!/bin/sh\nexit 0\n")
    os.chmod(binary, 0o755)
    with open(os.path.join(app, "Contents", "Info.plist"), "wb") as handle:
        plistlib.dump({"CFBundleShortVersionString": version}, handle)
    return app


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if len(argv) != 1:
        print("usage: dmg_smoke_test.py <OrbitAutoPilot.dmg>", file=sys.stderr)
        return 2
    dmg = os.path.abspath(argv[0])
    if not os.path.isfile(dmg):
        print(f"error: {dmg} does not exist", file=sys.stderr)
        return 2
    version = read_version()

    workdir = tempfile.mkdtemp(prefix="orbit-dmg-smoke-")
    try:
        digest = launcher.sha256_of(dmg)
        print(f"dmg={dmg}")
        print(f"sha256={digest}")

        manifest = launcher.parse_manifest(
            {
                "version": "9.9.9",
                "macos_url": "https://example.invalid/OrbitAutoPilot.dmg",
                "sha256": digest,
            }
        )
        launcher.verify_checksum(dmg, manifest["sha256"])
        try:
            launcher.verify_checksum(dmg, "0" * 64)
        except launcher.UpdateError:
            print("tampered_digest=rejected")
        else:
            raise SystemExit("error: a wrong sha256 was accepted")

        staged = launcher.stage_archive(dmg, os.path.join(workdir, "stage"))
        print(f"staged={staged}")
        staged_binary = os.path.join(
            staged, "Contents", "MacOS", launcher.APP_BUNDLE_NAME
        )
        if not os.path.isfile(staged_binary):
            raise SystemExit("error: the staged bundle has no executable")

        installed = make_installed_app(os.path.join(workdir, "Applications"), "0.0.0")
        helper_dir = os.path.join(workdir, "helper")
        script = launcher.build_helper_script(
            staged,
            installed,
            dead_pid(),
            workdir=helper_dir,
            relaunch=False,
            expected_version=version,
        )
        helper_path = launcher.write_helper(script, workdir=helper_dir)
        completed = subprocess.run(
            ["/bin/sh", helper_path], capture_output=True, text=True, timeout=300
        )
        if completed.returncode != 0:
            raise SystemExit(
                f"error: apply-update.sh failed ({completed.returncode}): "
                f"{(completed.stderr or completed.stdout).strip()[:400]}"
            )

        info_path = os.path.join(installed, "Contents", "Info.plist")
        with open(info_path, "rb") as handle:
            replaced_version = plistlib.load(handle).get("CFBundleShortVersionString")
        if replaced_version != version:
            raise SystemExit(
                f"error: replaced bundle version {replaced_version!r} != {version!r}"
            )
        if not os.path.isfile(
            os.path.join(installed, "Contents", "MacOS", launcher.APP_BUNDLE_NAME)
        ):
            raise SystemExit("error: the replaced bundle has no executable")

        print(f"replaced={installed}")
        print(f"version={replaced_version}")
        print("DMG SMOKE RESULT: PASS")
        return 0
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
