"""Strict binary framing for an isolated ALPHA TTS worker transport."""
from __future__ import annotations
import json
import struct
from dataclasses import dataclass
from tts_contract import AudioChunk, TTSContractError

_PREFIX = struct.Struct("!I")
MAX_HEADER_BYTES = 4096
MAX_PAYLOAD_BYTES = 256 * 1024
MAX_REQUEST_TEXT_CHARS = 4000


class TTSProtocolError(ValueError):
    pass


@dataclass(frozen=True)
class WorkerRequest:
    request_id: str
    text: str
    provider_id: str

    def __post_init__(self):
        if not isinstance(self.request_id, str) or not self.request_id or len(self.request_id) > 96:
            raise TTSProtocolError("invalid request_id")
        if not isinstance(self.text, str) or not self.text.strip() or len(self.text) > MAX_REQUEST_TEXT_CHARS:
            raise TTSProtocolError("text is empty or exceeds worker request limit")
        if not isinstance(self.provider_id, str) or not self.provider_id or len(self.provider_id) > 96 or any(ord(c) < 33 for c in self.provider_id):
            raise TTSProtocolError("invalid provider_id")


def _header_bytes(value):
    try:
        raw = json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")
    except (TypeError, ValueError, UnicodeError) as exc:
        raise TTSProtocolError("header cannot be encoded") from exc
    if not raw or len(raw) > MAX_HEADER_BYTES:
        raise TTSProtocolError("header exceeds protocol limit")
    return _PREFIX.pack(len(raw)) + raw


def _unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate key")
        result[key] = value
    return result


def _decode_frame(frame):
    if not isinstance(frame, bytes) or len(frame) < 4:
        raise TTSProtocolError("frame is truncated or not bytes")
    size = _PREFIX.unpack(frame[:4])[0]
    if not 1 <= size <= MAX_HEADER_BYTES or len(frame) < 4 + size:
        raise TTSProtocolError("invalid or truncated header")
    try:
        header = json.loads(frame[4:4 + size].decode("utf-8"), object_pairs_hook=_unique_pairs)
    except (UnicodeError, json.JSONDecodeError, ValueError) as exc:
        raise TTSProtocolError("invalid JSON header") from exc
    if not isinstance(header, dict):
        raise TTSProtocolError("header must be an object")
    return header, frame[4 + size:]


def encode_request(request):
    if not isinstance(request, WorkerRequest):
        raise TTSProtocolError("request must be WorkerRequest")
    return _header_bytes({"kind":"synthesize","request_id":request.request_id,
                          "provider_id":request.provider_id,"text":request.text})


def decode_request(frame):
    header, payload = _decode_frame(frame)
    if payload or set(header) != {"kind","request_id","provider_id","text"} or header["kind"] != "synthesize":
        raise TTSProtocolError("request frame fields do not match protocol")
    try:
        return WorkerRequest(header["request_id"], header["text"], header["provider_id"])
    except (KeyError, TypeError) as exc:
        raise TTSProtocolError("invalid request fields") from exc


def encode_audio_chunk(chunk):
    if not isinstance(chunk, AudioChunk):
        raise TTSProtocolError("chunk must be AudioChunk")
    if len(chunk.payload) > MAX_PAYLOAD_BYTES:
        raise TTSProtocolError("audio payload exceeds protocol limit")
    header = {"kind":"audio","request_id":chunk.request_id,"sequence":chunk.sequence,
              "final":chunk.final,"payload_length":len(chunk.payload)}
    return _header_bytes(header) + chunk.payload


def decode_audio_chunk(frame):
    header, payload = _decode_frame(frame)
    required = {"kind","request_id","sequence","final","payload_length"}
    if set(header) != required or header["kind"] != "audio":
        raise TTSProtocolError("audio frame fields do not match protocol")
    length = header["payload_length"]
    if type(length) is not int or not 1 <= length <= MAX_PAYLOAD_BYTES or len(payload) != length:
        raise TTSProtocolError("audio payload length mismatch or outside limit")
    try:
        return AudioChunk(header["request_id"], header["sequence"], payload, header["final"])
    except (TTSContractError, TypeError) as exc:
        raise TTSProtocolError("audio chunk violates ALPHA contract") from exc


def encode_cancel(request_id):
    if not isinstance(request_id, str) or not request_id or len(request_id) > 96:
        raise TTSProtocolError("invalid cancel request_id")
    return _header_bytes({"kind":"cancel","request_id":request_id})


def decode_cancel(frame):
    header, payload = _decode_frame(frame)
    if payload or set(header) != {"kind","request_id"} or header["kind"] != "cancel":
        raise TTSProtocolError("cancel frame fields do not match protocol")
    request_id = header["request_id"]
    if not isinstance(request_id, str) or not request_id or len(request_id) > 96:
        raise TTSProtocolError("invalid cancel request_id")
    return request_id


def _recv_exact(stream, size: int) -> bytes:
    if type(size) is not int or size < 0 or size > MAX_HEADER_BYTES + MAX_PAYLOAD_BYTES + 4:
        raise TTSProtocolError("requested read size is outside protocol bounds")
    parts = []
    remaining = size
    while remaining:
        piece = stream.recv(remaining)
        if not piece:
            raise TTSProtocolError("worker transport closed during a frame")
        parts.append(piece)
        remaining -= len(piece)
    return b"".join(parts)


def _validate_encoded_frame(frame: bytes) -> None:
    header, _ = _decode_frame(frame)
    kind = header.get("kind")
    if kind == "audio":
        decode_audio_chunk(frame)
    elif kind == "synthesize":
        decode_request(frame)
    elif kind == "cancel":
        decode_cancel(frame)
    else:
        raise TTSProtocolError("unsupported worker frame kind")


def read_frame(stream) -> bytes:
    """Read exactly one bounded frame from a connected stream socket."""
    prefix = _recv_exact(stream, 4)
    header_size = _PREFIX.unpack(prefix)[0]
    if not 1 <= header_size <= MAX_HEADER_BYTES:
        raise TTSProtocolError("invalid frame header length")
    header_raw = _recv_exact(stream, header_size)
    try:
        header = json.loads(header_raw.decode("utf-8"), object_pairs_hook=_unique_pairs)
    except (UnicodeError, json.JSONDecodeError, ValueError) as exc:
        raise TTSProtocolError("invalid JSON header") from exc
    if not isinstance(header, dict):
        raise TTSProtocolError("header must be an object")
    payload_size = header.get("payload_length", 0)
    if header.get("kind") == "audio":
        if type(payload_size) is not int or not 1 <= payload_size <= MAX_PAYLOAD_BYTES:
            raise TTSProtocolError("invalid audio payload length")
    elif payload_size != 0:
        raise TTSProtocolError("control frame cannot declare a payload")
    payload = _recv_exact(stream, payload_size)
    frame = prefix + header_raw + payload
    _validate_encoded_frame(frame)
    return frame


def write_frame(stream, frame: bytes) -> None:
    """Write one already-encoded, bounded frame to a connected stream socket."""
    if not isinstance(frame, bytes) or len(frame) < 5:
        raise TTSProtocolError("frame must be non-empty encoded bytes")
    if len(frame) > MAX_HEADER_BYTES + MAX_PAYLOAD_BYTES + 4:
        raise TTSProtocolError("frame exceeds transport limit")
    _validate_encoded_frame(frame)
    stream.sendall(frame)
