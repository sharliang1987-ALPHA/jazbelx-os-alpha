"""Strict environment-driven entry point for the ALPHA Guardian authority service.

The installer/system manager must supply all identity and path values. No UID,
GID, socket path, or persistent-state location is inferred by this module.
"""
from __future__ import annotations

import os
import signal
import threading
from dataclasses import dataclass
from typing import Mapping

from guardian_authority_service import GuardianAuthorityService


@dataclass(frozen=True)
class GuardianDaemonConfig:
    socket_path: str
    generation_state_path: str
    expected_uid: int
    allowed_gid: int


def _required(env: Mapping[str, str], key: str) -> str:
    value = env.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"missing required environment variable: {key}")
    return value.strip()


def load_config(env: Mapping[str, str] | None = None) -> GuardianDaemonConfig:
    source = os.environ if env is None else env
    socket_path = _required(source, "ALPHA_GUARDIAN_SOCKET")
    generation_path = _required(source, "ALPHA_GUARDIAN_GENERATION_STATE")
    if not os.path.isabs(socket_path) or not os.path.isabs(generation_path):
        raise ValueError("Guardian socket and generation paths must be absolute")

    parsed: dict[str, int] = {}
    for key in ("ALPHA_GUARDIAN_DESKTOP_UID", "ALPHA_GUARDIAN_ACCESS_GID"):
        raw = _required(source, key)
        if not raw.isascii() or not raw.isdecimal():
            raise ValueError(f"{key} must be a non-negative decimal integer")
        parsed[key] = int(raw, 10)

    return GuardianDaemonConfig(
        socket_path=socket_path,
        generation_state_path=generation_path,
        expected_uid=parsed["ALPHA_GUARDIAN_DESKTOP_UID"],
        allowed_gid=parsed["ALPHA_GUARDIAN_ACCESS_GID"],
    )


def main() -> int:
    config = load_config()
    service = GuardianAuthorityService(
        socket_path=config.socket_path,
        generation_state_path=config.generation_state_path,
        expected_uid=config.expected_uid,
        allowed_gid=config.allowed_gid,
    )
    stop_requested = threading.Event()

    def request_stop(_signum, _frame):
        stop_requested.set()

    previous = {}
    for signum in (signal.SIGTERM, signal.SIGINT):
        previous[signum] = signal.signal(signum, request_stop)

    try:
        service.start()
        stop_requested.wait()
    finally:
        try:
            service.close()
        finally:
            for signum, handler in previous.items():
                signal.signal(signum, handler)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
