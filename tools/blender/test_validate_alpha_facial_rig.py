import unittest
from validate_alpha_facial_rig import (
    REQUIRED_BONES, REQUIRED_SHAPE_KEYS, RIG_OBJECT, validate_contract,
)

class FacialRigContractTests(unittest.TestCase):
    def test_empty_scene_is_incomplete(self):
        result = validate_contract(None, None, [])
        self.assertEqual(result["status"], "INCOMPLETE")
        self.assertIn("missing_bones", result["errors"])
        self.assertIn("missing_shape_keys", result["errors"])

    def test_structural_armature_alone_is_not_ready(self):
        result = validate_contract("MESH", "ARMATURE", REQUIRED_BONES)
        self.assertEqual(result["status"], "INCOMPLETE")
        self.assertIn("missing_shape_keys", result["errors"])
        self.assertIn("head_not_bound_to_rig_by_armature_modifier", result["errors"])
        self.assertIn("missing_vertex_groups", result["errors"])

    def test_complete_contract_passes_but_does_not_claim_quality(self):
        result = validate_contract(
            "MESH", "ARMATURE", REQUIRED_BONES, REQUIRED_SHAPE_KEYS,
            [RIG_OBJECT], REQUIRED_BONES,
        )
        self.assertEqual(result["status"], "PASS")
        self.assertFalse(result["deformation_quality_verified"])
        self.assertFalse(result["identity_likeness_verified"])

    def test_missing_one_bone_is_reported(self):
        result = validate_contract(
            "MESH", "ARMATURE", REQUIRED_BONES[:-1], REQUIRED_SHAPE_KEYS,
            [RIG_OBJECT], REQUIRED_BONES,
        )
        self.assertIn("CTRL_brow_R", result["missing_bones"])
        self.assertEqual(result["status"], "INCOMPLETE")

if __name__ == "__main__":
    unittest.main()
