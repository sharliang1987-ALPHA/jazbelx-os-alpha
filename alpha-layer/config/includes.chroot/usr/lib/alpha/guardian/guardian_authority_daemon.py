"""Strict environment-driven entry point for the ALPHA Guardian authority service.

Desktop identity is resolved from the dedicated access group's actual system
membership. The daemon never assumes a numeric UID/GID or a username.
"""
from __future__ import annotations

import grp
import os
import pwd
import signal
import threading
from dataclasses import dataclass
from typing import Mapping

from guardian_authority_service import GuardianAuthorityService


@dataclass(frozen=True)
class GuardianDaemonConfig:
    socket_path: str
    generation_state_path: str
    access_group: str
    expected_uid: int
    allowed_gid: int
    snapshot_socket_path: str
    snapshot_sequence_state_path: str


def _required(env: Mapping[str, str], key: str) -> str:
    value = env.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"missing required environment variable: {key}")
    return value.strip()


def _resolve_group_identity(group_name: str) -> tuple[int, int]:
    try:
        group = grp.getgrnam(group_name)
    except KeyError as exc:
        raise ValueError("Guardian access group does not exist") from exc

    members = set(group.gr_mem)
    candidates = [
        entry for entry in pwd.getpwall()
        if entry.pw_name in members and entry.pw_name != "alpha-guardian"
    ]
    if len(candidates) != 1:
        raise ValueError(
            "Guardian access group must contain exactly one non-service desktop account"
        )
    return candidates[0].pw_uid, group.gr_gid


def load_config(env: Mapping[str, str] | None = None) -> GuardianDaemonConfig:
    source = os.environ if env is None else env
    socket_path = _required(source, "ALPHA_GUARDIAN_SOCKET")
    generation_path = _required(source, "ALPHA_GUARDIAN_GENERATION_STATE")
    access_group = _required(source, "ALPHA_GUARDIAN_ACCESS_GROUP")
    snapshot_base = source.get("ALPHA_GUARDIAN_SNAPSHOT_SOCKET_BASE", "/run/alpha-voice")
    if not isinstance(snapshot_base, str) or not os.path.isabs(snapshot_base):
        raise ValueError("Guardian snapshot socket base must be an absolute path")
    if not os.path.isabs(socket_path) or not os.path.isabs(generation_path):
        raise ValueError("Guardian socket and generation paths must be absolute")
    if any(char.isspace() for char in access_group) or "/" in access_group:
        raise ValueError("Guardian access group name is malformed")

    expected_uid, allowed_gid = _resolve_group_identity(access_group)
    snapshot_socket_path = os.path.join(
        snapshot_base, str(expected_uid), "guardian-snapshot.sock"
    )
    snapshot_sequence_state_path = os.path.join(
        os.path.dirname(generation_path), "snapshot-sequence.json"
    )
    return GuardianDaemonConfig(
        socket_path=socket_path,
        generation_state_path=generation_path,
        access_group=access_group,
        expected_uid=expected_uid,
        allowed_gid=allowed_gid,
        snapshot_socket_path=snapshot_socket_path,
        snapshot_sequence_state_path=snapshot_sequence_state_path,
    )


def main() -> int:
    config = load_config()
    service = GuardianAuthorityService(
        socket_path=config.socket_path,
        generation_state_path=config.generation_state_path,
        expected_uid=config.expected_uid,
        allowed_gid=config.allowed_gid,
        snapshot_socket_path=config.snapshot_socket_path,
        snapshot_sequence_state_path=config.snapshot_sequence_state_path,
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
