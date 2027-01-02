from __future__ import annotations

import hashlib
import os
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "alpha-layer" / "build-engine"))

from alpha_build_engine.runtime_supervisor import (  # noqa: E402
    RuntimeBinary,
    RuntimeSupervisorError,
    run_preflight,
)


class RuntimeSupervisorIntegrationTests(unittest.TestCase):
    def setUp(self) -> None:
        configured = os.environ.get("ALPHA_ISOLATION_RUNTIME_BIN")
        if not configured:
            self.skipTest("ALPHA_ISOLATION_RUNTIME_BIN is not configured")
        self.binary_path = Path(configured)
        self.binary_bytes = self.binary_path.read_bytes()
        self.binary = RuntimeBinary(
            path=self.binary_path,
            sha256=hashlib.sha256(self.binary_bytes).hexdigest(),
            owner_uid=os.getuid(),
        )

    def test_launches_real_runtime_and_returns_read_only_preflight(self) -> None:
        result = run_preflight(self.binary, "ci-runtime-01", timeout_seconds=10)
        self.assertEqual(result.request_id, "ci-runtime-01")
        self.assertIn(result.status, {"available", "unavailable", "unknown", "error"})
        self.assertFalse(
            result.execution_permitted,
            "diagnostic preflight must never authorize component builds",
        )
        self.assertTrue(result.checks)

    def test_rejects_unpinned_runtime_before_launch(self) -> None:
        bad = RuntimeBinary(
            path=self.binary_path,
            sha256="0" * 64,
            owner_uid=os.getuid(),
        )
        with self.assertRaises(RuntimeSupervisorError):
            run_preflight(bad, "ci-runtime-02", timeout_seconds=2)

    def test_rejects_invalid_request_id_before_launch(self) -> None:
        with self.assertRaises(RuntimeSupervisorError):
            run_preflight(self.binary, "../invalid", timeout_seconds=2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
