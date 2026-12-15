#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
BINARY="${1:?usage: run-alpha-os-validation.sh /absolute/path/to/alpha-memory}"
BINARY="$(readlink -f -- "$BINARY")"
if [[ ! -f "$BINARY" || ! -x "$BINARY" ]]; then
  echo "Alpha Memory binary missing or not executable: $BINARY" >&2
  exit 2
fi
if ! command -v readelf >/dev/null 2>&1; then
  echo "readelf is required." >&2
  exit 2
fi
HEADER="$(readelf -h "$BINARY")"
grep -q 'Class:.*ELF64' <<<"$HEADER"
grep -q 'Machine:.*Advanced Micro Devices X86-64' <<<"$HEADER"
echo "== Rust engine protocol-v1 black-box conformance =="
python3 "$ROOT/tests/protocol_v1_conformance.py" "$BINARY"
echo "PASS: protocol-v1 conformance completed."
