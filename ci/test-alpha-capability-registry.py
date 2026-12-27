#!/usr/bin/env python3
"""Tests for metadata-only ALPHA capability registration."""
from __future__ import annotations

import importlib.util
from pathlib import Path
import sys
import unittest

SOURCE = Path(__file__).resolve().parents[1] / (
    "alpha-layer/config/includes.chroot/usr/lib/alpha/agent/alpha/capability_registry.py"
)
SPEC = importlib.util.spec_from_file_location("alpha_capability_registry", SOURCE)
MODULE = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = MODULE
SPEC.loader.exec_module(MODULE)


def manifest(**overrides):
    value = {
        "id": "image.render",
        "name": "Image rendering",
        "category": "multimodal",
        "version": "1.0.0",
        "description": "Render a project image from an approved brief.",
        "inputs": {"prompt": "string"},
        "effects": ["read"],
        "source_digest": "a" * 64,
    }
    value.update(overrides)
    return value


class CapabilityRegistryTests(unittest.TestCase):
    def setUp(self):
        self.registry = MODULE.CapabilityRegistry()

    def test_new_capability_is_only_proposed_and_not_executable(self):
        result = self.registry.propose(manifest(), raw_size=300)
        self.assertEqual(result["state"], "proposed")
        self.assertFalse(result["permissions_granted"])
        self.assertFalse(result["executable"])

    def test_duplicate_id_is_rejected(self):
        self.registry.propose(manifest(), raw_size=300)
        with self.assertRaises(MODULE.RegistryError):
            self.registry.propose(manifest(), raw_size=300)

    def test_unknown_fields_fail_closed(self):
        with self.assertRaises(MODULE.RegistryError):
            self.registry.propose(manifest(unreviewed_permission="root"), raw_size=300)

    def test_invalid_semver_is_rejected(self):
        with self.assertRaises(MODULE.RegistryError):
            self.registry.propose(manifest(version="latest"), raw_size=300)

    def test_unknown_effect_is_rejected(self):
        with self.assertRaises(MODULE.RegistryError):
            self.registry.propose(manifest(effects=["root"]), raw_size=300)

    def test_input_schema_is_bounded_and_typed(self):
        with self.assertRaises(MODULE.RegistryError):
            self.registry.propose(manifest(inputs={"command": "shell"}), raw_size=300)
        too_many = {f"field{i}": "string" for i in range(33)}
        with self.assertRaises(MODULE.RegistryError):
            self.registry.propose(manifest(inputs=too_many), raw_size=300)

    def test_manifest_size_is_bounded(self):
        for size in (0, 16 * 1024 + 1):
            with self.subTest(size=size), self.assertRaises(MODULE.RegistryError):
                self.registry.propose(manifest(), raw_size=size)

    def test_snapshot_is_stable_and_sorted(self):
        self.registry.propose(manifest(id="zeta.action"), raw_size=300)
        self.registry.propose(manifest(id="alpha.action"), raw_size=300)
        ids = [item.capability_id for item in self.registry.snapshot()]
        self.assertEqual(ids, ["alpha.action", "zeta.action"])


if __name__ == "__main__":
    unittest.main()
