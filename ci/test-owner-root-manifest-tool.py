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


    def test_prepare_refuses_to_overwrite_existing_outputs(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            prefix_path = root / "prefix.bin"
            message_path = root / "message.bin"
            prefix_path.write_bytes(b"keep-prefix")
            message_path.write_bytes(b"keep-message")
            args = type("Args", (), {
                "key_id": "root",
                "public_key_hex": bytes(32).hex(),
                "prefix_out": str(prefix_path),
                "signing_message_out": str(message_path),
            })()
            with self.assertRaises(FileExistsError):
                manifest_tool.command_prepare(args)
            self.assertEqual(prefix_path.read_bytes(), b"keep-prefix")
            self.assertEqual(message_path.read_bytes(), b"keep-message")

    def test_prepare_rejects_same_output_path(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "same.bin"
            args = type("Args", (), {
                "key_id": "root",
                "public_key_hex": bytes(32).hex(),
                "prefix_out": str(output),
                "signing_message_out": str(output),
            })()
            with self.assertRaises(manifest_tool.ManifestError):
                manifest_tool.command_prepare(args)
            self.assertFalse(output.exists())

    def test_assemble_refuses_to_overwrite_manifest(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            prefix_path = root / "prefix.bin"
            signature_path = root / "signature.bin"
            output_path = root / "manifest.bin"
            prefix_path.write_bytes(manifest_tool.build_prefix(b"root", bytes(32)))
            signature_path.write_bytes(bytes(64))
            output_path.write_bytes(b"preserve-existing")
            args = type("Args", (), {
                "prefix": str(prefix_path),
                "signature": str(signature_path),
                "output": str(output_path),
            })()
            with self.assertRaises(FileExistsError):
                manifest_tool.command_assemble(args)
            self.assertEqual(output_path.read_bytes(), b"preserve-existing")

    def test_output_creation_does_not_follow_symlink(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = root / "target.bin"
            link = root / "output.bin"
            target.write_bytes(b"unchanged")
            link.symlink_to(target)
            with self.assertRaises(FileExistsError):
                manifest_tool.write_new_file(str(link), b"overwrite")
            self.assertEqual(target.read_bytes(), b"unchanged")
            self.assertEqual(
                sorted(item.name for item in root.iterdir()),
                ["output.bin", "target.bin"],
            )


if __name__ == "__main__":
    unittest.main()
