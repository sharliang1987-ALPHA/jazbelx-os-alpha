import tempfile
import unittest
from pathlib import Path
from alpha_static_security import scan_tree

class ScannerTests(unittest.TestCase):
    def test_detects_key_and_reports_hash_and_line(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root / "config.py"
            target.write_text('safe = True\nAWS = "AKIA1234567890ABCDEF"\n', encoding="utf-8")
            report = scan_tree(root)
            self.assertEqual(report.files_scanned, 1)
            self.assertEqual(len(report.findings), 1)
            self.assertEqual(report.findings[0].rule_id, "SSE002")
            self.assertEqual(report.findings[0].line, 2)
            self.assertEqual(len(report.findings[0].file_sha256), 64)

    def test_skips_symlink_and_oversized_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "large.py").write_text("x" * 30, encoding="utf-8")
            outside = root.parent / (root.name + "-outside.py")
            outside.write_text('token="abcdefghijklmnop"', encoding="utf-8")
            try:
                (root / "linked.py").symlink_to(outside)
                report = scan_tree(root, max_file_bytes=10)
                self.assertEqual(report.files_scanned, 0)
                self.assertEqual(report.files_skipped, 1)
                self.assertEqual(report.findings, ())
            finally:
                outside.unlink(missing_ok=True)

    def test_rejects_non_directory_and_bad_limit(self):
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / "x"
            file.write_text("x", encoding="utf-8")
            with self.assertRaises(ValueError):
                scan_tree(file)
            with self.assertRaises(ValueError):
                scan_tree(tmp, max_file_bytes=0)

if __name__ == "__main__":
    unittest.main()
