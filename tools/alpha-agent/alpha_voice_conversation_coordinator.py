"""Final-transcript handoff from Guardian ASR to the existing ALPHA Agent runtime.

The coordinator deliberately does not own microphone capture, Guardian policy,
model lifecycle, or TTS. It accepts only final transcript events from the
already-authorized input host and delegates dialogue to AgentRuntime.chat().
"""
from __future__ import annotations

import threading
from concurrent.futures import Future, ThreadPoolExecutor
from typing import Callable


class AlphaVoiceConversationError(RuntimeError):
    """Invalid lifecycle or transcript handoff."""


class AlphaVoiceConversationCoordinator:
    """Serialize final ASR turns and suppress results after session revocation."""

    def __init__(
        self,
        agent,
        model_id_provider: Callable[[], str],
        *,
        on_response: Callable[[str, dict], None],
        on_error: Callable[[Exception, dict], None] | None = None,
        use_memory_provider: Callable[[], bool] | None = None,
        speak: Callable[[str], object] | None = None,
        speak_requested_provider: Callable[[], bool] | None = None,
        callback_dispatcher: Callable[[Callable[[], None]], None] | None = None,
        max_pending: int = 1,
    ):
        if not callable(getattr(agent, "chat", None)):
            raise TypeError("agent must expose chat(message, model_id, use_memory=...)")
        if not callable(model_id_provider) or not callable(on_response):
            raise TypeError("model_id_provider and on_response must be callable")
        if on_error is not None and not callable(on_error):
            raise TypeError("on_error must be callable")
        if use_memory_provider is not None and not callable(use_memory_provider):
            raise TypeError("use_memory_provider must be callable")
        if speak is not None and not callable(speak):
            raise TypeError("speak must be callable")
        if speak_requested_provider is not None and not callable(speak_requested_provider):
            raise TypeError("speak_requested_provider must be callable")
        if callback_dispatcher is not None and not callable(callback_dispatcher):
            raise TypeError("callback_dispatcher must be callable")
        if type(max_pending) is not int or not 1 <= max_pending <= 8:
            raise ValueError("max_pending must be between 1 and 8")
        if speak_requested_provider is not None and speak is None:
            raise ValueError("speak is required when speak_requested_provider is configured")

        self._agent = agent
        self._model_id_provider = model_id_provider
        self._on_response = on_response
        self._on_error = on_error
        # UI integrations inject root.after/dispatch_to_main_thread here.
        # The default preserves headless/test compatibility.
        self._callback_dispatcher = callback_dispatcher or (lambda callback: callback())
        self._use_memory_provider = use_memory_provider or (lambda: False)
        self._speak = speak
        self._speak_requested_provider = speak_requested_provider or (lambda: False)
        self._executor = ThreadPoolExecutor(
            max_workers=1, thread_name_prefix="alpha-voice-dialogue"
        )
        self._lock = threading.RLock()
        self._active_session: tuple[str, int] | None = None
        self._closed = False
        self._pending = 0
        self._max_pending = max_pending
        self._futures: set[Future] = set()

    @property
    def active_session(self) -> tuple[str, int] | None:
        with self._lock:
            return self._active_session

    def activate(self, session_id: str, generation: int) -> None:
        if not isinstance(session_id, str) or not session_id or len(session_id) > 128:
            raise AlphaVoiceConversationError("invalid Guardian session identifier")
        if type(generation) is not int or generation < 1:
            raise AlphaVoiceConversationError("invalid Guardian session generation")
        with self._lock:
            if self._closed:
                raise AlphaVoiceConversationError("conversation coordinator is closed")
            self._active_session = (session_id, generation)

    def deactivate(self, session_id: str | None = None, generation: int | None = None) -> bool:
        with self._lock:
            active = self._active_session
            if active is None:
                return False
            if session_id is not None and active[0] != session_id:
                return False
            if generation is not None and active[1] != generation:
                return False
            self._active_session = None
            return True

    def on_transcript(self, event: dict) -> bool:
        """Queue one final transcript from AlphaVoiceInputServiceHost."""
        if not isinstance(event, dict):
            raise AlphaVoiceConversationError("transcript event must be an object")
        session_id = event.get("session_id")
        generation = event.get("generation")
        text = event.get("text")
        final = event.get("final")
        duration = event.get("audio_duration_ms")
        if (event.get("type") != "alpha.transcript"
                or not isinstance(session_id, str) or not session_id
                or type(generation) is not int or generation < 1
                or not isinstance(text, str) or not text.strip()
                or "\x00" in text or len(text) > 4000
                or type(final) is not bool
                or type(duration) is not int or not 0 <= duration <= 30000):
            raise AlphaVoiceConversationError("transcript event does not match the ASR contract")
        if not final:
            return False

        key = (session_id, generation)
        with self._lock:
            if self._closed or self._active_session != (session_id, generation):
                return False
            if self._pending >= self._max_pending:
                return False
            self._pending += 1
            future = self._executor.submit(self._process, text.strip(), dict(event), key)
            self._futures.add(future)
            future.add_done_callback(self._forget_future)
            return True

    def _is_current(self, key) -> bool:
        with self._lock:
            return not self._closed and self._active_session == key[:2]

    def _dispatch_if_current(self, callback: Callable[[], None], key) -> None:
        def guarded_callback():
            if self._is_current(key):
                callback()
        self._callback_dispatcher(guarded_callback)

    def _process(self, prompt: str, event: dict, key) -> None:
        try:
            model_id = self._model_id_provider()
            if not isinstance(model_id, str) or not model_id.strip():
                raise AlphaVoiceConversationError("no local model is selected")
            if not self._is_current(key):
                return
            answer = self._agent.chat(
                prompt, model_id.strip(), use_memory=bool(self._use_memory_provider())
            )
            if not isinstance(answer, str) or not answer.strip():
                raise AlphaVoiceConversationError("ALPHA Agent returned an empty response")
            if not self._is_current(key):
                return
            answer = answer.strip()
            self._dispatch_if_current(
                lambda: self._on_response(answer, event), key
            )
            # TTS is an independent, explicitly consented action. A missing
            # callback or false consent never starts synthesis.
            if (self._speak is not None and self._is_current(key)
                    and self._speak_requested_provider() is True):
                self._speak(answer)
        except Exception as exc:
            if self._on_error is not None and self._is_current(key):
                self._dispatch_if_current(lambda: self._on_error(exc, event), key)
        finally:
            with self._lock:
                self._pending = max(0, self._pending - 1)

    def _forget_future(self, future: Future) -> None:
        with self._lock:
            self._futures.discard(future)

    def close(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._closed = True
            self._active_session = None
        # A running local model request may not support cancellation. Its result
        # is suppressed by _is_current(); queued requests are cancelled.
        self._executor.shutdown(wait=False, cancel_futures=True)
