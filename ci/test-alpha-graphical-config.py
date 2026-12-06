#!/usr/bin/env python3
"""Static contract tests for the Alpha graphical login stack."""
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
PACKAGES = ROOT / "alpha-layer/config/package-lists/alpha-core.list.chroot"
LIGHTDM = ROOT / "alpha-layer/config/includes.chroot/etc/lightdm/lightdm.conf.d/50-alpha.conf"
GREETER = ROOT / "alpha-layer/config/includes.chroot/etc/lightdm/lightdm-gtk-greeter.conf"

class GraphicalConfigTests(unittest.TestCase):
    def test_required_display_stack_packages_are_explicit(self):
        packages = set(PACKAGES.read_text(encoding="utf-8").split())
        self.assertIn("lightdm", packages)
        self.assertIn("lightdm-gtk-greeter", packages)
        self.assertIn("openbox", packages)

    def test_lightdm_selects_known_greeter_and_session(self):
        config = LIGHTDM.read_text(encoding="utf-8")
        self.assertIn("[Seat:*]", config)
        self.assertIn("greeter-session=lightdm-gtk-greeter", config)
        self.assertIn("user-session=openbox", config)
        self.assertIn("allow-guest=false", config)
        # Greeter-specific options belong to the greeter's own config file.
        self.assertNotIn("greeter-show-manual-login", config)

    def test_greeter_theme_and_manual_login_configuration_exists(self):
        config = GREETER.read_text(encoding="utf-8")
        self.assertIn("[greeter]", config)
        self.assertIn("theme-name=Adwaita-dark", config)
        self.assertIn("user-background=false", config)
        self.assertIn("show-manual-login=true", config)

if __name__ == "__main__":
    unittest.main()
