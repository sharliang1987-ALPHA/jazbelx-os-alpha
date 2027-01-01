"""Tests for read-only ALPHA limb junction diagnostics."""
import unittest
from build_alpha_limb_quad_scaffolds import LIMB_SEGMENTS
from validate_alpha_limb_junctions import inspect_pair, validate_limb_junctions

class LimbJunctionTests(unittest.TestCase):
    def test_four_elbow_and_knee_pairs_are_checked(self):
        report = validate_limb_junctions()
        self.assertEqual(report["junction_count"], 4)
        self.assertEqual(set(report["junctions"]), {"Elbow_L", "Elbow_R", "Knee_L", "Knee_R"})

    def test_endpoint_centers_and_radii_match(self):
        report = validate_limb_junctions()
        self.assertTrue(report["all_endpoint_parameters_match"])
        for item in report["junctions"].values():
            self.assertEqual(item["center_gap"], 0.0)
            self.assertEqual(item["radius_gap"], 0.0)

    def test_bend_angle_is_finite_and_bounded(self):
        for item in validate_limb_junctions()["junctions"].values():
            self.assertGreaterEqual(item["bend_angle_degrees"], 0.0)
            self.assertLessEqual(item["bend_angle_degrees"], 180.0)

    def test_discontinuous_center_is_detected(self):
        first = ("a", (0, 0, 0), (0, 0, 1), 0.2, 0.1)
        second = ("b", (0.1, 0, 1), (0, 0, 2), 0.1, 0.05)
        result = inspect_pair(first, second)
        self.assertFalse(result["center_continuous"])
        self.assertFalse(result["endpoint_parameters_match"])

    def test_radius_mismatch_is_detected(self):
        first = ("a", (0, 0, 0), (0, 0, 1), 0.2, 0.1)
        second = ("b", (0, 0, 1), (0, 0, 2), 0.12, 0.05)
        result = inspect_pair(first, second)
        self.assertTrue(result["center_continuous"])
        self.assertFalse(result["radius_continuous"])

    def test_negative_tolerance_is_rejected(self):
        first = ("a", (0, 0, 0), (0, 0, 1), 0.2, 0.1)
        second = ("b", (0, 0, 1), (0, 0, 2), 0.1, 0.05)
        with self.assertRaises(ValueError):
            inspect_pair(first, second, center_tolerance=-1)

    def test_missing_pair_member_is_rejected(self):
        with self.assertRaises(ValueError):
            validate_limb_junctions(segments=LIMB_SEGMENTS[:-1])

if __name__ == "__main__":
    unittest.main()
