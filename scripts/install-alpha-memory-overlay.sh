#!/usr/bin/env bash
set -euo pipefail

STAGE="${1:?Usage: install-alpha-memory-overlay.sh STAGE_DIR BUILD_DIR}"
BUILD_ROOT="${2:?Usage: install-alpha-memory-overlay.sh STAGE_DIR BUILD_DIR}"
SOURCE="$STAGE/usr/bin/alpha-memory"
OVERLAY="$BUILD_ROOT/config/includes.chroot/usr/bin/alpha-memory"

if [[ ! -f "$SOURCE" || ! -x "$SOURCE" ]]; then
  echo "Staged alpha-memory binary is missing or not executable: $SOURCE" >&2
  exit 2
fi
if ! command -v file >/dev/null 2>&1; then
  echo "The 'file' utility is required to validate the staged executable." >&2
  exit 2
fi
DESCRIPTION="$(file -b "$SOURCE")"
case "$DESCRIPTION" in
  *"ELF 64-bit LSB"*"x86-64"*) ;;
  *)
    echo "Unexpected binary architecture; expected ELF64 x86-64, got: $DESCRIPTION" >&2
    exit 2
    ;;
esac

install -D -m 0755 "$SOURCE" "$OVERLAY"
cmp -s "$SOURCE" "$OVERLAY"
test -x "$OVERLAY"
printf 'Installed ALPHA MEMORY into live-build overlay: %s\n' "$OVERLAY"
sha256sum "$OVERLAY"
