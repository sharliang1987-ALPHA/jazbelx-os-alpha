"""Bounded lifecycle wrapper for local ALPHA TTS providers.

This is an in-process lifecycle boundary, not an OS process sandbox. Hard
termination of a blocked model call requires a future worker-process host.
"""
from __future__ import annotations

import math
import threading
import time
from collections.abc import Iterable, Iterator, Callable

from tts_contract import (
    AudioChunk, SynthesisMetadata, SynthesisRequest, TTSProvider,
    TTSContractError, validate_audio_stream,
)


class TTSRuntimeError(RuntimeError):
    """Lifecycle, cancellation, timeout, or resource-budget violation."""


class _ManagedAudioStream(Iterator[AudioChunk]):
    def __init__(self, owner, request_id, source, cancel_event, deadline):
        self._owner = owner
        self._raw_source = source
        self._source = validate_audio_stream(request_id, source)
        self._cancel_event = cancel_event
        self._deadline = deadline
        self._emitted_bytes = 0
        self._closed = False
        self._completed = False

    def __iter__(self):
        return self

    def __next__(self):
        if self._closed:
            raise StopIteration
        try:
            if self._cancel_event.is_set():
                raise TTSRuntimeError("synthesis cancelled")
            if self._owner._monotonic() > self._deadline:
                raise TTSRuntimeError("synthesis deadline exceeded")
            chunk = next(self._source)
            self._emitted_bytes += len(chunk.payload)
            if self._emitted_bytes > self._owner._max_audio_bytes:
                raise TTSRuntimeError("synthesis exceeded audio byte budget")
            return chunk
        except StopIteration:
            self._completed = True
            self.close()
            raise
        except TTSContractError as exc:
            self.close()
            raise TTSRuntimeError(f"provider stream violated contract: {exc}") from exc
        except Exception:
            self.close()
            raise

    def close(self):
        if self._closed:
            return
        self._closed = True
        close = getattr(self._source, "close", None)
        if callable(close):
            close()
        raw_close = getattr(self._raw_source, "close", None)
        if callable(raw_close):
            raw_close()
        self._owner._finish_stream(self._completed)


class ManagedTTSProvider:
    UNLOADED = "UNLOADED"
    READY = "READY"
    SYNTHESIZING = "SYNTHESIZING"
    FAILED = "FAILED"
    CLOSED = "CLOSED"

    def __init__(
        self,
        provider_factory: Callable[[], TTSProvider],
        *,
        max_request_chars: int = 4000,
        max_audio_bytes: int = 32 * 1024 * 1024,
        timeout_seconds: float = 45.0,
        monotonic: Callable[[], float] = time.monotonic,
    ):
        if not callable(provider_factory):
            raise ValueError("provider_factory must be callable")
        if type(max_request_chars) is not int or not 1 <= max_request_chars <= 20000:
            raise ValueError("max_request_chars must be in [1, 20000]")
        if type(max_audio_bytes) is not int or max_audio_bytes <= 0:
            raise ValueError("max_audio_bytes must be a positive integer")
        if isinstance(timeout_seconds, bool) or not isinstance(timeout_seconds, (int, float)):
            raise ValueError("timeout_seconds must be numeric")
        if not math.isfinite(timeout_seconds) or timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be finite and positive")
        self._factory = provider_factory
        self._max_request_chars = max_request_chars
        self._max_audio_bytes = max_audio_bytes
        self._timeout_seconds = float(timeout_seconds)
        self._monotonic = monotonic
        self._lock = threading.RLock()
        self._provider = None
        self._state = self.UNLOADED
        self._cancel_event = None
        self._active = False
        self._dispose_pending = False

    @property
    def state(self) -> str:
        with self._lock:
            return self._state

    @property
    def provider_id(self) -> str:
        with self._lock:
            if self._provider is None:
                raise TTSRuntimeError("provider is not loaded")
            return self._provider.provider_id

    def _dispose_provider(self) -> None:
        provider = self._provider
        self._provider = None
        if provider is None:
            return
        close = getattr(provider, "close", None)
        if callable(close):
            close()

    def _finish_stream(self, completed: bool) -> None:
        with self._lock:
            if not self._active:
                return
            self._active = False
            self._cancel_event = None
            if self._state == self.CLOSED or self._dispose_pending:
                try:
                    self._dispose_provider()
                finally:
                    self._dispose_pending = False
                    self._state = self.CLOSED
            else:
                self._state = self.READY

    def synthesize(self, request: SynthesisRequest):
        if not isinstance(request, SynthesisRequest):
            raise TTSRuntimeError("request must be a validated SynthesisRequest")
        if len(request.text) > self._max_request_chars:
            raise TTSRuntimeError("request exceeds managed text budget")

        with self._lock:
            if self._state == self.CLOSED:
                raise TTSRuntimeError("provider runtime is closed")
            if self._state == self.FAILED:
                raise TTSRuntimeError("provider runtime is failed; create a new runtime")
            if self._active:
                raise TTSRuntimeError("provider already has an active synthesis request")
            if self._provider is None:
                try:
                    self._provider = self._factory()
                    if not isinstance(getattr(self._provider, "provider_id", None), str):
                        raise TTSRuntimeError("provider factory returned an invalid provider")
                    self._state = self.READY
                except Exception:
                    self._state = self.FAILED
                    raise
            self._active = True
            self._cancel_event = threading.Event()
            cancel_event = self._cancel_event
            self._state = self.SYNTHESIZING
            deadline = self._monotonic() + self._timeout_seconds
            try:
                metadata, source = self._provider.synthesize(request)
                if not isinstance(metadata, SynthesisMetadata):
                    raise TTSRuntimeError("provider returned invalid synthesis metadata")
                if metadata.request_id != request.request_id:
                    raise TTSRuntimeError("provider metadata request_id mismatch")
                if not isinstance(source, Iterable):
                    raise TTSRuntimeError("provider returned a non-iterable audio stream")
            except Exception:
                self._active = False
                self._cancel_event = None
                self._state = self.FAILED
                raise
            return metadata, _ManagedAudioStream(
                self, request.request_id, source, cancel_event, deadline
            )

    def cancel_current(self) -> bool:
        with self._lock:
            if not self._active or self._cancel_event is None:
                return False
            self._cancel_event.set()
            return True

    def close(self) -> None:
        with self._lock:
            if self._state == self.CLOSED:
                return
            if self._cancel_event is not None:
                self._cancel_event.set()
            if self._active:
                self._dispose_pending = True
                self._state = self.CLOSED
                return
            try:
                self._dispose_provider()
            finally:
                self._state = self.CLOSED
                self._dispose_pending = False
