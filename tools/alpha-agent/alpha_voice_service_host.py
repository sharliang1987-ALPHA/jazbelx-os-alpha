"""Lifecycle host for ALPHA's Guardian-authenticated voice output path."""
from __future__ import annotations
import threading
import time
from enum import Enum
from pathlib import Path
from typing import Callable
from audio_output_pump import AudioOutputPump
from alpha_voice_playback_controller import AlphaVoicePlaybackController, VoicePlaybackState
from guardian_event_adapter import GuardianEventAdapter
from guardian_ipc_server import GuardianUnixIPCServer
from guardian_tts_revocation import GuardianTTSRevocationRegistry
from voice_session_coordinator import VoiceSynthesisSession

class AlphaVoiceHostError(RuntimeError):
    pass

class AlphaVoiceHostState(str, Enum):
    NEW = "new"
    RUNNING = "running"
    STOPPING = "stopping"
    STOPPED = "stopped"
    FAILED = "failed"

class AlphaVoiceServiceHost:
    """Own the authenticated Guardian IPC ingress and playback controllers."""
    def __init__(self, *, socket_path: str | Path, event_adapter: GuardianEventAdapter,
                 revocation_registry: GuardianTTSRevocationRegistry, expected_uid: int,
                 allowed_gid: int | None = None,
                 on_playback_state: Callable[[str, VoicePlaybackState], None] | None = None,
                 join_timeout_seconds: float = 2.0):
        if not isinstance(event_adapter, GuardianEventAdapter):
            raise TypeError("event_adapter must be a GuardianEventAdapter")
        if not isinstance(revocation_registry, GuardianTTSRevocationRegistry):
            raise TypeError("revocation_registry must be a GuardianTTSRevocationRegistry")
        if on_playback_state is not None and not callable(on_playback_state):
            raise TypeError("on_playback_state must be callable")
        if (isinstance(join_timeout_seconds, bool) or not isinstance(join_timeout_seconds, (int, float))
                or join_timeout_seconds <= 0):
            raise ValueError("join_timeout_seconds must be positive")
        self._socket_path = Path(socket_path)
        self._adapter, self._registry = event_adapter, revocation_registry
        self._expected_uid, self._allowed_gid = expected_uid, allowed_gid
        self._on_playback_state = on_playback_state
        self._join_timeout = float(join_timeout_seconds)
        self._lock = threading.RLock()
        self._state = AlphaVoiceHostState.NEW
        self._server = None
        self._server_thread = None
        self._server_error = None
        self._controllers: dict[str, AlphaVoicePlaybackController] = {}

    @property
    def state(self):
        with self._lock:
            return self._state

    @property
    def server_error(self):
        with self._lock:
            return self._server_error

    @property
    def active_playbacks(self):
        with self._lock:
            return tuple(sorted(self._controllers))

    def start(self):
        with self._lock:
            if self._state is not AlphaVoiceHostState.NEW:
                raise AlphaVoiceHostError("voice host can only be started once")
            server = GuardianUnixIPCServer(
                self._socket_path, self._adapter, expected_uid=self._expected_uid,
                allowed_gid=self._allowed_gid, on_verified_event=self._registry)
            try:
                server.bind()
            except Exception:
                self._state = AlphaVoiceHostState.FAILED
                raise
            self._server = server
            thread = threading.Thread(target=self._serve, name="alpha-guardian-ipc", daemon=True)
            self._server_thread = thread
            self._state = AlphaVoiceHostState.RUNNING
            try:
                thread.start()
            except Exception:
                server.close()
                self._server = None
                self._state = AlphaVoiceHostState.FAILED
                raise

    def _serve(self):
        try:
            server = self._server
            if server is not None:
                server.serve_forever()
        except Exception as exc:
            with self._lock:
                if self._state is AlphaVoiceHostState.RUNNING:
                    self._server_error = exc
                    self._state = AlphaVoiceHostState.FAILED

    def start_playback(self, session: VoiceSynthesisSession, pump: AudioOutputPump):
        if not isinstance(session, VoiceSynthesisSession):
            raise TypeError("session must be a VoiceSynthesisSession")
        if not isinstance(pump, AudioOutputPump):
            raise TypeError("pump must be an AudioOutputPump")
        with self._lock:
            if self._state is not AlphaVoiceHostState.RUNNING:
                raise AlphaVoiceHostError("Guardian voice host is not running")
            session_id = session.session_id
            if session_id in self._controllers:
                raise AlphaVoiceHostError("playback already exists for this session")
            def state_changed(state):
                if state in {VoicePlaybackState.COMPLETED, VoicePlaybackState.STOPPED,
                             VoicePlaybackState.FAILED, VoicePlaybackState.CLOSED}:
                    with self._lock:
                        self._controllers.pop(session_id, None)
                if self._on_playback_state is not None:
                    try:
                        self._on_playback_state(session_id, state)
                    except Exception:
                        pass
            controller = AlphaVoicePlaybackController(
                on_state=state_changed, revocation_registry=self._registry)
            self._controllers[session_id] = controller
            try:
                controller.start(session, pump)
            except Exception:
                self._controllers.pop(session_id, None)
                raise
            return controller

    def close(self):
        with self._lock:
            if self._state in {AlphaVoiceHostState.STOPPED, AlphaVoiceHostState.STOPPING}:
                return
            self._state = AlphaVoiceHostState.STOPPING
            server, thread = self._server, self._server_thread
            controllers = tuple(self._controllers.values())
        deadline = time.monotonic() + self._join_timeout
        if server is not None:
            server.close()
        for controller in controllers:
            controller.close()
        workers_stopped = all(
            controller.wait(timeout=max(0.0, deadline - time.monotonic()))
            for controller in controllers
        )
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=max(0.0, deadline - time.monotonic()))
        with self._lock:
            self._controllers.clear()
            server_stopped = thread is None or not thread.is_alive()
            if not workers_stopped or not server_stopped:
                self._server_error = AlphaVoiceHostError("voice host workers did not stop before timeout")
                self._state = AlphaVoiceHostState.FAILED
            else:
                self._state = AlphaVoiceHostState.STOPPED

    def __enter__(self):
        self.start()
        return self

    def __exit__(self, *_args):
        self.close()
