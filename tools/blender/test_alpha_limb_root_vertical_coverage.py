"""Tests for provisional limb-root vertical coverage diagnostics."""
import unittest
from analyze_alpha_limb_root_vertical_coverage import (
    evaluate_root_coverage, ring_vertical_extent
)
from build_alpha_limb_quad_scaffolds import LIMB_SEGMENTS

class LimbRootVerticalCoverageTests(unittest.TestCase):
    def test_root_extent_is_ordered(self):
        segment = next(item for item in LIMB_SEGMENTS if item[0] == "Thigh_L")
        low, high = ring_vertical_extent(segment)
        self.assertLess(low, high)

    def test_all_four_roots_are_reported(self):
        report = evaluate_root_coverage()
        self.assertEqual(set(report["regions"]), {"shoulder_L", "shoulder_R", "hip_L", "hip_R"})

    def test_hip_root_exceeds_current_torso_lower_domain(self):
        item = evaluate_root_coverage()["regions"]["hip_L"]
        self.assertGreater(item["vertical_gap_below_torso_domain"], 0)
        self.assertFalse(item["coverage_complete"])

    def test_both_hip_roots_have_same_vertical_coverage(self):
        regions = evaluate_root_coverage()["regions"]
        self.assertAlmostEqual(regions["hip_L"]["root_ring_min_z"], regions["hip_R"]["root_ring_min_z"])
        self.assertAlmostEqual(regions["hip_L"]["root_ring_max_z"], regions["hip_R"]["root_ring_max_z"])

    def test_margin_expands_screening_domain(self):
        base = evaluate_root_coverage(margin=0.0)
        padded = evaluate_root_coverage(margin=0.1)
        self.assertLessEqual(
            padded["recommended_torso_domain_min_z_for_screening"],
            base["recommended_torso_domain_min_z_for_screening"]
        )

    def test_missing_roots_are_flagged(self):
        report = evaluate_root_coverage(limb_segments=())
        self.assertEqual(report["regions"]["hip_L"]["status"], "MISSING_SEGMENT")

    def test_no_geometry_or_approval_claims(self):
        report = evaluate_root_coverage()
        self.assertFalse(report["geometry_modified"])
        self.assertFalse(report["mesh_welded"])
        self.assertFalse(report["anatomical_extension_approved"])
        self.assertFalse(report["transition_topology_approved"])

if __name__ == "__main__":
    unittest.main()
