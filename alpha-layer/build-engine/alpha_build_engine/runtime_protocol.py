"""Strict client for Isolation Runtime protocol v1 (read-only preflight only).

The caller supplies already-connected binary streams and must enforce a monotonic
I/O deadline/cancellation policy. This module never spawns a process, opens a
socket, or authorizes build execution.
"""
from __future__ import annotations

from dataclasses import dataclass
import json
from typing import BinaryIO

PROTOCOL_VERSION = 1
MAX_FRAME_BYTES = 64 * 1024
_ALLOWED_STATES = frozenset({"available", "unavailable", "unknown", "error"})


class ProtocolError(ValueError):
    """Malformed, uncorrelated, or unsupported runtime protocol data."""


@dataclass(frozen=True)
class PreflightCheck:
    name: str
    state: str
    evidence: str


@dataclass(frozen=True)
class PreflightResult:
    request_id: str
    status: str
    execution_permitted: bool
    checks: tuple[PreflightCheck, ...]


def _valid_request_id(value: object) -> bool:
    return (
        isinstance(value, str)
        and 1 <= len(value.encode("ascii", errors="ignore")) <= 64
        and value.isascii()
        and all(ch.isalnum() or ch in "-_." for ch in value)
    )


def _reject_duplicate_pairs(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ProtocolError(f"duplicate JSON field: {key}")
        result[key] = value
    return result


def _read_exact(reader: BinaryIO, count: int) -> bytes:
    chunks = bytearray()
    while len(chunks) < count:
        chunk = reader.read(count - len(chunks))
        if not chunk:
            raise ProtocolError("truncated protocol frame")
        chunks.extend(chunk)
    return bytes(chunks)


def _read_frame(reader: BinaryIO) -> bytes:
    header = _read_exact(reader, 4)
    length = int.from_bytes(header, "big")
    if not 1 <= length <= MAX_FRAME_BYTES:
        raise ProtocolError("invalid protocol frame length")
    return _read_exact(reader, length)


def _write_frame(writer: BinaryIO, payload: bytes) -> None:
    if not 1 <= len(payload) <= MAX_FRAME_BYTES:
        raise ProtocolError("invalid protocol payload length")
    writer.write(len(payload).to_bytes(4, "big") + payload)
    flush = getattr(writer, "flush", None)
    if callable(flush):
        flush()


def _parse_response(payload: bytes, expected_request_id: str) -> PreflightResult:
    try:
        raw = json.loads(payload.decode("utf-8"), object_pairs_hook=_reject_duplicate_pairs)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ProtocolError("invalid response JSON") from exc
    if not isinstance(raw, dict):
        raise ProtocolError("response must be a JSON object")
    required = {
        "protocol_version", "request_id", "operation", "status",
        "execution_permitted", "checks",
    }
    if set(raw) != required:
        raise ProtocolError("response fields do not match protocol v1")
    if type(raw["protocol_version"]) is not int or raw["protocol_version"] != PROTOCOL_VERSION:
        raise ProtocolError("unsupported response protocol version")
    if raw["request_id"] != expected_request_id or not _valid_request_id(raw["request_id"]):
        raise ProtocolError("response request_id mismatch or invalid")
    if raw["operation"] != "preflight":
        raise ProtocolError("unexpected response operation")
    if not isinstance(raw["status"], str) or raw["status"] not in _ALLOWED_STATES:
        raise ProtocolError("invalid preflight status")
    if type(raw["execution_permitted"]) is not bool:
        raise ProtocolError("execution_permitted must be boolean")
    checks_raw = raw["checks"]
    if not isinstance(checks_raw, list) or len(checks_raw) > 256:
        raise ProtocolError("checks must be a bounded array")
    checks: list[PreflightCheck] = []
    for item in checks_raw:
        if not isinstance(item, dict) or set(item) != {"name", "state", "evidence"}:
            raise ProtocolError("invalid preflight check shape")
        if not isinstance(item["name"], str) or not item["name"] or len(item["name"]) > 128:
            raise ProtocolError("invalid preflight check name")
        if not isinstance(item["state"], str) or item["state"] not in _ALLOWED_STATES:
            raise ProtocolError("invalid preflight check state")
        if not isinstance(item["evidence"], str) or len(item["evidence"]) > 4096:
            raise ProtocolError("invalid preflight evidence")
        checks.append(PreflightCheck(item["name"], item["state"], item["evidence"]))
    # Enforce the same aggregate semantics as the Rust runtime. This is
    # diagnostic consistency only; it never grants build-execution authority.
    if not checks:
        expected_status = "unknown"
    elif any(check.state == "error" for check in checks):
        expected_status = "error"
    elif any(check.state == "unavailable" for check in checks):
        expected_status = "unavailable"
    elif any(check.state == "unknown" for check in checks):
        expected_status = "unknown"
    else:
        expected_status = "available"
    expected_permitted = bool(checks) and all(check.state == "available" for check in checks)
    if raw["status"] != expected_status or raw["execution_permitted"] != expected_permitted:
        raise ProtocolError("preflight aggregate fields contradict check results")
    return PreflightResult(
        request_id=raw["request_id"],
        status=raw["status"],
        execution_permitted=raw["execution_permitted"],
        checks=tuple(checks),
    )


def request_preflight(reader: BinaryIO, writer: BinaryIO, request_id: str) -> PreflightResult:
    """Exchange exactly one read-only preflight request over supplied streams."""
    if not _valid_request_id(request_id):
        raise ProtocolError("invalid request_id")
    request = json.dumps(
        {"protocol_version": PROTOCOL_VERSION, "request_id": request_id, "operation": "preflight"},
        separators=(",", ":"),
        ensure_ascii=True,
    ).encode("utf-8")
    _write_frame(writer, request)
    return _parse_response(_read_frame(reader), request_id)
