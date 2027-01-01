"""Session-side sender for Guardian-authorized PCM over an authenticated AF_UNIX socket.

The broker runs in the logged-in desktop session so PipeWire access is
available there. The receiving alpha-voice worker remains isolated. This
class accepts an already-connected socket; socket discovery/activation and
OS permission evidence remain deployment responsibilities.
"""
from __future__ import annotations

import socket
import struct
import time
from typing import Callable

from guardian_pcm_transport_protocol import (
    GuardianPCMFrame,
    GuardianPCMProtocolError,
    MAX_PCM_PAYLOAD_BYTES,
    encode_pcm_frame,
)
from guardian_voice_gate import GuardianVoiceGate, VoiceAction
from pipewire_audio_input_capture import PCMInputFormat


class GuardianPCMStreamBrokerError(PermissionError):
    """Broker peer, capture, or Guardian authorization check failed."""


class GuardianPCMStreamBroker:
    def __init__(
        self,
        connection: socket.socket,
        capture,
        snapshot_provider: Callable,
        gate: GuardianVoiceGate,
        *,
        expected_worker_uid: int,
        session_id: str,
        generation: int,
        audio_format: PCMInputFormat | None = None,
        clock_ms: Callable[[], int] | None = None,
        max_payload_bytes: int = MAX_PCM_PAYLOAD_BYTES,
    ):
        if not isinstance(connection, socket.socket):
            raise TypeError("connection must be a socket")
        if not callable(snapshot_provider):
            raise TypeError("snapshot_provider must be callable")
        if not isinstance(gate, GuardianVoiceGate):
            raise TypeError("gate must be a GuardianVoiceGate")
        if type(expected_worker_uid) is not int or expected_worker_uid < 1:
            raise ValueError("expected_worker_uid must be a positive system UID")
        if not isinstance(session_id, str) or not session_id:
            raise ValueError("session_id is required")
        if type(generation) is not int or generation < 1:
            raise ValueError("generation must be positive")
        if type(max_payload_bytes) is not int or not 2 <= max_payload_bytes <= MAX_PCM_PAYLOAD_BYTES:
            raise ValueError("max_payload_bytes is outside protocol bounds")
        self._connection = connection
        self._capture = capture
        self._snapshot_provider = snapshot_provider
        self._gate = gate
        self._session_id = session_id
        self._generation = generation
        self._format = audio_format or PCMInputFormat()
        if not isinstance(self._format, PCMInputFormat):
            raise TypeError("audio_format must be PCMInputFormat")
        self._clock = clock_ms or (lambda: time.monotonic_ns() // 1_000_000)
        if not callable(self._clock):
            raise TypeError("clock_ms must be callable")
        self._max_payload = max_payload_bytes
        self._sequence = 0
        self._closed = False
        if not hasattr(socket, "SO_PEERCRED"):
            connection.close()
            raise GuardianPCMStreamBrokerError("SO_PEERCRED is unavailable")
        try:
            raw = connection.getsockopt(
                socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i")
            )
            pid, uid, gid = struct.unpack("3i", raw)
        except OSError as exc:
            connection.close()
            raise GuardianPCMStreamBrokerError("cannot authenticate alpha-voice worker") from exc
        if pid <= 0 or uid != expected_worker_uid or gid < 0:
            connection.close()
            self._closed = True
            raise GuardianPCMStreamBrokerError("connected PCM consumer is not alpha-voice")
        self.peer_pid, self.peer_uid, self.peer_gid = pid, uid, gid

    @property
    def last_sequence(self) -> int:
        return self._sequence - 1

    def send_next_frame(self, *, timeout_seconds: float = 0.25) -> bool:
        if self._closed:
            raise GuardianPCMStreamBrokerError("PCM broker is closed")
        try:
            snapshot = self._snapshot_provider()
            self._gate.authorize(VoiceAction.LISTEN, snapshot)
            if snapshot.generation != self._generation:
                raise GuardianPCMStreamBrokerError("Guardian generation changed; stream must restart")
            payload = self._capture.read_chunk(timeout_seconds=timeout_seconds)
            if payload is None:
                return False
            if not isinstance(payload, bytes) or not 1 <= len(payload) <= self._max_payload:
                raise GuardianPCMStreamBrokerError("capture returned an invalid or oversized PCM chunk")
            if len(payload) % self._format.frame_bytes:
                raise GuardianPCMStreamBrokerError("capture returned unaligned PCM samples")
            # Re-read trusted authority after capture and immediately before
            # releasing bytes to the worker. A new generation always requires
            # a fresh stream instance and sequence space.
            current = self._snapshot_provider()
            self._gate.authorize(VoiceAction.LISTEN, current)
            if current.generation != self._generation or current != snapshot:
                raise GuardianPCMStreamBrokerError("Guardian authority changed during PCM capture")
            frame = GuardianPCMFrame(
                session_id=self._session_id,
                generation=self._generation,
                sequence=self._sequence,
                captured_monotonic_ms=self._clock(),
                sample_rate_hz=self._format.sample_rate_hz,
                channels=self._format.channels,
                payload=payload,
            )
            packet = encode_pcm_frame(frame)
            self._connection.sendall(packet)
            self._sequence += 1
            return True
        except Exception:
            self.close()
            raise

    def close(self):
        if self._closed:
            return
        self._closed = True
        try:
            self._capture.stop()
        except Exception:
            pass
        try:
            self._connection.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        self._connection.close()

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        self.close()
