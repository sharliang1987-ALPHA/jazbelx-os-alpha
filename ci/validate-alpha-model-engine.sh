#!/bin/sh
# Low-resource, offline validation for the dependency-free ALPHA Model Engine.
# Run from any directory with: sh ci/validate-alpha-model-engine.sh
set -eu

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
MANIFEST="$ROOT/alpha-layer/model-engine/Cargo.toml"

if ! command -v rustc >/dev/null 2>&1; then
    echo "ERROR: rustc is not installed; no compilation or tests were run." >&2
    exit 127
fi
if ! command -v cargo >/dev/null 2>&1; then
    echo "ERROR: cargo is not installed; no compilation or tests were run." >&2
    exit 127
fi

echo "== Rust toolchain =="
rustc --version
cargo --version

# Keep memory and CPU use bounded; this crate currently has no dependencies.
export CARGO_BUILD_JOBS=1
export CARGO_INCREMENTAL=0
export CARGO_NET_OFFLINE=true
export RUSTFLAGS="-C debuginfo=0"

echo "== Offline unit tests =="
cargo test --offline --manifest-path "$MANIFEST"

if command -v rustfmt >/dev/null 2>&1; then
    echo "== Formatting check =="
    rustfmt --edition 2021 --check "$ROOT/alpha-layer/model-engine/src/lib.rs"
else
    echo "NOTICE: rustfmt is unavailable; formatting check was skipped." >&2
fi

echo "VALIDATION PASSED: offline unit tests completed successfully."
