"""Tests for the ALPHA pelvis-to-thigh transition contract."""
import copy
import json
import unittest
from pathlib import Path
from validate_alpha_pelvis_thigh_transition_contract import validate_contract

CONTRACT_PATH = Path(__file__).with_name("alpha_pelvis_thigh_transition_contract.json")

class PelvisThighContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.contract = json.loads(CONTRACT_PATH.read_text(encoding="utf-8"))

    def test_canonical_contract_is_valid(self):
        result = validate_contract(self.contract)
        self.assertTrue(result["valid"], result["errors"])

    def test_rejects_direct_32_to_24_weld(self):
        data = copy.deepcopy(self.contract)
        data["transition_requirements"]["direct_32_to_24_loop_weld_allowed"] = True
        self.assertFalse(validate_contract(data)["valid"])

    def test_rejects_simple_elliptical_extension_shortcut(self):
        data = copy.deepcopy(self.contract)
        data["prohibited_shortcuts"].remove("extend_elliptical_torso_loft_and_claim_leg_attachment")
        self.assertFalse(validate_contract(data)["valid"])

    def test_rejects_missing_groin_bridge(self):
        data = copy.deepcopy(self.contract)
        data["required_surface_regions"].remove("central_groin_bridge")
        self.assertFalse(validate_contract(data)["valid"])

    def test_rejects_missing_deformation_test(self):
        data = copy.deepcopy(self.contract)
        data["required_deformation_tests"].remove("hip_adduction_left_and_right")
        self.assertFalse(validate_contract(data)["valid"])

    def test_rejects_premature_approval(self):
        data = copy.deepcopy(self.contract)
        data["acceptance_gates"]["rig_ready"] = True
        self.assertFalse(validate_contract(data)["valid"])

    def test_does_not_modify_or_approve_geometry(self):
        result = validate_contract(self.contract)
        self.assertFalse(result["geometry_modified"])
        self.assertFalse(result["mesh_welded"])
        self.assertFalse(result["anatomy_verified"])
        self.assertFalse(result["quad_topology_approved"])
        self.assertFalse(result["rig_ready"])

if __name__ == "__main__":
    unittest.main()
