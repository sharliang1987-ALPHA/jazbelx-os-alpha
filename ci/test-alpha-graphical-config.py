#!/usr/bin/env python3
"""Static contract tests for the Alpha direct-to-Openbox live session."""
from pathlib import Path
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]
PACKAGES = ROOT / "alpha-layer/config/package-lists/alpha-core.list.chroot"
LIGHTDM = ROOT / "alpha-layer/config/includes.chroot/etc/lightdm/lightdm.conf.d/50-alpha.conf"
LIGHTDM_MAIN = ROOT / "alpha-layer/config/includes.chroot/etc/lightdm/lightdm.conf"
BUILD_WORKFLOW = ROOT / ".github/workflows/build-iso.yml"
QEMU_TEST = ROOT / "ci/test-iso-qemu.sh"
ROOTFS_TEST = ROOT / "ci/validate-graphical-rootfs.sh"
BOOT_DIAGNOSTICS_SERVICE = ROOT / "alpha-layer/config/includes.chroot/etc/systemd/system/alpha-boot-diagnostics.service"
BOOT_DIAGNOSTICS_SCRIPT = ROOT / "alpha-layer/config/includes.chroot/usr/local/sbin/alpha-boot-diagnostics"

class GraphicalConfigTests(unittest.TestCase):
    def test_required_display_stack_is_minimal_and_explicit(self):
        packages = set(PACKAGES.read_text(encoding="utf-8").split())
        for package in ("lightdm", "openbox", "xserver-xorg", "adwaita-icon-theme"):
            self.assertIn(package, packages)
        self.assertNotIn("slick-greeter", packages)
        self.assertNotIn("lightdm-gtk-greeter", packages)

    def test_lightdm_autologs_into_openbox_for_live_media(self):
        config = LIGHTDM.read_text(encoding="utf-8")
        effective = LIGHTDM_MAIN.read_text(encoding="utf-8")
        for value in ("[Seat:*]", "user-session=openbox", "allow-guest=false"):
            self.assertIn(value, config)
        for value in ("user-session=openbox", "autologin-user=user",
                      "autologin-user-timeout=0", "autologin-session=openbox"):
            self.assertIn(value, effective)
        self.assertNotIn("greeter-session=", effective)

    def test_diagnostic_services_do_not_inject_windows_into_product_image(self):
        diagnostics = BOOT_DIAGNOSTICS_SERVICE.read_text(encoding="utf-8")
        self.assertIn("After=lightdm.service", diagnostics)
        self.assertIn("Wants=lightdm.service", diagnostics)
        self.assertIn("ExecStartPre=/bin/sleep 20", diagnostics)
        self.assertIn("ExecStart=/usr/local/sbin/alpha-boot-diagnostics", diagnostics)
        self.assertTrue(BOOT_DIAGNOSTICS_SCRIPT.exists())
        diagnostics_script = BOOT_DIAGNOSTICS_SCRIPT.read_text(encoding="utf-8")
        self.assertIn("(^|[[:space:]/])", diagnostics_script)
        self.assertIn("openbox", diagnostics_script)
        self.assertIn("alpha-os-openbox", diagnostics_script)
        self.assertIn("alpha-os-wallpaper.png", diagnostics_script)
        self.assertIn("xrandr --query", diagnostics_script)
        product_includes = ROOT / "alpha-layer/config/includes.chroot"
        self.assertFalse((product_includes / "etc/systemd/system/alpha-x-probe.service").exists())
        self.assertFalse((product_includes / "usr/local/sbin/alpha-x-probe").exists())
        workflow = BUILD_WORKFLOW.read_text(encoding="utf-8")
        self.assertNotIn("ci/prepare-alpha-x-probe.sh", workflow)
        self.assertNotIn("ALPHA_DIAGNOSTIC_BUILD=1", workflow)
        self.assertIn("ALPHA_DIAGNOSTIC_BUILD=0", workflow)
        self.assertIn("alpha-boot-diagnostics.service", workflow)

    def test_rootfs_validator_checks_direct_live_session(self):
        script = ROOTFS_TEST.read_text(encoding="utf-8")
        for value in ("xserver-xorg", "xserver-xorg-core", "lightdm", "openbox"):
            self.assertIn(value, script)
        self.assertNotIn("require_package slick-greeter", script)
        self.assertIn("forbid_package slick-greeter", script)
        self.assertIn("/usr/bin/Xorg", script)
        self.assertIn("/usr/share/xsessions/openbox.desktop", script)
        for value in ("autologin-user=user", "autologin-user-timeout=0",
                      "autologin-session=openbox", "user-session=openbox"):
            self.assertIn(value, script)
        workflow = BUILD_WORKFLOW.read_text(encoding="utf-8")
        self.assertIn("Validate graphical packages and sessions inside built root filesystem", workflow)
        self.assertIn("validate-graphical-rootfs.sh", workflow)
        self.assertLess(workflow.index("Build AMD64 live ISO"), workflow.index("Validate graphical packages"))
        self.assertLess(workflow.index("Validate graphical packages"), workflow.index("Verify ISO and checksum"))

    def test_qemu_and_validation_shell_scripts_have_valid_bash_syntax(self):
        scripts = (QEMU_TEST, ROOTFS_TEST)
        for script in scripts:
            with self.subTest(script=str(script)):
                result = subprocess.run(["bash", "-n", str(script)], capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stderr)

    def test_qemu_test_requires_lightdm_live_session_in_both_firmwares(self):
        script = QEMU_TEST.read_text(encoding="utf-8")
        self.assertIn("pam_unix", script)
        self.assertIn("autologin", script)
        self.assertIn("Openbox", script)
        self.assertNotIn(r"\${1", script, "QEMU ISO argument must expand as a shell parameter")
        self.assertIn("ALPHA BOOT DIAGNOSTICS: processes", script)
        self.assertIn("proceso Openbox real", script)
        self.assertIn("ALPHA_OS_OPENBOX_SESSION_READY", script)
        self.assertIn("autostart de escritorio", script)
        self.assertIn("run_boot BIOS", script)
        self.assertIn("run_boot UEFI", script)

    def test_qemu_runner_rejects_missing_iso_argument_with_usage(self):
        result = subprocess.run(
            ["bash", str(QEMU_TEST)],
            capture_output=True,
            text=True,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Uso: test-iso-qemu.sh", result.stderr)

    def test_qemu_requires_openbox_process_before_accepting_screenshot(self):
        script = QEMU_TEST.read_text(encoding="utf-8")
        self.assertLess(
            script.index("proceso Openbox real"),
            script.index("if ! capture_screen"),
        )

    def test_successful_build_can_publish_iso_artifact(self):
        workflow = BUILD_WORKFLOW.read_text(encoding="utf-8")
        self.assertNotIn("ALPHA_DIAGNOSTIC_BUILD=1", workflow)
        self.assertIn("ALPHA_DIAGNOSTIC_BUILD=0", workflow)
        self.assertIn("if: success() && env.ALPHA_DIAGNOSTIC_BUILD != '1'", workflow)
        self.assertIn("retention-days: 7", workflow)
        self.assertIn("Upload QEMU failure diagnostics", workflow)
        self.assertIn("retention-days: 3", workflow)

if __name__ == "__main__":
    unittest.main()
