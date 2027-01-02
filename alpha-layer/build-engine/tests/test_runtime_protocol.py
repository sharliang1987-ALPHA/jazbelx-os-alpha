from __future__ import annotations

import io
import json
import unittest

from alpha_build_engine.runtime_protocol import (
    MAX_FRAME_BYTES,
    ProtocolError,
    request_preflight,
)


def frame(value: bytes) -> bytes:
    return len(value).to_bytes(4, "big") + value


def response(request_id: str = "build-01", **overrides: object) -> bytes:
    value: dict[str, object] = {
        "protocol_version": 1,
        "request_id": request_id,
        "operation": "preflight",
        "status": "unknown",
        "execution_permitted": False,
        "checks": [{"name": "kernel", "state": "available", "evidence": "Linux"}],
    }
    value.update(overrides)
    return json.dumps(value, separators=(",", ":")).encode()


class RuntimeProtocolClientTests(unittest.TestCase):
    def test_request_is_framed_and_response_correlated(self) -> None:
        output = io.BytesIO()
        result = request_preflight(io.BytesIO(frame(response())), output, "build-01")
        self.assertEqual(result.request_id, "build-01")
        self.assertFalse(result.execution_permitted)
        request_payload = output.getvalue()[4:]
        request = json.loads(request_payload)
        self.assertEqual(request, {
            "protocol_version": 1,
            "request_id": "build-01",
            "operation": "preflight",
        })

    def test_rejects_mismatched_request_id(self) -> None:
        with self.assertRaises(ProtocolError):
            request_preflight(io.BytesIO(frame(response("other"))), io.BytesIO(), "build-01")

    def test_rejects_truncated_and_oversized_frames(self) -> None:
        with self.assertRaises(ProtocolError):
            request_preflight(io.BytesIO(b"\x00\x00\x00\x05{}"), io.BytesIO(), "build-01")
        with self.assertRaises(ProtocolError):
            request_preflight(io.BytesIO((MAX_FRAME_BYTES + 1).to_bytes(4, "big")), io.BytesIO(), "build-01")

    def test_rejects_duplicate_and_unknown_fields(self) -> None:
        duplicate = (
            b'{"protocol_version":1,"protocol_version":1,"request_id":"build-01",'
            b'"operation":"preflight","status":"unknown","execution_permitted":false,"checks":[]}'
        )
        with self.assertRaises(ProtocolError):
            request_preflight(io.BytesIO(frame(duplicate)), io.BytesIO(), "build-01")
        with self.assertRaises(ProtocolError):
            request_preflight(
                io.BytesIO(frame(response(extra="no"))), io.BytesIO(), "build-01"
            )

    def test_rejects_wrong_types_and_invalid_check(self) -> None:
        with self.assertRaises(ProtocolError):
            request_preflight(
                io.BytesIO(frame(response(execution_permitted=1))), io.BytesIO(), "build-01"
            )
        with self.assertRaises(ProtocolError):
            request_preflight(
                io.BytesIO(frame(response(checks=[{"name": "x", "state": "root", "evidence": ""}]))),
                io.BytesIO(), "build-01",
            )

    def test_rejects_inconsistent_aggregate_status_and_permission(self) -> None:
        with self.assertRaises(ProtocolError):
            request_preflight(
                io.BytesIO(frame(response(status="available"))), io.BytesIO(), "build-01"
            )
        with self.assertRaises(ProtocolError):
            request_preflight(
                io.BytesIO(frame(response(
                    status="unknown",
                    checks=[{"name": "kernel", "state": "available", "evidence": "Linux"}],
                    execution_permitted=True,
                ))),
                io.BytesIO(), "build-01",
            )

    def test_rejects_invalid_request_ids(self) -> None:
        for request_id in ("", "../x", "has space", "é", "a" * 65):
            with self.subTest(request_id=request_id):
                with self.assertRaises(ProtocolError):
                    request_preflight(io.BytesIO(), io.BytesIO(), request_id)


if __name__ == "__main__":
    unittest.main()
