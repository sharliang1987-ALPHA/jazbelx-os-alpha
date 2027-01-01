"""Guardian voice snapshot publisher for the authenticated Unix-socket ingress.

Sequence allocation is deliberately injected: production must provide a
durable monotonic allocator shared across producer restarts. This client does
not claim peer authentication; the receiving Guardian server verifies the
client's kernel credentials with SO_PEERCRED.
"""
from __future__ import annotations

import json
import socket
import struct
from pathlib import Path
from typing import Callable

from guardian_voice_gate import GuardianVoiceSnapshot


class GuardianSnapshotPublisherError(RuntimeError):
    pass


class GuardianSnapshotUnixPublisher:
    MAX_REPLY_BYTES = 512
    TIMEOUT_SECONDS = 1.0
    PROTOCOL = "alpha.guardian.voice-snapshot.v1"

    def __init__(
        self,
        socket_path: str | Path,
        sequence_provider: Callable[[], int],
        *,
        expected_peer_uid: int | None = None,
        timeout_seconds: float = TIMEOUT_SECONDS,
    ) -> None:
        self.path = Path(socket_path)
        if not self.path.is_absolute() or len(str(self.path).encode()) >= 104:
            raise ValueError("socket_path must be absolute and fit AF_UNIX limits")
        if not callable(sequence_provider):
            raise TypeError("sequence_provider must be callable")
        if type(timeout_seconds) not in (int, float) or not 0.1 <= timeout_seconds <= 10:
            raise ValueError("timeout must be in [0.1, 10] seconds")
        if expected_peer_uid is not None and (type(expected_peer_uid) is not int or expected_peer_uid < 0):
            raise ValueError("expected_peer_uid must be a non-negative integer")
        self._sequence_provider = sequence_provider
        self._expected_peer_uid = expected_peer_uid
        self._timeout = float(timeout_seconds)

    @staticmethod
    def _snapshot_payload(snapshot: GuardianVoiceSnapshot) -> dict:
        if not isinstance(snapshot, GuardianVoiceSnapshot):
            raise GuardianSnapshotPublisherError("snapshot is missing or untyped")
        boolean_fields = (
            "guardian_healthy", "user_consent",
            "microphone_permission", "microphone_available",
            "speaker_permission", "speaker_available",
            "renderer_permission", "renderer_available",
        )
        if any(type(getattr(snapshot, name)) is not bool for name in boolean_fields):
            raise GuardianSnapshotPublisherError("snapshot contains invalid capability types")
        for name in ("captured_monotonic_ms", "generation"):
            value = getattr(snapshot, name)
            if type(value) is not int or value < 0:
                raise GuardianSnapshotPublisherError("snapshot contains invalid numeric fields")
        return {
            name: getattr(snapshot, name)
            for name in boolean_fields + ("captured_monotonic_ms", "generation")
        }

    def publish(self, snapshot: GuardianVoiceSnapshot) -> int:
        fields = self._snapshot_payload(snapshot)
        sequence = self._sequence_provider()
        if type(sequence) is not int or sequence < 0:
            raise GuardianSnapshotPublisherError("durable sequence provider returned an invalid value")
        envelope = {
            "protocol": self.PROTOCOL,
            "sequence": sequence,
            "snapshot": fields,
        }
        raw = json.dumps(envelope, separators=(",", ":"), allow_nan=False).encode("utf-8") + b"\n"
        if len(raw) > 4096:
            raise GuardianSnapshotPublisherError("snapshot frame exceeds protocol limit")

        client = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            client.settimeout(self._timeout)
            client.connect(str(self.path))
            if self._expected_peer_uid is not None:
                if not hasattr(socket, "SO_PEERCRED"):
                    raise GuardianSnapshotPublisherError("SO_PEERCRED is unavailable")
                credentials = client.getsockopt(
                    socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i")
                )
                _pid, peer_uid, _gid = struct.unpack("3i", credentials)
                if peer_uid != self._expected_peer_uid:
                    raise GuardianSnapshotPublisherError("snapshot socket peer UID is not the expected desktop account")
            client.sendall(raw)
            response = self._read_reply(client)
        except GuardianSnapshotPublisherError:
            raise
        except OSError as exc:
            raise GuardianSnapshotPublisherError("Guardian IPC transport failed") from exc
        finally:
            client.close()

        if (
            not isinstance(response, dict)
            or set(response) not in ({"ok", "code"}, {"ok", "code", "sequence"})
            or response.get("ok") is not True
            or response.get("code") != "accepted"
            or response.get("sequence") != sequence
        ):
            raise GuardianSnapshotPublisherError("Guardian did not acknowledge this snapshot sequence")
        return sequence

    def _read_reply(self, client: socket.socket) -> dict:
        data = bytearray()
        while len(data) <= self.MAX_REPLY_BYTES:
            chunk = client.recv(min(128, self.MAX_REPLY_BYTES + 1 - len(data)))
            if not chunk:
                break
            newline = chunk.find(b"\n")
            if newline >= 0:
                data.extend(chunk[:newline])
                if chunk[newline + 1:].strip():
                    raise GuardianSnapshotPublisherError("Guardian reply contains trailing data")
                break
            data.extend(chunk)
        if not data or len(data) > self.MAX_REPLY_BYTES:
            raise GuardianSnapshotPublisherError("Guardian reply is empty or oversized")
        try:
            response = json.loads(data.decode("utf-8"))
        except (UnicodeError, json.JSONDecodeError) as exc:
            raise GuardianSnapshotPublisherError("Guardian reply is invalid JSON") from exc
        return response
