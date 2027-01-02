"""Explicit-consent coordinator for ALPHA's desktop microphone input session.

This host composes the existing desktop PCM broker with the isolated ASR
worker launcher supplied by the platform integration. It never starts capture
during bind/start and never infers OS permission from PipeWire availability.
"""
from __future__ import annotations

import json
import threading
from enum import Enum
from typing import Callable

from guardian_pcm_broker_service import GuardianPCMBrokerService
from guardian_voice_gate import GuardianVoiceGate, VoiceAction, GuardianVoiceSnapshot

def _unique_transcript_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate transcript JSON key")
        result[key] = value
    return result


def _reject_transcript_constant(value):
    raise ValueError("non-finite JSON constant is forbidden: " + value)



class AlphaVoiceInputHostError(RuntimeError):
    pass


class AlphaVoiceInputHostState(str, Enum):
    NEW = "new"
    BOUND = "bound"
    LISTENING = "listening"
    STOPPING = "stopping"
    STOPPED = "stopped"
    FAILED = "failed"


class AlphaVoiceInputServiceHost:
    """Bind Guardian first; start microphone and ASR only after explicit consent."""

    def __init__(self, *, authority, snapshot_provider: Callable,
                 gate: GuardianVoiceGate, listener, capture_factory: Callable,
                 expected_worker_uid: int, pcm_socket: str, snapshot_socket: str,
                 desktop_uid: int, worker_uid: int, transport_gid: int,
                 model_dir: str, worker_launcher: Callable,
                 on_transcript: Callable, profile_path: str = "/etc/alpha/alpha-asr-profile.json",
                 broker_service_factory=GuardianPCMBrokerService):
        required = ("bind", "revalidate", "grant_consent", "revoke_consent")
        if not all(callable(getattr(authority, name, None)) for name in required):
            raise TypeError("authority must implement Guardian session lifecycle operations")
        if not callable(snapshot_provider) or not callable(capture_factory):
            raise TypeError("snapshot_provider and capture_factory must be callable")
        if not isinstance(gate, GuardianVoiceGate):
            raise TypeError("gate must be GuardianVoiceGate")
        if not callable(worker_launcher) or not callable(on_transcript):
            raise TypeError("worker_launcher and on_transcript must be callable")
        if not callable(getattr(listener, "bind", None)) or not callable(getattr(listener, "close", None)):
            raise TypeError("listener must implement bind and close")
        for name, value in (("expected_worker_uid", expected_worker_uid),
                            ("desktop_uid", desktop_uid), ("worker_uid", worker_uid),
                            ("transport_gid", transport_gid)):
            if type(value) is not int or value < 1:
                raise ValueError(name + " must be a positive system identity")
        for name, value in (("pcm_socket", pcm_socket), ("snapshot_socket", snapshot_socket),
                            ("model_dir", model_dir), ("profile_path", profile_path)):
            if not isinstance(value, str) or not value.startswith("/"):
                raise ValueError(name + " must be an absolute path")
        if not callable(broker_service_factory):
            raise TypeError("broker_service_factory must be callable")
        self._authority, self._snapshot_provider, self._gate = authority, snapshot_provider, gate
        self._listener, self._capture_factory = listener, capture_factory
        self._expected_worker_uid = expected_worker_uid
        self._pcm_socket, self._snapshot_socket = pcm_socket, snapshot_socket
        self._desktop_uid, self._worker_uid, self._transport_gid = desktop_uid, worker_uid, transport_gid
        self._model_dir, self._profile_path = model_dir, profile_path
        self._worker_launcher, self._on_transcript = worker_launcher, on_transcript
        self._broker_factory = broker_service_factory
        self._lock = threading.RLock()
        self._state = AlphaVoiceInputHostState.NEW
        self._session_id = None
        self._generation = None
        self._broker = None
        self._broker_thread = None
        self._worker = None
        self._consent = False
        self._error = None

    def set_transcript_handler(self, handler: Callable):
        """Install the application transcript handoff before binding or capture."""
        if not callable(handler):
            raise TypeError("transcript handler must be callable")
        with self._lock:
            if self._state is not AlphaVoiceInputHostState.NEW:
                raise AlphaVoiceInputHostError("transcript handler can only be set before binding")
            self._on_transcript = handler

    @property
    def state(self):
        with self._lock:
            return self._state

    @property
    def error(self):
        with self._lock:
            return self._error

    @property
    def session(self):
        with self._lock:
            return self._session_id, self._generation

    def bind(self):
        """Standalone compatibility path: create a Guardian binding once."""
        with self._lock:
            if self._state is not AlphaVoiceInputHostState.NEW:
                raise AlphaVoiceInputHostError("input host can only bind once")
        result = self._authority.bind()
        self.bind_session(result.session_id, result.generation)
        return result

    def bind_session(self, session_id: str, generation: int):
        """Adopt an already-bound desktop Guardian session without rebinding."""
        if not isinstance(session_id, str) or not session_id:
            raise AlphaVoiceInputHostError("Guardian session id is invalid")
        if type(generation) is not int or generation < 1:
            raise AlphaVoiceInputHostError("Guardian session generation is invalid")
        with self._lock:
            if self._state is not AlphaVoiceInputHostState.NEW:
                raise AlphaVoiceInputHostError("input host can only bind once")
            self._session_id, self._generation = session_id, generation
            self._state = AlphaVoiceInputHostState.BOUND
            return (session_id, generation)

    def grant_listen_consent(self):
        with self._lock:
            if self._state is not AlphaVoiceInputHostState.BOUND:
                raise AlphaVoiceInputHostError("Guardian session is not bound")
            result = self._authority.grant_consent(("microphone", "renderer"))
            snapshot = self._snapshot_provider()
            if (not isinstance(snapshot, GuardianVoiceSnapshot)
                    or snapshot.generation != self._generation
                    or not snapshot.user_consent):
                self._authority.revoke_consent(["microphone"])
                raise AlphaVoiceInputHostError("Guardian did not confirm current microphone consent")
            self._consent = True
            return result

    def _accept_transcript_line(self, line):
        if not isinstance(line, (str, bytes)) or len(line) > 16384:
            raise AlphaVoiceInputHostError("ASR worker emitted an invalid transcript record")
        try:
            event = json.loads(line, object_pairs_hook=_unique_transcript_object,
                               parse_constant=_reject_transcript_constant)
        except (UnicodeError, json.JSONDecodeError, ValueError) as exc:
            raise AlphaVoiceInputHostError("ASR worker emitted invalid JSON") from exc
        if (not isinstance(event, dict)
                or set(event) != {"type", "session_id", "generation", "text", "final", "audio_duration_ms"}
                or event["type"] != "alpha.transcript"
                or event["session_id"] != self._session_id
                or type(event["generation"]) is not int
                or event["generation"] != self._generation
                or not isinstance(event["text"], str)
                or len(event["text"]) > 4000
                or "\x00" in event["text"]
                or type(event["final"]) is not bool
                or type(event["audio_duration_ms"]) is not int
                or not 0 <= event["audio_duration_ms"] <= 30000):
            raise AlphaVoiceInputHostError("ASR transcript does not match the bound Guardian session")
        if event["text"].strip():
            # Serialize delivery with stop/revoke so no transcript crosses the
            # application boundary after the listen authority has been withdrawn.
            with self._lock:
                if (self._state is not AlphaVoiceInputHostState.LISTENING
                        or not self._consent):
                    return False
                self._on_transcript(event)
                return True
        return False

    def start_listening(self):
        with self._lock:
            if self._state is not AlphaVoiceInputHostState.BOUND or not self._consent:
                raise AlphaVoiceInputHostError("explicit Guardian microphone consent is required")
            result = self._authority.revalidate()
            if result.session_id != self._session_id or result.generation != self._generation:
                self._consent = False
                self._authority.revoke_consent(["microphone"])
                raise AlphaVoiceInputHostError("Guardian session changed; bind and consent again")
            snapshot = self._snapshot_provider()
            self._gate.authorize(VoiceAction.LISTEN, snapshot)
            if snapshot.generation != self._generation:
                raise AlphaVoiceInputHostError("Guardian generation changed before capture")
            self._listener.bind()
            try:
                broker = self._broker_factory(
                    self._listener, self._capture_factory, self._snapshot_provider, self._gate,
                    expected_worker_uid=self._expected_worker_uid,
                    session_id=self._session_id, generation=self._generation)
            except Exception:
                self._listener.close()
                raise
            argv = [
                "/usr/bin/python3", "/usr/lib/alpha/alpha_voice_asr_worker.py",
                "--pcm-socket", self._pcm_socket,
                "--snapshot-socket", self._snapshot_socket,
                "--broker-uid", str(self._desktop_uid),
                "--desktop-uid", str(self._desktop_uid),
                "--worker-uid", str(self._worker_uid),
                "--transport-gid", str(self._transport_gid),
                "--session-id", self._session_id,
                "--generation", str(self._generation),
                "--model-dir", self._model_dir,
                "--profile", self._profile_path,
            ]
            self._broker = broker
            self._state = AlphaVoiceInputHostState.LISTENING
            self._broker_thread = threading.Thread(
                target=self._serve_broker, name="alpha-guardian-pcm-broker", daemon=True)
            try:
                self._broker_thread.start()
                self._worker = self._worker_launcher(argv, self._accept_transcript_line)
                if self._worker is None:
                    raise AlphaVoiceInputHostError("ASR worker launcher returned no process handle")
                if self._state is not AlphaVoiceInputHostState.LISTENING:
                    self._terminate_worker()
                    raise AlphaVoiceInputHostError("PCM broker failed while the ASR worker was starting")
            except Exception as exc:
                with self._lock:
                    self._state = AlphaVoiceInputHostState.FAILED
                    self._error = exc
                    self._consent = False
                    if self._broker is broker:
                        self._broker = None
                    thread = self._broker_thread
                    self._broker_thread = None
                    worker = self._worker
                    self._worker = None
                try:
                    broker.close()
                except Exception:
                    pass
                if thread is not None and thread is not threading.current_thread():
                    thread.join(timeout=2.0)
                self._terminate_handle(worker)
                try:
                    self._authority.revoke_consent(["microphone"])
                except Exception:
                    pass
                raise AlphaVoiceInputHostError("could not start the Guardian-gated ASR session") from exc

    def _serve_broker(self):
        try:
            while True:
                with self._lock:
                    broker, state = self._broker, self._state
                if broker is None or state is not AlphaVoiceInputHostState.LISTENING:
                    return
                broker.serve_once(accept_timeout_seconds=0.25, frame_timeout_seconds=0.25)
                with self._lock:
                    if self._state is not AlphaVoiceInputHostState.LISTENING:
                        return
        except Exception as exc:
            with self._lock:
                if self._state is AlphaVoiceInputHostState.LISTENING:
                    self._error = exc
                    self._state = AlphaVoiceInputHostState.FAILED
                broker = self._broker
                self._broker = None
                self._consent = False
            if broker is not None:
                try:
                    broker.close()
                except Exception:
                    pass
            try:
                self._authority.revoke_consent(["microphone"])
            except Exception:
                pass
            self._terminate_worker()

    def revoke_listen_consent(self):
        with self._lock:
            had_consent = self._consent
            self._consent = False
        try:
            if had_consent:
                self._authority.revoke_consent(["microphone"])
        finally:
            self.stop_listening()

    def stop_listening(self):
        with self._lock:
            broker, worker, thread = self._broker, self._worker, self._broker_thread
            self._broker = self._worker = self._broker_thread = None
            if self._state not in {AlphaVoiceInputHostState.STOPPED, AlphaVoiceInputHostState.NEW}:
                self._state = AlphaVoiceInputHostState.STOPPING
        if broker is not None:
            broker.close()
        self._terminate_handle(worker)
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=2.0)
        with self._lock:
            if self._state is not AlphaVoiceInputHostState.FAILED:
                self._state = AlphaVoiceInputHostState.BOUND if self._session_id else AlphaVoiceInputHostState.STOPPED

    def _terminate_worker(self):
        with self._lock:
            worker = self._worker
            self._worker = None
        self._terminate_handle(worker)

    @staticmethod
    def _terminate_handle(worker):
        if worker is None:
            return
        try:
            if worker.poll() is None:
                worker.terminate()
                try:
                    worker.wait(timeout=1.0)
                except Exception:
                    worker.kill()
        except Exception:
            pass

    def close(self):
        try:
            self.revoke_listen_consent()
        except Exception:
            self.stop_listening()
        with self._lock:
            self._state = AlphaVoiceInputHostState.STOPPED
            self._session_id = self._generation = None

