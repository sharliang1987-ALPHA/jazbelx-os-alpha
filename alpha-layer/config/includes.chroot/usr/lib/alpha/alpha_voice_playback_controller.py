"""Single-session, background host for ALPHA Guardian-gated audio playback.

The UI supplies an already authorized VoiceSynthesisSession and a configured
AudioOutputPump. UI callbacks are dispatched by the host supplied callback
(e.g. Tk root.after); this module never touches a GUI toolkit.
"""
from __future__ import annotations

import threading
from enum import Enum
from typing import Callable

from audio_output_pump import AudioOutputPump, AudioOutputResult


class VoicePlaybackError(RuntimeError):
    pass


class VoicePlaybackState(str, Enum):
    IDLE = "idle"
    PLAYING = "playing"
    COMPLETED = "completed"
    STOPPING = "stopping"
    STOPPED = "stopped"
    FAILED = "failed"
    CLOSED = "closed"


class AlphaVoicePlaybackController:
    """Own one output pump/session pair and keep blocking playback off the UI."""

    def __init__(self, *, on_state: Callable[[VoicePlaybackState], None] | None = None,
                 on_complete: Callable[[AudioOutputResult], None] | None = None,
                 on_error: Callable[[str], None] | None = None,
                 revocation_registry=None):
        for callback in (on_state, on_complete, on_error):
            if callback is not None and not callable(callback):
                raise TypeError("callbacks must be callable")
        self._on_state = on_state
        self._on_complete = on_complete
        if revocation_registry is not None and not callable(getattr(revocation_registry, 'register', None)):
            raise TypeError('revocation_registry must expose register()')
        self._on_error = on_error
        self._revocation_registry = revocation_registry
        self._lock = threading.RLock()
        self._state = VoicePlaybackState.IDLE
        self._session = None
        self._pump = None
        self._thread = None
        self._stop_requested = threading.Event()

    @property
    def state(self) -> VoicePlaybackState:
        with self._lock:
            return self._state

    def _notify(self, callback, *args):
        if callback is not None:
            try:
                callback(*args)
            except Exception:
                # A UI callback must never compromise audio cancellation.
                pass

    def _set_state(self, state):
        with self._lock:
            if self._state is VoicePlaybackState.CLOSED:
                return
            self._state = state
        self._notify(self._on_state, state)

    def start(self, session, pump: AudioOutputPump) -> None:
        if not isinstance(pump, AudioOutputPump):
            raise TypeError("pump must be an AudioOutputPump")
        if not isinstance(getattr(session, "session_id", None), str):
            raise TypeError("session must expose a session_id")
        with self._lock:
            if self._state is VoicePlaybackState.CLOSED:
                raise VoicePlaybackError("playback controller is closed")
            if self._thread is not None and self._thread.is_alive():
                raise VoicePlaybackError("a playback session is already active")
            if self._state in {VoicePlaybackState.PLAYING, VoicePlaybackState.STOPPING}:
                raise VoicePlaybackError("previous playback has not stopped")
            if self._revocation_registry is not None:
                self._revocation_registry.register(session.session_id, self)
            self._session, self._pump = session, pump
            self._stop_requested.clear()
            self._state = VoicePlaybackState.PLAYING
            thread = threading.Thread(target=self._run, name="alpha-voice-playback", daemon=True)
            self._thread = thread
            try:
                thread.start()
            except Exception:
                self._state = VoicePlaybackState.FAILED
                self._session = self._pump = None
                if self._revocation_registry is not None:
                    self._revocation_registry.unregister(session.session_id, self)
                raise
        self._notify(self._on_state, VoicePlaybackState.PLAYING)

    def _run(self):
        with self._lock:
            session, pump = self._session, self._pump
        try:
            result = pump.play(session)
            if self._stop_requested.is_set():
                self._set_state(VoicePlaybackState.STOPPED)
            else:
                self._set_state(VoicePlaybackState.COMPLETED)
                self._notify(self._on_complete, result)
        except Exception as exc:
            if self._stop_requested.is_set():
                self._set_state(VoicePlaybackState.STOPPED)
            else:
                self._set_state(VoicePlaybackState.FAILED)
                self._notify(self._on_error, "La reproducción de ALPHA se interrumpió de forma segura.")
        finally:
            with self._lock:
                self._session = None
                self._pump = None
            if self._revocation_registry is not None:
                self._revocation_registry.unregister(session.session_id, self)

    def stop(self) -> bool:
        with self._lock:
            if self._state is not VoicePlaybackState.PLAYING:
                return False
            session, pump = self._session, self._pump
            self._stop_requested.set()
            self._state = VoicePlaybackState.STOPPING
        self._notify(self._on_state, VoicePlaybackState.STOPPING)
        try:
            pump.stop(session)
        finally:
            close = getattr(session, "close", None)
            if callable(close):
                try:
                    close()
                except Exception:
                    pass
        return True

    def wait(self, timeout: float | None = None) -> bool:
        """Wait for the playback worker to exit; never joins the current thread."""
        if timeout is not None and (
            isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or timeout < 0
        ):
            raise ValueError("timeout must be non-negative or None")
        with self._lock:
            thread = self._thread
        if thread is None or thread is threading.current_thread():
            return True
        thread.join(timeout=timeout)
        return not thread.is_alive()

    def revoke(self) -> bool:
        """Guardian registry callback: revoke the active playback session."""
        return self.stop()

    def close(self) -> None:
        with self._lock:
            if self._state is VoicePlaybackState.CLOSED:
                return
            active = self._state is VoicePlaybackState.PLAYING
        if active:
            self.stop()
        with self._lock:
            self._state = VoicePlaybackState.CLOSED
        self._notify(self._on_state, VoicePlaybackState.CLOSED)
