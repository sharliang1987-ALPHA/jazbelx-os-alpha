import os
import sys
import tempfile
import unittest
from pathlib import Path

AGENT_ROOT = Path(__file__).resolve().parents[1] / "alpha-layer/config/includes.chroot/usr/lib/alpha/agent"
sys.path.insert(0, str(AGENT_ROOT))

from alpha_memory_gateway import AlphaMemoryGateway, MemoryGatewayError
from alpha_memory_identity import AuthenticatedPrincipal
from alpha_memory_registry import AuthorizationRegistry

class FakeAdapter:
    def __init__(self, result=None):
        self.result = [] if result is None else result
        self.calls = []
    def call(self, action, **payload):
        self.calls.append((action, payload))
        return self.result

class GatewayTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.registry = AuthorizationRegistry(os.path.join(self.tmp.name, "acl.sqlite3"))
        self.registry.create_project(project_id="personal", project_ref="personal", owner_principal_id="a"*64)
        self.adapter = FakeAdapter([{"record_id":"r1"}])
        self.gateway = AlphaMemoryGateway(registry=self.registry, adapter=self.adapter)
        self.principal = AuthenticatedPrincipal(subject="a"*64, issuer="alpha-agent-single-owner",
                                                authn_method="bearer", authenticated_at=1000)
    def tearDown(self):
        self.tmp.cleanup()
    def test_owner_can_search_fixed_project(self):
        result = self.gateway.search(principal=self.principal,
                                     payload={"project_ref":"personal","query":"alpha","limit":3})
        self.assertEqual(result, [{"record_id":"r1"}])
        self.assertEqual(self.adapter.calls[0], ("search", {"project_id":"personal","query":"alpha","limit":3}))
    def test_identity_override_rejected(self):
        with self.assertRaises(MemoryGatewayError):
            self.gateway.search(principal=self.principal,
                                payload={"project_ref":"personal","query":"alpha","limit":3,"principal_id":"b"*64})
        self.assertEqual(self.adapter.calls, [])
    def test_other_owner_denied(self):
        other = AuthenticatedPrincipal(subject="b"*64, issuer="alpha-agent-single-owner",
                                       authn_method="bearer", authenticated_at=1000)
        with self.assertRaises(MemoryGatewayError):
            self.gateway.search(principal=other, payload={"project_ref":"personal","query":"alpha","limit":3})
        self.assertEqual(self.adapter.calls, [])
    def test_mutations_not_exposed(self):
        self.assertFalse(hasattr(self.gateway, "save"))
        self.assertFalse(hasattr(self.gateway, "delete"))

if __name__ == "__main__":
    unittest.main(verbosity=2)
