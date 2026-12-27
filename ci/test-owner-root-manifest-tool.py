import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path

MODULE_PATH = Path(__file__).resolve().parents[1] / "tools/owner_root_manifest.py"
SPEC = importlib.util.spec_from_file_location("owner_root_manifest", MODULE_PATH)
manifest_tool = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = manifest_tool
SPEC.loader.exec_module(manifest_tool)


class OwnerRootManifestToolTests(unittest.TestCase):
    def test_round_trip_canonical_manifest(self):
        key_id = b"jazbelx-installation-root"
        public_key = bytes(range(32))
        prefix = manifest_tool.build_prefix(key_id, public_key)
        signature = bytes([0xA5]) * 64
        parsed_id, parsed_key, parsed_signature = manifest_tool.parse_manifest(prefix + signature)
        self.assertEqual(parsed_id, key_id.decode("ascii"))
        self.assertEqual(parsed_key, public_key)
        self.assertEqual(parsed_signature, signature)

    def test_rejects_invalid_key_identity(self):
        with self.assertRaises(manifest_tool.ManifestError):
            manifest_tool.build_prefix(b"Invalid-Key", bytes(32))
        with self.assertRaises(manifest_tool.ManifestError):
            manifest_tool.build_prefix(b"", bytes(32))

    def test_rejects_wrong_magic_version_truncation_and_trailing_data(self):
        prefix = manifest_tool.build_prefix(b"root", bytes(32))
        signature = bytes(64)
        valid = prefix + signature
        for invalid in (
            b"NOPE" + valid[4:],
            valid[:8] + b"\x00\x02" + valid[10:],
            valid[:-1],
            valid + b"\x00",
        ):
            with self.subTest(length=len(invalid)):
                with self.assertRaises(manifest_tool.ManifestError):
                    manifest_tool.parse_manifest(invalid)

    def test_rejects_wrong_signature_length_during_assembly(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            prefix_path = root / "prefix.bin"
            signature_path = root / "signature.bin"
            prefix_path.write_bytes(manifest_tool.build_prefix(b"root", bytes(32)))
            signature_path.write_bytes(bytes(63))
            args = type("Args", (), {
                "prefix": str(prefix_path),
                "signature": str(signature_path),
                "output": str(root / "manifest.bin"),
            })()
            with self.assertRaises(manifest_tool.ManifestError):
                manifest_tool.command_assemble(args)


if __name__ == "__main__":
    unittest.main()
