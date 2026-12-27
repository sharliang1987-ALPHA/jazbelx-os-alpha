import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path

MODULE_PATH = Path(__file__).resolve().parents[1] / "ci/guard-owner-root-image.py"
SPEC = importlib.util.spec_from_file_location("owner_root_image_guard", MODULE_PATH)
guard = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = guard
SPEC.loader.exec_module(guard)


class OwnerRootImageGuardTests(unittest.TestCase):
    def test_allows_candidate_image_without_trust_material(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            overlay = root / "overlay"
            target = root / "target"
            overlay.mkdir()
            target.mkdir()
            guard.OVERLAY = overlay
            guard.TARGET = target
            self.assertEqual(guard.main(), 0)

    def test_rejects_manifest_until_boot_verifier_is_integrated(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            overlay = root / "overlay"
            target = root / "target"
            overlay.mkdir()
            target.mkdir()
            (overlay / "owner-root.manifest").write_bytes(b"unverified")
            guard.OVERLAY = overlay
            guard.TARGET = target
            with self.assertRaises(SystemExit):
                guard.main()

    def test_rejects_installation_private_key_material(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            overlay = root / "overlay"
            target = root / "target"
            overlay.mkdir()
            target.mkdir()
            (target / "installation-root.private").write_bytes(b"secret")
            guard.OVERLAY = overlay
            guard.TARGET = target
            with self.assertRaises(SystemExit):
                guard.main()


if __name__ == "__main__":
    unittest.main()
