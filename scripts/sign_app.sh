#!/bin/bash
# Sign a .app bundle inside-out with the hardened runtime.
#
#   scripts/sign_app.sh <app> [identity] [entitlements]
#
# Nested Mach-O files are signed first (libraries without entitlements, helper
# executables with them), then the bundle itself. Pass "-" to ad-hoc sign, which
# is what an unsigned release needs after lipo/Info.plist edits invalidate
# PyInstaller's own signature (Apple Silicon refuses to run an invalid signature).
# Without an identity and without "-" the script fails with exit 3.
set -euo pipefail

APP="${1:?usage: sign_app.sh <app> [identity] [entitlements]}"
IDENTITY="${2:-}"
ENTITLEMENTS="${3:-assets/entitlements.plist}"

if [ ! -d "$APP" ]; then
  echo "error: $APP is not an application bundle" >&2
  exit 2
fi

if [ -z "$IDENTITY" ]; then
  IDENTITY="$(security find-identity -v -p codesigning 2>/dev/null | awk '/Developer ID Application/{print $2; exit}' || true)"
fi
if [ -z "$IDENTITY" ]; then
  echo "error: no 'Developer ID Application' identity in the keychain" >&2
  exit 3
fi
if [ ! -f "$ENTITLEMENTS" ]; then
  echo "error: entitlements file $ENTITLEMENTS not found" >&2
  exit 2
fi

# `--timestamp` needs a real certificate, and an ad-hoc signature cannot carry the
# hardened runtime; `--deep` lets codesign walk the embedded frameworks in order.
if [ "$IDENTITY" = "-" ]; then
  echo "ad-hoc signing $APP"
  /usr/bin/codesign --force --deep --sign - "$APP"
  /usr/bin/codesign --verify --deep --strict --verbose=2 "$APP"
  echo "signed (ad-hoc) $APP"
  exit 0
fi

echo "signing with $IDENTITY $APP"

while IFS= read -r -d '' file; do
  if ! file -b "$file" 2>/dev/null | grep -q "Mach-O"; then
    continue
  fi
  if [ -x "$file" ]; then
    /usr/bin/codesign --force --timestamp --options runtime \
      --entitlements "$ENTITLEMENTS" --sign "$IDENTITY" "$file"
  else
    /usr/bin/codesign --force --timestamp --options runtime --sign "$IDENTITY" "$file"
  fi
done < <(find "$APP/Contents" -type f -print0)

/usr/bin/codesign --force --timestamp --options runtime \
  --entitlements "$ENTITLEMENTS" --sign "$IDENTITY" "$APP"

/usr/bin/codesign --verify --deep --strict --verbose=2 "$APP"
echo "signed $APP"
