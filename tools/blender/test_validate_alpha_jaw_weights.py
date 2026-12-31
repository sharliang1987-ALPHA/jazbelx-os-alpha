import unittest
from validate_alpha_jaw_weights import validate_vertex_weights

class JawWeightDiagnosticTests(unittest.TestCase):
    def test_normalized_weights_pass(self):
        result = validate_vertex_weights([(1.0, 0.0), (0.5, 0.5), (0.0, 1.0)])
        self.assertEqual(result["status"], "PASS")
        self.assertEqual(result["checked_vertices"], 3)

    def test_non_normalized_weights_fail(self):
        result = validate_vertex_weights([(0.2, 0.2)])
        self.assertEqual(result["status"], "FAIL")
        self.assertEqual(result["errors"][0]["reason"], "weights_not_normalized")

    def test_out_of_range_weight_fails(self):
        result = validate_vertex_weights([(1.2, -0.2)])
        self.assertEqual(result["status"], "FAIL")

    def test_non_finite_weight_fails(self):
        result = validate_vertex_weights([(float("nan"), 1.0)])
        self.assertEqual(result["status"], "FAIL")

    def test_malformed_pair_fails(self):
        result = validate_vertex_weights([(0.5,)])
        self.assertEqual(result["status"], "FAIL")

if __name__ == "__main__":
    unittest.main()
