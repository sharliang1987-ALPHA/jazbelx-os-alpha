"""Unit tests for ALPHA shoulder/hip transition scene inventory preflight."""
import unittest
from validate_alpha_shoulder_hip_transition_readiness import (
    REQUIRED, TORSO_OBJECT, evaluate_inventory
)

def complete_inventory():
    records = {TORSO_OBJECT: {"type": "MESH", "properties": {}}}
    for guide, limb in REQUIRED.values():
        records[guide] = {"type": "CURVE", "properties": {"guide_only": True}}
        records[limb] = {"type": "MESH", "properties": {"rig_ready": False}}
    return records

class ShoulderHipInventoryTests(unittest.TestCase):
    def test_complete_inventory_is_detected(self):
        report = evaluate_inventory(complete_inventory())
        self.assertTrue(report["scene_inventory_complete"])
        self.assertEqual(report["status"], "SCENE_INVENTORY_COMPLETE")

    def test_missing_object_is_reported(self):
        records = complete_inventory()
        records.pop("ALPHA_RETOPO_GUIDE_shoulder_L")
        report = evaluate_inventory(records)
        self.assertFalse(report["scene_inventory_complete"])
        self.assertIn("ALPHA_RETOPO_GUIDE_shoulder_L", report["missing_expected_objects"])

    def test_wrong_object_type_is_not_accepted(self):
        records = complete_inventory()
        records["ALPHA_RETOPO_GUIDE_hip_R"]["type"] = "MESH"
        report = evaluate_inventory(records)
        self.assertFalse(report["regions"]["hip_R"]["guide_present"])
        self.assertFalse(report["scene_inventory_complete"])

    def test_empty_inventory_is_incomplete(self):
        report = evaluate_inventory({})
        self.assertFalse(report["scene_inventory_complete"])
        self.assertEqual(len(report["missing_expected_objects"]), 9)

    def test_preflight_never_claims_geometry_approval(self):
        report = evaluate_inventory(complete_inventory())
        self.assertFalse(report["surface_fit_evaluated"])
        self.assertFalse(report["boundary_correspondence_evaluated"])
        self.assertFalse(report["anatomy_verified"])
        self.assertFalse(report["quad_topology_approved"])
        self.assertFalse(report["rig_ready"])

    def test_invalid_input_is_rejected(self):
        with self.assertRaises(ValueError):
            evaluate_inventory([])

if __name__ == "__main__":
    unittest.main()
