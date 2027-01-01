"""Tests for parametric shoulder/hip boundary sampling."""
import unittest
from analyze_alpha_shoulder_hip_boundary_sampling import (
    analyze_all_boundaries, analyze_boundary, torso_radii_at_z
)

class ShoulderHipBoundarySamplingTests(unittest.TestCase):
    def test_torso_radii_interpolate_inside_domain(self):
        radii = torso_radii_at_z(4.30)
        self.assertEqual(radii, (0.72, 0.34))

    def test_torso_radii_do_not_extrapolate(self):
        self.assertIsNone(torso_radii_at_z(2.70))
        self.assertIsNone(torso_radii_at_z(5.30))

    def test_four_regions_are_reported(self):
        report = analyze_all_boundaries()
        self.assertEqual(set(report["regions"]), {"shoulder_L", "shoulder_R", "hip_L", "hip_R"})

    def test_hip_boundary_reports_out_of_domain_samples(self):
        result = analyze_all_boundaries()["regions"]["hip_L"]
        self.assertGreater(result["outside_torso_domain_count"], 0)
        self.assertFalse(result["boundary_fit_approved"])

    def test_shoulders_are_sampled_without_extrapolation(self):
        result = analyze_all_boundaries()["regions"]["shoulder_L"]
        self.assertGreater(result["sample_count"], 0)
        self.assertFalse(result["boundary_fit_approved"])

    def test_missing_segment_is_not_silently_accepted(self):
        report = analyze_all_boundaries(())
        self.assertEqual(report["regions"]["shoulder_L"]["status"], "MISSING_SEGMENT")

    def test_analysis_never_approves_or_modifies_geometry(self):
        report = analyze_all_boundaries()
        self.assertFalse(report["actual_blender_surface_evaluated"])
        self.assertFalse(report["transition_patch_created"])
        self.assertFalse(report["mesh_welded"])
        self.assertFalse(report["anatomy_verified"])
        self.assertFalse(report["quad_topology_approved"])
        self.assertFalse(report["rig_ready"])

if __name__ == "__main__":
    unittest.main()
