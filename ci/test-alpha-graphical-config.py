#!/usr/bin/env python3
"""Static contract tests for the Alpha graphical login stack."""
from pathlib import Path
import unittest
import subprocess

ROOT = Path(__file__).resolve().parents[1]
PACKAGES = ROOT / "alpha-layer/config/package-lists/alpha-core.list.chroot"
LIGHTDM = ROOT / "alpha-layer/config/includes.chroot/etc/lightdm/lightdm.conf.d/50-alpha.conf"
GREETER = ROOT / "alpha-layer/config/includes.chroot/etc/lightdm/lightdm-gtk-greeter.conf"
BUILD_WORKFLOW = ROOT / ".github/workflows/build-iso.yml"
QEMU_TEST = ROOT / "ci/test-iso-qemu.sh"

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

    def test_qemu_and_probe_shell_scripts_have_valid_bash_syntax(self):
        scripts = (
            QEMU_TEST,
            ROOT / "ci/alpha-x-probe.sh",
            ROOT / "ci/prepare-alpha-x-probe.sh",
        )
        for script in scripts:
            with self.subTest(script=str(script)):
                result = subprocess.run(
                    ["bash", "-n", str(script)],
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(result.returncode, 0, result.stderr)

    def test_qemu_validation_stops_guest_and_reports_uefi_skip_accurately(self):
        script = QEMU_TEST.read_text(encoding="utf-8")
        self.assertIn("stop_qemu", script)
        self.assertIn("detenido después de validar la sesión gráfica", script)
        self.assertIn("UEFI omitido por configuración diagnóstica", script)
        self.assertIn("Pruebas de arranque BIOS y UEFI en QEMU completadas", script)

    def test_failed_diagnostic_builds_retain_evidence_without_publishing_iso(self):
        workflow = BUILD_WORKFLOW.read_text(encoding="utf-8")
        self.assertIn("ALPHA_DIAGNOSTIC_BUILD=1", workflow)
        self.assertIn("if: failure()", workflow)
        self.assertIn("jazbelx-os-alpha-0.1-boot-diagnostics", workflow)
        self.assertIn("qemu-logs/*.log", workflow)
        self.assertIn("qemu-logs/*.ppm", workflow)
        self.assertIn("build/build.log", workflow)
        self.assertIn("ALPHA_DIAGNOSTIC_BUILD !=", workflow)

if __name__ == "__main__":
    unittest.main()
