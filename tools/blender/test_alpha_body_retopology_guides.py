"""Pure tests for provisional ALPHA body retopology guide geometry."""
import math
import unittest

from build_alpha_body_retopology_guides import GUIDES, ring_points

class RetopologyGuideTests(unittest.TestCase):
    def test_all_required_body_regions_have_guides(self):
        labels = {item[0] for item in GUIDES}
        for required in ("torso_ribcage", "torso_waist", "pelvis_hip",
                         "shoulder_L", "shoulder_R", "elbow_L", "elbow_R",
                         "wrist_L", "wrist_R", "hip_L", "hip_R",
                         "knee_L", "knee_R", "ankle_L", "ankle_R"):
            self.assertIn(required, labels)

    def test_horizontal_ring_keeps_z_constant(self):
        points = ring_points((1, 2, 3), (2, 1), "horizontal", 16)
        self.assertEqual(len(points), 16)
        self.assertTrue(all(p[2] == 3 for p in points))

    def test_vertical_ring_keeps_x_constant(self):
        points = ring_points((1, 2, 3), (2, 1), "vertical_x", 16)
        self.assertEqual(len(points), 16)
        self.assertTrue(all(p[0] == 1 for p in points))

    def test_ring_is_closed_by_cyclic_curve_contract(self):
        points = ring_points((0, 0, 0), (1, 1), "horizontal", 32)
        self.assertAlmostEqual(points[0][0], points[-1][0], delta=0.03)
        self.assertAlmostEqual(points[0][1], points[-1][1], delta=0.20)

    def test_invalid_radius_rejected(self):
        with self.assertRaises(ValueError):
            ring_points((0, 0, 0), (1, 0), "horizontal")

    def test_invalid_plane_rejected(self):
        with self.assertRaises(ValueError):
            ring_points((0, 0, 0), (1, 1), "diagonal")

    def test_non_finite_coordinate_rejected(self):
        with self.assertRaises(ValueError):
            ring_points((0, 0, math.nan), (1, 1), "horizontal")

if __name__ == "__main__":
    unittest.main()
