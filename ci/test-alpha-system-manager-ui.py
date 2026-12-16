import ast, unittest
from pathlib import Path
ROOT=Path(__file__).parents[1]
SOURCE=ROOT/"alpha-layer/config/includes.chroot/usr/lib/alpha/system_manager_ui.py"
class SystemManagerUITests(unittest.TestCase):
    def test_ui_uses_fixed_pkexec_command_and_no_shell(self):
        source=SOURCE.read_text(encoding="utf-8"); ast.parse(source)
        self.assertIn('"pkexec"',source); self.assertIn('"apply"',source)
        self.assertIn("self.fingerprint",source); self.assertNotIn("shell=True",source)
        self.assertIn("REPORT.read_text",source); self.assertIn("messagebox.askyesno",source)
    def test_polkit_client_and_openbox_agent_are_packaged_and_started(self):
        packages=(ROOT/"alpha-layer/config/package-lists/alpha-core.list.chroot").read_text()
        autostart=(ROOT/"alpha-layer/config/includes.chroot/etc/xdg/openbox/autostart").read_text()
        self.assertRegex(packages,r"(?m)^pkexec$")
        self.assertRegex(packages,r"(?m)^lxpolkit$")
        self.assertIn("lxpolkit &",autostart)
if __name__=="__main__": unittest.main()
