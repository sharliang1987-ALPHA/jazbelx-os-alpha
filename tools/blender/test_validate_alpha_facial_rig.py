import unittest
from validate_alpha_facial_rig import (
    REQUIRED_BONES, REQUIRED_SHAPE_KEYS, RIG_OBJECT, BOUND_GROUPS, validate_contract,
)

class FacialRigContractTests(unittest.TestCase):
    def test_empty_scene_is_incomplete(self):
        result = validate_contract(None, None, [])
        self.assertEqual(result["status"], "INCOMPLETE")
        self.assertIn("missing_bones", result["errors"])
        self.assertIn("missing_shape_keys", result["errors"])
        self.assertIn("missing_stage_one_vertex_groups", result["errors"])

    def test_head_jaw_groups_are_sufficient_for_current_stage(self):
        result = validate_contract("MESH", "ARMATURE", REQUIRED_BONES, (),
                                   [RIG_OBJECT], BOUND_GROUPS)
        self.assertEqual(result["status"], "INCOMPLETE")
        self.assertNotIn("missing_stage_one_vertex_groups", result["errors"])
        self.assertEqual(len(result["deferred_vertex_groups"]), 4)
        self.assertIn("missing_shape_keys", result["errors"])

    def test_complete_contract_passes_but_does_not_claim_quality(self):
        result = validate_contract("MESH", "ARMATURE", REQUIRED_BONES, REQUIRED_SHAPE_KEYS,
                                   [RIG_OBJECT], REQUIRED_BONES)
        self.assertEqual(result["status"], "PASS")
        self.assertFalse(result["deformation_quality_verified"])
        self.assertFalse(result["identity_likeness_verified"])

    def test_missing_one_bone_is_reported(self):
        result = validate_contract("MESH", "ARMATURE", REQUIRED_BONES[:-1], REQUIRED_SHAPE_KEYS,
                                   [RIG_OBJECT], BOUND_GROUPS)
        self.assertIn("CTRL_brow_R", result["missing_bones"])
        self.assertEqual(result["status"], "INCOMPLETE")

if __name__ == "__main__":
    unittest.main()
