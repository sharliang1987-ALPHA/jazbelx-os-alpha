#!/usr/bin/env python3
"""Tests for the local ALPHA event journal."""
import importlib.util
import json
import tempfile
from pathlib import Path
import unittest

MODULE = Path(__file__).resolve().parents[1] / "alpha-layer/config/includes.chroot/usr/local/lib/alpha-os/alpha-event-journal.py"
SPEC = importlib.util.spec_from_file_location("alpha_event_journal", MODULE)
JOURNAL = importlib.util.module_from_spec(SPEC)
assert SPEC and SPEC.loader
SPEC.loader.exec_module(JOURNAL)


class EventJournalTests(unittest.TestCase):
    def event(self, **overrides):
        data = {
            "source": "resource-manager",
            "event_type": "resource.sample",
            "severity": "info",
            "status": "observed",
            "summary": "CPU and memory sample collected",
            "details": {"cpu_load": 0.4, "memory_percent": 61.2},
        }
        data.update(overrides)
        return data

    def test_normalizes_event_with_timestamp_and_id(self):
        event = JOURNAL.normalize_event(self.event())
        self.assertEqual(event["schema_version"], 1)
        self.assertTrue(event["event_id"])
        self.assertTrue(event["timestamp_utc"].endswith("+00:00"))

    def test_rejects_unknown_source_or_event_type(self):
        with self.assertRaises(ValueError):
            JOURNAL.normalize_event(self.event(source="arbitrary"))
        with self.assertRaises(ValueError):
            JOURNAL.normalize_event(self.event(event_type="shell.output"))

    def test_rejects_transcript_and_secret_fields(self):
        with self.assertRaises(ValueError):
            JOURNAL.normalize_event(self.event(transcript="private speech"))
        with self.assertRaises(ValueError):
            JOURNAL.normalize_event(self.event(details={"api_token": "secret"}))

    def test_rejects_non_scalar_or_oversized_details(self):
        with self.assertRaises(ValueError):
            JOURNAL.normalize_event(self.event(details={"nested": {"x": 1}}))
        with self.assertRaises(ValueError):
            JOURNAL.normalize_event(self.event(details={f"field_{i}": i for i in range(13)}))

    def test_append_and_read_recent(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "events.jsonl"
            first = JOURNAL.append_event(self.event(summary="First event"), path)
            second = JOURNAL.append_event(self.event(summary="Second event"), path)
            events = JOURNAL.read_recent(path, 1)
            self.assertEqual(len(events), 1)
            self.assertEqual(events[0]["event_id"], second["event_id"])
            self.assertNotEqual(first["event_id"], second["event_id"])
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    def test_missing_journal_returns_empty_list(self):
        with tempfile.TemporaryDirectory() as directory:
            self.assertEqual(JOURNAL.read_recent(Path(directory) / "missing.jsonl"), [])

    def test_rejects_symlink_journal(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            actual = root / "actual.jsonl"
            actual.write_text("", encoding="utf-8")
            link = root / "link.jsonl"
            link.symlink_to(actual)
            with self.assertRaises(ValueError):
                JOURNAL.append_event(self.event(), link)
            with self.assertRaises(ValueError):
                JOURNAL.read_recent(link)

    def test_rejects_invalid_read_limit(self):
        with self.assertRaises(ValueError):
            JOURNAL.read_recent(Path("unused"), 0)
        with self.assertRaises(ValueError):
            JOURNAL.read_recent(Path("unused"), 501)

if __name__ == "__main__":
    unittest.main()
