"""Lazy, bounded streaming ASR adapter for sherpa-onnx Zipformer transducers."""
from __future__ import annotations
import importlib
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from guardian_pcm_transport_protocol import GuardianPCMFrame

class AlphaASRError(RuntimeError):
    pass

@dataclass(frozen=True)
class ASRTranscriptUpdate:
    session_id: str
    generation: int
    text: str
    is_final: bool
    audio_duration_ms: int

class SherpaOnnxStreamingASR:
    """One-session online recognizer; transcript data is returned, never persisted."""
    def __init__(self, model_dir, *, provider="cpu", num_threads=2,
                 max_utterance_ms=30000, max_frame_ms=200,
                 recognizer=None, numpy_module=None, sample_converter=None):
        self._model_dir = Path(model_dir)
        self._provider = provider
        self._num_threads = num_threads
        self._max_utterance_ms = max_utterance_ms
        self._max_frame_ms = max_frame_ms
        if provider not in ("cpu", "cuda", "coreml"):
            raise ValueError("unsupported sherpa-onnx provider")
        if type(num_threads) is not int or not 1 <= num_threads <= 64:
            raise ValueError("num_threads must be between 1 and 64")
        if type(max_utterance_ms) is not int or not 1000 <= max_utterance_ms <= 60000:
            raise ValueError("max_utterance_ms must be between 1000 and 60000")
        if type(max_frame_ms) is not int or not 1 <= max_frame_ms <= 1000:
            raise ValueError("max_frame_ms must be between 1 and 1000")
        self._recognizer = recognizer or self._load_recognizer()
        self._numpy = numpy_module
        self._sample_converter = sample_converter
        self._stream = self._recognizer.create_stream()
        self._session_id = None
        self._generation = None
        self._last_sequence = -1
        self._audio_duration_ms = 0
        self._last_text = ""
        self._closed = False

    def _load_recognizer(self):
        files = {name: self._model_dir / name for name in
                 ("encoder.onnx", "decoder.onnx", "joiner.onnx", "tokens.txt")}
        missing = [str(path) for path in files.values() if not path.is_file()]
        if missing:
            raise AlphaASRError("ASR model files are missing: " + ", ".join(missing))
        try:
            sherpa = importlib.import_module("sherpa_onnx")
        except ImportError as exc:
            raise AlphaASRError("sherpa-onnx runtime is not installed") from exc
        try:
            return sherpa.OnlineRecognizer.from_transducer(
                tokens=str(files["tokens.txt"]),
                encoder=str(files["encoder.onnx"]),
                decoder=str(files["decoder.onnx"]),
                joiner=str(files["joiner.onnx"]),
                num_threads=self._num_threads, provider=self._provider,
                sample_rate=16000, feature_dim=80, decoding_method="greedy_search",
            )
        except Exception as exc:
            raise AlphaASRError("could not initialize the configured sherpa-onnx model") from exc

    def _to_float32(self, payload):
        if self._sample_converter is not None:
            return self._sample_converter(payload)
        try:
            if self._numpy is None:
                self._numpy = importlib.import_module("numpy")
            return self._numpy.frombuffer(payload, dtype="<i2").astype(self._numpy.float32) / 32768.0
        except ImportError as exc:
            raise AlphaASRError("NumPy is required by the sherpa-onnx Python adapter") from exc

    @staticmethod
    def _result_text(result):
        return result if isinstance(result, str) else getattr(result, "text", "")

    def _decode_ready(self):
        while self._recognizer.is_ready(self._stream):
            self._recognizer.decode_stream(self._stream)

    def accept_frame(self, frame: GuardianPCMFrame):
        if self._closed:
            raise AlphaASRError("ASR adapter is closed")
        if not isinstance(frame, GuardianPCMFrame):
            raise AlphaASRError("input must be a GuardianPCMFrame")
        if frame.channels != 1 or frame.sample_rate_hz != 16000:
            raise AlphaASRError("ASR requires mono PCM16LE at 16000 Hz")
        if len(frame.payload) % 2:
            raise AlphaASRError("PCM payload is not aligned to int16 samples")
        duration = max(1, round((len(frame.payload) // 2) * 1000 / frame.sample_rate_hz))
        if duration > self._max_frame_ms:
            raise AlphaASRError("PCM frame exceeds configured duration bound")
        if self._session_id is None:
            self._session_id, self._generation = frame.session_id, frame.generation
        if frame.session_id != self._session_id or frame.generation != self._generation:
            self.reset()
            raise AlphaASRError("Guardian session or generation changed; ASR stream reset")
        if frame.sequence <= self._last_sequence:
            raise AlphaASRError("PCM sequence replay or rollback")
        if self._audio_duration_ms + duration > self._max_utterance_ms:
            final = self.finish_utterance()
            self._session_id, self._generation = frame.session_id, frame.generation
            self._stream.accept_waveform(frame.sample_rate_hz, self._to_float32(frame.payload))
            self._last_sequence = frame.sequence
            self._audio_duration_ms = duration
            self._decode_ready()
            text = self._result_text(self._recognizer.get_result(self._stream)).strip()
            return final if final is not None else (ASRTranscriptUpdate(
                frame.session_id, frame.generation, text, False, duration) if text else None)
        self._stream.accept_waveform(frame.sample_rate_hz, self._to_float32(frame.payload))
        self._last_sequence = frame.sequence
        self._audio_duration_ms += duration
        self._decode_ready()
        text = self._result_text(self._recognizer.get_result(self._stream)).strip()
        if not text or text == self._last_text:
            return None
        self._last_text = text
        return ASRTranscriptUpdate(self._session_id, self._generation, text, False, self._audio_duration_ms)

    def finish_utterance(self):
        if self._closed:
            raise AlphaASRError("ASR adapter is closed")
        if self._session_id is None or self._audio_duration_ms == 0:
            return None
        self._stream.input_finished()
        self._decode_ready()
        text = self._result_text(self._recognizer.get_result(self._stream)).strip()
        update = ASRTranscriptUpdate(self._session_id, self._generation, text, True, self._audio_duration_ms) if text else None
        self._stream = self._recognizer.create_stream()
        self._audio_duration_ms = 0
        self._last_text = ""
        self._last_sequence = -1
        return update

    def reset(self):
        if self._closed:
            return
        self._stream = self._recognizer.create_stream()
        self._session_id = None
        self._generation = None
        self._last_sequence = -1
        self._audio_duration_ms = 0
        self._last_text = ""

    def close(self):
        self.reset()
        self._closed = True
