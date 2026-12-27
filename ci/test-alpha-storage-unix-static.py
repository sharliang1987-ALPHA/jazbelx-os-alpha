#!/usr/bin/env python3
"""Static contract checks for Linux authenticated Unix socket transport."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
UNIX = (ROOT / "alpha-layer/component-sdk/storage/src/unix.rs").read_text()
LIB = (ROOT / "alpha-layer/component-sdk/storage/src/lib.rs").read_text()
README = (ROOT / "alpha-layer/component-sdk/storage/README.md").read_text()


def require(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def main() -> None:
    require("#![cfg(target_os = \"linux\")]" in UNIX, "transport must be Linux-gated")
    require("UnixListener::bind" in UNIX, "missing Unix-domain socket listener")
    require("SO_PEERCRED" in UNIX, "missing kernel peer credential verification")
    require("getsockopt(" in UNIX, "missing getsockopt peer credential call")
    require("pub uid: u32" in UNIX and "pub gid: u32" in UNIX,
            "peer UID/GID must be available to Runtime policy")
    require("resolve_component" in UNIX, "missing Runtime identity resolver")
    require("open_authenticated_session(component_id)" in UNIX,
            "socket peer must be bound to authenticated IPC session")
    require("Permissions::from_mode(0o600)" in UNIX, "socket must be owner-only")
    require("set_read_timeout" in UNIX and "set_write_timeout" in UNIX,
            "missing bounded socket I/O timeouts")
    require("payload_len > IPC_MAX_PAYLOAD_BYTES" in UNIX,
            "payload must be bounded before allocation")
    require("session.close()" in UNIX, "session must close on EOF and transport errors")
    require("serve_one" in UNIX, "missing one-client server entry point")
    require("pub mod unix;" in LIB, "Linux transport module must be exported")
    require("Three Linux transport tests" in README, "README must report Linux test coverage")
    require("resolver must enforce the deployment's" in README,
            "Runtime identity mapping responsibility must be documented")
    print("PASS: Linux Storage IPC transport static contract (15 assertions)")


if __name__ == "__main__":
    main()
