import importlib.util
import unittest
from pathlib import Path

MODULE_PATH = Path(__file__).resolve().parents[1] / "alpha-layer/config/includes.chroot/usr/local/lib/alpha-os/alpha-adaptive-experience.py"
SPEC = importlib.util.spec_from_file_location("alpha_adaptive_experience", MODULE_PATH)
MOD = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MOD)


def request(width, height=800, orientation="portrait", inputs=None):
    return {
        "display": {"width_dp": width, "height_dp": height, "orientation": orientation},
        "input_methods": inputs or ["touch"],
    }


class AdaptiveExperienceTests(unittest.TestCase):
    def test_phone_uses_handheld_layout(self):
        result = MOD.evaluate(request(393))
        self.assertEqual(result["mode"], "handheld")
        self.assertEqual(result["layout"]["navigation"], "bottom")
        self.assertEqual(result["layout"]["content_columns"], 1)

    def test_tablet_portrait_reflows_to_single_column(self):
        result = MOD.evaluate(request(800, orientation="portrait"))
        self.assertEqual(result["mode"], "tablet")
        self.assertEqual(result["layout"]["content_columns"], 1)
        self.assertEqual(result["layout"]["windowing"], "adaptive-pane")

    def test_tablet_landscape_uses_two_panes(self):
        result = MOD.evaluate(request(800, 1100, "landscape", ["touch", "stylus"]))
        self.assertEqual(result["mode"], "tablet")
        self.assertEqual(result["layout"]["content_columns"], 2)
        self.assertTrue(result["input_capabilities"]["stylus"])

    def test_desktop_uses_multi_window(self):
        result = MOD.evaluate(request(1440, 900, "landscape", ["pointer", "keyboard"]))
        self.assertEqual(result["mode"], "desktop")
        self.assertEqual(result["layout"]["windowing"], "multi-window")
        self.assertEqual(result["layout"]["content_columns"], 3)

    def test_large_touch_only_screen_prefers_tablet_mode(self):
        result = MOD.evaluate(request(1280, 800, "landscape", ["touch"]))
        self.assertEqual(result["mode"], "tablet")

    def test_rejects_missing_or_invalid_metrics(self):
        with self.assertRaises(ValueError):
            MOD.evaluate({"display": {}, "input_methods": []})
        with self.assertRaises(ValueError):
            MOD.evaluate(request(0))

    def test_rejects_unknown_input_capability(self):
        with self.assertRaises(ValueError):
            MOD.evaluate(request(393, inputs=["touch", "admin"]))

    def test_policy_never_changes_hardware_or_permissions(self):
        result = MOD.evaluate(request(1440, 900, "landscape", ["pointer", "keyboard"]))
        self.assertFalse(result["safety"]["hardware_modified"])
        self.assertFalse(result["safety"]["permissions_changed"])


if __name__ == "__main__":
    unittest.main()
