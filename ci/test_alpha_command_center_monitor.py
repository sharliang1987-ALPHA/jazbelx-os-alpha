import importlib.util
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
MONITOR_PATH = ROOT / "alpha-layer/config/includes.chroot/usr/local/lib/alpha-os/alpha-command-center-monitor.py"
OBSERVER_PATH = ROOT / "alpha-layer/config/includes.chroot/usr/local/lib/alpha-os/alpha-resource-manager.py"
JOURNAL_PATH = ROOT / "alpha-layer/config/includes.chroot/usr/local/lib/alpha-os/alpha-event-journal.py"


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


monitor = load("alpha_command_center_monitor", MONITOR_PATH)
observer = load("alpha_resource_manager_for_monitor_test", OBSERVER_PATH)
journal = load("alpha_event_journal_for_monitor_test", JOURNAL_PATH)


class CommandCenterMonitorTests(unittest.TestCase):
    def sample(self):
        return {
            "schema_version": 1,
            "observed_at_unix": 100,
            "cpu": {"load_per_cpu": 0.4},
            "memory": {"used_percent": 42.0},
            "thermal": {"max_c": 48.0},
            "power": {"battery_percent": None, "battery_status": "unknown"},
        }

    def recommendation(self):
        return {"mode": "performance", "signals": []}

    def test_fingerprint_uses_coarse_buckets(self):
        first = self.sample()
        second = self.sample()
        second["memory"]["used_percent"] = 44.9
        self.assertEqual(
            monitor.fingerprint(first, self.recommendation()),
            monitor.fingerprint(second, self.recommendation()),
        )

    def test_fingerprint_detects_material_change(self):
        first = self.sample()
        second = self.sample()
        second["memory"]["used_percent"] = 50.1
        self.assertNotEqual(
            monitor.fingerprint(first, self.recommendation()),
            monitor.fingerprint(second, self.recommendation()),
        )

    def test_event_contains_only_allowlisted_operational_metadata(self):
        event = monitor.make_event(self.sample(), self.recommendation())
        normalized = journal.normalize_event(event)
        self.assertEqual(normalized["event_type"], "resource.sample")
        self.assertNotIn("transcript", str(normalized).lower())
        self.assertFalse(normalized.get("details", {}).get("execution") == "executed")

    def test_once_records_one_event(self):
        class FakeObserver:
            observe = staticmethod(self.sample)
            recommend = staticmethod(lambda sample: self.recommendation())

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "events.jsonl"
            result = monitor.run_once(FakeObserver, journal, path)
            events = journal.read_recent(path)
        self.assertEqual(result["status"], "recorded")
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["source"], "resource-manager")

    def test_watch_rejects_fast_interval(self):
        with self.assertRaises(ValueError):
            list(monitor.watch(observer, journal, Path("/tmp/unused-alpha-events"),
                               interval=1, heartbeat=60, samples=1))

    def test_watch_rejects_heartbeat_shorter_than_interval(self):
        with self.assertRaises(ValueError):
            list(monitor.watch(observer, journal, Path("/tmp/unused-alpha-events"),
                               interval=5, heartbeat=4, samples=1))

    def test_watch_records_first_sample_then_suppresses_unchanged_samples(self):
        class FakeObserver:
            @staticmethod
            def observe():
                return self.sample()

            @staticmethod
            def recommend(sample):
                return self.recommendation()

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "events.jsonl"
            with patch.object(monitor.time, "sleep", return_value=None), \\
                 patch.object(monitor.time, "monotonic", side_effect=[0.0, 1.0, 2.0]):
                results = list(monitor.watch(FakeObserver, journal, path,
                                              interval=2, heartbeat=60, samples=3))
            events = journal.read_recent(path)
        self.assertEqual([item["status"] for item in results],
                         ["recorded", "unchanged", "unchanged"])
        self.assertEqual(len(events), 1)


if __name__ == "__main__":
    unittest.main()
