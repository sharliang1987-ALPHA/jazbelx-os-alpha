"""Single lifecycle composition for ALPHA Guardian-gated spoken responses.
This layer composes existing contracts; it does not create a second TTS engine,
Guardian policy, or audio backend.
"""
from __future__ import annotations
import threading
from typing import Callable
from alpha_voice_response_bridge import AlphaVoiceResponseBridge
from alpha_voice_service_host import AlphaVoiceServiceHost
from audio_output_pump import AudioOutputPump
from voice_session_coordinator import VoiceSessionCoordinator, VoiceSynthesisSession

class AlphaVoiceRuntimeError(RuntimeError):
    pass

class AlphaVoiceRuntime:
    """Own one bridge/host composition and expose explicit speak/stop/close."""
    def __init__(self, *, host: AlphaVoiceServiceHost,
                 coordinator: VoiceSessionCoordinator,
                 output_pump_factory: Callable[[], AudioOutputPump],
                 provider_id: str, profile_id: str = "alpha-warm-mx-v1",
                 max_response_chars: int = 4000):
        if not isinstance(host, AlphaVoiceServiceHost):
            raise TypeError("host must be an AlphaVoiceServiceHost")
        if not isinstance(coordinator, VoiceSessionCoordinator):
            raise TypeError("coordinator must be a VoiceSessionCoordinator")
        if not callable(output_pump_factory):
            raise TypeError("output_pump_factory must be callable")
        try:
            provider = host.snapshot_provider
        except Exception as exc:
            raise AlphaVoiceRuntimeError("host must have Guardian snapshot IPC configured") from exc
        if coordinator.snapshot_provider is not provider:
            raise AlphaVoiceRuntimeError("host and coordinator must share the exact Guardian snapshot provider")
        self._host, self._coordinator = host, coordinator
        self._pump_factory = output_pump_factory
        self._bridge = AlphaVoiceResponseBridge(
            coordinator, provider, provider_id=provider_id,
            profile_id=profile_id, max_response_chars=max_response_chars)
        self._lock = threading.RLock()
        self._started = False
        self._closed = False
        self._sessions: dict[str, VoiceSynthesisSession] = {}

    @property
    def started(self):
        with self._lock:
            return self._started and not self._closed

    @property
    def active_sessions(self):
        with self._lock:
            active = tuple(sid for sid, session in self._sessions.items()
                           if session.state.value == "active")
            for sid in tuple(self._sessions):
                if sid not in active:
                    self._sessions.pop(sid, None)
            return tuple(sorted(active))

    def start(self):
        with self._lock:
            if self._closed:
                raise AlphaVoiceRuntimeError("voice runtime is closed")
            if self._started:
                raise AlphaVoiceRuntimeError("voice runtime can only be started once")
            self._host.start()
            self._started = True

    def speak(self, response_text: str, *, speak_requested: bool):
        with self._lock:
            if self._closed or not self._started:
                raise AlphaVoiceRuntimeError("voice runtime is not running")
            if type(speak_requested) is not bool:
                raise AlphaVoiceRuntimeError("speech must be explicitly requested")
            if not speak_requested:
                return None
            session = None
            try:
                session = self._bridge.on_agent_response(response_text, speak_requested=True)
                if not isinstance(session, VoiceSynthesisSession):
                    raise AlphaVoiceRuntimeError("response bridge did not create a voice session")
                pump = self._pump_factory()
                if not isinstance(pump, AudioOutputPump):
                    raise AlphaVoiceRuntimeError("output pump factory returned an invalid pump")
                self._host.start_playback(session, pump)
                self._sessions[session.session_id] = session
                return session.session_id
            except Exception as exc:
                if isinstance(session, VoiceSynthesisSession):
                    try:
                        self._bridge.stop(session)
                    except Exception:
                        session.close()
                if isinstance(exc, AlphaVoiceRuntimeError):
                    raise
                raise AlphaVoiceRuntimeError("Guardian-authorized speech could not be started") from exc

    def stop(self, session_id: str):
        if not isinstance(session_id, str) or not session_id:
            raise ValueError("session_id is required")
        with self._lock:
            session = self._sessions.pop(session_id, None)
            if session is None:
                return False
            self._host.stop_playback(session_id)
            self._bridge.stop(session)
            return True

    def close(self):
        with self._lock:
            if self._closed:
                return
            self._closed = True
            sessions, self._sessions = tuple(self._sessions.values()), {}
        self._bridge.close()
        self._host.close()
        for session in sessions:
            session.close()
        with self._lock:
            self._started = False

    def __enter__(self):
        self.start()
        return self

    def __exit__(self, *_args):
        self.close()
