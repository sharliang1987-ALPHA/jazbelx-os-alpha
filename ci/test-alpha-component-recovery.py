#!/usr/bin/env python3
"""Tests for the component activation recovery coordinator."""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "alpha-layer" / "component-sdk"))
import alpha_component_recovery as recovery


class ComponentRecoveryTests(unittest.TestCase):
    def test_inspection_is_read_only(self):
        with patch.object(recovery, "inspect_activation_operations", return_value=[
            {"operation_id": "op-1", "state": "PREPARED"}]) as inspect:
            result = recovery.inspect_recovery_state(journal_path="unused")
        inspect.assert_called_once()
        self.assertTrue(result["mutated"] is False)
        self.assertEqual(result["pending_count"], 1)

    def test_recovers_each_pending_operation(self):
        pending = [{"operation_id": "op-1"}, {"operation_id": "op-2"}]
        with patch.object(recovery, "inspect_activation_operations", return_value=pending):
            with patch.object(recovery, "reconcile_activation", side_effect=[
                {"status": "POINTER_SWITCHED", "active_pointer_changed": True},
                {"status": "POINTER_SWITCHED_RECONCILED", "active_pointer_changed": False},
            ]) as reconcile:
                result = recovery.recover_pending_activations(
                    journal_path="unused", components_root="/unused", now=100)
        self.assertEqual(reconcile.call_count, 2)
        self.assertEqual(result["operations_examined"], 2)
        self.assertEqual(result["summary"]["POINTER_SWITCHED"], 1)
        self.assertEqual(result["summary"]["POINTER_SWITCHED_RECONCILED"], 1)
        self.assertFalse(result["permissions_granted"])
        self.assertFalse(result["services_started"])

    def test_failure_is_reported_without_claiming_pointer_change(self):
        with patch.object(recovery, "inspect_activation_operations",
                          return_value=[{"operation_id": "op-bad"}]):
            with patch.object(recovery, "reconcile_activation",
                              side_effect=recovery.ActivationSwitchError("unexpected pointer")):
                result = recovery.recover_pending_activations(
                    journal_path="unused", components_root="/unused", now=100)
        self.assertEqual(result["results"][0]["status"], "RECOVERY_REQUIRED")
        self.assertFalse(result["results"][0]["active_pointer_changed"])
        self.assertEqual(result["operations_examined"], 1)

    def test_empty_journal_is_successful_noop(self):
        with patch.object(recovery, "inspect_activation_operations", return_value=[]):
            result = recovery.recover_pending_activations(
                journal_path="unused", components_root="/unused", now=100)
        self.assertEqual(result["operations_examined"], 0)
        self.assertEqual(result["summary"], {})


if __name__ == "__main__":
    unittest.main()
