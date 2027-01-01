"""Authenticated AF_UNIX receiver for Guardian-authorized PCM streams.

The receiving worker authenticates the broker with SO_PEERCRED, validates
every bounded frame, and re-checks the live Guardian authorization callback
before each frame read. It does not open audio devices or grant consent.
"""
from __future__ import annotations

import socket
import struct
from typing import Callable

from guardian_pcm_transport_protocol import (
    GuardianPCMFrame,
    GuardianPCMFrameValidator,
    GuardianPCMProtocolError,
    MAX_HEADER_BYTES,
    MAX_PCM_PAYLOAD_BYTES,
    decode_pcm_frame,
)


class GuardianPCMStreamError(PermissionError):
    """PCM stream failed peer, authorization, framing, or freshness checks."""


class GuardianPCMStreamReceiver:
    def __init__(
        self,
        connection: socket.socket,
        *,
        expected_peer_uid: int,
        session_id: str,
        generation: int,
        clock_ms: Callable[[], int],
        authorization_check: Callable[[], bool],
        max_age_ms: int = 500,
        read_timeout_seconds: float = 0.25,
    ):
        if not isinstance(connection, socket.socket):
            raise TypeError("connection must be a socket")
        if type(expected_peer_uid) is not int or expected_peer_uid < 0:
            raise ValueError("expected_peer_uid must be a non-negative integer")
        if not callable(authorization_check):
            raise TypeError("authorization_check must be callable")
        if (type(read_timeout_seconds) not in (int, float)
                or read_timeout_seconds <= 0):
            raise ValueError("read_timeout_seconds must be positive")
        self._connection = connection
        self._authorization_check = authorization_check
        self._closed = False
        if not hasattr(socket, "SO_PEERCRED"):
            raise GuardianPCMStreamError("SO_PEERCRED is unavailable")
        try:
            raw = connection.getsockopt(
                socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i")
            )
            pid, uid, gid = struct.unpack("3i", raw)
        except OSError as exc:
            raise GuardianPCMStreamError("cannot authenticate PCM broker peer") from exc
        if pid <= 0 or uid != expected_peer_uid or gid < 0:
            connection.close()
            self._closed = True
            raise GuardianPCMStreamError("PCM broker peer credentials denied")
        self.peer_pid = pid
        self.peer_uid = uid
        self.peer_gid = gid
        self._validator = GuardianPCMFrameValidator(
            session_id=session_id,
            generation=generation,
            clock_ms=clock_ms,
            max_age_ms=max_age_ms,
        )
        connection.settimeout(read_timeout_seconds)

    @property
    def last_sequence(self) -> int:
        return self._validator.last_sequence

    def _recv_exact(self, size: int) -> bytes:
        chunks = bytearray()
        while len(chunks) < size:
            part = self._connection.recv(size - len(chunks))
            if not part:
                raise GuardianPCMStreamError("PCM broker closed the stream")
            chunks.extend(part)
        return bytes(chunks)

    def read_frame(self) -> GuardianPCMFrame:
        if self._closed:
            raise GuardianPCMStreamError("PCM stream receiver is closed")
        try:
            if self._authorization_check() is not True:
                raise GuardianPCMStreamError("Guardian authorization is not active")
            prefix = self._recv_exact(4)
            header_size = struct.unpack("!I", prefix)[0]
            if not 1 <= header_size <= MAX_HEADER_BYTES:
                raise GuardianPCMStreamError("PCM header length is outside bounds")
            header = self._recv_exact(header_size)
            # Parse only enough untrusted header data to establish a bounded
            # payload read. Full schema validation remains in decode_pcm_frame.
            import json
            try:
                envelope = json.loads(
                    header.decode("utf-8"),
                    object_pairs_hook=_unique_object,
                )
            except (UnicodeError, json.JSONDecodeError, ValueError) as exc:
                raise GuardianPCMStreamError("invalid PCM stream header") from exc
            if not isinstance(envelope, dict):
                raise GuardianPCMStreamError("PCM stream header must be an object")
            payload_size = envelope.get("payload_length")
            if (type(payload_size) is not int
                    or not 1 <= payload_size <= MAX_PCM_PAYLOAD_BYTES):
                raise GuardianPCMStreamError("PCM payload length is outside bounds")
            payload = self._recv_exact(payload_size)
            try:
                frame = decode_pcm_frame(prefix + header + payload)
                validated = self._validator.validate(frame)
                # Revocation during a bounded socket read must discard the
                # just-received frame rather than deliver it after consent ends.
                if self._authorization_check() is not True:
                    raise GuardianPCMStreamError("Guardian authorization was revoked during frame receive")
                return validated
            except GuardianPCMProtocolError as exc:
                raise GuardianPCMStreamError(str(exc)) from exc
        except Exception:
            self.close()
            raise

    def close(self):
        if self._closed:
            return
        self._closed = True
        try:
            self._connection.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        self._connection.close()

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        self.close()


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result
