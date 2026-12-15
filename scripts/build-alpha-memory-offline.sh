#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
MANIFEST="$ROOT/alpha-layer/alpha-memory/Cargo.toml"
LOCKFILE="$ROOT/alpha-layer/alpha-memory/Cargo.lock"
DESTDIR="${1:-$ROOT/.alpha-memory-stage}"
if [[ "$(uname -s)" != "Linux" || "$(uname -m)" != "x86_64" ]]; then
  echo "ALPHA MEMORY requiere un host Linux x86_64." >&2; exit 2
fi
for command in cargo rustc rustfmt readelf python3; do
  command -v "$command" >/dev/null 2>&1 || { echo "Falta herramienta requerida: $command" >&2; exit 2; }
done
[[ -s "$MANIFEST" ]] || { echo "Cargo.toml no encontrado." >&2; exit 2; }
[[ -s "$LOCKFILE" ]] || { echo "Cargo.lock no existe. Genera, revisa y confirma el lockfile antes de compilar offline." >&2; exit 2; }
export CARGO_NET_OFFLINE=true
cargo fmt --check --manifest-path "$MANIFEST"
python3 "$ROOT/alpha-layer/alpha-memory/tests/test_schema.py"
cargo test --locked --offline --manifest-path "$MANIFEST"
cargo build --locked --offline --release --manifest-path "$MANIFEST"
BIN="$ROOT/alpha-layer/alpha-memory/target/release/alpha-memory"
[[ -s "$BIN" ]] || { echo "No se produjo el binario alpha-memory." >&2; exit 1; }
HEADER="$(readelf -h "$BIN")"
grep -q 'Class:.*ELF64' <<<"$HEADER"
grep -q 'Machine:.*Advanced Micro Devices X86-64' <<<"$HEADER"
install -D -m 0755 "$BIN" "$DESTDIR/usr/bin/alpha-memory"
sha256sum "$DESTDIR/usr/bin/alpha-memory"
python3 "$ROOT/tests/protocol_v1_conformance.py" "$DESTDIR/usr/bin/alpha-memory"
echo "ALPHA MEMORY compilado y validado; staging: $DESTDIR/usr/bin/alpha-memory"
