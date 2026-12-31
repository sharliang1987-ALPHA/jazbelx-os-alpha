import json
import unittest
from pathlib import Path

CONTRACT = Path(__file__).with_name("alpha_body_retopology_contract.json")

class BodyRetopologyContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads(CONTRACT.read_text(encoding="utf-8"))

    def test_body_only_and_guide_preserved(self):
        self.assertEqual(self.data["scope"], "body_only")
        self.assertTrue(self.data["source_must_remain_unchanged"])

    def test_all_six_regions_are_required(self):
        regions = self.data["regions"]
        self.assertEqual(len(regions), 6)
        self.assertTrue(all(region["required"] for region in regions))

    def test_every_region_has_motion_and_flow_contract(self):
        for region in self.data["regions"]:
            self.assertTrue(region["motions"])
            self.assertTrue(region["flow"])

    def test_approval_is_blocked_until_review(self):
        approval = self.data["approval"]
        self.assertFalse(approval["quad_topology_approved"])
        self.assertFalse(approval["rig_ready"])
        self.assertTrue(approval["requires_blender_visual_review"])
        self.assertTrue(approval["requires_deformation_tests"])

    def test_required_pose_suite_is_present(self):
        self.assertGreaterEqual(len(self.data["test_poses"]), 7)

if __name__ == "__main__":
    unittest.main()
