#!/usr/bin/env python3
"""Tests for ALPHA risk-based action evaluation."""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
import unittest

SOURCE = Path(__file__).resolve().parents[1] / (
    "alpha-layer/config/includes.chroot/usr/lib/alpha/agent/alpha/action_policy.py"
)
SPEC = importlib.util.spec_from_file_location("alpha_action_policy", SOURCE)
MODULE = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = MODULE
SPEC.loader.exec_module(MODULE)


class ActionPolicyTests(unittest.TestCase):
    def setUp(self):
        self.grant = MODULE.Grant(
            principal_id="owner-1",
            capability_id="workspace.read",
            operations=("read",),
            resource_prefix="/projects/alpha",
            expires_at=2000,
        )

    def request(self, **overrides):
        values = dict(
            capability_id="workspace.read",
            operation="read",
            resource="/projects/alpha/README.md",
        )
        values.update(overrides)
        return MODULE.ActionRequest(**values)

    def test_routine_action_inside_active_grant_is_autonomous(self):
        result = MODULE.evaluate_action(
            self.request(), principal_id="owner-1",
            grant=self.grant, now=1000,
        )
        self.assertEqual(result.risk, MODULE.Risk.ROUTINE)
        self.assertEqual(result.decision, MODULE.Decision.ALLOW_WITHIN_GRANT)

    def test_routine_action_outside_grant_requests_permission(self):
        result = MODULE.evaluate_action(
            self.request(resource="/projects/other/README.md"),
            principal_id="owner-1", grant=self.grant, now=1000,
        )
        self.assertEqual(result.decision, MODULE.Decision.PERMISSION_REQUIRED)

    def test_revoked_or_expired_grant_never_authorizes(self):
        revoked = MODULE.Grant(**{**self.grant.__dict__, "revoked": True})
        expired = MODULE.Grant(**{**self.grant.__dict__, "expires_at": 999})
        for grant in (revoked, expired):
            with self.subTest(grant=grant):
                result = MODULE.evaluate_action(
                    self.request(), principal_id="owner-1",
                    grant=grant, now=1000,
                )
                self.assertNotEqual(result.decision, MODULE.Decision.ALLOW_WITHIN_GRANT)

    def test_sensitive_action_requires_separate_permission(self):
        result = MODULE.evaluate_action(
            self.request(operation="install"),
            principal_id="owner-1", grant=self.grant, now=1000,
        )
        self.assertEqual(result.risk, MODULE.Risk.SENSITIVE)
        self.assertEqual(result.decision, MODULE.Decision.PERMISSION_REQUIRED)

    def test_high_impact_action_requires_exact_confirmation(self):
        result = MODULE.evaluate_action(
            self.request(operation="publish", affects_third_parties=True),
            principal_id="owner-1", grant=self.grant, now=1000,
        )
        self.assertEqual(result.risk, MODULE.Risk.HIGH_IMPACT)
        self.assertEqual(result.decision, MODULE.Decision.EXPLICIT_CONFIRMATION_REQUIRED)

    def test_exact_confirmation_does_not_bypass_separate_permission(self):
        result = MODULE.evaluate_action(
            self.request(operation="payment"),
            principal_id="owner-1", grant=self.grant, now=1000,
            exact_confirmation=True,
        )
        self.assertEqual(result.decision, MODULE.Decision.PERMISSION_REQUIRED)

    def test_security_boundary_change_is_denied(self):
        result = MODULE.evaluate_action(
            self.request(changes_security_boundary=True),
            principal_id="owner-1", grant=self.grant, now=1000,
        )
        self.assertEqual(result.decision, MODULE.Decision.DENY)

    def test_malformed_request_fails_closed(self):
        result = MODULE.evaluate_action(
            self.request(resource="../outside"),
            principal_id="owner-1", grant=self.grant, now=1000,
        )
        self.assertNotEqual(result.decision, MODULE.Decision.ALLOW_WITHIN_GRANT)


if __name__ == "__main__":
    unittest.main()
