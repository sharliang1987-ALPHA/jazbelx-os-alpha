"""Bounded energy-based VAD for Guardian-authenticated PCM frames.

This is a deterministic pre-segmentation stage, not speech recognition and not
a neural classifier. It never opens devices and accepts only validated PCM
frame objects from the Guardian transport receiver.
"""
from __future__ import annotations

import struct
from collections import deque
from dataclasses import dataclass
from typing import Deque

from guardian_pcm_transport_protocol import GuardianPCMFrame


class AlphaVADError(ValueError):
    """VAD input or configuration violates the bounded PCM contract."""


@dataclass(frozen=True)
class SpeechSegment:
    session_id: str
    generation: int
    sample_rate_hz: int
    channels: int
    pcm_s16le: bytes
    started_monotonic_ms: int
    ended_monotonic_ms: int
    duration_ms: int
    speech_frames: int


class AlphaEnergyVAD:
    """Hysteresis + pre-roll + silence hangover with a strict utterance cap."""

    def __init__(
        self,
        *,
        start_rms: int = 520,
        stop_rms: int = 300,
        silence_duration_ms: int = 450,
        pre_roll_ms: int = 200,
        min_speech_ms: int = 120,
        max_utterance_ms: int = 12_000,
    ):
        values = (start_rms, stop_rms, silence_duration_ms, pre_roll_ms,
                  min_speech_ms, max_utterance_ms)
        if any(type(value) is not int for value in values):
            raise AlphaVADError("VAD thresholds and durations must be integers")
        if not 0 <= stop_rms < start_rms <= 32767:
            raise AlphaVADError("RMS thresholds must satisfy 0 <= stop < start <= 32767")
        if silence_duration_ms < 1 or pre_roll_ms < 0 or min_speech_ms < 1:
            raise AlphaVADError("VAD durations are outside valid bounds")
        if max_utterance_ms < min_speech_ms or max_utterance_ms > 30_000:
            raise AlphaVADError("maximum utterance must be between min speech and 30 seconds")
        self.start_rms = start_rms
        self.stop_rms = stop_rms
        self.silence_duration_ms = silence_duration_ms
        self.pre_roll_ms = pre_roll_ms
        self.min_speech_ms = min_speech_ms
        self.max_utterance_ms = max_utterance_ms
        self._pre_roll: Deque[tuple[GuardianPCMFrame, int, int]] = deque()
        self._pre_roll_duration_ms = 0
        self._active = False
        self._session_id: str | None = None
        self._generation: int | None = None
        self._sample_rate = 0
        self._channels = 0
        self._parts: list[bytes] = []
        self._duration_ms = 0
        self._speech_frames = 0
        self._speech_duration_ms = 0
        self._frames: list[GuardianPCMFrame] = []
        self._silence_ms = 0
        self._last_frame_speech = False
        self._started_ms = 0
        self._ended_ms = 0

    @property
    def active(self) -> bool:
        return self._active

    @property
    def speech_duration_ms(self) -> int:
        return self._speech_duration_ms if self._active else 0

    @property
    def last_frame_speech(self) -> bool:
        return self._last_frame_speech

    @property
    def min_speech_duration_ms(self) -> int:
        return self.min_speech_ms

    @property
    def buffered_bytes(self) -> int:
        return sum(len(frame.payload) for frame, _duration, _level in self._pre_roll) + sum(
            len(part) for part in self._parts
        )

    @staticmethod
    def _duration(frame: GuardianPCMFrame) -> int:
        samples_per_channel = len(frame.payload) // (2 * frame.channels)
        return max(1, round(samples_per_channel * 1000 / frame.sample_rate_hz))

    @staticmethod
    def _rms(payload: bytes) -> int:
        count = len(payload) // 2
        if count == 0 or len(payload) % 2:
            raise AlphaVADError("PCM payload must contain complete signed 16-bit samples")
        total = 0
        for (sample,) in struct.iter_unpack("<h", payload):
            total += sample * sample
        return int((total / count) ** 0.5)

    def _reset_segment(self) -> None:
        self._active = False
        self._session_id = None
        self._generation = None
        self._sample_rate = 0
        self._channels = 0
        self._parts = []
        self._frames = []
        self._duration_ms = 0
        self._speech_frames = 0
        self._speech_duration_ms = 0
        self._silence_ms = 0
        self._started_ms = 0
        self._ended_ms = 0

    def reset(self) -> None:
        self._pre_roll.clear()
        self._pre_roll_duration_ms = 0
        self._reset_segment()

    def _start(self) -> None:
        if not self._pre_roll:
            return
        first, _duration, _level = self._pre_roll[0]
        self._session_id = first.session_id
        self._generation = first.generation
        self._sample_rate = first.sample_rate_hz
        self._channels = first.channels
        self._started_ms = first.captured_monotonic_ms
        self._frames = [frame for frame, _duration, _level in self._pre_roll]
        self._parts = [frame.payload for frame, _duration, _level in self._pre_roll]
        self._duration_ms = self._pre_roll_duration_ms
        speech_frames = [(duration, level) for _frame, duration, level in self._pre_roll if level >= self.stop_rms]
        self._speech_frames = len(speech_frames)
        self._speech_duration_ms = sum(duration for duration, _level in speech_frames)
        self._ended_ms = self._pre_roll[-1][0].captured_monotonic_ms
        self._active = True
        self._pre_roll.clear()
        self._pre_roll_duration_ms = 0

    def _finish(self) -> SpeechSegment | None:
        if not self._active:
            return None
        segment = None
        if self._speech_duration_ms >= self.min_speech_ms and self._speech_frames:
            segment = SpeechSegment(
                session_id=self._session_id,
                generation=self._generation,
                sample_rate_hz=self._sample_rate,
                channels=self._channels,
                pcm_s16le=b"".join(self._parts),
                started_monotonic_ms=self._started_ms,
                ended_monotonic_ms=self._ended_ms,
                duration_ms=self._duration_ms,
                speech_frames=self._speech_frames,
            )
        self._reset_segment()
        return segment

    @property
    def active_frames(self) -> tuple[GuardianPCMFrame, ...]:
        return tuple(self._frames) if self._active else ()

    def process(self, frame: GuardianPCMFrame) -> SpeechSegment | None:
        if not isinstance(frame, GuardianPCMFrame):
            raise AlphaVADError("input must be a GuardianPCMFrame")
        if frame.channels != 1:
            raise AlphaVADError("energy VAD currently accepts mono PCM only")
        if frame.sample_rate_hz < 8000 or frame.sample_rate_hz > 48000:
            raise AlphaVADError("sample rate is outside VAD bounds")
        duration = self._duration(frame)
        if duration > 1000:
            raise AlphaVADError("individual PCM frame exceeds one second")
        level = self._rms(frame.payload)
        self._last_frame_speech = level >= self.stop_rms

        if self._active:
            if (frame.session_id != self._session_id
                    or frame.generation != self._generation
                    or frame.sample_rate_hz != self._sample_rate
                    or frame.channels != self._channels):
                self._finish()
                self._pre_roll.clear()
                self._pre_roll_duration_ms = 0
            else:
                self._parts.append(frame.payload)
                self._frames.append(frame)
                self._duration_ms += duration
                self._ended_ms = frame.captured_monotonic_ms
                if level < self.stop_rms:
                    self._silence_ms += duration
                else:
                    self._silence_ms = 0
                    self._speech_frames += 1
                    self._speech_duration_ms += duration
                if self._duration_ms >= self.max_utterance_ms:
                    return self._finish()
                if self._silence_ms >= self.silence_duration_ms:
                    return self._finish()
                return None

        self._pre_roll.append((frame, duration, level))
        self._pre_roll_duration_ms += duration
        while len(self._pre_roll) > 1 and self._pre_roll_duration_ms > self.pre_roll_ms:
            _old, old_duration, _old_level = self._pre_roll.popleft()
            self._pre_roll_duration_ms -= old_duration
        if level >= self.start_rms:
            self._start()
        return None

    def flush(self) -> SpeechSegment | None:
        return self._finish()
