"""Unit tests for read-only ALPHA pelvis boundary graph analysis."""
import unittest
from inspect_alpha_pelvis_bifurcation_topology import analyze_boundary_graph

class PelvisBoundaryGraphTests(unittest.TestCase):
    def test_single_cycle(self):
        result = analyze_boundary_graph([(0, 1), (1, 2), (2, 3), (3, 0)])
        self.assertEqual(len(result), 1)
        self.assertTrue(result[0]["is_simple_cycle"])
        self.assertEqual(result[0]["vertex_count"], 4)

    def test_three_scaffold_cycles_remain_separate(self):
        edges = []
        for offset, size in ((0, 32), (100, 24), (200, 24)):
            edges.extend((offset + i, offset + ((i + 1) % size)) for i in range(size))
        result = analyze_boundary_graph(edges)
        self.assertEqual(sorted(item["vertex_count"] for item in result), [24, 24, 32])
        self.assertTrue(all(item["is_simple_cycle"] for item in result))

    def test_rejects_open_chain_as_cycle(self):
        result = analyze_boundary_graph([(0, 1), (1, 2), (2, 3)])
        self.assertFalse(result[0]["is_simple_cycle"])
        self.assertFalse(result[0]["all_degree_two"])

    def test_detects_branch_vertex(self):
        result = analyze_boundary_graph([(0, 1), (1, 2), (1, 3), (3, 0)])
        self.assertFalse(result[0]["is_simple_cycle"])

    def test_detects_disconnected_components(self):
        result = analyze_boundary_graph([(0, 1), (1, 2), (2, 0), (8, 9), (9, 10), (10, 8)])
        self.assertEqual(len(result), 2)
        self.assertTrue(all(item["is_simple_cycle"] for item in result))

    def test_rejects_self_loop(self):
        with self.assertRaises(ValueError):
            analyze_boundary_graph([(1, 1)])

if __name__ == "__main__":
    unittest.main()
