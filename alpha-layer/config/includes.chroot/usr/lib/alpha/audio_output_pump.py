"""Guardian-rechecked, bounded PCM output pump for ALPHA voice sessions.

The module deliberately defines a device boundary, not a concrete ALSA/PulseAudio
backend. A platform sink must make abort() thread-safe and unblock write/drain.
"""
from __future__ import annotations
import threading
from dataclasses import dataclass
from enum import Enum
from typing import Callable, Protocol
from tts_contract import AudioChunk


class AudioOutputError(RuntimeError):
    pass


class AudioOutputState(str, Enum):
    IDLE = "idle"
    PLAYING = "playing"
    COMPLETED = "completed"
    STOPPED = "stopped"
    FAILED = "failed"


@dataclass(frozen=True)
class PCMOutputFormat:
    sample_rate_hz: int = 24000
    channels: int = 1
    encoding: str = "pcm_s16le"

    def __post_init__(self):
        if type(self.sample_rate_hz) is not int or not 8000 <= self.sample_rate_hz <= 48000:
            raise ValueError("sample rate must be an integer in [8000, 48000]")
        if type(self.channels) is not int or self.channels not in (1, 2):
            raise ValueError("channels must be mono or stereo")
        if self.encoding != "pcm_s16le":
            raise ValueError("only raw signed 16-bit little-endian PCM is supported")


class PCMOutputSink(Protocol):
    """Platform device port. abort() must be safe from another thread."""
    def write(self, payload: bytes) -> None: ...
    def drain(self) -> None: ...
    def abort(self) -> None: ...


@dataclass(frozen=True)
class AudioOutputResult:
    session_id: str
    chunks_written: int
    bytes_written: int
    sample_rate_hz: int
    channels: int


class AudioOutputPump:
    """Consume one authorized voice session and forward bounded PCM to a sink."""

    def __init__(self, sink: PCMOutputSink, authorize_output: Callable[[str], bool], *,
                 audio_format: PCMOutputFormat | None = None,
                 max_total_bytes: int = 128 * 1024 * 1024):
        if not callable(getattr(sink, "write", None)) or not callable(getattr(sink, "drain", None)) or not callable(getattr(sink, "abort", None)):
            raise TypeError("sink must implement write, drain and abort")
        if not callable(authorize_output):
            raise TypeError("authorize_output must be callable")
        if type(max_total_bytes) is not int or not 1 <= max_total_bytes <= 512 * 1024 * 1024:
            raise ValueError("max_total_bytes outside supported bounds")
        self._sink = sink
        self._authorize = authorize_output
        self._format = audio_format or PCMOutputFormat()
        if not isinstance(self._format, PCMOutputFormat):
            raise TypeError("audio_format must be PCMOutputFormat")
        self._max_bytes = max_total_bytes
        self._lock = threading.RLock()
        self._stop_requested = threading.Event()
        self._state = AudioOutputState.IDLE
        self._session_id: str | None = None

    @property
    def state(self) -> AudioOutputState:
        with self._lock:
            return self._state

    def play(self, session) -> AudioOutputResult:
        session_id = getattr(session, "session_id", None)
        if not isinstance(session_id, str) or not session_id or len(session_id) > 96:
            raise AudioOutputError("a valid voice session is required")
        with self._lock:
            if self._state is not AudioOutputState.IDLE:
                raise AudioOutputError("output pump is single-use")
            self._state = AudioOutputState.PLAYING
            self._session_id = session_id
        frame_bytes = self._format.channels * 2
        chunks_written = total_bytes = expected_sequence = 0
        saw_final = False
        try:
            for chunk in session:
                if self._stop_requested.is_set():
                    raise AudioOutputError("playback was stopped")
                if not self._authorize(session_id):
                    raise AudioOutputError("Guardian denied audio output")
                if not isinstance(chunk, AudioChunk) or chunk.request_id != session_id:
                    raise AudioOutputError("audio chunk belongs to another session")
                if chunk.sequence != expected_sequence or saw_final:
                    raise AudioOutputError("audio chunk sequence is invalid")
                if len(chunk.payload) % frame_bytes:
                    raise AudioOutputError("PCM chunk ends inside an audio frame")
                if total_bytes + len(chunk.payload) > self._max_bytes:
                    raise AudioOutputError("audio output byte budget exceeded")
                self._sink.write(chunk.payload)
                chunks_written += 1
                total_bytes += len(chunk.payload)
                expected_sequence += 1
                saw_final = chunk.final
                if self._stop_requested.is_set():
                    raise AudioOutputError("playback was stopped")
            if not saw_final:
                raise AudioOutputError("voice session ended without a final audio chunk")
            if self._stop_requested.is_set() or not self._authorize(session_id):
                raise AudioOutputError("audio output authorization was withdrawn")
            self._sink.drain()
            with self._lock:
                if self._stop_requested.is_set():
                    raise AudioOutputError("playback was stopped")
                self._state = AudioOutputState.COMPLETED
            return AudioOutputResult(session_id, chunks_written, total_bytes,
                                     self._format.sample_rate_hz, self._format.channels)
        except Exception as exc:
            try:
                self._sink.abort()
            except Exception:
                pass
            with self._lock:
                if self._state is AudioOutputState.PLAYING:
                    self._state = AudioOutputState.FAILED
            if isinstance(exc, AudioOutputError):
                raise
            raise AudioOutputError("PCM output failed closed") from exc

    def stop(self, session=None) -> bool:
        with self._lock:
            if self._state is not AudioOutputState.PLAYING:
                return False
            if session is not None and getattr(session, "session_id", None) != self._session_id:
                raise AudioOutputError("stop request targets another session")
            self._stop_requested.set()
        # Never wait for the playback lock here: a device write may be blocked.
        try:
            self._sink.abort()
        finally:
            if session is not None:
                close = getattr(session, "close", None)
                if callable(close):
                    try:
                        close()
                    except Exception:
                        pass
            with self._lock:
                if self._state is AudioOutputState.PLAYING:
                    self._state = AudioOutputState.STOPPED
        return True
