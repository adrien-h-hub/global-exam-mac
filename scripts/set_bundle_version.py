"""Write client/VERSION into a built .app bundle's Info.plist.

PyInstaller does not take the macOS bundle version from the project, so a bundle
built without this step reports 0.0.0 in Finder, the About window and Sparkle-style
update checks. Run it before signing (changing Info.plist invalidates a signature).

    python scripts/set_bundle_version.py dist/OrbitAutoPilot.app 3.4.8
"""

import os
import plistlib
import sys


def set_bundle_version(app_path, version):
    """Set CFBundleShortVersionString/CFBundleVersion; returns the updated plist."""
    version = str(version).strip()
    if not version or version == "0.0.0":
        raise ValueError(f"refusing to write an empty version ({version!r})")
    info_path = os.path.join(app_path, "Contents", "Info.plist")
    with open(info_path, "rb") as handle:
        info = plistlib.load(handle)
    info["CFBundleShortVersionString"] = version
    info["CFBundleVersion"] = version
    with open(info_path, "wb") as handle:
        plistlib.dump(info, handle)
    return info


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if len(argv) != 2:
        print("usage: set_bundle_version.py <OrbitAutoPilot.app> <version>", file=sys.stderr)
        return 2
    app_path, version = argv
    try:
        info = set_bundle_version(app_path, version)
    except (OSError, ValueError, plistlib.InvalidFileException) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(
        f"{app_path}: CFBundleShortVersionString={info['CFBundleShortVersionString']} "
        f"CFBundleVersion={info['CFBundleVersion']}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
