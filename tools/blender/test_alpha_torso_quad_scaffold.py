import unittest
from build_alpha_torso_quad_scaffold import (
    RINGS, SEGMENTS, validate_rings, build_vertices_faces
)

class TorsoQuadScaffoldTests(unittest.TestCase):
    def test_default_rings_are_valid(self):
        self.assertTrue(validate_rings())

    def test_mesh_has_expected_vertex_and_quad_counts(self):
        vertices, faces = build_vertices_faces()
        self.assertEqual(len(vertices), len(RINGS) * SEGMENTS)
        self.assertEqual(len(faces), (len(RINGS) - 1) * SEGMENTS)
        self.assertTrue(all(len(face) == 4 for face in faces))

    def test_each_ring_has_consistent_height(self):
        vertices, _ = build_vertices_faces()
        for index, ring in enumerate(RINGS):
            ring_vertices = vertices[index * SEGMENTS:(index + 1) * SEGMENTS]
            self.assertTrue(all(abs(v[2] - ring[0]) < 1e-9 for v in ring_vertices))

    def test_nonpositive_radius_is_rejected(self):
        with self.assertRaises(ValueError):
            validate_rings(((3, 1, 1), (2, 0, 1)))

    def test_non_descending_ring_order_is_rejected(self):
        with self.assertRaises(ValueError):
            validate_rings(((2, 1, 1), (3, 1, 1)))

    def test_nonfinite_value_is_rejected(self):
        with self.assertRaises(ValueError):
            validate_rings(((3, 1, 1), (2, float("nan"), 1)))

    def test_too_few_segments_are_rejected(self):
        with self.assertRaises(ValueError):
            validate_rings(segments=4)

if __name__ == "__main__":
    unittest.main()
