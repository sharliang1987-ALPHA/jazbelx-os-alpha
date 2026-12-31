import unittest
from build_alpha_body_blockout import PROFILE, validate_profile, derive_dimensions

class BodyProfileTests(unittest.TestCase):
    def test_supplied_profile_is_valid(self):
        self.assertTrue(validate_profile(PROFILE))

    def test_dimensions_are_positive(self):
        self.assertTrue(all(v > 0 for v in derive_dimensions().values()))

    def test_out_of_range_value_is_rejected(self):
        profile = dict(PROFILE, muscle=1.2)
        with self.assertRaises(ValueError):
            validate_profile(profile)

    def test_non_finite_value_is_rejected(self):
        profile = dict(PROFILE, weight=float("nan"))
        with self.assertRaises(ValueError):
            validate_profile(profile)

    def test_dimension_derivation_is_deterministic(self):
        self.assertEqual(derive_dimensions(), derive_dimensions())

if __name__ == "__main__":
    unittest.main()
