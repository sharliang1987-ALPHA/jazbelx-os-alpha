#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
MANIFEST="$ROOT/alpha-layer/alpha-memory/Cargo.toml"
LOCKFILE="$ROOT/alpha-layer/alpha-memory/Cargo.lock"
DESTDIR="${1:-$ROOT/.alpha-memory-stage}"

if [[ "$(uname -s)" != "Linux" || "$(uname -m)" != "x86_64" ]]; then
  echo "ALPHA MEMORY packaging requires a Linux x86_64 build host." >&2
  exit 2
fi
if ! command -v cargo >/dev/null 2>&1 || ! command -v rustc >/dev/null 2>&1; then
  echo "Rust toolchain missing: cargo and rustc are required." >&2
  exit 2
fi
if [[ ! -s "$LOCKFILE" ]]; then
  echo "Cargo.lock is missing. Generate and review it once, then commit it before offline builds." >&2
  exit 2
fi

export CARGO_NET_OFFLINE=true
cargo test --locked --offline --manifest-path "$MANIFEST"
cargo build --locked --offline --release --manifest-path "$MANIFEST"

BIN="$ROOT/alpha-layer/alpha-memory/target/release/alpha-memory"
if [[ ! -s "$BIN" ]]; then
  echo "Expected release binary was not produced." >&2
  exit 1
fi
if command -v readelf >/dev/null 2>&1; then
  readelf -h "$BIN" | grep -q 'Class:.*ELF64'
  readelf -h "$BIN" | grep -q 'Machine:.*Advanced Micro Devices X86-64'
fi

install -D -m 0755 "$BIN" "$DESTDIR/usr/bin/alpha-memory"
test -x "$DESTDIR/usr/bin/alpha-memory"
printf 'ALPHA MEMORY staged at: %s\n' "$DESTDIR/usr/bin/alpha-memory"
