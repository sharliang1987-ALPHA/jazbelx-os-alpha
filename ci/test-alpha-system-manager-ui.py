import ast, unittest
from pathlib import Path
SOURCE=Path(__file__).parents[1]/"alpha-layer/config/includes.chroot/usr/lib/alpha/system_manager_ui.py"
class SystemManagerUITests(unittest.TestCase):
    def test_ui_uses_fixed_pkexec_command_and_no_shell(self):
        source=SOURCE.read_text(encoding="utf-8"); ast.parse(source)
        self.assertIn('"pkexec"',source); self.assertIn('"apply"',source)
        self.assertIn("self.fingerprint",source); self.assertNotIn("shell=True",source)
        self.assertIn("REPORT.read_text",source); self.assertIn("messagebox.askyesno",source)
if __name__=="__main__": unittest.main()
