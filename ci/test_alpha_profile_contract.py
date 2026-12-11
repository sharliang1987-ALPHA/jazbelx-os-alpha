import importlib.util
import unittest
from pathlib import Path

MODULE = Path(__file__).parents[1] / "alpha-layer/config/includes.chroot/usr/local/lib/alpha-os/alpha-profile-contract.py"
SPEC = importlib.util.spec_from_file_location("alpha_profile_contract", MODULE)
MOD = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MOD)


def valid_plan():
    domains = {
        name: {"status": "detected", "summary": "test"}
        for name in MOD.REQUIRED_DOMAINS
    }
    return {
        "document_schema_version": 1,
        "product": "ALPHA OS",
        "approval_status": "not-approved-for-application",
        "plan": {
            "product": "ALPHA OS",
            "phase": "installer-preflight",
            "decision_scope": "recommendation-only",
            "profile": "legacy",
            "desktop_mode": "lightweight",
            "hardware_assessment": domains,
            "feature_policy": {
                "animations": "disabled",
                "desktop_effects": "hardware-dependent",
                "background_indexing": "paused",
                "optional_services": "on-demand",
                "local_ai_models": "defer-until-capacity-check",
                "cache_budget": "small",
                "update_schedule": "manual-or-idle",
                "thermal_response": "observe-and-recommend-only",
                "power_saving": "respect-firmware-and-user-settings",
            },
            "safety": {
                "read_only": True,
                "automatic_partitioning": False,
                "automatic_driver_installation": False,
            },
        },
    }


class ProfileContractTests(unittest.TestCase):
    def test_valid_plan_normalizes_to_non_executable_profile(self):
        result = MOD.normalize(valid_plan())
        self.assertEqual(result["profile"], "legacy")
        self.assertEqual(result["approval_status"], "requires-explicit-user-confirmation")
        self.assertEqual(result["application_status"], "not-implemented")
        self.assertFalse(result["execution_allowed"])
        self.assertTrue(result["safety"]["no_disk_or_partition_operations"])

    def test_rejects_wrong_product(self):
        data = valid_plan()
        data["plan"]["product"] = "OTHER"
        with self.assertRaises(MOD.ProfileError):
            MOD.normalize(data)

    def test_rejects_unknown_profile(self):
        data = valid_plan()
        data["plan"]["profile"] = "turbo"
        with self.assertRaises(MOD.ProfileError):
            MOD.normalize(data)

    def test_rejects_missing_hardware_domain(self):
        data = valid_plan()
        del data["plan"]["hardware_assessment"]["graphics"]
        with self.assertRaises(MOD.ProfileError):
            MOD.normalize(data)

    def test_rejects_unapproved_policy_value(self):
        data = valid_plan()
        data["plan"]["feature_policy"]["optional_services"] = "stop-security-daemons"
        with self.assertRaises(MOD.ProfileError):
            MOD.normalize(data)

    def test_rejects_non_read_only_inventory(self):
        data = valid_plan()
        data["plan"]["safety"]["read_only"] = False
        with self.assertRaises(MOD.ProfileError):
            MOD.normalize(data)

    def test_rejects_automatic_partitioning(self):
        data = valid_plan()
        data["plan"]["safety"]["automatic_partitioning"] = True
        with self.assertRaises(MOD.ProfileError):
            MOD.normalize(data)


if __name__ == "__main__":
    unittest.main()
