import importlib.util
import types
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "inspect_alpha_scene.py"
spec = importlib.util.spec_from_file_location("alpha_scene_inspector", SCRIPT)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def mesh(name="AlphaMesh", shape_keys=None):
    keys = [types.SimpleNamespace(name=value) for value in (shape_keys or [])]
    data = types.SimpleNamespace(
        name=name + "Data", vertices=[1, 2, 3], polygons=[1, 2],
        shape_keys=types.SimpleNamespace(key_blocks=keys) if shape_keys is not None else None,
    )
    return types.SimpleNamespace(name=name, type="MESH", data=data)


def armature(name="AlphaRig", bones=None):
    data = types.SimpleNamespace(name=name + "Data",
        bones=[types.SimpleNamespace(name=value) for value in (bones or [])])
    return types.SimpleNamespace(name=name, type="ARMATURE", data=data)


class InspectAlphaSceneTests(unittest.TestCase):
    def test_reports_mesh_armature_and_shape_keys(self):
        report = module.inspect_objects([mesh(shape_keys=["Basis", "jaw_open"]), armature(bones=["root", "head"])])
        self.assertEqual(report["status"], "STRUCTURE_PRESENT")
        self.assertEqual(report["mesh_count"], 1)
        self.assertEqual(report["armature_count"], 1)
        self.assertEqual(report["meshes"][0]["shape_keys"], ["Basis", "jaw_open"])
        self.assertFalse(report["claims"]["rig_profile_compatibility_verified"])

    def test_missing_armature_is_incomplete(self):
        report = module.inspect_objects([mesh(shape_keys=["Basis"])])
        self.assertEqual(report["status"], "INCOMPLETE")
        self.assertIn("No armature object found", report["issues"])

    def test_missing_shape_keys_is_reported(self):
        report = module.inspect_objects([mesh(), armature(bones=["root"])])
        self.assertTrue(any("shape keys" in issue for issue in report["issues"]))

    def test_empty_armature_is_reported(self):
        report = module.inspect_objects([mesh(shape_keys=["Basis"]), armature()])
        self.assertTrue(any("no bones" in issue for issue in report["issues"]))

    def test_read_only_and_preserves_other_objects(self):
        camera = types.SimpleNamespace(name="Camera", type="CAMERA", data=None)
        report = module.inspect_objects([camera])
        self.assertEqual(report["other_objects"], [{"object": "Camera", "type": "CAMERA"}])
        self.assertEqual(camera.name, "Camera")
        self.assertEqual(report["inspection"], "READ_ONLY")


if __name__ == "__main__":
    unittest.main()
