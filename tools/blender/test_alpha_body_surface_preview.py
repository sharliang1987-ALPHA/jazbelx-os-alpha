import unittest
from build_alpha_body_surface_preview import (
    validate_settings, VOXEL_SIZE, SMOOTH_FACTOR, SMOOTH_ITERATIONS
)

class SurfacePreviewSettingsTests(unittest.TestCase):
    def test_defaults_are_valid(self):
        self.assertTrue(validate_settings())

    def test_voxel_size_must_be_positive(self):
        with self.assertRaises(ValueError):
            validate_settings(voxel_size=0)

    def test_smoothing_factor_is_bounded(self):
        with self.assertRaises(ValueError):
            validate_settings(smooth_factor=1.1)

    def test_smoothing_iterations_are_bounded_integers(self):
        with self.assertRaises(ValueError):
            validate_settings(smooth_iterations=21)
        with self.assertRaises(ValueError):
            validate_settings(smooth_iterations=2.5)

    def test_defaults_are_explicit(self):
        self.assertGreater(VOXEL_SIZE, 0)
        self.assertGreaterEqual(SMOOTH_FACTOR, 0)
        self.assertGreaterEqual(SMOOTH_ITERATIONS, 0)

if __name__ == "__main__":
    unittest.main()
