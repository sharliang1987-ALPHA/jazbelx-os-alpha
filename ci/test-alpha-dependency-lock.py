#!/usr/bin/env python3
"""Tests for strict offline dependency lockfile validation."""
import hashlib
import json
from pathlib import Path
import sys
import unittest
ROOT=Path(__file__).resolve().parents[1]
AGENT=ROOT/"alpha-layer/config/includes.chroot/usr/lib/alpha/agent"
sys.path.insert(0,str(AGENT))
from alpha.dependency_lock import validate_dependency_lock, DependencyLockError

class DependencyLockTests(unittest.TestCase):
    def package(self, **changes):
        item={"name":"example-lib","version":"1.2.3","wheel":"example_lib-1.2.3-py3-none-any.whl","sha256":["a"*64],"license":"MIT","source":"pypi.org"}
        item.update(changes)
        return item

    def lock(self, packages=None, **changes):
        data={"schema_version":1,"python":"3.13","packages":packages if packages is not None else [self.package()]}
        data.update(changes)
        return json.dumps(data).encode()

    def test_exact_pinned_package_is_accepted(self):
        result=validate_dependency_lock(self.lock())
        self.assertEqual(result.packages[0].normalized_name,"example-lib")
        self.assertEqual(result.packages[0].version,"1.2.3")
        self.assertEqual(len(result.lock_sha256),64)

    def test_wheel_name_and_version_must_match_lock_entry(self):
        with self.assertRaises(DependencyLockError):
            validate_dependency_lock(self.lock([self.package(wheel="different-9.9.9-py3-none-any.whl")]))

    def test_all_artifact_hashes_are_retained(self):
        hashes=["a"*64,"b"*64]
        result=validate_dependency_lock(self.lock([self.package(sha256=hashes)]))
        self.assertEqual(result.packages[0].sha256s,tuple(hashes))
    def test_duplicate_normalized_names_are_rejected(self):
        with self.assertRaises(DependencyLockError):
            validate_dependency_lock(self.lock([self.package(name="example_lib"),self.package(name="example.lib")]))

    def test_floating_version_is_rejected(self):
        with self.assertRaises(DependencyLockError):
            validate_dependency_lock(self.lock([self.package(version=">=1.0")]))

    def test_unapproved_source_is_rejected(self):
        with self.assertRaises(DependencyLockError):
            validate_dependency_lock(self.lock([self.package(source="https://example.invalid/pkg.whl")]))

    def test_invalid_wheel_path_is_rejected(self):
        with self.assertRaises(DependencyLockError):
            validate_dependency_lock(self.lock([self.package(wheel="../payload.whl")]))

    def test_invalid_hash_is_rejected(self):
        with self.assertRaises(DependencyLockError):
            validate_dependency_lock(self.lock([self.package(sha256=["not-a-hash"])]))

    def test_unknown_fields_are_rejected(self):
        with self.assertRaises(DependencyLockError):
            validate_dependency_lock(self.lock(unexpected=True))

    def test_invalid_json_is_rejected(self):
        with self.assertRaises(DependencyLockError):
            validate_dependency_lock(b"{broken")

if __name__=="__main__":
    unittest.main()
