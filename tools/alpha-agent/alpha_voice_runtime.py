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
                 max_response_chars: int = 4000, session_authority=None,
                 input_host=None, conversation_coordinator=None):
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
        if session_authority is not None and not all(
            callable(getattr(session_authority, name, None))
            for name in ("bind", "grant_consent", "revoke_consent")
        ):
            raise TypeError("session_authority must implement bind, grant_consent and revoke_consent")
        if input_host is not None:
            if session_authority is None:
                raise AlphaVoiceRuntimeError("shared Guardian authority is required when an input host is attached")
            if getattr(input_host, "_authority", None) is not session_authority:
                raise AlphaVoiceRuntimeError("input host and runtime must share the exact Guardian session authority")
            if not callable(getattr(input_host, "bind_session", None)):
                raise TypeError("input_host must support bind_session")
        if conversation_coordinator is not None:
            if not all(callable(getattr(conversation_coordinator, name, None))
                       for name in ("activate", "deactivate")):
                raise TypeError("conversation_coordinator must support activate and deactivate")
            if input_host is None:
                raise AlphaVoiceRuntimeError("conversation coordinator requires an attached input host")
            input_host.set_transcript_handler(conversation_coordinator.on_transcript)
        self._conversation_coordinator = conversation_coordinator
        self._session_binding = None
        self._session_authority = session_authority
        self._input_host = input_host
        self._consent_granted = False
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
            try:
                if self._session_authority is not None:
                    binding = self._session_authority.bind()
                    self._session_binding = (binding.session_id, binding.generation)
                    if self._input_host is not None:
                        self._input_host.bind_session(binding.session_id, binding.generation)
                    if self._conversation_coordinator is not None:
                        self._conversation_coordinator.activate(binding.session_id, binding.generation)
            except Exception as exc:
                if self._conversation_coordinator is not None and self._session_binding is not None:
                    self._conversation_coordinator.deactivate(*self._session_binding)
                self._session_binding = None
                if self._input_host is not None:
                    try:
                        self._input_host.close()
                    except Exception:
                        pass
                self._host.close()
                raise AlphaVoiceRuntimeError("Guardian could not bind the shared desktop voice session") from exc
            self._started = True

    @property
    def input_listening(self) -> bool:
        """Expose capture state without granting microphone permission."""
        if self._input_host is None:
            return False
        return getattr(getattr(self._input_host, "state", None), "value", None) == "listening"

    def grant_listen_consent(self) -> None:
        with self._lock:
            if self._closed or not self._started or self._input_host is None:
                raise AlphaVoiceRuntimeError("Guardian microphone input is unavailable")
            self._input_host.grant_listen_consent()

    def start_listening(self) -> None:
        """Start capture only after the caller explicitly grants microphone consent."""
        with self._lock:
            if self._closed or not self._started or self._input_host is None:
                raise AlphaVoiceRuntimeError("Guardian microphone input is unavailable")
            self._input_host.start_listening()

    def stop_listening(self) -> None:
        """Stop capture and revoke only microphone consent."""
        with self._lock:
            if self._input_host is None:
                return
            self._input_host.revoke_listen_consent()

    @property
    def output_capable(self) -> bool:
        """True only when Guardian reports fresh speaker and renderer permission."""
        with self._lock:
            if self._closed or not self._started:
                return False
            try:
                snapshot = self._host.snapshot_provider()
            except Exception:
                return False
            return bool(
                snapshot.guardian_healthy
                and snapshot.speaker_permission
                and snapshot.speaker_available
                and snapshot.renderer_permission
                and snapshot.renderer_available
            )

    @property
    def consent_active(self) -> bool:
        with self._lock:
            if not self._consent_granted:
                return False
            try:
                return bool(self._host.snapshot_provider().user_consent)
            except Exception:
                return False

    def grant_consent(self) -> None:
        with self._lock:
            if self._closed or not self._started or self._session_authority is None:
                raise AlphaVoiceRuntimeError("Guardian session authority is unavailable")
            if not self.output_capable:
                raise AlphaVoiceRuntimeError("Guardian has not established speaker and renderer permissions")
            self._session_authority.grant_consent(("speaker", "renderer"))
            if not self.consent_active:
                raise AlphaVoiceRuntimeError("Guardian did not confirm voice-output consent")
            self._consent_granted = True

    def revoke_consent(self) -> None:
        with self._lock:
            if self._session_authority is None or not self._consent_granted:
                return
            self._session_authority.revoke_consent(["speaker"])
            self._consent_granted = False

    def speak(self, response_text: str, *, speak_requested: bool):
        with self._lock:
            if self._closed or not self._started:
                raise AlphaVoiceRuntimeError("voice runtime is not running")
            if type(speak_requested) is not bool:
                raise AlphaVoiceRuntimeError("speech must be explicitly requested")
            if not speak_requested:
                return None
            if self._session_authority is not None and not self.consent_active:
                raise AlphaVoiceRuntimeError("explicit Guardian voice-output consent is not active")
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
        try:
            self.revoke_consent()
        except Exception:
            pass
        self._bridge.close()
        if self._conversation_coordinator is not None and self._session_binding is not None:
            self._conversation_coordinator.deactivate(*self._session_binding)
        self._session_binding = None
        if self._input_host is not None:
            try:
                self._input_host.close()
            except Exception:
                pass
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
