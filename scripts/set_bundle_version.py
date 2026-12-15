"""Write client/VERSION and the native macOS metadata into a built .app.

PyInstaller does not take the macOS bundle version from the project, so a bundle
built without this step reports 0.0.0 in Finder, the About window and Sparkle-style
update checks. It also stamps the Retina (``NSHighResolutionCapable``) flag, the
minimum macOS version and the bundle identity so Finder and Gatekeeper show a
complete application. Run it before signing: changing Info.plist invalidates a
signature.

    python scripts/set_bundle_version.py "dist/Global Exam Bot.app" 3.4.8
"""

import os
import plistlib
import re
import sys

# The name Finder shows. The bundle identifier stays the original one so
# Gatekeeper, the keychain and existing installs keep their identity.
APP_NAME = "Global Exam Bot"
BUNDLE_IDENTIFIER = "com.orbitautopilot.app"
MINIMUM_MACOS = "11.0"


def version_key(value):
    parts = re.findall(r"\d+", str(value or ""))
    return tuple(int(part) for part in parts) or (0,)


def bundle_metadata(version):
    """The Info.plist keys every release must ship."""
    return {
        "CFBundleShortVersionString": version,
        "CFBundleVersion": version,
        "CFBundleDisplayName": APP_NAME,
        "CFBundleName": APP_NAME,
        "CFBundleIdentifier": BUNDLE_IDENTIFIER,
        "LSMinimumSystemVersion": MINIMUM_MACOS,
        "NSHighResolutionCapable": True,
        "NSRequiresAquaSystemAppearance": False,
        "LSApplicationCategoryType": "public.app-category.education",
    }


def set_bundle_version(app_path, version):
    """Set the release metadata; returns the updated plist."""
    version = str(version).strip()
    if not version or version == "0.0.0":
        raise ValueError(f"refusing to write an empty version ({version!r})")
    info_path = os.path.join(app_path, "Contents", "Info.plist")
    with open(info_path, "rb") as handle:
        info = plistlib.load(handle)
    metadata = bundle_metadata(version)
    identifier = info.get("CFBundleIdentifier") or metadata["CFBundleIdentifier"]
    minimum = str(info.get("LSMinimumSystemVersion") or "")
    if not minimum or version_key(minimum) < version_key(MINIMUM_MACOS):
        minimum = MINIMUM_MACOS
    # Preserve everything PyInstaller already wrote (icon, document types, ...),
    # but never downgrade a stronger identifier or min-OS the build declared.
    metadata.pop("CFBundleIdentifier")
    metadata.pop("LSMinimumSystemVersion")
    info.update(metadata)
    info["CFBundleIdentifier"] = identifier
    info["LSMinimumSystemVersion"] = minimum
    with open(info_path, "wb") as handle:
        plistlib.dump(info, handle)
    return info


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if len(argv) != 2:
        print("usage: set_bundle_version.py <app bundle> <version>", file=sys.stderr)
        return 2
    app_path, version = argv
    try:
        info = set_bundle_version(app_path, version)
    except (OSError, ValueError, plistlib.InvalidFileException) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(
        f"{app_path}: CFBundleShortVersionString={info['CFBundleShortVersionString']} "
        f"CFBundleVersion={info['CFBundleVersion']} "
        f"LSMinimumSystemVersion={info.get('LSMinimumSystemVersion')} "
        f"NSHighResolutionCapable={info.get('NSHighResolutionCapable')}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
