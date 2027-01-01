"""Tests for read-only pelvis/thigh boundary correspondence helpers."""
import unittest
from inspect_alpha_pelvis_boundary_correspondence import ordered_cycle, vector_metrics, choose_loop


class BoundaryCorrespondenceTests(unittest.TestCase):
    def test_orders_simple_cycle(self):
        order = ordered_cycle([(0, 1), (1, 2), (2, 3), (3, 0)])
        self.assertEqual(len(order), 4)
        self.assertEqual(set(order), {0, 1, 2, 3})

    def test_rejects_open_boundary_chain(self):
        with self.assertRaises(ValueError):
            ordered_cycle([(0, 1), (1, 2), (2, 3)])

    def test_rejects_branching_boundary(self):
        with self.assertRaises(ValueError):
            ordered_cycle([(0, 1), (1, 2), (1, 3), (3, 0)])

    def test_metrics_report_world_perimeter_and_centroid(self):
        r = vector_metrics([(0,0,0),(2,0,0),(2,1,0),(0,1,0)])
        self.assertAlmostEqual(r["perimeter_world"], 6.0)
        self.assertEqual(r["centroid_world"], [1.0, 0.5, 0.0])
        self.assertAlmostEqual(r["mean_edge_length_world"], 1.5)

    def test_selects_lowest_and_highest_loop(self):
        loops = [
            {"metrics": {"centroid_world": [0,0,1]}},
            {"metrics": {"centroid_world": [0,0,3]}},
        ]
        self.assertIs(choose_loop(loops, "lowest"), loops[0])
        self.assertIs(choose_loop(loops, "highest"), loops[1])


if __name__ == "__main__":
    unittest.main()
