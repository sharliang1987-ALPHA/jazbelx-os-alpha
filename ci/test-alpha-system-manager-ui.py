import ast
import unittest
from pathlib import Path

SOURCE = Path(__file__).parents[1] / "alpha-layer/config/includes.chroot/usr/lib/alpha/system_manager_ui.py"

class SystemManagerUITests(unittest.TestCase):
    def test_ui_is_unprivileged_and_read_only(self):
        tree = ast.parse(SOURCE.read_text(encoding="utf-8"))
        calls = [node for node in ast.walk(tree) if isinstance(node, ast.Call)]
        names = [node.func.id for node in calls if isinstance(node.func, ast.Name)]
        self.assertNotIn("system", names)
        self.assertNotIn("Popen", names)
        self.assertIn("json.loads", SOURCE.read_text(encoding="utf-8"))
        self.assertIn("REPORT.read_text", SOURCE.read_text(encoding="utf-8"))

if __name__ == "__main__":
    unittest.main()
