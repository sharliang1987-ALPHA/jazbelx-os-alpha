import ast, re, unittest
from pathlib import Path

ROOT = Path(__file__).parents[1]
SOURCE = ROOT / "alpha-layer/config/includes.chroot/usr/lib/alpha/system_manager_ui.py"
AUTOSTART = ROOT / "alpha-layer/config/includes.chroot/etc/xdg/openbox/autostart"
PACKAGES = ROOT / "alpha-layer/config/package-lists/alpha-core.list.chroot"


class SystemManagerUITests(unittest.TestCase):
    def test_ui_uses_fixed_pkexec_command_and_no_shell(self):
        source = SOURCE.read_text(encoding="utf-8")
        ast.parse(source)
        self.assertIn('"pkexec"', source)
        self.assertIn('"apply"', source)
        self.assertIn("self.fingerprint", source)
        self.assertNotIn("shell=True", source)
        self.assertIn("REPORT.read_text", source)
        self.assertIn("messagebox.askyesno", source)

    def test_polkit_client_and_openbox_agent_are_packaged_and_started(self):
        packages = PACKAGES.read_text(encoding="utf-8")
        autostart = AUTOSTART.read_text(encoding="utf-8")

        self.assertRegex(packages, r"(?m)^pkexec$")
        self.assertRegex(packages, r"(?m)^lxpolkit$")

        # Keep the session helper independent from Guardian: Guardian owns only
        # PCManFM, Tint2 and Assistant. Require lxpolkit to be launched in the
        # background, while allowing stdout/stderr to be captured in its log.
        self.assertRegex(
            autostart,
            r"(?m)^if command -v lxpolkit >/dev/null 2>&1; then "
            r"lxpolkit(?:\s+[^\n;&]+)*\s+& fi$",
        )
        self.assertIn("/tmp/alpha-lxpolkit.log", autostart)


if __name__ == "__main__":
    unittest.main()
