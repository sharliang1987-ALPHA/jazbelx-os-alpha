"""Provider-neutral, validated contract for ALPHA text-to-speech adapters.

This module defines metadata and bounded audio chunks only. It performs no
synthesis, device discovery, playback, microphone capture, or network I/O.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Iterator, Protocol


class TTSContractError(ValueError):
    """Raised when synthesis metadata or audio chunks violate the contract."""


@dataclass(frozen=True)
class AudioFormat:
    sample_rate_hz: int
    channels: int
    encoding: str
    container: str

    def __post_init__(self) -> None:
        if type(self.sample_rate_hz) is not int or not 8000 <= self.sample_rate_hz <= 192000:
            raise TTSContractError("sample_rate_hz must be an integer in [8000, 192000]")
        if type(self.channels) is not int or not 1 <= self.channels <= 2:
            raise TTSContractError("channels must be mono or stereo")
        if not isinstance(self.encoding, str) or self.encoding not in {"pcm_s16le", "pcm_f32le", "opus"}:
            raise TTSContractError("unsupported audio encoding")
        if not isinstance(self.container, str) or self.container not in {"raw", "wav", "ogg"}:
            raise TTSContractError("unsupported audio container")
        if self.encoding == "opus" and self.container != "ogg":
            raise TTSContractError("opus audio must use the ogg container")
        if self.encoding.startswith("pcm_") and self.container == "ogg":
            raise TTSContractError("PCM audio cannot use the ogg container")


@dataclass(frozen=True)
class SynthesisRequest:
    request_id: str
    text: str
    locale: str = "es-MX"
    profile_id: str = "alpha-warm-mx-v1"

    def __post_init__(self) -> None:
        if not isinstance(self.request_id, str) or not self.request_id or len(self.request_id) > 96:
            raise TTSContractError("request_id must be non-empty and at most 96 characters")
        if not isinstance(self.text, str) or not self.text.strip() or len(self.text) > 20000:
            raise TTSContractError("text must contain 1 to 20000 characters")
        if not isinstance(self.locale, str) or self.locale != "es-MX":
            raise TTSContractError("ALPHA voice contract currently requires locale es-MX")
        if not isinstance(self.profile_id, str) or not self.profile_id or len(self.profile_id) > 96:
            raise TTSContractError("profile_id must be non-empty and at most 96 characters")


@dataclass(frozen=True)
class SynthesisMetadata:
    request_id: str
    audio_format: AudioFormat
    duration_ms: int | None
    codec: str
    provider_id: str

    def __post_init__(self) -> None:
        if not isinstance(self.request_id, str) or not self.request_id or len(self.request_id) > 96:
            raise TTSContractError("invalid synthesis request_id")
        if not isinstance(self.audio_format, AudioFormat):
            raise TTSContractError("audio_format must be AudioFormat")
        if self.duration_ms is not None and (
            type(self.duration_ms) is not int or not 0 <= self.duration_ms <= 30 * 60 * 1000
        ):
            raise TTSContractError("duration_ms must be None or an integer in the supported range")
        if not isinstance(self.codec, str) or not self.codec or len(self.codec) > 32:
            raise TTSContractError("codec must be non-empty and bounded")
        if not isinstance(self.provider_id, str) or not self.provider_id or len(self.provider_id) > 96:
            raise TTSContractError("provider_id must be non-empty and bounded")


@dataclass(frozen=True)
class AudioChunk:
    request_id: str
    sequence: int
    payload: bytes
    final: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.request_id, str) or not self.request_id or len(self.request_id) > 96:
            raise TTSContractError("invalid chunk request_id")
        if type(self.sequence) is not int or self.sequence < 0:
            raise TTSContractError("chunk sequence must be a non-negative integer")
        if not isinstance(self.payload, bytes) or not self.payload:
            raise TTSContractError("audio chunk payload must be non-empty bytes")
        if len(self.payload) > 256 * 1024:
            raise TTSContractError("audio chunk exceeds 256 KiB")
        if type(self.final) is not bool:
            raise TTSContractError("final must be boolean")


def validate_audio_stream(request_id: str, chunks: Iterable[AudioChunk]) -> Iterator[AudioChunk]:
    """Validate a complete ordered stream while preserving lazy delivery.

    The final-chunk requirement is checked when iteration is exhausted. A
    consumer that cancels early must close the underlying iterator and treat
    the stream as cancelled rather than successfully completed.
    """
    if not isinstance(request_id, str) or not request_id or len(request_id) > 96:
        raise TTSContractError("invalid stream request_id")

    expected_sequence = 0
    saw_final = False
    for chunk in chunks:
        if saw_final:
            raise TTSContractError("audio stream contains data after final chunk")
        if not isinstance(chunk, AudioChunk):
            raise TTSContractError("audio stream items must be AudioChunk instances")
        if chunk.request_id != request_id:
            raise TTSContractError("audio chunk request_id does not match stream")
        if chunk.sequence != expected_sequence:
            raise TTSContractError("audio chunk sequence is repeated or discontinuous")
        expected_sequence += 1
        saw_final = chunk.final
        yield chunk

    if not saw_final:
        raise TTSContractError("audio stream ended without a final chunk")


class TTSProvider(Protocol):
    """Minimal provider interface; host owns authorization and playback."""

    @property
    def provider_id(self) -> str: ...

    def synthesize(self, request: SynthesisRequest) -> tuple[SynthesisMetadata, Iterable[AudioChunk]]:
        """Return metadata and ordered chunks; must not access audio devices."""
        ...
