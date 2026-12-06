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
ROOTFS_TEST = ROOT / "ci/validate-graphical-rootfs.sh"
PROBE_SERVICE = ROOT / "ci/alpha-x-probe.service"
BOOT_DIAGNOSTICS_SERVICE = ROOT / "alpha-layer/config/includes.chroot/etc/systemd/system/alpha-boot-diagnostics.service"
BOOT_DIAGNOSTICS_SCRIPT = ROOT / "alpha-layer/config/includes.chroot/usr/local/sbin/alpha-boot-diagnostics"

class GraphicalConfigTests(unittest.TestCase):
    def test_required_display_stack_packages_are_explicit(self):
        packages = set(PACKAGES.read_text(encoding="utf-8").split())
        self.assertIn("lightdm", packages)
        self.assertIn("lightdm-gtk-greeter", packages)
        self.assertIn("openbox", packages)
        self.assertIn("xserver-xorg", packages)
        self.assertIn("adwaita-gtk-theme", packages)
        self.assertIn("adwaita-icon-theme", packages)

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

    def test_diagnostic_services_are_ordered_and_ci_probe_stays_out_of_product_layer(self):
        probe = PROBE_SERVICE.read_text(encoding="utf-8")
        self.assertIn("After=lightdm.service", probe)
        self.assertIn("Wants=lightdm.service", probe)
        self.assertIn("ExecStartPre=/bin/sleep 55", probe)
        self.assertIn("TimeoutStartSec=120", probe)

        diagnostics = BOOT_DIAGNOSTICS_SERVICE.read_text(encoding="utf-8")
        self.assertIn("After=lightdm.service", diagnostics)
        self.assertIn("Wants=lightdm.service", diagnostics)
        self.assertIn("ExecStartPre=/bin/sleep 20", diagnostics)
        self.assertIn("ExecStart=/usr/local/sbin/alpha-boot-diagnostics", diagnostics)

        product_includes = ROOT / "alpha-layer/config/includes.chroot"
        self.assertFalse((product_includes / "etc/systemd/system/alpha-x-probe.service").exists())
        self.assertFalse((product_includes / "usr/local/sbin/alpha-x-probe").exists())

        workflow = BUILD_WORKFLOW.read_text(encoding="utf-8")
        self.assertIn("ci/prepare-alpha-x-probe.sh", workflow)
        self.assertIn("alpha-boot-diagnostics.service", workflow)
        self.assertIn("test -L", workflow)

    def test_rootfs_validator_checks_installed_graphical_stack_and_runs_after_build(self):
        script = ROOTFS_TEST.read_text(encoding="utf-8")
        for package in ("xserver-xorg", "xserver-xorg-core", "lightdm", "lightdm-gtk-greeter", "openbox"):
            self.assertIn(package, script)
        self.assertIn("/usr/bin/Xorg", script)
        self.assertIn("/usr/share/xgreeters/lightdm-gtk-greeter.desktop", script)
        self.assertIn("/usr/share/xsessions/openbox.desktop", script)
        self.assertIn("/usr/share/themes/Adwaita/gtk-3.0/gtk.css", script)
        self.assertIn("/usr/share/themes/Adwaita-dark/gtk-3.0/gtk.css", script)
        self.assertIn("greeter-session=lightdm-gtk-greeter", script)
        self.assertIn("user-session=openbox", script)
        self.assertIn("show-manual-login=true", script)

        workflow = BUILD_WORKFLOW.read_text(encoding="utf-8")
        self.assertIn("Validate graphical packages and sessions inside built root filesystem", workflow)
        self.assertIn("validate-graphical-rootfs.sh", workflow)
        self.assertIn("build/chroot", workflow)
        self.assertLess(workflow.index("Build AMD64 live ISO"), workflow.index("Validate graphical packages"))
        self.assertLess(workflow.index("Validate graphical packages"), workflow.index("Verify ISO and checksum"))

    def test_qemu_and_probe_shell_scripts_have_valid_bash_syntax(self):
        scripts = (
            QEMU_TEST,
            ROOT / "ci/alpha-x-probe.sh",
            ROOT / "ci/prepare-alpha-x-probe.sh",
            ROOTFS_TEST,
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
