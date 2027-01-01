"""Authenticated Guardian PCM input runtime for VAD-gated local ASR."""
from __future__ import annotations
import socket
import threading
from pathlib import Path
from typing import Callable

from alpha_voice_input_pipeline import AlphaVoiceInputPipeline
from guardian_pcm_stream_receiver import GuardianPCMStreamReceiver
from guardian_pcm_worker import GuardianPCMWorker
from guardian_voice_gate import GuardianVoiceGate, VoiceAction

class AlphaGuardianPCMInputRuntimeError(PermissionError):
    pass

class AlphaGuardianPCMInputRuntime:
    """Connect to the desktop PCM broker and run one fail-closed ASR session.

    The snapshot provider must be backed by an authenticated Guardian snapshot
    transport in this process. This class never manufactures permission or consent.
    """
    def __init__(self, *, socket_path: str | Path, expected_broker_uid: int,
                 session_id: str, generation: int, snapshot_provider: Callable,
                 gate: GuardianVoiceGate, pipeline: AlphaVoiceInputPipeline,
                 connection_factory=None, clock_ms=None, max_age_ms=500,
                 read_timeout_seconds=0.25, max_frames=None):
        path = Path(socket_path)
        if not path.is_absolute():
            raise ValueError("PCM broker socket path must be absolute")
        if type(expected_broker_uid) is not int or expected_broker_uid < 0:
            raise ValueError("expected_broker_uid must be non-negative")
        if not isinstance(session_id, str) or not session_id:
            raise ValueError("session_id is required")
        if type(generation) is not int or generation < 1:
            raise ValueError("generation must be positive")
        if not callable(snapshot_provider):
            raise TypeError("snapshot_provider must be callable")
        if not isinstance(gate, GuardianVoiceGate):
            raise TypeError("gate must be GuardianVoiceGate")
        if not isinstance(pipeline, AlphaVoiceInputPipeline):
            raise TypeError("pipeline must be AlphaVoiceInputPipeline")
        if max_frames is not None and (type(max_frames) is not int or max_frames < 1):
            raise ValueError("max_frames must be positive")
        self._path, self._broker_uid = path, expected_broker_uid
        self._session_id, self._generation = session_id, generation
        self._snapshot_provider, self._gate, self._pipeline = snapshot_provider, gate, pipeline
        self._connection_factory = connection_factory or self._connect
        if not callable(self._connection_factory):
            raise TypeError("connection_factory must be callable")
        self._clock = clock_ms or (lambda: __import__("time").monotonic_ns() // 1_000_000)
        if not callable(self._clock):
            raise TypeError("clock_ms must be callable")
        self._max_age, self._read_timeout = max_age_ms, read_timeout_seconds
        self._max_frames = max_frames
        self._lock = threading.RLock()
        self._receiver = None
        self._worker = None
        self._closed = False

    def _connect(self):
        connection = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        connection.settimeout(self._read_timeout)
        try:
            connection.connect(str(self._path))
            return connection
        except Exception:
            connection.close()
            raise

    def _authorized(self):
        try:
            snapshot = self._snapshot_provider()
            if snapshot.generation != self._generation:
                return False
            return self._gate.authorize(VoiceAction.LISTEN, snapshot) is True
        except Exception:
            return False

    @property
    def running(self):
        with self._lock:
            return self._worker is not None and self._worker.running

    def run(self):
        with self._lock:
            if self._closed:
                raise AlphaGuardianPCMInputRuntimeError("PCM input runtime is closed")
            if self._worker is not None:
                raise AlphaGuardianPCMInputRuntimeError("PCM input runtime can only run once")
            if not self._authorized():
                raise AlphaGuardianPCMInputRuntimeError("Guardian denied microphone listening")
            connection = self._connection_factory()
            try:
                receiver = GuardianPCMStreamReceiver(
                    connection, expected_peer_uid=self._broker_uid,
                    session_id=self._session_id, generation=self._generation,
                    clock_ms=self._clock, authorization_check=self._authorized,
                    max_age_ms=self._max_age, read_timeout_seconds=self._read_timeout)
            except Exception:
                connection.close()
                raise
            worker = GuardianPCMWorker(receiver, self._pipeline.process_frame, max_frames=self._max_frames)
            self._receiver, self._worker = receiver, worker
        try:
            return worker.run()
        except Exception as exc:
            raise AlphaGuardianPCMInputRuntimeError("Guardian PCM input worker failed closed") from exc
        finally:
            self._pipeline.reset()

    def stop(self):
        with self._lock:
            worker = self._worker
            self._closed = True
        if worker is not None:
            worker.stop()
        else:
            self._pipeline.reset()

    def close(self):
        self.stop()
        self._pipeline.close()
