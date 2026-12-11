import importlib.util
import json
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

ROOT = Path(__file__).parents[1]
MODULE = ROOT / "alpha-layer/config/includes.chroot/usr/local/lib/alpha-os/alpha-session-adapter.py"
SPEC = importlib.util.spec_from_file_location("alpha_session_adapter", MODULE)
MOD = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MOD)


def profile(name="legacy", approved=True):
    return {
        "schema_version": 1,
        "product": "ALPHA OS",
        "profile": name,
        "approval_status": "approved-for-installation" if approved else "requires-explicit-user-confirmation",
        "application_status": "pending-first-boot",
        "execution_allowed": False,
        "feature_policy": {
            "animations": "disabled",
            "desktop_effects": "disabled",
            "background_indexing": "paused",
        },
    }


class SessionAdapterTests(unittest.TestCase):
    def test_missing_profile_uses_safe_conservative_fallback(self):
        plan = MOD.build_plan({})
        self.assertEqual(plan["profile"], "conservative")
        self.assertEqual(plan["mode"], "lightweight")
        self.assertEqual(plan["components"]["wallpaper_rendering"], "skip")

    def test_legacy_profile_skips_wallpaper_work(self):
        plan = MOD.build_plan(profile("legacy"))
        self.assertEqual(plan["components"]["wallpaper_rendering"], "skip")
        self.assertEqual(plan["feature_policy"]["animations"], "disabled")

    def test_performance_profile_allows_wallpaper_if_tools_exist(self):
        plan = MOD.build_plan(profile("performance"))
        self.assertEqual(plan["mode"], "standard")
        self.assertEqual(plan["components"]["wallpaper_rendering"], "allow-if-tools-available")

    def test_unapproved_profile_is_not_loaded(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "profile.json"
            path.write_text(json.dumps(profile(approved=False)), encoding="utf-8")
            self.assertEqual(MOD.load_profile(path), {})

    def test_wrong_product_is_not_loaded(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "profile.json"
            data = profile()
            data["product"] = "OTHER"
            path.write_text(json.dumps(data), encoding="utf-8")
            self.assertEqual(MOD.load_profile(path), {})

    def test_symlink_profile_is_not_loaded(self):
        with tempfile.TemporaryDirectory() as temp, tempfile.TemporaryDirectory() as other:
            actual = Path(other) / "profile.json"
            actual.write_text(json.dumps(profile()), encoding="utf-8")
            link = Path(temp) / "profile.json"
            link.symlink_to(actual)
            self.assertEqual(MOD.load_profile(link), {})

    def test_plan_is_limited_to_user_session(self):
        plan = MOD.build_plan(profile("standard"))
        self.assertEqual(plan["execution_scope"], "current-user-session-only")
        self.assertTrue(plan["safety"]["no_system_configuration_changes"])
        self.assertTrue(plan["safety"]["no_driver_kernel_disk_or_power_changes"])
    def test_adaptive_panel_generates_handheld_layout(self):
        base = "panel_position = bottom center horizontal\npanel_size = 100% 42\npanel_padding = 8 4 8\nlauncher_icon_size = 24\npanel_items = LTSC\n"
        with tempfile.TemporaryDirectory() as temp:
            source = Path(temp) / "tint2rc"
            source.write_text(base, encoding="utf-8")
            path, label = MOD.adaptive_panel_config({"adaptive_experience": {"status": "evaluated", "policy": {"mode": "handheld"}}}, source)
            try:
                generated = Path(path).read_text(encoding="utf-8")
                self.assertEqual(label, "handheld-panel")
                self.assertIn("panel_size = 100% 48", generated)
                self.assertIn("launcher_icon_size = 28", generated)
            finally:
                if path:
                    Path(path).unlink(missing_ok=True)

    def test_adaptive_panel_writes_real_lines_and_preserves_base_config(self):
        base = "panel_position = bottom center horizontal\npanel_size = 100% 42\npanel_padding = 8 4 8\nlauncher_icon_size = 24\npanel_items = LTSC\n"
        with tempfile.TemporaryDirectory() as temp:
            source = Path(temp) / "tint2rc"
            source.write_text(base, encoding="utf-8")
            path, _ = MOD.adaptive_panel_config({"adaptive_experience": {"status": "evaluated", "policy": {"mode": "desktop"}}}, source)
            try:
                generated = Path(path).read_text(encoding="utf-8")
                self.assertEqual(source.read_text(encoding="utf-8"), base)
                self.assertEqual(len(generated.splitlines()), len(base.splitlines()))
                self.assertNotIn("\\n", generated)
                self.assertEqual(Path(path).stat().st_mode & 0o777, 0o600)
            finally:
                if path:
                    Path(path).unlink(missing_ok=True)

    def test_adaptive_panel_generates_tablet_rail_layout(self):
        base = "panel_position = bottom center horizontal\npanel_size = 100% 42\npanel_padding = 8 4 8\nlauncher_icon_size = 24\n"
        with tempfile.TemporaryDirectory() as temp:
            source = Path(temp) / "tint2rc"
            source.write_text(base, encoding="utf-8")
            path, label = MOD.adaptive_panel_config({"adaptive_experience": {"status": "evaluated", "policy": {"mode": "tablet"}}}, source)
            try:
                generated = Path(path).read_text(encoding="utf-8")
                self.assertEqual(label, "tablet-panel")
                self.assertIn("panel_position = left center vertical", generated)
                self.assertIn("panel_size = 64 100%", generated)
            finally:
                if path:
                    Path(path).unlink(missing_ok=True)

    def test_adaptive_panel_refuses_unknown_policy_without_guessing(self):
        with tempfile.TemporaryDirectory() as temp:
            source = Path(temp) / "tint2rc"
            source.write_text("panel_position = bottom center horizontal\n", encoding="utf-8")
            path, reason = MOD.adaptive_panel_config({"adaptive_experience": {"status": "evaluated", "policy": {"mode": "foldable"}}}, source)
            self.assertIsNone(path)
            self.assertEqual(reason, "unsupported-layout-or-base-config-unavailable")

    def test_session_plan_includes_shared_adaptive_policy(self):
        evidence = {
            "status": "evaluated",
            "adapter": "x11-desktop",
            "policy": {"mode": "desktop", "layout": {"navigation": "sidebar"}},
            "shell_reflow": "not-yet-implemented",
        }
        with patch.object(MOD, "adaptive_experience_plan", return_value=evidence):
            plan = MOD.build_plan(profile("standard"))
        self.assertEqual(plan["adaptive_experience"]["status"], "evaluated")
        self.assertEqual(plan["adaptive_experience"]["policy"]["mode"], "desktop")
        self.assertEqual(plan["adaptive_experience"]["shell_reflow"], "not-yet-implemented")

    def test_adaptive_failure_does_not_break_session_plan(self):
        with patch.object(MOD, "adaptive_experience_plan",
                          return_value={"status": "unavailable", "reason": "test"}):
            plan = MOD.build_plan({})
        self.assertEqual(plan["profile"], "conservative")
        self.assertEqual(plan["adaptive_experience"]["status"], "unavailable")


if __name__ == "__main__":
    unittest.main()
