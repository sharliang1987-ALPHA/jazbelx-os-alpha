#!/usr/bin/env python3
"""Black-box conformance checks for the ALPHA MEMORY stdio protocol v1.

Usage:
  python3 tests/protocol_v1_conformance.py /path/to/alpha-memory

Uses only the Python standard library and an isolated temporary HOME.
It never touches the caller's real ALPHA MEMORY database.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


MAX_FRAME_BYTES = 1_048_576
if len(sys.argv) != 2:
    raise SystemExit("usage: protocol_v1_conformance.py /path/to/alpha-memory")
BINARY_ARG = sys.argv[1]
# Remove the executable argument before unittest parses its own arguments.
sys.argv = [sys.argv[0]]


class ProtocolV1Conformance(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.binary = str(Path(BINARY_ARG).resolve())
        if not Path(cls.binary).is_file():
            raise SystemExit(f"binary not found: {cls.binary}")
        if not os.access(cls.binary, os.X_OK):
            raise SystemExit(f"binary is not executable: {cls.binary}")

    def run_engine(self, payload: bytes) -> tuple[int, list[dict], bytes]:
        with tempfile.TemporaryDirectory(prefix="alpha-memory-v1-") as home:
            env = {
                "HOME": home,
                "PATH": "/usr/bin:/bin",
                "LANG": "C.UTF-8",
            }
            completed = subprocess.run(
                [self.binary],
                input=payload,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                env=env,
                timeout=5,
                check=False,
            )
        # Decode strictly: malformed output must fail the test, not be replaced.
        text = completed.stdout.decode("utf-8", errors="strict")
        lines = text.splitlines()
        responses = [json.loads(line) for line in lines if line]
        return completed.returncode, responses, completed.stderr

    def assert_envelope(self, response: dict, request_id: str, ok: bool) -> None:
        self.assertEqual(response.get("protocol_version"), 1)
        self.assertEqual(response.get("request_id"), request_id)
        self.assertIs(response.get("ok"), ok)
        if ok:
            self.assertIsNone(response.get("error"))
            self.assertIn("data", response)
        else:
            self.assertIsNone(response.get("data"))
            self.assertIsInstance(response.get("error"), dict)
            self.assertIn("code", response["error"])
            self.assertIn("message", response["error"])

    def test_valid_search_returns_correlated_success(self) -> None:
        requests = [
            {
                "protocol_version": 1,
                "request_id": "conformance-init",
                "action": "init_project",
                "project_id": "conformance-project",
                "name": "Conformance",
            },
            {
                "protocol_version": 1,
                "request_id": "conformance-search-01",
                "action": "search",
                "query": "alpha",
                "project_id": "conformance-project",
                "limit": 8,
            },
        ]
        payload = b"".join((json.dumps(item) + "\n").encode() for item in requests)
        code, responses, _ = self.run_engine(payload)
        self.assertEqual(code, 0)
        self.assertEqual(len(responses), 2)
        self.assert_envelope(responses[0], "conformance-init", True)
        self.assert_envelope(responses[1], "conformance-search-01", True)
        self.assertIsInstance(responses[1]["data"], list)

    def test_multiple_frames_produce_one_response_each(self) -> None:
        requests = [
            {
                "protocol_version": 1,
                "request_id": "multi-init",
                "action": "init_project",
                "project_id": "multi-project",
                "name": "Multi frame",
            },
            *[
                {
                    "protocol_version": 1,
                    "request_id": f"multi-{i}",
                    "action": "search",
                    "query": "alpha",
                    "project_id": "multi-project",
                }
                for i in range(2)
            ],
        ]
        payload = b"".join((json.dumps(item) + "\n").encode() for item in requests)
        code, responses, _ = self.run_engine(payload)
        self.assertEqual(code, 0)
        self.assertEqual([r["request_id"] for r in responses], ["multi-init", "multi-0", "multi-1"])
        for response in responses:
            self.assert_envelope(response, response["request_id"], True)

    def test_unsupported_version_fails_closed(self) -> None:
        request = {
            "protocol_version": 999,
            "request_id": "version-mismatch",
            "action": "search",
            "query": "alpha",
        }
        code, responses, _ = self.run_engine((json.dumps(request) + "\n").encode())
        self.assertEqual(code, 0)
        self.assertEqual(len(responses), 1)
        self.assert_envelope(responses[0], request["request_id"], False)
        self.assertEqual(responses[0]["error"]["code"], "UNSUPPORTED_PROTOCOL")

    def test_malformed_json_returns_structured_error(self) -> None:
        code, responses, _ = self.run_engine(b'{"protocol_version":1,\n')
        self.assertEqual(code, 0)
        self.assertEqual(len(responses), 1)
        self.assert_envelope(responses[0], "invalid-request", False)
        self.assertEqual(responses[0]["error"]["code"], "INVALID_REQUEST")

    def test_invalid_request_id_is_rejected(self) -> None:
        request = {
            "protocol_version": 1,
            "request_id": "not a valid id",
            "action": "search",
            "query": "alpha",
        }
        code, responses, _ = self.run_engine((json.dumps(request) + "\n").encode())
        self.assertEqual(code, 0)
        self.assertEqual(len(responses), 1)
        self.assert_envelope(responses[0], "invalid-request-id", False)
        self.assertEqual(responses[0]["error"]["code"], "INVALID_REQUEST_ID")

    def test_invalid_utf8_is_rejected_as_invalid_frame(self) -> None:
        code, responses, _ = self.run_engine(b"\xff\n")
        self.assertEqual(code, 0)
        self.assertEqual(len(responses), 1)
        self.assert_envelope(responses[0], "invalid-frame", False)
        self.assertEqual(responses[0]["error"]["code"], "INVALID_FRAME")

    def test_oversized_input_frame_is_rejected(self) -> None:
        # The payload exceeds the documented 1 MiB frame ceiling.
        payload = b"x" * (MAX_FRAME_BYTES + 1) + b"\n"
        code, responses, _ = self.run_engine(payload)
        self.assertEqual(code, 0)
        self.assertEqual(len(responses), 1)
        self.assert_envelope(responses[0], "invalid-frame", False)
        self.assertEqual(responses[0]["error"]["code"], "INVALID_FRAME")


    def test_project_save_search_delete_lifecycle(self) -> None:
        requests = [
            {"protocol_version": 1, "request_id": "life-init", "action": "init_project",
             "project_id": "project-one", "name": "Project One"},
            {"protocol_version": 1, "request_id": "life-save", "action": "save",
             "record_id": "memory-life-1", "project_id": "project-one",
             "kind": "confirmed_decision", "title": "Release window",
             "content": "Alpha release window is January."},
            {"protocol_version": 1, "request_id": "life-search", "action": "search",
             "query": "release January", "project_id": "project-one", "limit": 8},
            {"protocol_version": 1, "request_id": "life-delete", "action": "delete",
             "project_id": "project-one", "record_id": "memory-life-1"},
            {"protocol_version": 1, "request_id": "life-after-delete", "action": "search",
             "query": "release January", "project_id": "project-one", "limit": 8},
        ]
        payload = b"".join((json.dumps(item) + "\n").encode() for item in requests)
        code, responses, _ = self.run_engine(payload)
        self.assertEqual(code, 0)
        self.assertEqual(len(responses), len(requests))
        for response, request in zip(responses, requests):
            self.assertEqual(response.get("request_id"), request["request_id"])
            self.assertEqual(response.get("protocol_version"), 1)
        self.assertTrue(responses[0]["ok"])
        self.assertTrue(responses[1]["ok"])
        self.assertTrue(responses[2]["ok"])
        self.assertEqual([r["record_id"] for r in responses[2]["data"]], ["memory-life-1"])
        self.assertTrue(responses[3]["ok"])
        self.assertTrue(responses[3]["data"]["deleted"])
        self.assertTrue(responses[4]["ok"])
        self.assertEqual(responses[4]["data"], [])

    def test_search_is_scoped_to_requested_project(self) -> None:
        requests = [
            {"protocol_version": 1, "request_id": "scope-init-a", "action": "init_project",
             "project_id": "project-a", "name": "Project A"},
            {"protocol_version": 1, "request_id": "scope-init-b", "action": "init_project",
             "project_id": "project-b", "name": "Project B"},
            {"protocol_version": 1, "request_id": "scope-save-a", "action": "save",
             "record_id": "scope-record-a", "project_id": "project-a",
             "kind": "fact", "title": "Shared keyword", "content": "orion confidential alpha"},
            {"protocol_version": 1, "request_id": "scope-save-b", "action": "save",
             "record_id": "scope-record-b", "project_id": "project-b",
             "kind": "fact", "title": "Shared keyword", "content": "orion confidential beta"},
            {"protocol_version": 1, "request_id": "scope-search-a", "action": "search",
             "query": "orion", "project_id": "project-a", "limit": 8},
            {"protocol_version": 1, "request_id": "scope-search-b", "action": "search",
             "query": "orion", "project_id": "project-b", "limit": 8},
        ]
        payload = b"".join((json.dumps(item) + "\n").encode() for item in requests)
        code, responses, _ = self.run_engine(payload)
        self.assertEqual(code, 0)
        self.assertEqual(len(responses), len(requests))
        self.assertTrue(all(item["ok"] for item in responses))
        self.assertEqual([r["record_id"] for r in responses[4]["data"]], ["scope-record-a"])
        self.assertEqual([r["record_id"] for r in responses[5]["data"]], ["scope-record-b"])

    def test_duplicate_record_id_is_rejected_without_overwrite(self) -> None:
        requests = [
            {"protocol_version": 1, "request_id": "dup-init", "action": "init_project",
             "project_id": "dup-project", "name": "Duplicate Test"},
            {"protocol_version": 1, "request_id": "dup-first", "action": "save",
             "record_id": "duplicate-id", "project_id": "dup-project",
             "kind": "fact", "title": "Original title", "content": "original unique phrase"},
            {"protocol_version": 1, "request_id": "dup-second", "action": "save",
             "record_id": "duplicate-id", "project_id": "dup-project",
             "kind": "fact", "title": "Changed title", "content": "replacement unique phrase"},
            {"protocol_version": 1, "request_id": "dup-search", "action": "search",
             "query": "original phrase", "project_id": "dup-project", "limit": 8},
        ]
        payload = b"".join((json.dumps(item) + "\n").encode() for item in requests)
        code, responses, _ = self.run_engine(payload)
        self.assertEqual(code, 0)
        self.assertEqual(len(responses), len(requests))
        self.assertTrue(responses[0]["ok"])
        self.assertTrue(responses[1]["ok"])
        self.assertFalse(responses[2]["ok"])
        self.assertEqual(responses[2]["error"]["code"], "RECORD_REJECTED")
        self.assertTrue(responses[3]["ok"])
        self.assertEqual(len(responses[3]["data"]), 1)
        self.assertEqual(responses[3]["data"][0]["title"], "Original title")

    def test_delete_cannot_cross_project_boundary(self) -> None:
        requests = [
            {"protocol_version": 1, "request_id": "x-init-a", "action": "init_project", "project_id": "project-a", "name": "A"},
            {"protocol_version": 1, "request_id": "x-init-b", "action": "init_project", "project_id": "project-b", "name": "B"},
            {"protocol_version": 1, "request_id": "x-save-b", "action": "save", "record_id": "protected-record", "project_id": "project-b", "kind": "fact", "title": "Protected", "content": "private project b note"},
            {"protocol_version": 1, "request_id": "x-delete-a", "action": "delete", "record_id": "protected-record", "project_id": "project-a"},
            {"protocol_version": 1, "request_id": "x-search-b", "action": "search", "query": "private project", "project_id": "project-b", "limit": 8},
            {"protocol_version": 1, "request_id": "x-delete-b", "action": "delete", "record_id": "protected-record", "project_id": "project-b"},
        ]
        payload = b"".join((json.dumps(item) + "\n").encode() for item in requests)
        code, responses, _ = self.run_engine(payload)
        self.assertEqual(code, 0)
        self.assertEqual(len(responses), len(requests))
        self.assertTrue(all(item["ok"] for item in responses))
        self.assertFalse(responses[3]["data"]["deleted"])
        self.assertEqual([item["record_id"] for item in responses[4]["data"]], ["protected-record"])
        self.assertTrue(responses[5]["data"]["deleted"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
