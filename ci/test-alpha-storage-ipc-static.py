#!/usr/bin/env python3
"""Static contract checks for the transport-neutral Storage IPC broker."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
IPC = (ROOT / "alpha-layer/component-sdk/storage/src/ipc.rs").read_text()
HOST = (ROOT / "alpha-layer/component-sdk/storage/src/host_api.rs").read_text()
LIB = (ROOT / "alpha-layer/component-sdk/storage/src/lib.rs").read_text()
README = (ROOT / "alpha-layer/component-sdk/storage/README.md").read_text()


def require(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def main() -> None:
    require('pub const IPC_MAGIC: [u8; 4] = *b"ALPH"' in IPC, "missing protocol magic")
    require("IPC_PROTOCOL_VERSION: u16 = 1" in IPC, "missing protocol version")
    require("IPC_HEADER_BYTES: usize = 28" in IPC, "unexpected fixed header size")
    require("request_id: u64" in IPC, "missing request correlation identifier")
    require("payload_len > IPC_MAX_PAYLOAD_BYTES" in IPC, "missing payload bound")
    require("bytes.len() != IPC_HEADER_BYTES.saturating_add(payload_len)" in IPC,
            "decoder must reject truncated or trailing frame bytes")
    require("authenticated_component_id: &str" in IPC,
            "broker identity must come from the trusted session")
    require("request.status != 0" in IPC, "request status must be validated")
    require("request.kind != IPC_REQUEST_KIND" in IPC, "broker must reject response frames")
    require("dispatch_authenticated(" in IPC, "broker must use authenticated storage dispatch")
    require("authenticated_component_id: &str" in HOST,
            "host dispatch must accept trusted identity out of band")
    require("grants: grants.clone()" in HOST, "dispatch must use shared Runtime grants")
    require("pub struct StorageIpcBroker" in IPC, "missing broker type")
    require("pub use ipc::{IpcFrame, IpcProtocolError, StorageIpcBroker" in LIB,
            "broker API must be exported")
    require("identity is never accepted from frame bytes" in README,
            "README must state the identity trust boundary")
    require("No multi-client worker pool" in README,
            "README must disclose the transport worker-pool limitation")
    require("not a process supervisor or sandbox" in README,
            "README must distinguish IPC transport from process isolation")
    require("broker_returns_permission_denied_for_ungranted_authenticated_component" in IPC,
            "missing negative authorization broker test")
    require("broker_executes_put_and_read_using_session_identity" in IPC,
            "missing broker end-to-end storage operation test")
    require("open_authenticated_session" in IPC, "missing identity-bound IPC session factory")
    require("component_id: String" in IPC, "session must retain authenticated identity")
    require("SessionClosed" in IPC, "closed sessions must reject requests")
    require("authenticated_session_pins_identity_and_rejects_after_close" in IPC,
            "missing pinned-identity session test")
    print("PASS: Storage IPC static contract (22 assertions)")


if __name__ == "__main__":
    main()
