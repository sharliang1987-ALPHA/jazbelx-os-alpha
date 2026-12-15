#!/usr/bin/env python3
"""Tests for Alpha's bounded activity journal."""
from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

MODULE = Path(__file__).resolve().parents[1] / "alpha-layer/config/includes.chroot/usr/lib/alpha/activity_log.py"
spec = importlib.util.spec_from_file_location("alpha_activity_log", MODULE)
activity = importlib.util.module_from_spec(spec)
assert spec and spec.loader
spec.loader.exec_module(activity)


class ActivityLogTests(unittest.TestCase):
    def test_record_and_read_newest_first(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "activity.jsonl"
            activity.record_event("system", "boot", "Session ready", path=path, timestamp=10)
            activity.record_event("agent", "alpha-agent", "Task completed", "success", path=path, timestamp=11)
            events = activity.read_events(path=path)
            self.assertEqual([event["timestamp"] for event in events], [11.0, 10.0])

    def test_journal_is_one_json_object_per_line(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "activity.jsonl"
            activity.record_event("system", "boot", "first", path=path, timestamp=1)
            activity.record_event("system", "boot", "second", path=path, timestamp=2)
            lines = path.read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(lines), 2)
            self.assertEqual([json.loads(line)["message"] for line in lines], ["first", "second"])

    def test_redacts_secrets_and_limits_fields(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "activity.jsonl"
            event = activity.record_event(
                "security", "auth-service", "api_key=abc123 Bearer xyz987", path=path
            )
            self.assertNotIn("abc123", event["message"])
            self.assertNotIn("xyz987", event["message"])
            self.assertIn("[REDACTED]", event["message"])

    def test_rejects_unknown_category_and_severity(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "activity.jsonl"
            with self.assertRaises(ValueError):
                activity.record_event("unknown", "test", "message", path=path)
            with self.assertRaises(ValueError):
                activity.record_event("system", "test", "message", "critical", path=path)

    def test_read_missing_file_and_limit_validation(self):
        with tempfile.TemporaryDirectory() as temp:
            self.assertEqual(activity.read_events(path=Path(temp) / "missing"), [])
            with self.assertRaises(ValueError):
                activity.read_events(0, path=Path(temp) / "missing")

    def test_rotation_keeps_bounded_recent_events(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "activity.jsonl"
            for index in range(1800):
                activity.record_event("system", "test", f"event {index:04d}", path=path, timestamp=index)
            self.assertLessEqual(path.stat().st_size, activity.MAX_BYTES)
            events = activity.read_events(activity.MAX_EVENTS, path=path)
            self.assertLessEqual(len(events), activity.MAX_EVENTS)
            self.assertEqual(events[0]["timestamp"], 1799.0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
