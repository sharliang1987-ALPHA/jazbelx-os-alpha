"""Bounded, replay-resistant framing for Guardian-authorized microphone PCM.

This is a transport codec and receiver-side validator only. Authentication of
the AF_UNIX peer is the broker/server's responsibility (SO_PEERCRED); this
module never treats JSON fields as identity evidence and never opens devices.
"""
from __future__ import annotations

import json
import struct
from dataclasses import dataclass
from typing import Callable

_PREFIX = struct.Struct("!I")
MAX_HEADER_BYTES = 2048
MAX_PCM_PAYLOAD_BYTES = 64 * 1024
PROTOCOL = "alpha.guardian.pcm.v1"


class GuardianPCMProtocolError(ValueError):
    """PCM frame is malformed, unbounded, stale, or replayed."""


@dataclass(frozen=True)
class GuardianPCMFrame:
    session_id: str
    generation: int
    sequence: int
    captured_monotonic_ms: int
    sample_rate_hz: int
    channels: int
    payload: bytes

    def __post_init__(self):
        if (not isinstance(self.session_id, str) or not self.session_id
                or len(self.session_id) > 128
                or any(ord(char) < 33 for char in self.session_id)):
            raise GuardianPCMProtocolError("invalid session_id")
        if type(self.generation) is not int or self.generation < 1:
            raise GuardianPCMProtocolError("generation must be a positive integer")
        if type(self.sequence) is not int or self.sequence < 0:
            raise GuardianPCMProtocolError("sequence must be a non-negative integer")
        if type(self.captured_monotonic_ms) is not int or self.captured_monotonic_ms < 0:
            raise GuardianPCMProtocolError("invalid monotonic capture timestamp")
        if type(self.sample_rate_hz) is not int or not 8000 <= self.sample_rate_hz <= 48000:
            raise GuardianPCMProtocolError("sample rate is outside supported bounds")
        if type(self.channels) is not int or self.channels not in (1, 2):
            raise GuardianPCMProtocolError("channels must be mono or stereo")
        if not isinstance(self.payload, bytes) or not 1 <= len(self.payload) <= MAX_PCM_PAYLOAD_BYTES:
            raise GuardianPCMProtocolError("PCM payload is empty or exceeds its bound")
        frame_bytes = self.channels * 2  # signed 16-bit little-endian samples
        if len(self.payload) % frame_bytes:
            raise GuardianPCMProtocolError("PCM payload is not sample-frame aligned")


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def encode_pcm_frame(frame: GuardianPCMFrame) -> bytes:
    if not isinstance(frame, GuardianPCMFrame):
        raise GuardianPCMProtocolError("frame must be GuardianPCMFrame")
    header = {
        "protocol": PROTOCOL,
        "session_id": frame.session_id,
        "generation": frame.generation,
        "sequence": frame.sequence,
        "captured_monotonic_ms": frame.captured_monotonic_ms,
        "sample_rate_hz": frame.sample_rate_hz,
        "channels": frame.channels,
        "encoding": "pcm_s16le",
        "payload_length": len(frame.payload),
    }
    try:
        raw = json.dumps(header, separators=(",", ":"), allow_nan=False).encode("utf-8")
    except (TypeError, ValueError, UnicodeError) as exc:
        raise GuardianPCMProtocolError("PCM header cannot be encoded") from exc
    if not 1 <= len(raw) <= MAX_HEADER_BYTES:
        raise GuardianPCMProtocolError("PCM header exceeds protocol limit")
    return _PREFIX.pack(len(raw)) + raw + frame.payload


def decode_pcm_frame(raw: bytes) -> GuardianPCMFrame:
    if not isinstance(raw, bytes) or len(raw) < 5:
        raise GuardianPCMProtocolError("PCM frame is truncated")
    header_size = _PREFIX.unpack(raw[:4])[0]
    if not 1 <= header_size <= MAX_HEADER_BYTES or len(raw) < 4 + header_size:
        raise GuardianPCMProtocolError("invalid PCM header length")
    try:
        header = json.loads(
            raw[4:4 + header_size].decode("utf-8"),
            object_pairs_hook=_unique_object,
        )
    except (UnicodeError, json.JSONDecodeError, ValueError) as exc:
        raise GuardianPCMProtocolError("invalid PCM JSON header") from exc
    required = {
        "protocol", "session_id", "generation", "sequence",
        "captured_monotonic_ms", "sample_rate_hz", "channels",
        "encoding", "payload_length",
    }
    if (not isinstance(header, dict) or set(header) != required
            or header.get("protocol") != PROTOCOL
            or header.get("encoding") != "pcm_s16le"):
        raise GuardianPCMProtocolError("PCM header fields do not match protocol")
    payload_length = header["payload_length"]
    if (type(payload_length) is not int
            or not 1 <= payload_length <= MAX_PCM_PAYLOAD_BYTES
            or len(raw) != 4 + header_size + payload_length):
        raise GuardianPCMProtocolError("PCM payload length mismatch or outside bound")
    try:
        return GuardianPCMFrame(
            session_id=header["session_id"],
            generation=header["generation"],
            sequence=header["sequence"],
            captured_monotonic_ms=header["captured_monotonic_ms"],
            sample_rate_hz=header["sample_rate_hz"],
            channels=header["channels"],
            payload=raw[4 + header_size:],
        )
    except (KeyError, TypeError) as exc:
        raise GuardianPCMProtocolError("invalid PCM frame fields") from exc


class GuardianPCMFrameValidator:
    """Bind one receiver to one Guardian session generation and reject replay."""

    def __init__(
        self,
        *,
        session_id: str,
        generation: int,
        clock_ms: Callable[[], int],
        max_age_ms: int = 500,
        max_future_skew_ms: int = 50,
    ):
        if not isinstance(session_id, str) or not session_id:
            raise ValueError("session_id is required")
        if type(generation) is not int or generation < 1:
            raise ValueError("generation must be positive")
        if not callable(clock_ms):
            raise TypeError("clock_ms must be callable")
        if type(max_age_ms) is not int or max_age_ms <= 0:
            raise ValueError("max_age_ms must be positive")
        if type(max_future_skew_ms) is not int or max_future_skew_ms < 0:
            raise ValueError("max_future_skew_ms must be non-negative")
        self._session_id = session_id
        self._generation = generation
        self._clock = clock_ms
        self._max_age = max_age_ms
        self._future_skew = max_future_skew_ms
        self._last_sequence = -1

    @property
    def last_sequence(self) -> int:
        return self._last_sequence

    def validate(self, frame: GuardianPCMFrame) -> GuardianPCMFrame:
        if not isinstance(frame, GuardianPCMFrame):
            raise GuardianPCMProtocolError("untyped PCM frame")
        if frame.session_id != self._session_id:
            raise GuardianPCMProtocolError("PCM frame belongs to another session")
        if frame.generation != self._generation:
            raise GuardianPCMProtocolError("PCM frame Guardian generation mismatch")
        if frame.sequence <= self._last_sequence:
            raise GuardianPCMProtocolError("PCM frame replay or sequence rollback")
        now = self._clock()
        if type(now) is not int or now < 0:
            raise GuardianPCMProtocolError("invalid local monotonic clock")
        age = now - frame.captured_monotonic_ms
        if age < -self._future_skew or age > self._max_age:
            raise GuardianPCMProtocolError("PCM frame is stale or from the future")
        self._last_sequence = frame.sequence
        return frame
