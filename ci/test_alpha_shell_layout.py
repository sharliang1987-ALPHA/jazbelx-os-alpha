import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).parents[1]
MODULE = ROOT / "alpha-layer/config/includes.chroot/usr/local/lib/alpha-os/alpha-shell-layout.py"
SPEC = importlib.util.spec_from_file_location("alpha_shell_layout", MODULE)
MOD = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MOD)


def policy(mode, navigation, columns, windowing="adaptive-pane", density="comfortable"):
    return {
        "product": "ALPHA OS",
        "schema_version": 1,
        "decision_scope": "presentation-only",
        "mode": mode,
        "layout": {
            "navigation": navigation,
            "content_columns": columns,
            "windowing": windowing,
            "density": density,
            "safe_area_aware": True,
        },
    }


class AlphaShellLayoutTests(unittest.TestCase):
    def test_handheld_uses_bottom_navigation_and_single_task(self):
        result = MOD.compose(policy("handheld", "bottom", 1, "single-task"))
        self.assertEqual(result["navigation"], "bottom-navigation")
        self.assertEqual(result["content"]["regions"], ["primary-content"])
        self.assertEqual(result["interaction_model"], "single-task")
        self.assertTrue(result["state_continuity"]["preserve_form_state"])

    def test_tablet_adds_secondary_content_when_two_columns_fit(self):
        result = MOD.compose(policy("tablet", "rail", 2))
        self.assertEqual(result["navigation"], "navigation-rail")
        self.assertIn("secondary-content", result["content"]["regions"])
        self.assertEqual(result["panel"]["edge"], "left")

    def test_tablet_portrait_can_remain_single_pane(self):
        result = MOD.compose(policy("tablet", "rail", 1))
        self.assertEqual(result["interaction_model"], "single-pane")
        self.assertNotIn("secondary-content", result["content"]["regions"])

    def test_desktop_exposes_sidebar_and_context_panel(self):
        result = MOD.compose(policy("desktop", "sidebar", 3, "multi-window", "compact"))
        self.assertEqual(result["navigation"], "sidebar")
        self.assertEqual(result["content"]["regions"], ["sidebar", "primary-content", "context-panel"])
        self.assertEqual(result["interaction_model"], "multi-window")

    def test_rejects_navigation_conflicting_with_mode(self):
        with self.assertRaises(ValueError):
            MOD.compose(policy("tablet", "bottom", 1))

    def test_rejects_unknown_or_incomplete_policy(self):
        with self.assertRaises(ValueError):
            MOD.compose({"product": "ALPHA OS", "schema_version": 1, "decision_scope": "presentation-only", "mode": "foldable", "layout": {}})

    def test_layout_is_presentation_only_and_does_not_move_windows(self):
        result = MOD.compose(policy("desktop", "sidebar", 3, "multi-window", "compact"))
        self.assertTrue(result["safety"]["presentation_only"])
        self.assertFalse(result["safety"]["moves_windows"])
        self.assertFalse(result["safety"]["launches_applications"])


if __name__ == "__main__":
    unittest.main()
