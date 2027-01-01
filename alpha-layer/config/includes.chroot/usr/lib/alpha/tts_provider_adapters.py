"""Isolated, lazy-loaded adapters for local Piper and VoxCPM2 TTS engines.

These adapters produce validated PCM chunks only. They never access audio
devices, microphones, Guardian, networking, or the ALPHA application runtime.
"""
from __future__ import annotations

import math
import struct
from pathlib import Path
from typing import Iterable, Iterator

from tts_contract import (
    AudioChunk, AudioFormat, SynthesisMetadata, SynthesisRequest,
    TTSContractError,
)

_MAX_CHUNK_BYTES = 256 * 1024


class TTSAdapterError(RuntimeError):
    """Provider setup or output could not satisfy the ALPHA TTS contract."""


def _split_pcm16(payload: bytes) -> Iterator[bytes]:
    if not isinstance(payload, bytes) or not payload:
        return
    # Keep chunks sample-aligned and within AudioChunk's 256 KiB ceiling.
    size = _MAX_CHUNK_BYTES - (_MAX_CHUNK_BYTES % 2)
    for offset in range(0, len(payload), size):
        piece = payload[offset:offset + size]
        if len(piece) % 2:
            raise TTSAdapterError("PCM16 payload ended on a partial sample")
        if piece:
            yield piece


def _ordered_audio_chunks(request_id: str, payloads: Iterable[bytes]) -> Iterator[AudioChunk]:
    """Bound provider payloads and mark only the actual last chunk as final."""
    iterator = iter(payloads)
    pending: bytes | None = None
    sequence = 0
    try:
        for payload in iterator:
            for piece in _split_pcm16(payload):
                if pending is not None:
                    yield AudioChunk(request_id, sequence, pending, final=False)
                    sequence += 1
                pending = piece
        if pending is None:
            raise TTSAdapterError("provider returned no audio samples")
        yield AudioChunk(request_id, sequence, pending, final=True)
    finally:
        close = getattr(iterator, "close", None)
        if callable(close):
            close()


def _float_samples_to_pcm16(samples) -> bytes:
    """Convert a one-dimensional float waveform in [-1, 1] to little-endian PCM16."""
    if hasattr(samples, "detach"):
        samples = samples.detach().cpu()
    if hasattr(samples, "numpy"):
        samples = samples.numpy()
    if hasattr(samples, "tolist"):
        samples = samples.tolist()
    if not isinstance(samples, (list, tuple)) or not samples:
        raise TTSAdapterError("VoxCPM2 yielded an empty or unsupported waveform")
    if any(isinstance(value, (list, tuple)) for value in samples):
        raise TTSAdapterError("VoxCPM2 waveform must be mono and one-dimensional")
    values = []
    for value in samples:
        if isinstance(value, bool):
            raise TTSAdapterError("waveform samples must be numeric")
        try:
            sample = float(value)
        except (TypeError, ValueError) as exc:
            raise TTSAdapterError("waveform contains a non-numeric sample") from exc
        if not math.isfinite(sample) or sample < -1.0 or sample > 1.0:
            raise TTSAdapterError("waveform sample is non-finite or outside [-1, 1]")
        values.append(max(-32768, min(32767, round(sample * 32767))))
    return struct.pack("<" + "h" * len(values), *values)


class PiperTTSProvider:
    """Piper 1.9+ adapter; model is loaded explicitly from a local ONNX file."""

    provider_id = "piper-tts"

    def __init__(self, voice, sample_rate_hz: int, channels: int = 1):
        self._voice = voice
        self._format = AudioFormat(sample_rate_hz, channels, "pcm_s16le", "raw")

    @classmethod
    def load_local(cls, model_path: str | Path) -> "PiperTTSProvider":
        path = Path(model_path).expanduser()
        if not path.is_file() or path.suffix.lower() != ".onnx":
            raise TTSAdapterError("Piper model_path must be an existing local .onnx file")
        try:
            from piper_tts import PiperVoice
        except ImportError as exc:
            raise TTSAdapterError("Piper is not installed; install piper-tts in its isolated environment") from exc
        try:
            voice = PiperVoice.load(str(path))
            sample_rate = int(voice.config.sample_rate)
        except Exception as exc:
            raise TTSAdapterError(f"could not load local Piper voice: {exc}") from exc
        return cls(voice, sample_rate_hz=sample_rate, channels=1)

    def synthesize(self, request: SynthesisRequest):
        def payloads():
            for item in self._voice.synthesize(request.text):
                if getattr(item, "sample_rate", None) != self._format.sample_rate_hz:
                    raise TTSAdapterError("Piper chunk sample rate changed or disagrees with voice config")
                if getattr(item, "sample_width", None) != 2:
                    raise TTSAdapterError("Piper adapter accepts only 16-bit PCM chunks")
                if getattr(item, "sample_channels", None) != self._format.channels:
                    raise TTSAdapterError("Piper chunk channel count changed or is unsupported")
                data = getattr(item, "audio_int16_bytes", None)
                if not isinstance(data, bytes) or not data:
                    raise TTSAdapterError("Piper returned an empty or invalid PCM chunk")
                yield data

        metadata = SynthesisMetadata(
            request.request_id, self._format, None, "pcm_s16le", self.provider_id
        )
        return metadata, _ordered_audio_chunks(request.request_id, payloads())


class VoxCPM2TTSProvider:
    """VoxCPM2 adapter; loads only an existing local model directory."""

    provider_id = "voxcpm2"

    def __init__(self, model, sample_rate_hz: int | None = None):
        self._model = model
        if sample_rate_hz is None:
            try:
                sample_rate_hz = int(model.tts_model.sample_rate)
            except (AttributeError, TypeError, ValueError) as exc:
                raise TTSAdapterError("VoxCPM2 model does not expose a valid sample rate") from exc
        self._format = AudioFormat(sample_rate_hz, 1, "pcm_s16le", "raw")

    @classmethod
    def load_local(cls, model_path: str | Path) -> "VoxCPM2TTSProvider":
        path = Path(model_path).expanduser()
        if not path.is_dir():
            raise TTSAdapterError("VoxCPM2 model_path must be an existing local directory")
        try:
            from voxcpm import VoxCPM
        except ImportError as exc:
            raise TTSAdapterError("VoxCPM2 is not installed; install voxcpm in its isolated environment") from exc
        try:
            model = VoxCPM.from_pretrained(str(path), load_denoiser=False)
            return cls(model)
        except Exception as exc:
            raise TTSAdapterError(f"could not load local VoxCPM2 model: {exc}") from exc

    def synthesize(self, request: SynthesisRequest):
        def payloads():
            try:
                stream = self._model.generate_streaming(text=request.text)
                for samples in stream:
                    yield _float_samples_to_pcm16(samples)
            except TTSAdapterError:
                raise
            except Exception as exc:
                raise TTSAdapterError(f"VoxCPM2 streaming generation failed: {exc}") from exc

        metadata = SynthesisMetadata(
            request.request_id, self._format, None, "pcm_s16le", self.provider_id
        )
        return metadata, _ordered_audio_chunks(request.request_id, payloads())
