#!/usr/bin/env python3
"""Static contract checks for API and service wiring of persistent capabilities."""
import ast
from pathlib import Path
import unittest
ROOT=Path(__file__).resolve().parents[1]
MAIN=ROOT/"alpha-layer/config/includes.chroot/usr/lib/alpha/agent/alpha/main.py"
SERVICE=ROOT/"alpha-layer/config/includes.chroot/usr/lib/alpha/agent_service.py"

class CapabilityApiContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source=MAIN.read_text(encoding="utf-8")
        cls.tree=ast.parse(cls.source)
        cls.functions={node.name:node for node in ast.walk(cls.tree) if isinstance(node,(ast.FunctionDef,ast.AsyncFunctionDef))}

    def test_lifespan_initializes_persistent_store(self):
        lifespan=self.functions["lifespan"]
        text=ast.get_source_segment(self.source,lifespan)
        self.assertIn("PersistentCapabilityRegistry(settings.capability_database_path)",text)

    def test_proposal_endpoint_requires_owner_and_persists(self):
        endpoint=self.functions["propose_capability"]
        text=ast.get_source_segment(self.source,endpoint)
        self.assertIn("Depends(require_owner)",text)
        self.assertIn("store.propose(request.manifest",text)
        self.assertIn("permissions_granted",text)
        self.assertIn("executable",text)

    def test_registered_listing_is_owner_scoped(self):
        endpoint=self.functions["list_registered_capabilities"]
        text=ast.get_source_segment(self.source,endpoint)
        self.assertIn("Depends(require_owner)",text)
        self.assertIn("store.snapshot()",text)

    def test_proposal_does_not_call_approval_or_execution(self):
        endpoint=self.functions["propose_capability"]
        calls={node.func.attr for node in ast.walk(endpoint) if isinstance(node,ast.Call) and isinstance(node.func,ast.Attribute)}
        self.assertNotIn("record_review",calls)
        self.assertNotIn("mark_available",calls)
        self.assertNotIn("approve",calls)
        self.assertNotIn("run_once",calls)

    def test_user_service_sets_absolute_capability_database_path(self):
        source=SERVICE.read_text(encoding="utf-8")
        self.assertIn('"ALPHA_CAPABILITY_DATABASE_PATH": str(DATA_DIR / "capabilities.sqlite3")',source)

    def test_static_validation_endpoint_is_owner_scoped_and_non_executing(self):
        endpoint=self.functions["validate_capability_static"]
        text=ast.get_source_segment(self.source,endpoint)
        self.assertIn("Depends(require_owner)",text)
        self.assertIn("validate_python_source(",text)
        self.assertIn('"sandbox_executed": False',text)
        self.assertIn('"validation_state_changed": False',text)
    def test_dependency_inspection_endpoint_is_authenticated_and_non_installing(self):
        endpoint=self.functions["inspect_capability_dependencies"]
        text=ast.get_source_segment(self.source,endpoint)
        self.assertIn("Depends(require_owner)",text)
        self.assertIn("inspect_python_dependencies(",text)
        self.assertIn('"dependencies_installed": False',text)
    def test_lockfile_validation_is_authenticated_and_non_installing(self):
        endpoint=self.functions["validate_capability_lockfile"]
        text=ast.get_source_segment(self.source,endpoint)
        self.assertIn("Depends(require_owner)",text)
        self.assertIn("validate_dependency_lock(",text)
        self.assertIn('"dependencies_installed": False',text)
        self.assertIn("artifact_acquisition_and_hash_verification",text)
    def test_static_catalog_endpoint_is_preserved(self):
        endpoint=self.functions["list_capabilities"]
        text=ast.get_source_segment(self.source,endpoint)
        self.assertIn("capability_catalog()",text)

if __name__=="__main__":
    unittest.main()
