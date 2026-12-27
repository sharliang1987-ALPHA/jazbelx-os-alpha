#!/usr/bin/env python3
"""Tests for non-executing dependency inventory."""
import hashlib
from pathlib import Path
import sys
import unittest
ROOT=Path(__file__).resolve().parents[1]
AGENT=ROOT/"alpha-layer/config/includes.chroot/usr/lib/alpha/agent"
sys.path.insert(0,str(AGENT))
from alpha.dependency_inspector import inspect_python_dependencies

class DependencyInspectorTests(unittest.TestCase):
    def inspect(self, source):
        digest=hashlib.sha256(source.encode("utf-8")).hexdigest()
        return inspect_python_dependencies(source,expected_sha256=digest)

    def test_standard_library_import_is_classified(self):
        report=self.inspect("import json\\nfrom pathlib import Path\\n")
        self.assertIn("json",report.standard_library)
        self.assertIn("pathlib",report.standard_library)
        self.assertEqual(report.external_modules,())

    def test_unknown_import_is_reported_as_external_not_installed(self):
        report=self.inspect("import hypothetical_package\\n")
        self.assertEqual(report.external_modules,("hypothetical_package",))

    def test_dynamic_import_is_flagged(self):
        report=self.inspect("def load(name):\\n    return __import__(name)\\n")
        self.assertTrue(report.dynamic_imports_detected)

    def test_digest_mismatch_fails(self):
        with self.assertRaises(ValueError):
            inspect_python_dependencies("import json\\n",expected_sha256="0"*64)

    def test_invalid_syntax_fails(self):
        with self.assertRaises(ValueError):
            self.inspect("def broken(:\\n pass\\n")

if __name__=="__main__":
    unittest.main()
