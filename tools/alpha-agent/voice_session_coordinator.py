"""Guardian-gated, session-scoped ALPHA voice synthesis lifecycle."""
from __future__ import annotations
import threading
from enum import Enum
from typing import Callable, Iterator
from audio_session_clock import AudioInterruption, AudioSessionClock, AudioSessionState
from guardian_tts_revocation import GuardianTTSRevocationRegistry
from guardian_voice_gate import GuardianVoiceGate, GuardianVoiceSnapshot, VoiceAction
from tts_contract import AudioChunk, SynthesisRequest


class VoiceSessionError(RuntimeError):
    pass


class VoiceSessionState(str, Enum):
    ACTIVE = "active"
    COMPLETED = "completed"
    STOPPED = "stopped"
    REVOKED = "revoked"
    FAILED = "failed"


class VoiceSynthesisSession(Iterator[AudioChunk]):
    """One authorized output session. The session itself is Guardian-revocable."""
    def __init__(self, session_id: str, worker, source, gate: GuardianVoiceGate,
                 snapshot_provider: Callable[[], GuardianVoiceSnapshot],
                 registry: GuardianTTSRevocationRegistry, clock_ms: Callable[[], int],
                 on_finish: Callable[[str, "VoiceSynthesisSession"], None]):
        self.session_id = session_id
        self._worker = worker
        self._source = iter(source)
        self._gate = gate
        self._snapshot_provider = snapshot_provider
        self._registry = registry
        self._on_finish = on_finish
        self._lock = threading.RLock()
        self._revocation_requested = threading.Event()
        self._state = VoiceSessionState.ACTIVE
        self._saw_final = False
        self._clock = AudioSessionClock(session_id, clock_ms=clock_ms)
        self._clock.start()

    @property
    def state(self) -> VoiceSessionState:
        with self._lock:
            return self._state

    @property
    def audio_state(self) -> AudioSessionState:
        return self._clock.state

    def __iter__(self):
        return self

    def __next__(self) -> AudioChunk:
        with self._lock:
            if self._state is not VoiceSessionState.ACTIVE:
                raise StopIteration
            try:
                self._gate.authorize(VoiceAction.SPEAK, self._snapshot_provider())
                chunk = next(self._source)
                if self._revocation_requested.is_set():
                    self._finish(VoiceSessionState.REVOKED)
                    raise StopIteration
                if not isinstance(chunk, AudioChunk) or chunk.request_id != self.session_id:
                    raise VoiceSessionError("TTS worker returned an invalid session chunk")
                if self._saw_final:
                    raise VoiceSessionError("TTS worker emitted data after final chunk")
                if chunk.final:
                    self._saw_final = True
                    try:
                        next(self._source)
                    except StopIteration:
                        self._finish(VoiceSessionState.COMPLETED)
                    else:
                        raise VoiceSessionError("TTS worker emitted data after final chunk")
                return chunk
            except StopIteration:
                if self._state is not VoiceSessionState.ACTIVE:
                    raise
                self._fail("TTS stream ended without a final chunk")
                raise VoiceSessionError("TTS stream ended without a final chunk")
            except Exception:
                if self._revocation_requested.is_set():
                    self._finish(VoiceSessionState.REVOKED)
                    raise StopIteration
                if self._state is VoiceSessionState.ACTIVE:
                    self._fail("voice synthesis failed or authorization was withdrawn")
                raise

    def _finish(self, state: VoiceSessionState) -> None:
        if self._state is not VoiceSessionState.ACTIVE:
            return
        self._state = state
        if state is VoiceSessionState.COMPLETED:
            self._clock.complete()
        elif state is VoiceSessionState.REVOKED:
            self._clock.interrupt(AudioInterruption.GUARDIAN_REVOKED)
        elif state is VoiceSessionState.FAILED:
            self._clock.interrupt(AudioInterruption.RENDERER_UNAVAILABLE)
        else:
            self._clock.stop()
        self._registry.unregister(self.session_id, self)
        self._on_finish(self.session_id, self)

    def _fail(self, _reason: str) -> None:
        try:
            self._worker.cancel_current()
        finally:
            close = getattr(self._source, "close", None)
            if callable(close):
                try:
                    close()
                except Exception:
                    pass
            self._finish(VoiceSessionState.FAILED)

    def close(self) -> None:
        with self._lock:
            if self._state is not VoiceSessionState.ACTIVE:
                return
            try:
                self._worker.cancel_current()
            finally:
                close = getattr(self._source, "close", None)
                if callable(close):
                    try:
                        close()
                    except Exception:
                        pass
                self._finish(VoiceSessionState.STOPPED)

    def revoke(self) -> bool:
        """Guardian callback. Kill the worker without waiting for the stream lock."""
        if self._state is not VoiceSessionState.ACTIVE or self._revocation_requested.is_set():
            return False
        # Do not acquire the session lock before terminating the worker: __next__
        # may be blocked in socket receive while holding it.
        self._revocation_requested.set()
        try:
            self._worker.revoke()
        finally:
            with self._lock:
                self._finish(VoiceSessionState.REVOKED)
        return True


class VoiceSessionCoordinator:
    """Creates a fresh, one-session worker only after Guardian authorizes speech."""
    def __init__(self, gate: GuardianVoiceGate, registry: GuardianTTSRevocationRegistry,
                 worker_factory: Callable[[], object], snapshot_provider: Callable[[], GuardianVoiceSnapshot],
                 *, clock_ms: Callable[[], int]):
        if not isinstance(gate, GuardianVoiceGate):
            raise TypeError("gate must be GuardianVoiceGate")
        if not isinstance(registry, GuardianTTSRevocationRegistry):
            raise TypeError("registry must be GuardianTTSRevocationRegistry")
        if not callable(worker_factory) or not callable(snapshot_provider) or not callable(clock_ms):
            raise TypeError("worker_factory, snapshot_provider and clock_ms must be callable")
        self._gate, self._registry = gate, registry
        self._worker_factory, self._snapshot_provider = worker_factory, snapshot_provider
        self._clock_ms = clock_ms
        self._lock = threading.RLock()
        self._sessions: dict[str, VoiceSynthesisSession] = {}

    @property
    def snapshot_provider(self):
        """Exact provider callable used for per-chunk Guardian reauthorization."""
        return self._snapshot_provider

    @property
    def active_sessions(self) -> tuple[str, ...]:
        with self._lock:
            return tuple(sorted(self._sessions))

    def start(self, request: SynthesisRequest, provider_id: str,
              snapshot: GuardianVoiceSnapshot) -> VoiceSynthesisSession:
        if not isinstance(request, SynthesisRequest):
            raise VoiceSessionError("request must be a validated SynthesisRequest")
        if not isinstance(provider_id, str) or not provider_id:
            raise VoiceSessionError("provider_id is required")
        self._gate.authorize(VoiceAction.SPEAK, snapshot)
        session_id = request.request_id
        with self._lock:
            if session_id in self._sessions:
                raise VoiceSessionError("voice session ID is already active")
            worker = self._worker_factory()
            if not callable(getattr(worker, "synthesize", None)) or not callable(getattr(worker, "revoke", None)):
                raise VoiceSessionError("worker does not implement the supervised TTS contract")
            source = worker.synthesize(request, provider_id)
            session = VoiceSynthesisSession(session_id, worker, source, self._gate,
                self._snapshot_provider, self._registry, self._clock_ms, self._on_finish)
            try:
                self._registry.register(session_id, session)
            except Exception:
                worker.revoke()
                raise
            self._sessions[session_id] = session
            return session

    def _on_finish(self, session_id: str, session: VoiceSynthesisSession) -> None:
        with self._lock:
            if self._sessions.get(session_id) is session:
                del self._sessions[session_id]

    def close_all(self) -> None:
        with self._lock:
            sessions = tuple(self._sessions.values())
        for session in sessions:
            session.close()
