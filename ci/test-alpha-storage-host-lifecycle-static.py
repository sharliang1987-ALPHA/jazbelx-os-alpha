#!/usr/bin/env python3
"""Static contract checks for StorageHost callback lifecycle ordering."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = (ROOT / "alpha-layer/component-sdk/storage/src/host_api.rs").read_text()
LIB = (ROOT / "alpha-layer/component-sdk/storage/src/lib.rs").read_text()
README = (ROOT / "alpha-layer/component-sdk/storage/README.md").read_text()


def require(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def main() -> None:
    require("struct HostCallGate" in SOURCE, "missing callback admission gate")
    require("in_flight: usize" in SOURCE, "missing in-flight callback counter")
    require("Condvar" in SOURCE, "missing callback drain condition variable")
    require("state.closing" in SOURCE, "missing closed-session rejection")
    require("state.in_flight = state.in_flight.checked_add(1)" in SOURCE,
            "callback admission must increment with overflow protection")
    require("self.drained.wait(state)" in SOURCE, "shutdown must wait for admitted callbacks")
    require(SOURCE.count("context.lifecycle.enter()") >= 2,
            "both ABI callback paths must acquire lifecycle admission")
    require("self.context.grants.revoke(&self.context.component_id)" in SOURCE,
            "shutdown must revoke the authenticated component grants")
    require("self.context.lifecycle.close_and_drain()" in SOURCE,
            "shutdown must close and drain the callback gate")
    require("impl<B: StorageBackend + Send + 'static> Drop for StorageHost<B>" in SOURCE,
            "missing best-effort host teardown")
    require("pub use host_api::{HostLifecycleError, StorageHost" in LIB,
            "lifecycle error must be exported")
    require("stop/destroy the component" in SOURCE,
            "Runtime quiescence obligation must be documented in code")
    require("three additional lifecycle tests" in " ".join(README.split()),
            "README must document lifecycle coverage")
    print("PASS: StorageHost lifecycle static contract (13 assertions)")


if __name__ == "__main__":
    main()
