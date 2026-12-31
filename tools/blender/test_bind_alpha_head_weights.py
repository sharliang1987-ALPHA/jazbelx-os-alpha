import unittest
from bind_alpha_head_weights import calculate_weights, jaw_weight, smoothstep

class HeadJawWeightTests(unittest.TestCase):
    def test_smoothstep_endpoints_and_midpoint(self):
        self.assertEqual(smoothstep(0), 0.0)
        self.assertEqual(smoothstep(1), 1.0)
        self.assertAlmostEqual(smoothstep(0.5), 0.5)

    def test_lower_vertices_receive_more_jaw_influence(self):
        self.assertGreater(jaw_weight(0.60), jaw_weight(0.76))
        self.assertGreater(jaw_weight(0.76), jaw_weight(0.95))

    def test_weights_are_normalized(self):
        weights = calculate_weights([(0, 0, 0.1), (0, 0, 0.76), (0, 0, 1.4)])
        for head, jaw in weights:
            self.assertAlmostEqual(head + jaw, 1.0)
            self.assertGreaterEqual(head, 0.0)
            self.assertGreaterEqual(jaw, 0.0)
            self.assertLessEqual(head, 1.0)
            self.assertLessEqual(jaw, 1.0)

    def test_invalid_coordinate_rejected(self):
        with self.assertRaises(ValueError):
            calculate_weights([(0.0, float("nan"), 0.5)])

    def test_invalid_range_rejected(self):
        with self.assertRaises(ValueError):
            jaw_weight(0.5, 1.0, 1.0)

if __name__ == "__main__":
    unittest.main()
