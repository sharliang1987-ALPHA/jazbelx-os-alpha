"""Explicit, Guardian-gated bridge from ALPHA Agent text responses to TTS sessions.

This adapter does not start playback. The desktop/audio host must explicitly
request speech and consume the returned session through an authorized renderer.
"""
from __future__ import annotations
from typing import Callable
from uuid import uuid4
from guardian_voice_gate import GuardianVoiceSnapshot
from tts_contract import SynthesisRequest
from voice_session_coordinator import VoiceSessionCoordinator, VoiceSynthesisSession


class VoiceResponseBridgeError(RuntimeError):
    """Invalid response or unavailable voice-output bridge."""


class AlphaVoiceResponseBridge:
    """Convert a completed Agent response into an optional authorized TTS stream."""

    def __init__(self, coordinator: VoiceSessionCoordinator,
                 snapshot_provider: Callable[[], GuardianVoiceSnapshot], *,
                 provider_id: str, profile_id: str = "alpha-warm-mx-v1",
                 request_id_factory: Callable[[], str] | None = None,
                 max_response_chars: int = 4000):
        if not isinstance(coordinator, VoiceSessionCoordinator):
            raise TypeError("coordinator must be a VoiceSessionCoordinator")
        if not callable(snapshot_provider):
            raise TypeError("snapshot_provider must be callable")
        if provider_id not in {"piper-tts", "voxcpm2"}:
            raise ValueError("provider_id is not allowlisted")
        if not isinstance(profile_id, str) or not profile_id or len(profile_id) > 96:
            raise ValueError("profile_id must be a non-empty bounded string")
        if type(max_response_chars) is not int or not 1 <= max_response_chars <= 4000:
            raise ValueError("max_response_chars must be in [1, 4000]")
        if request_id_factory is not None and not callable(request_id_factory):
            raise TypeError("request_id_factory must be callable")
        self._coordinator = coordinator
        self._snapshot_provider = snapshot_provider
        self._provider_id = provider_id
        self._profile_id = profile_id
        self._request_id_factory = request_id_factory or (lambda: uuid4().hex)
        self._max_chars = max_response_chars
        self._closed = False
        self._sessions: dict[str, VoiceSynthesisSession] = {}

    def on_agent_response(self, response_text: str, *,
                          speak_requested: bool) -> VoiceSynthesisSession | None:
        """Create a lazy stream only after an explicit speech request."""
        if self._closed:
            raise VoiceResponseBridgeError("voice response bridge is closed")
        if type(speak_requested) is not bool:
            raise VoiceResponseBridgeError("speak_requested must be an explicit boolean")
        if not isinstance(response_text, str) or not response_text.strip():
            raise VoiceResponseBridgeError("Agent response must contain text")
        normalized = response_text.strip()
        if len(normalized) > self._max_chars:
            raise VoiceResponseBridgeError("Agent response exceeds the speech text budget")
        if not speak_requested:
            return None
        request_id = self._request_id_factory()
        if not isinstance(request_id, str) or not request_id or len(request_id) > 96:
            raise VoiceResponseBridgeError("request ID factory returned an invalid identifier")
        try:
            request = SynthesisRequest(request_id, normalized, "es-MX", self._profile_id)
            snapshot = self._snapshot_provider()
            if not isinstance(snapshot, GuardianVoiceSnapshot):
                raise VoiceResponseBridgeError("trusted Guardian snapshot is unavailable")
            session = self._coordinator.start(request, self._provider_id, snapshot)
            self._sessions[session.session_id] = session
            return session
        except VoiceResponseBridgeError:
            raise
        except Exception as exc:
            raise VoiceResponseBridgeError(
                "ALPHA voice response was not authorized or could not start") from exc

    def stop(self, session: VoiceSynthesisSession) -> bool:
        if not isinstance(session, VoiceSynthesisSession):
            raise TypeError("session must be a VoiceSynthesisSession")
        if self._sessions.get(session.session_id) is not session:
            raise VoiceResponseBridgeError("session is not owned by this response bridge")
        was_active = session.state.value == "active"
        session.close()
        self._sessions.pop(session.session_id, None)
        return was_active and session.state.value == "stopped"

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        sessions, self._sessions = tuple(self._sessions.values()), {}
        for session in sessions:
            session.close()
