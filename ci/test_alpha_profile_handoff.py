import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).parents[1]
MODULE = ROOT / "alpha-layer/config/includes.chroot/usr/local/lib/alpha-os/alpha-profile-handoff.py"
SPEC = importlib.util.spec_from_file_location("alpha_profile_handoff", MODULE)
MOD = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MOD)


def valid_document():
    contract = MOD.load_contract()
    domains = {name: {"status": "detected", "summary": "test"}
               for name in contract.REQUIRED_DOMAINS}
    return {
        "product": "ALPHA OS",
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


class ProfileHandoffTests(unittest.TestCase):
    def test_requires_explicit_confirmation(self):
        with tempfile.TemporaryDirectory() as temp:
            with self.assertRaises(MOD.HandoffError):
                MOD.persist(valid_document(), Path(temp), confirm=False)

    def test_persists_approved_profile_without_executing_it(self):
        with tempfile.TemporaryDirectory() as temp:
            target = Path(temp)
            path = MOD.persist(valid_document(), target, confirm=True)
            saved = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(path.relative_to(target).as_posix(), "etc/alpha-os/hardware-profile.json")
            self.assertEqual(saved["approval_status"], "approved-for-installation")
            self.assertEqual(saved["application_status"], "pending-first-boot")
            self.assertFalse(saved["execution_allowed"])
            self.assertFalse(saved["installation_handoff"]["policies_applied_during_installation"])

    def test_refuses_to_overwrite_existing_profile_by_default(self):
        with tempfile.TemporaryDirectory() as temp:
            target = Path(temp)
            MOD.persist(valid_document(), target, confirm=True)
            with self.assertRaises(MOD.HandoffError):
                MOD.persist(valid_document(), target, confirm=True)

    def test_rejects_symlinked_destination_directory(self):
        with tempfile.TemporaryDirectory() as temp, tempfile.TemporaryDirectory() as elsewhere:
            target = Path(temp)
            (target / "etc").symlink_to(Path(elsewhere), target_is_directory=True)
            with self.assertRaises(MOD.HandoffError):
                MOD.persist(valid_document(), target, confirm=True)

    def test_rollback_requires_confirmation_and_removes_only_profile(self):
        with tempfile.TemporaryDirectory() as temp:
            target = Path(temp)
            path = MOD.persist(valid_document(), target, confirm=True)
            with self.assertRaises(MOD.HandoffError):
                MOD.rollback(target, confirm=False)
            MOD.rollback(target, confirm=True)
            self.assertFalse(path.exists())

    def test_rejects_invalid_profile_before_writing(self):
        with tempfile.TemporaryDirectory() as temp:
            document = valid_document()
            document["plan"]["profile"] = "turbo"
            with self.assertRaises(MOD.HandoffError):
                MOD.persist(document, Path(temp), confirm=True)
            self.assertFalse((Path(temp) / "etc").exists())


if __name__ == "__main__":
    unittest.main()
