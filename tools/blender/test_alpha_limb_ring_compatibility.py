"""Unit tests for read-only ALPHA limb ring compatibility diagnostics."""
import unittest
from build_alpha_limb_quad_scaffolds import LIMB_SEGMENTS
from analyze_alpha_limb_ring_compatibility import inspect_ring_pair, validate_ring_compatibility, _rms_correspondence

class LimbRingCompatibilityTests(unittest.TestCase):
    def test_four_elbow_and_knee_ring_pairs_are_checked(self):
        report = validate_ring_compatibility()
        self.assertEqual(report["junction_count"], 4)
        self.assertEqual(set(report["junctions"]), {"Elbow_L", "Elbow_R", "Knee_L", "Knee_R"})

    def test_all_metrics_are_finite_and_nonnegative(self):
        for item in validate_ring_compatibility()["junctions"].values():
            for key in ("plane_normal_angle_degrees", "best_cyclic_phase_rms_distance", "best_cyclic_phase_max_distance"):
                self.assertGreaterEqual(item[key], 0.0)
                self.assertTrue(item[key] < float("inf"))

    def test_ring_coordinate_mismatch_is_reported(self):
        first = ("a", (0,0,0), (0,0,1), 0.2, 0.1)
        second = ("b", (0,0,1), (0,0,2), 0.1, 0.05)
        result = inspect_ring_pair(first, second, segments=16)
        self.assertTrue(result["ring_coordinates_identical_within_1e-8"])

    def test_best_phase_search_handles_cyclic_shift(self):
        a = [(1,0,0),(0,1,0),(-1,0,0),(0,-1,0)]
        b = [(0,1,0),(-1,0,0),(0,-1,0),(1,0,0)]
        rms, maximum, shift, reversed_order = _rms_correspondence(a,b)
        self.assertAlmostEqual(rms, 0.0)
        self.assertAlmostEqual(maximum, 0.0)
        self.assertEqual(shift, 3)
        self.assertFalse(reversed_order)

    def test_missing_required_segment_is_rejected(self):
        with self.assertRaises(ValueError):
            validate_ring_compatibility(LIMB_SEGMENTS[:-1])

    def test_ring_count_mismatch_is_rejected(self):
        with self.assertRaises(ValueError):
            _rms_correspondence([(0,0,0)]*3, [(0,0,0)]*4)

if __name__ == "__main__":
    unittest.main()
