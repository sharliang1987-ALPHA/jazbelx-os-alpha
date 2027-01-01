"""Tests for ALPHA chest/breast surface design contract."""
import copy
import json
import unittest
from pathlib import Path
from validate_alpha_chest_breast_surface_contract import validate_contract

CONTRACT_PATH = Path(__file__).with_name("alpha_chest_breast_surface_contract.json")

class ChestBreastSurfaceContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.contract = json.loads(CONTRACT_PATH.read_text(encoding="utf-8"))

    def test_canonical_contract_is_valid(self):
        result = validate_contract(self.contract)
        self.assertTrue(result["valid"], result["errors"])

    def test_rejects_sphere_attachment_shortcut(self):
        data = copy.deepcopy(self.contract)
        data["design_principles"]["independent_sphere_or_capsule_attachments_allowed"] = True
        self.assertFalse(validate_contract(data)["valid"])

    def test_requires_sternal_continuity(self):
        data = copy.deepcopy(self.contract)
        data["design_principles"]["sternal_cleavage_region_must_remain_continuous"] = False
        self.assertFalse(validate_contract(data)["valid"])

    def test_requires_inframammary_transitions(self):
        data = copy.deepcopy(self.contract)
        data["required_surface_regions"].remove("left_inframammary_transition")
        self.assertFalse(validate_contract(data)["valid"])

    def test_requires_pose_and_breathing_tests(self):
        data = copy.deepcopy(self.contract)
        data["required_deformation_tests"].remove("breathing_expansion")
        self.assertFalse(validate_contract(data)["valid"])

    def test_rejects_premature_topology_approval(self):
        data = copy.deepcopy(self.contract)
        data["acceptance_gates"]["surface_topology_approved"] = True
        self.assertFalse(validate_contract(data)["valid"])

    def test_protects_canonical_photos(self):
        data = copy.deepcopy(self.contract)
        data["source_photos_must_remain_unchanged"] = False
        self.assertFalse(validate_contract(data)["valid"])

if __name__ == "__main__":
    unittest.main()
