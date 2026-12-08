#!/bin/bash
# Verify a built macOS bundle the way an installed copy has to work:
# executable, architectures, version metadata, icon and (when present) signature.
#
#   scripts/verify_bundle.sh <OrbitAutoPilot.app> <expected version> [--require-universal]
set -euo pipefail

APP="${1:?usage: verify_bundle.sh <app> <expected version> [--require-universal]}"
EXPECTED="${2:?usage: verify_bundle.sh <app> <expected version> [--require-universal]}"
UNIVERSAL="${3:-}"

if [ ! -d "$APP" ]; then
  echo "error: $APP is not an application bundle" >&2
  exit 1
fi

NAME="$(basename "$APP" .app)"
BINARY="$APP/Contents/MacOS/$NAME"
if [ ! -x "$BINARY" ]; then
  echo "error: missing executable $BINARY" >&2
  exit 1
fi

ARCHS="$(lipo -archs "$BINARY")"
echo "archs=$ARCHS"

if [ "$UNIVERSAL" = "--require-universal" ]; then
  case " $ARCHS " in
    *" arm64 "*) ;;
    *) echo "error: $NAME lacks the arm64 slice (archs: $ARCHS)" >&2; exit 1 ;;
  esac
  case " $ARCHS " in
    *" x86_64 "*) ;;
    *) echo "error: $NAME lacks the x86_64 slice (archs: $ARCHS)" >&2; exit 1 ;;
  esac
  # Dependencies and helper executables must also be fat, otherwise the Intel or
  # Apple Silicon slice dies at dlopen() time even though the main binary is fine.
  while IFS= read -r -d '' file; do
    if [ -L "$file" ]; then
      continue
    fi
    if ! file -b "$file" | grep -q "Mach-O"; then
      continue
    fi
    FILE_ARCHS="$(lipo -archs "$file" 2>/dev/null || true)"
    case " $FILE_ARCHS " in
      *" arm64 "*) ;;
      *) echo "error: ${file#"$APP"/} lacks arm64 (archs: ${FILE_ARCHS:-unknown})" >&2; exit 1 ;;
    esac
    case " $FILE_ARCHS " in
      *" x86_64 "*) ;;
      *) echo "error: ${file#"$APP"/} lacks x86_64 (archs: ${FILE_ARCHS:-unknown})" >&2; exit 1 ;;
    esac
  done < <(find "$APP" -type f -print0)
fi

INFO="$APP/Contents/Info.plist"
VERSION="$(/usr/libexec/PlistBuddy -c 'Print :CFBundleShortVersionString' "$INFO")"
if [ "$VERSION" != "$EXPECTED" ]; then
  echo "error: Info.plist version $VERSION does not match $EXPECTED" >&2
  exit 1
fi

HIGHDPI="$(/usr/libexec/PlistBuddy -c 'Print :NSHighResolutionCapable' "$INFO" 2>/dev/null || true)"
if [ "$HIGHDPI" != "true" ]; then
  echo "error: Info.plist does not declare NSHighResolutionCapable=true (Retina)" >&2
  exit 1
fi
MINIMUM="$(/usr/libexec/PlistBuddy -c 'Print :LSMinimumSystemVersion' "$INFO" 2>/dev/null || true)"
if [ -z "$MINIMUM" ]; then
  echo "error: Info.plist has no LSMinimumSystemVersion" >&2
  exit 1
fi

echo "minimum_macos=$MINIMUM"

ICON="$(/usr/libexec/PlistBuddy -c 'Print :CFBundleIconFile' "$INFO" 2>/dev/null || true)"
if [ -z "$ICON" ]; then
  echo "error: Info.plist has no CFBundleIconFile" >&2
  exit 1
fi
ICON_PATH="$APP/Contents/Resources/$ICON"
if [ ! -f "$ICON_PATH" ] && [ -f "$ICON_PATH.icns" ]; then
  ICON_PATH="$ICON_PATH.icns"
fi
if [ ! -f "$ICON_PATH" ]; then
  echo "error: icon $ICON is missing from Contents/Resources" >&2
  exit 1
fi
if [ "$(head -c 4 "$ICON_PATH")" != "icns" ]; then
  echo "error: $ICON_PATH is not an .icns container" >&2
  exit 1
fi

if codesign -dv "$APP" >/dev/null 2>&1; then
  codesign --verify --deep --strict --verbose=2 "$APP"
  echo "signature=verified"
else
  echo "signature=unsigned"
fi

echo "verified $APP (version $VERSION, archs $ARCHS, icon $ICON)"
