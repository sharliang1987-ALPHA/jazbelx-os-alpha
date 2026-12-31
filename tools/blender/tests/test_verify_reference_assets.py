import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "verify_reference_assets.py"


class VerifyReferenceAssetsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.ref_dir = Path(self.temp.name)
        self.payload = b"unchanged reference bytes"
        (self.ref_dir / "sample.jpg").write_bytes(self.payload)
        self.manifest = {
            "images": [{
                "filename": "sample.jpg",
                "bytes": len(self.payload),
                "sha256": hashlib.sha256(self.payload).hexdigest()
            }]
        }
        self.write_manifest()

    def tearDown(self):
        self.temp.cleanup()

    def write_manifest(self):
        (self.ref_dir / "REFERENCE-MANIFEST.json").write_text(
            json.dumps(self.manifest), encoding="utf-8"
        )

    def run_verifier(self):
        return subprocess.run(
            [sys.executable, str(SCRIPT), "--reference-dir", str(self.ref_dir)],
            capture_output=True, text=True, check=False
        )

    def test_accepts_exact_bytes(self):
        result = self.run_verifier()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("PASS", result.stdout)

    def test_rejects_modified_bytes(self):
        (self.ref_dir / "sample.jpg").write_bytes(b"changed")
        result = self.run_verifier()
        self.assertEqual(result.returncode, 1)
        self.assertIn("SHA256 MISMATCH", result.stderr)

    def test_rejects_missing_image(self):
        (self.ref_dir / "sample.jpg").unlink()
        result = self.run_verifier()
        self.assertEqual(result.returncode, 1)
        self.assertIn("MISSING sample.jpg", result.stderr)

    def test_rejects_wrong_size_even_when_hash_is_valid(self):
        self.manifest["images"][0]["bytes"] += 1
        self.write_manifest()
        result = self.run_verifier()
        self.assertEqual(result.returncode, 1)
        self.assertIn("SIZE MISMATCH", result.stderr)

    def test_rejects_path_traversal(self):
        self.manifest["images"][0]["filename"] = "../sample.jpg"
        self.write_manifest()
        result = self.run_verifier()
        self.assertEqual(result.returncode, 1)
        self.assertIn("Invalid JPG filename", result.stderr)

    def test_rejects_non_object_entry(self):
        self.manifest["images"] = ["sample.jpg"]
        self.write_manifest()
        result = self.run_verifier()
        self.assertEqual(result.returncode, 1)
        self.assertIn("expected an object", result.stderr)

    def test_rejects_duplicate_filename(self):
        self.manifest["images"].append(dict(self.manifest["images"][0]))
        self.write_manifest()
        result = self.run_verifier()
        self.assertEqual(result.returncode, 1)
        self.assertIn("Duplicate filename", result.stderr)


if __name__ == "__main__":
    unittest.main()
