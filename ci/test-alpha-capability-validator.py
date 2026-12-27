#!/usr/bin/env python3
"""Tests for bounded static capability source inspection."""
import hashlib
from pathlib import Path
import sys
import unittest
ROOT=Path(__file__).resolve().parents[1]
AGENT=ROOT/"alpha-layer/config/includes.chroot/usr/lib/alpha/agent"
sys.path.insert(0,str(AGENT))
from alpha.capability_validator import validate_python_source

class CapabilityValidatorTests(unittest.TestCase):
    def inspect(self, source):
        digest=hashlib.sha256(source.encode("utf-8")).hexdigest()
        return validate_python_source(source,expected_sha256=digest)

    def test_safe_small_python_source_passes_static_scan_only(self):
        report=self.inspect("import math\\ndef area(r):\\n    return math.pi * r * r\\n")
        self.assertTrue(report.passed)
        self.assertEqual(dict(report.checks)["sandbox"],"not_performed")
        self.assertEqual(report.language,"python")

    def test_forbidden_import_is_reported(self):
        report=self.inspect("import os\\ndef run():\\n    return 1\\n")
        self.assertFalse(report.passed)
        self.assertTrue(any(item.startswith("import_not_allowed:os") for item in report.findings))

    def test_dynamic_execution_is_reported(self):
        report=self.inspect("def run(value):\\n    return eval(value)\\n")
        self.assertFalse(report.passed)
        self.assertIn("forbidden_call:eval",report.findings)

    def test_syntax_error_fails(self):
        report=self.inspect("def broken(:\\n    pass\\n")
        self.assertFalse(report.passed)
        self.assertTrue(any(item.startswith("syntax_error:") for item in report.findings))

    def test_digest_mismatch_is_rejected(self):
        with self.assertRaises(ValueError):
            validate_python_source("x = 1\\n",expected_sha256="0"*64)

    def test_source_size_is_bounded(self):
        source="x = 1\\n" * 50000
        digest=hashlib.sha256(source.encode()).hexdigest()
        with self.assertRaises(ValueError):
            validate_python_source(source,expected_sha256=digest)

if __name__=="__main__":
    unittest.main()
