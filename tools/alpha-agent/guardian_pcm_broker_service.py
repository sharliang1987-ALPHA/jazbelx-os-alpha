"""Lifecycle coordinator for authenticated Guardian PCM broker connections."""
from __future__ import annotations

import socket
import struct
import threading
from typing import Callable

from guardian_pcm_stream_broker import (
    GuardianPCMStreamBroker,
    GuardianPCMStreamBrokerError,
)
from guardian_voice_gate import GuardianVoiceGate, VoiceAction


class GuardianPCMBrokerServiceError(PermissionError):
    """PCM broker service failed authentication, authority, or lifecycle checks."""


class GuardianPCMBrokerService:
    """Accept one worker, authenticate it, then and only then open PCM capture."""

    def __init__(
        self,
        listener,
        capture_factory: Callable[[], object],
        snapshot_provider: Callable[[], object],
        gate: GuardianVoiceGate,
        *,
        expected_worker_uid: int,
        session_id: str,
        generation: int,
        broker_factory: Callable[..., GuardianPCMStreamBroker] = GuardianPCMStreamBroker,
        clock_ms: Callable[[], int] | None = None,
    ):
        if not callable(capture_factory) or not callable(snapshot_provider):
            raise TypeError("capture_factory and snapshot_provider must be callable")
        if not isinstance(gate, GuardianVoiceGate):
            raise TypeError("gate must be GuardianVoiceGate")
        if type(expected_worker_uid) is not int or expected_worker_uid < 1:
            raise ValueError("expected_worker_uid must be a positive system UID")
        if not isinstance(session_id, str) or not session_id:
            raise ValueError("session_id is required")
        if type(generation) is not int or generation < 1:
            raise ValueError("generation must be positive")
        if not callable(broker_factory):
            raise TypeError("broker_factory must be callable")
        self._listener = listener
        self._capture_factory = capture_factory
        self._snapshot_provider = snapshot_provider
        self._gate = gate
        self._expected_uid = expected_worker_uid
        self._session_id = session_id
        self._generation = generation
        self._broker_factory = broker_factory
        self._clock_ms = clock_ms
        self._lock = threading.RLock()
        self._active: GuardianPCMStreamBroker | None = None
        self._stopping = threading.Event()
        self._closed = False

    @property
    def active(self) -> bool:
        with self._lock:
            return self._active is not None

    def serve_once(
        self,
        *,
        accept_timeout_seconds: float = 0.25,
        frame_timeout_seconds: float = 0.25,
        max_frames: int | None = None,
    ) -> int:
        if max_frames is not None and (type(max_frames) is not int or max_frames < 1):
            raise ValueError("max_frames must be a positive integer")
        with self._lock:
            if self._closed:
                raise GuardianPCMBrokerServiceError("PCM broker service is closed")
            if self._stopping.is_set():
                raise GuardianPCMBrokerServiceError("PCM broker service is stopping")
            if self._active is not None:
                raise GuardianPCMBrokerServiceError("a PCM worker is already connected")
        connection = self._listener.accept(timeout_seconds=accept_timeout_seconds)
        if connection is None:
            return 0
        capture = None
        broker = None
        try:
            # Authenticate kernel-reported peer credentials before invoking the
            # capture factory. The broker repeats this check at its own boundary.
            if not hasattr(socket, "SO_PEERCRED"):
                raise GuardianPCMBrokerServiceError("SO_PEERCRED is unavailable")
            raw = connection.getsockopt(
                socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i")
            )
            pid, uid, gid = struct.unpack("3i", raw)
            if pid <= 0 or uid != self._expected_uid or gid < 0:
                raise GuardianPCMBrokerServiceError("PCM worker peer credentials denied")
            snapshot = self._snapshot_provider()
            self._gate.authorize(VoiceAction.LISTEN, snapshot)
            if snapshot.generation != self._generation:
                raise GuardianPCMBrokerServiceError("Guardian generation changed before PCM capture")
            with self._lock:
                if self._closed or self._stopping.is_set():
                    raise GuardianPCMBrokerServiceError("PCM broker service is stopping")
                capture = self._capture_factory()
            kwargs = {
                "expected_worker_uid": self._expected_uid,
                "session_id": self._session_id,
                "generation": self._generation,
            }
            if self._clock_ms is not None:
                kwargs["clock_ms"] = self._clock_ms
            broker = self._broker_factory(
                connection, capture, self._snapshot_provider, self._gate, **kwargs
            )
            connection = None
            with self._lock:
                if self._closed or self._stopping.is_set():
                    raise GuardianPCMBrokerServiceError("PCM broker service is stopping")
                self._active = broker
            sent = 0
            while not self._stopping.is_set():
                if max_frames is not None and sent >= max_frames:
                    break
                if not broker.send_next_frame(timeout_seconds=frame_timeout_seconds):
                    continue
                sent += 1
            return sent
        except Exception:
            if broker is not None:
                broker.close()
            elif capture is not None:
                try:
                    capture.stop()
                except Exception:
                    pass
            if connection is not None:
                connection.close()
            raise
        finally:
            if broker is not None:
                broker.close()
            with self._lock:
                if self._active is broker:
                    self._active = None

    def stop(self) -> None:
        self._stopping.set()
        with self._lock:
            active = self._active
        if active is not None:
            active.close()

    def close(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._closed = True
        self.stop()
        self._listener.close()

