import unittest
from validate_alpha_body_topology import validate_topology_counts

class BodyTopologyPreflightTests(unittest.TestCase):
    def test_closed_connected_all_quad_mesh_passes(self):
        result = validate_topology_counts(8, 12, 6, 0, 0, 0, 1, 6, 0, 0)
        self.assertEqual(result["status"], "PASS_STRUCTURAL_QUAD_PREFLIGHT")

    def test_boundary_edges_fail(self):
        result = validate_topology_counts(8, 12, 6, 4, 0, 0, 1, 6, 0, 0)
        self.assertEqual(result["status"], "FAIL_STRUCTURAL_PREFLIGHT")

    def test_nonmanifold_edges_fail(self):
        result = validate_topology_counts(8, 12, 6, 0, 0, 1, 1, 6, 0, 0)
        self.assertEqual(result["status"], "FAIL_STRUCTURAL_PREFLIGHT")

    def test_disconnected_mesh_fails(self):
        result = validate_topology_counts(16, 24, 12, 0, 0, 0, 2, 12, 0, 0)
        self.assertEqual(result["status"], "FAIL_STRUCTURAL_PREFLIGHT")

    def test_triangles_and_ngons_fail_all_quad_gate(self):
        result = validate_topology_counts(8, 12, 6, 0, 0, 0, 1, 4, 1, 1)
        self.assertEqual(result["status"], "FAIL_STRUCTURAL_PREFLIGHT")

    def test_empty_mesh_fails(self):
        result = validate_topology_counts(0, 0, 0, 0, 0, 0, 0, 0, 0, 0)
        self.assertEqual(result["status"], "FAIL_EMPTY_MESH")

    def test_negative_counts_rejected(self):
        with self.assertRaises(ValueError):
            validate_topology_counts(-1, 0, 0, 0, 0, 0, 0, 0, 0, 0)

if __name__ == "__main__":
    unittest.main()
