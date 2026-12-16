"""Live macOS smoke test for the built DMG: install the old app, update it.

Runs only on macOS (it uses the real hdiutil/ditto/open), so the release
workflow can prove that the published DMG updates an installed app:

1. mount the previous published DMG and install its ``.app`` into a simulated
   ``/Applications`` folder;
2. hash the new DMG, reject a tampered digest, mount it and stage the new app;
3. run the generated ``apply-update.sh`` helper against the installed old app,
   exactly as a real update replaces it, and check its result marker;
4. verify the replaced bundle has the new version and old copies are removed;
5. relaunch the replaced app through ``open`` with ``--smoke-test`` and check
   that the running version is the new one.

    python scripts/dmg_smoke_test.py <new.dmg> --previous-dmg <old.dmg>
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


def parse_arguments(argv):
    argv = list(argv)
    previous = ""
    if "--previous-dmg" in argv:
        index = argv.index("--previous-dmg")
        if index + 1 >= len(argv):
            raise SystemExit("error: --previous-dmg needs a path")
        previous = argv[index + 1]
        del argv[index : index + 2]
    if len(argv) != 1:
        raise SystemExit(
            "usage: dmg_smoke_test.py <new.dmg> [--previous-dmg <old.dmg>]"
        )
    return os.path.abspath(argv[0]), os.path.abspath(previous) if previous else ""


def main(argv=None):
    dmg, previous_dmg = parse_arguments(sys.argv[1:] if argv is None else argv)
    if not os.path.isfile(dmg):
        raise SystemExit(f"error: {dmg} does not exist")
    if previous_dmg and not os.path.isfile(previous_dmg):
        raise SystemExit(f"error: previous DMG {previous_dmg} does not exist")
    version = read_version()

    workdir = tempfile.mkdtemp(prefix="orbit-dmg-smoke-")
    try:
        digest = launcher.sha256_of(dmg)
        print(f"dmg={dmg}")
        print(f"sha256={digest}")

        manifest = launcher.parse_manifest(
            {
                "version": "9.9.9",
                "macos_url": "https://example.invalid/Global-Exam-Bot.dmg",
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
        launcher.verify_staged_version(staged, version)

        applications = os.path.join(workdir, "Applications")
        os.makedirs(applications, exist_ok=True)
        if previous_dmg:
            previous_stage = os.path.join(workdir, "previous")
            previous_app = launcher.stage_archive(previous_dmg, previous_stage)
            previous_version = launcher.installed_version_at(previous_app)
            if not previous_version:
                raise SystemExit("error: the previous DMG has no bundle version")
            if previous_version == version:
                raise SystemExit(
                    f"error: the previous DMG is already version {version}"
                )
            installed = os.path.join(
                applications, os.path.basename(previous_app)
            )
            copy = subprocess.run(
                ["ditto", previous_app, installed],
                capture_output=True,
                text=True,
                check=False,
            )
            if copy.returncode != 0:
                raise SystemExit(
                    "error: could not install the previous DMG: "
                    f"{(copy.stderr or copy.stdout).strip()[:400]}"
                )
            print("previous_source=published_dmg")
        else:
            previous_version = "0.0.0"
            installed = make_installed_app(applications, previous_version)
            print("previous_source=synthetic")
        legacy_copy = os.path.join(
            applications, launcher.LEGACY_APP_BUNDLE_NAME + ".app"
        )
        if os.path.isdir(installed) and os.path.basename(installed) != os.path.basename(
            legacy_copy
        ):
            subprocess.run(
                ["ditto", installed, legacy_copy],
                capture_output=True,
                text=True,
                check=False,
            )
        if launcher.installed_version_at(installed) != previous_version:
            raise SystemExit("error: the simulated installed app has the wrong version")
        print(f"previous_version={previous_version}")

        result_path = os.path.join(workdir, "update_result.json")
        helper_dir = os.path.join(workdir, "helper")
        script = launcher.build_helper_script(
            staged,
            installed,
            dead_pid(),
            workdir=helper_dir,
            relaunch=False,
            expected_version=version,
            result_path=result_path,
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
        update_result = launcher.read_update_result(result_path)
        if not update_result or update_result.get("status") != "success":
            raise SystemExit(f"error: update helper result was {update_result!r}")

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
        previous_copy = installed + launcher.PREVIOUS_SUFFIX
        if os.path.exists(previous_copy):
            raise SystemExit("error: the previous bundle backup was not removed")
        leftovers = [
            name
            for name in os.listdir(applications)
            if name.startswith(".orbit-update.")
            or name.endswith(launcher.PREVIOUS_SUFFIX)
            or name.endswith(".app.new")
            or (
                name == launcher.LEGACY_APP_BUNDLE_NAME + ".app"
                and name != os.path.basename(installed)
            )
        ]
        if leftovers:
            raise SystemExit(
                f"error: update staging folders were not cleaned: {leftovers}"
            )
        print(f"replaced={installed}")
        print(f"version={replaced_version}")

        reopened = subprocess.run(
            [
                "/usr/bin/open",
                "-n",
                "-W",
                installed,
                "--args",
                "--smoke-test",
                "--smoke-report",
                os.path.join(workdir, "relaunch-smoke.txt"),
            ],
            capture_output=True,
            text=True,
            timeout=300,
            check=False,
        )
        report_path = os.path.join(workdir, "relaunch-smoke.txt")
        report = ""
        if os.path.isfile(report_path):
            with open(report_path, "r", encoding="utf-8") as handle:
                report = handle.read()
        if reopened.returncode != 0 or not report:
            raise SystemExit(
                "error: open could not relaunch the updated app "
                f"({reopened.returncode}): "
                f"{(reopened.stderr or reopened.stdout).strip()[:400]}"
            )
        if f"version=OK {version}" not in report:
            raise SystemExit(
                "error: the relaunched app did not report the new version:\n"
                + report[:1200]
            )
        if "SMOKE RESULT: PASS" not in report:
            raise SystemExit(
                "error: the relaunched app smoke test failed:\n" + report[:1200]
            )
        print(f"relaunched_version={version}")
        print("open_relaunch=verified")
        print("DMG SMOKE RESULT: PASS")
        return 0
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
