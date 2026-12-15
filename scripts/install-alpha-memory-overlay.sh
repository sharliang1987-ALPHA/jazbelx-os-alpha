#!/usr/bin/env bash
set -euo pipefail
STAGE="${1:?Uso: install-alpha-memory-overlay.sh STAGE_DIR BUILD_ROOT}"
BUILD_ROOT="${2:?Uso: install-alpha-memory-overlay.sh STAGE_DIR BUILD_ROOT}"
SOURCE="${STAGE%/}/usr/bin/alpha-memory"
DEST="${BUILD_ROOT%/}/config/includes.chroot/usr/bin/alpha-memory"
[[ -f "$SOURCE" && -x "$SOURCE" ]] || { echo "Binario staged ausente o no ejecutable: $SOURCE" >&2; exit 2; }
command -v readelf >/dev/null 2>&1 || { echo "readelf es obligatorio." >&2; exit 2; }
HEADER="$(readelf -h "$SOURCE")"
grep -q 'Class:.*ELF64' <<<"$HEADER"
grep -q 'Machine:.*Advanced Micro Devices X86-64' <<<"$HEADER"
install -D -m 0755 "$SOURCE" "$DEST"
cmp -s "$SOURCE" "$DEST"
test -x "$DEST"
sha256sum "$DEST"
echo "ALPHA MEMORY instalado en el overlay live-build: $DEST"
