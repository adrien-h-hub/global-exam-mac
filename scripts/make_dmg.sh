#!/bin/bash
# Build a compressed .dmg around an .app bundle.
#
#   scripts/make_dmg.sh <app> <output.dmg> [volume name]
set -euo pipefail

APP="${1:?usage: make_dmg.sh <app> <output.dmg> [volume name]}"
OUTPUT="${2:?usage: make_dmg.sh <app> <output.dmg> [volume name]}"
VOLUME="${3:-Global Exam Bot}"

if [ ! -d "$APP" ]; then
  echo "error: $APP is not an application bundle" >&2
  exit 2
fi

STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT

ditto "$APP" "$STAGE/$(basename "$APP")"
ln -s /Applications "$STAGE/Applications"

rm -f "$OUTPUT"
hdiutil create -volname "$VOLUME" -srcfolder "$STAGE" -ov -format UDZO "$OUTPUT" >/dev/null
SIZE="$(du -h "$OUTPUT" | cut -f1)"
echo "created $OUTPUT ($SIZE)"
