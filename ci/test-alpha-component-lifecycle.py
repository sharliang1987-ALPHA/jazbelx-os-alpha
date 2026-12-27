#!/usr/bin/env python3
"""Tests for the evidence-gated component lifecycle ledger."""
import shutil
import sys
import tempfile
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
SDK = ROOT / "alpha-layer" / "component-sdk"
sys.path.insert(0, str(SDK))

from alpha_component_factory import prepare_component
from alpha_component_lifecycle import (
    LifecycleError,
    list_lifecycle,
    record_transition,
)


class ComponentLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name)
        self.components = self.base / "components"
        self.components.mkdir()
        self.registry = self.base / "state" / "registry.json"
        self.ledger = self.base / "state" / "lifecycle.json"
        self.result = prepare_component(
            components_root=self.components,
            component_id="org.jazbelx.lifecycle-test",
            name="Lifecycle Test",
            registry_path=self.registry,
        )
        self.identity = {
            "component_id": self.result["component_id"],
            "version": self.result["version"],
            "source_sha256": self.result["source_sha256"],
            "registry_path": self.registry,
            "ledger_path": self.ledger,
        }

    def tearDown(self):
        self.temp.cleanup()

    def transition(self, state, **kwargs):
        return record_transition(target_state=state, **self.identity, **kwargs)

    def test_records_registered_and_build_pending(self):
        first = self.transition("REGISTERED")
        second = self.transition("BUILD_PENDING")
        self.assertEqual(first["previous_state"], None)
        self.assertEqual(second["previous_state"], "REGISTERED")
        self.assertEqual(len(list_lifecycle(self.ledger)), 2)

    def test_rejects_skipping_build_stage(self):
        with self.assertRaises(LifecycleError):
            self.transition("BUILT")

    def test_rejects_built_without_artifact_evidence(self):
        self.transition("REGISTERED")
        self.transition("BUILD_PENDING")
        with self.assertRaises(LifecycleError):
            self.transition("BUILT")

    def test_records_artifact_evidence_by_digest(self):
        self.transition("REGISTERED")
        self.transition("BUILD_PENDING")
        evidence = self.base / "evidence"
        evidence.mkdir()
        (evidence / "artifact.json").write_text('{"sha256":"fixture"}', encoding="utf-8")
        event = self.transition("BUILT", evidence_dir=evidence)
        self.assertEqual(event["state"], "BUILT")
        self.assertEqual(len(event["evidence"]["artifact"]["sha256"]), 64)

    def test_requires_approval_evidence(self):
        self.transition("REGISTERED")
        self.transition("BUILD_PENDING")
        evidence = self.base / "evidence"
        evidence.mkdir()
        (evidence / "artifact.json").write_text("{}", encoding="utf-8")
        self.transition("BUILT", evidence_dir=evidence)
        (evidence / "test_report.json").write_text("{}", encoding="utf-8")
        self.transition("TESTED", evidence_dir=evidence)
        with self.assertRaises(LifecycleError):
            self.transition("APPROVED")

    def test_rejects_changed_source_digest(self):
        wrong = dict(self.identity)
        wrong["source_sha256"] = "0" * 64
        with self.assertRaises(LifecycleError):
            record_transition(target_state="REGISTERED", **wrong)

    def test_rejects_invalid_transition_after_active(self):
        states = ["REGISTERED", "BUILD_PENDING"]
        for state in states:
            self.transition(state)
        evidence = self.base / "evidence"
        evidence.mkdir()
        for state, filename in [
            ("BUILT", "artifact.json"),
            ("TESTED", "test_report.json"),
            ("APPROVED", "approval_record.json"),
            ("INTEGRATED", "integration_record.json"),
            ("ACTIVE", "activation_record.json"),
        ]:
            (evidence / filename).write_text("{}", encoding="utf-8")
            self.transition(state, evidence_dir=evidence)
        with self.assertRaises(LifecycleError):
            self.transition("TESTED", evidence_dir=evidence)

    def test_rejects_corrupt_ledger(self):
        self.ledger.parent.mkdir(parents=True, exist_ok=True)
        self.ledger.write_text("{bad", encoding="utf-8")
        with self.assertRaises(LifecycleError):
            list_lifecycle(self.ledger)


if __name__ == "__main__":
    unittest.main()
