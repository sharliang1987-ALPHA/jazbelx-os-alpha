import sys
from pathlib import Path
AGENT_ROOT = Path(__file__).resolve().parents[1] / "alpha-layer/config/includes.chroot/usr/lib/alpha/agent"
sys.path.insert(0, str(AGENT_ROOT))

import os
import tempfile
import unittest
import time

from alpha_memory_gateway import AlphaMemoryGateway, MemoryGatewayError
from alpha_memory_identity import AuthenticatedPrincipal
from alpha_memory_registry import AuthorizationRegistry


class FakeAdapter:
    def __init__(self, result=None, error=None):
        self.result = [] if result is None else result
        self.error = error
        self.calls = []

    def call(self, action, **payload):
        self.calls.append((action, payload))
        if self.error:
            raise self.error
        return self.result


class GatewayTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.registry = AuthorizationRegistry(os.path.join(self.tmp.name, "acl.sqlite3"))
        self.registry.create_project(project_id="canonical-1", project_ref="opaque-ref",
                                     owner_principal_id="a" * 64)
        self.adapter = FakeAdapter([{"record_id": "r1"}])
        self.gateway = AlphaMemoryGateway(registry=self.registry, adapter=self.adapter)
        self.principal = AuthenticatedPrincipal(
            subject="a" * 64, issuer="alpha-agent-single-owner",
            authn_method="bearer", authenticated_at=1000
        )
        self.payload = {"project_ref": "opaque-ref", "query": "alpha", "limit": 3}

    def tearDown(self):
        self.tmp.cleanup()

    def test_authorized_search_uses_canonical_project_id(self):
        result = self.gateway.search(principal=self.principal, payload=self.payload)
        self.assertEqual(result, [{"record_id": "r1"}])
        action, args = self.adapter.calls[0]
        self.assertEqual(action, "search")
        self.assertEqual(args, {"project_id": "canonical-1", "query": "alpha", "limit": 3})

    def test_untrusted_identity_override_rejected_before_adapter(self):
        payload = dict(self.payload, principal_id="b" * 64)
        with self.assertRaises(MemoryGatewayError) as caught:
            self.gateway.search(principal=self.principal, payload=payload)
        self.assertEqual(caught.exception.code, "INVALID_REQUEST")
        self.assertEqual(self.adapter.calls, [])

    def test_wrong_project_reference_denied(self):
        payload = dict(self.payload, project_ref="guessed")
        with self.assertRaises(MemoryGatewayError) as caught:
            self.gateway.search(principal=self.principal, payload=payload)
        self.assertEqual(caught.exception.code, "ACCESS_DENIED")
        self.assertEqual(self.adapter.calls, [])

    def test_unregistered_principal_denied(self):
        other = AuthenticatedPrincipal(
            subject="b" * 64, issuer="alpha-agent-single-owner",
            authn_method="bearer", authenticated_at=1000
        )
        with self.assertRaises(MemoryGatewayError):
            self.gateway.search(principal=other, payload=self.payload)
        self.assertEqual(self.adapter.calls, [])

    def test_expired_identity_denied(self):
        expired = AuthenticatedPrincipal(
            subject="a" * 64, issuer="alpha-agent-single-owner",
            authn_method="bearer", authenticated_at=1000, expires_at=1000
        )
        with self.assertRaises(MemoryGatewayError) as caught:
            self.gateway.search(principal=expired, payload=self.payload)
        self.assertEqual(caught.exception.code, "AUTHENTICATION_REQUIRED")
        self.assertEqual(self.adapter.calls, [])

    def test_model_cannot_supply_principal_object(self):
        with self.assertRaises(MemoryGatewayError):
            self.gateway.search(principal={"subject": "a" * 64}, payload=self.payload)
        self.assertEqual(self.adapter.calls, [])

    def _last_search_audit_outcome(self):
        import sqlite3
        with sqlite3.connect(self.registry.database_path) as db:
            row = db.execute(
                "SELECT outcome FROM authorization_audit WHERE action='search' "
                "ORDER BY event_id DESC LIMIT 1"
            ).fetchone()
        return row[0] if row else None

    def test_denied_search_audit_survives_gateway_exception(self):
        payload = dict(self.payload, project_ref="guessed")
        with self.assertRaises(MemoryGatewayError):
            self.gateway.search(principal=self.principal, payload=payload)
        self.assertEqual(self._last_search_audit_outcome(), "ACCESS_DENIED")

    def test_adapter_failure_audit_survives_gateway_exception(self):
        self.adapter.error = RuntimeError("engine unavailable")
        with self.assertRaises(MemoryGatewayError) as caught:
            self.gateway.search(principal=self.principal, payload=self.payload)
        self.assertEqual(caught.exception.code, "MEMORY_UNAVAILABLE")
        self.assertEqual(self._last_search_audit_outcome(), "ALLOW")

    def test_invalid_limit_rejected(self):
        with self.assertRaises(MemoryGatewayError):
            self.gateway.search(principal=self.principal,
                                payload=dict(self.payload, limit=True))
        self.assertEqual(self.adapter.calls, [])

    def test_revocation_during_adapter_dispatch_discards_results(self):
        self.registry.grant_member(project_id="canonical-1", principal_id="b" * 64, role="reader")
        reader = AuthenticatedPrincipal(
            subject="b" * 64, issuer="alpha-agent-single-owner",
            authn_method="bearer", authenticated_at=1000
        )
        class RevokingAdapter:
            def call(inner_self, action, **payload):
                self.registry.change_member(
                    project_id="canonical-1", principal_id="b" * 64, status="revoked")
                return [{"record_id": "must-not-escape"}]
        gateway = AlphaMemoryGateway(registry=self.registry, adapter=RevokingAdapter())
        with self.assertRaises(MemoryGatewayError) as caught:
            gateway.search(principal=reader, payload=self.payload)
        self.assertEqual(caught.exception.code, "AUTHORIZATION_REVOKED")
        self.assertEqual(self._last_search_audit_outcome(), "AUTHORIZATION_REVOKED")

    def test_project_disable_during_adapter_dispatch_discards_results(self):
        class DisablingAdapter:
            def call(inner_self, action, **payload):
                self.registry.set_project_status(project_id="canonical-1", status="disabled")
                return [{"record_id": "must-not-escape"}]
        gateway = AlphaMemoryGateway(registry=self.registry, adapter=DisablingAdapter())
        with self.assertRaises(MemoryGatewayError) as caught:
            gateway.search(principal=self.principal, payload=self.payload)
        self.assertEqual(caught.exception.code, "AUTHORIZATION_REVOKED")
        self.assertEqual(self._last_search_audit_outcome(), "AUTHORIZATION_REVOKED")

    def test_session_revoked_during_dispatch_discards_results(self):
        now = int(time.time())
        session_principal = AuthenticatedPrincipal(
            subject="a" * 64, issuer="alpha-agent-single-owner",
            authn_method="session", authenticated_at=now,
            expires_at=now + 300, session_id="session-123",
            session_epoch=1, audience="alpha-agent-api",
        )
        class RevokedSessionStore:
            def validate_session_lease(inner_self, **lease):
                self.assertEqual(lease["session_id"], "session-123")
                return False
        gateway = AlphaMemoryGateway(
            registry=self.registry, adapter=self.adapter,
            session_store=RevokedSessionStore(),
        )
        with self.assertRaises(MemoryGatewayError) as caught:
            gateway.search(principal=session_principal, payload=self.payload)
        self.assertEqual(caught.exception.code, "SESSION_REVOKED")
        self.assertEqual(len(self.adapter.calls), 1)

    def test_session_authentication_requires_lease_metadata(self):
        now = int(time.time())
        incomplete = AuthenticatedPrincipal(
            subject="a" * 64, issuer="alpha-agent-single-owner",
            authn_method="session", authenticated_at=now,
            expires_at=now + 300,
        )
        with self.assertRaises(MemoryGatewayError) as caught:
            self.gateway.search(principal=incomplete, payload=self.payload)
        self.assertEqual(caught.exception.code, "AUTHENTICATION_REQUIRED")
        self.assertEqual(self.adapter.calls, [])

    def test_session_authentication_without_store_fails_closed(self):
        now = int(time.time())
        principal = AuthenticatedPrincipal(
            subject="a" * 64, issuer="alpha-agent-single-owner",
            authn_method="session", authenticated_at=now,
            expires_at=now + 300, session_id="session-123",
            session_epoch=1, audience="alpha-agent-api",
        )
        with self.assertRaises(MemoryGatewayError) as caught:
            self.gateway.search(principal=principal, payload=self.payload)
        self.assertEqual(caught.exception.code, "AUTHENTICATION_REQUIRED")
        self.assertEqual(self.adapter.calls, [])

    def test_mutation_action_is_not_exposed(self):
        self.assertFalse(hasattr(self.gateway, "save"))
        self.assertFalse(hasattr(self.gateway, "delete"))

    def test_missing_registry_project_denied(self):
        with self.assertRaises(MemoryGatewayError):
            self.gateway.search(principal=self.principal,
                                payload=dict(self.payload, project_ref="not-found"))
        self.assertEqual(self.adapter.calls, [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
