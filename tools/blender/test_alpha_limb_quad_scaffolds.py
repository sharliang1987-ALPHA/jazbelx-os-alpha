"""Unit tests for ALPHA provisional limb segment geometry."""
import math
import unittest
from build_alpha_limb_quad_scaffolds import (
    SEGMENTS, LIMB_SEGMENTS, build_segment_geometry, build_all_limb_geometry
)

class LimbScaffoldTests(unittest.TestCase):
    def test_all_eight_segments_are_generated(self):
        geometry = build_all_limb_geometry()
        self.assertEqual(len(geometry), 8)
        self.assertEqual(set(geometry), {item[0] for item in LIMB_SEGMENTS})

    def test_each_segment_has_expected_quad_counts(self):
        for vertices, faces in build_all_limb_geometry().values():
            self.assertEqual(len(vertices), SEGMENTS * 2)
            self.assertEqual(len(faces), SEGMENTS)
            self.assertTrue(all(len(face) == 4 for face in faces))

    def test_vertices_are_finite(self):
        for vertices, _ in build_all_limb_geometry().values():
            self.assertTrue(all(math.isfinite(c) for point in vertices for c in point))

    def test_zero_length_segment_is_rejected(self):
        with self.assertRaises(ValueError):
            build_segment_geometry((0, 0, 0), (0, 0, 0), 1, 1)

    def test_nonpositive_radius_is_rejected(self):
        with self.assertRaises(ValueError):
            build_segment_geometry((0, 0, 0), (0, 0, 1), 0, 1)

    def test_nonfinite_coordinate_is_rejected(self):
        with self.assertRaises(ValueError):
            build_segment_geometry((0, 0, 0), (0, float("nan"), 1), 1, 1)

    def test_invalid_segment_count_is_rejected(self):
        with self.assertRaises(ValueError):
            build_segment_geometry((0, 0, 0), (0, 0, 1), 1, 1, 7)

if __name__ == "__main__":
    unittest.main()
