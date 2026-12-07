#!/bin/bash
# Merge two single-architecture PyInstaller .app bundles into one universal2 bundle.
#
#   scripts/merge_universal2.sh <arm64.app> <x86_64.app> <output.app>
#
# Every Mach-O file present in both trees is merged with `lipo -create`; data files
# are taken from the arm64 build. The result is verified to contain both slices,
# which is what makes a single download work on Intel and Apple Silicon Macs.
set -euo pipefail

if [ "$#" -ne 3 ]; then
  echo "usage: $0 <arm64.app> <x86_64.app> <output.app>" >&2
  exit 2
fi

ARM_APP="$1"
X64_APP="$2"
OUT_APP="$3"

for app in "$ARM_APP" "$X64_APP"; do
  if [ ! -d "$app" ]; then
    echo "error: $app is not an application bundle" >&2
    exit 2
  fi
done

is_macho() {
  file -b "$1" 2>/dev/null | grep -q "Mach-O"
}

rm -rf "$OUT_APP"
mkdir -p "$OUT_APP"
ditto "$ARM_APP" "$OUT_APP"

MERGED=0
COPIED=0
while IFS= read -r -d '' file; do
  rel="${file#"$OUT_APP"/}"
  counterpart="$X64_APP/$rel"
  if [ -L "$file" ]; then
    continue
  fi
  if [ -e "$counterpart" ] && is_macho "$file" && is_macho "$counterpart"; then
    tmp="$(mktemp "${file}.lipo.XXXXXX")"
    lipo -create -output "$tmp" "$file" "$counterpart"
    mv "$tmp" "$file"
    MERGED=$((MERGED + 1))
  fi
done < <(find "$OUT_APP" -type f -print0)

# Anything that only exists in the Intel build was not merged and must be added,
# otherwise the arch verification below has a chance to miss it entirely.
while IFS= read -r -d '' file; do
  rel="${file#"$X64_APP"/}"
  if [ ! -e "$OUT_APP/$rel" ]; then
    mkdir -p "$(dirname "$OUT_APP/$rel")"
    ditto "$file" "$OUT_APP/$rel"
    COPIED=$((COPIED + 1))
  fi
done < <(find "$X64_APP" -type f -print0)

EXECUTABLE_NAME="$(basename "$ARM_APP" .app)"
MAIN_EXECUTABLE="$OUT_APP/Contents/MacOS/$EXECUTABLE_NAME"
if [ ! -f "$MAIN_EXECUTABLE" ]; then
  echo "error: $MAIN_EXECUTABLE not found in the merged bundle" >&2
  exit 1
fi

FAILED=0
while IFS= read -r -d '' file; do
  if ! is_macho "$file"; then
    continue
  fi
  archs="$(lipo -archs "$file" 2>/dev/null || true)"
  case " $archs " in
    *" arm64 "*) ;;
    *) echo "error: ${file#"$OUT_APP"/} lacks arm64 (archs: ${archs:-unknown})" >&2; FAILED=$((FAILED + 1)); continue ;;
  esac
  case " $archs " in
    *" x86_64 "*) ;;
    *) echo "error: ${file#"$OUT_APP"/} lacks x86_64 (archs: ${archs:-unknown})" >&2; FAILED=$((FAILED + 1)) ;;
  esac
done < <(find "$OUT_APP" -type f -print0)

if [ "$FAILED" -ne 0 ]; then
  echo "error: $FAILED file(s) are not universal2; the merge is incomplete" >&2
  exit 1
fi

if [ "$MERGED" -eq 0 ]; then
  echo "error: no Mach-O file was merged, the inputs are not single-arch bundles" >&2
  exit 1
fi

echo "merged $MERGED Mach-O file(s) ($COPIED copied) into $OUT_APP"
lipo -archs "$MAIN_EXECUTABLE"
