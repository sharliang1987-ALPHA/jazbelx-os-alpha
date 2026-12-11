import importlib.util
import unittest
from pathlib import Path

MODULE = Path(__file__).parents[1] / "alpha-layer/config/includes.chroot/usr/local/lib/alpha-os/alpha-resource-manager.py"
SPEC = importlib.util.spec_from_file_location("alpha_resource_manager", MODULE)
MOD = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MOD)


def sample(used=40, load=0.2, temp=45, battery=90, status="discharging"):
    return {
        "cpu": {"load_per_cpu": load},
        "memory": {"used_percent": used},
        "thermal": {"max_c": temp},
        "power": {"battery_percent": battery, "battery_status": status},
    }


class ResourceManagerTests(unittest.TestCase):
    def test_low_pressure_recommends_performance(self):
        result = MOD.recommend(sample())
        self.assertEqual(result["mode"], "performance")
        self.assertFalse(result["safety"]["changes_applied"])

    def test_moderate_pressure_recommends_balanced(self):
        self.assertEqual(MOD.recommend(sample(used=84))["mode"], "balanced")

    def test_critical_memory_recommends_eco(self):
        self.assertEqual(MOD.recommend(sample(used=93))["mode"], "eco")

    def test_critical_temperature_recommends_eco(self):
        result = MOD.recommend(sample(temp=91))
        self.assertEqual(result["mode"], "eco")
        self.assertIn("thermal-critical", result["signals"])

    def test_low_battery_recommends_balanced(self):
        result = MOD.recommend(sample(battery=12))
        self.assertEqual(result["mode"], "balanced")
        self.assertIn("battery-low", result["signals"])

    def test_charging_battery_does_not_trigger_low_battery(self):
        result = MOD.recommend(sample(battery=10, status="charging"))
        self.assertNotIn("battery-low", result["signals"])

    def test_security_services_are_never_modified(self):
        result = MOD.recommend(sample(used=99, temp=95))
        self.assertTrue(result["safety"]["security_services_untouched"])
        self.assertFalse(result["safety"]["automatic_service_stopping"])

    def test_missing_metrics_do_not_recommend_performance(self):
        result = MOD.recommend({"cpu": {}, "memory": {}, "thermal": {}, "power": {}})
        self.assertEqual(result["mode"], "balanced")
        self.assertIn("insufficient-metrics", result["signals"])

    def test_watch_emits_initial_mode_and_transition(self):
        original_observe = MOD.observe
        original_sleep = MOD.time.sleep
        samples = iter([
            {"cpu": {"load_per_cpu": 0.2}, "memory": {"used_percent": 30},
             "thermal": {"max_c": 40}, "power": {}},
            {"cpu": {"load_per_cpu": 2.0}, "memory": {"used_percent": 85},
             "thermal": {"max_c": 40}, "power": {}},
            {"cpu": {"load_per_cpu": 2.0}, "memory": {"used_percent": 85},
             "thermal": {"max_c": 40}, "power": {}},
        ])
        MOD.observe = lambda: next(samples)
        MOD.time.sleep = lambda _seconds: None
        try:
            events = list(MOD.watch(2, 3))
        finally:
            MOD.observe = original_observe
            MOD.time.sleep = original_sleep
        self.assertEqual(events[0]["runtime_state"]["transition"], {"from": None, "to": "performance"})
        self.assertIsNone(events[1]["runtime_state"]["transition"])
        self.assertEqual(events[2]["runtime_state"]["transition"], {"from": "performance", "to": "balanced"})
        self.assertFalse(events[2]["runtime_state"]["changes_applied"])

    def test_watch_rejects_too_fast_interval(self):
        with self.assertRaises(ValueError):
            next(MOD.watch(1, 1))


if __name__ == "__main__":
    unittest.main()
