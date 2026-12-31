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
    def setUp(self):
        self.report = module.inspect_objects([
            mesh(shape_keys=["Basis", "jaw_open", "eye_blink_left"]),
            armature(bones=["root", "head", "head_yaw"]),
        ])

    def test_reports_mesh_armature_and_shape_keys(self):
        self.assertEqual(self.report["status"], "STRUCTURE_PRESENT")
        self.assertEqual(self.report["mesh_count"], 1)
        self.assertEqual(self.report["armature_count"], 1)
        self.assertEqual(self.report["meshes"][0]["shape_keys"], ["Basis", "jaw_open", "eye_blink_left"])
        self.assertFalse(self.report["claims"]["rig_profile_compatibility_verified"])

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

    def test_exact_profile_controls_match(self):
        profile = {"rig_id": "alpha-test", "controls": [
            {"name": "jaw_open", "kind": "blendshape"},
            {"name": "head_yaw", "kind": "bone"},
        ]}
        result = module.compare_profile_controls(self.report, profile)
        self.assertEqual(result["status"], "COMPATIBLE")
        self.assertTrue(result["compatibility_verified"])

    def test_missing_profile_controls_are_incompatible(self):
        profile = {"rig_id": "alpha-test", "controls": [
            {"name": "mouth_funnel", "kind": "blendshape"},
            {"name": "neck_twist", "kind": "bone"},
        ]}
        result = module.compare_profile_controls(self.report, profile)
        self.assertEqual(result["status"], "INCOMPATIBLE")
        self.assertEqual(result["missing_blendshapes"], ["mouth_funnel"])
        self.assertEqual(result["missing_bones"], ["neck_twist"])

    def test_parameter_controls_remain_unverified(self):
        profile = {"rig_id": "alpha-test", "controls": [
            {"name": "eye_aim_horizontal", "kind": "parameter"},
        ]}
        result = module.compare_profile_controls(self.report, profile)
        self.assertEqual(result["status"], "INCOMPLETE")
        self.assertEqual(result["unverified_parameters"], ["eye_aim_horizontal"])

    def test_invalid_profile_is_rejected(self):
        with self.assertRaises(ValueError):
            module.compare_profile_controls(self.report, {"controls": ["jaw_open"]})


if __name__ == "__main__":
    unittest.main()
