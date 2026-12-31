import unittest
from validate_alpha_head_topology import analyze_topology

class HeadTopologyPreflightTests(unittest.TestCase):
    def test_closed_single_component_mesh_passes_integrity(self):
        result = analyze_topology(4, [2, 2, 2, 2, 2, 2], 4, 1)
        self.assertEqual(result["status"], "PASS")
        self.assertTrue(result["closed_surface"])

    def test_boundary_edges_are_reported_without_calling_them_invalid(self):
        result = analyze_topology(4, [1, 1, 2, 2, 2], 2, 1)
        self.assertEqual(result["status"], "PASS")
        self.assertEqual(result["boundary_edge_count"], 2)
        self.assertFalse(result["closed_surface"])

    def test_nonmanifold_and_wire_edges_fail(self):
        result = analyze_topology(4, [0, 3, 2], 2, 1)
        self.assertEqual(result["status"], "FAIL")
        self.assertIn("wire_edges_present", result["errors"])
        self.assertIn("nonmanifold_edges_present", result["errors"])

    def test_disconnected_components_fail(self):
        result = analyze_topology(8, [2, 2, 2], 2, 2)
        self.assertIn("head_mesh_not_single_connected_component", result["errors"])

    def test_empty_mesh_fails(self):
        result = analyze_topology(0, [], 0, 0)
        self.assertIn("empty_mesh", result["errors"])

if __name__ == "__main__":
    unittest.main()
