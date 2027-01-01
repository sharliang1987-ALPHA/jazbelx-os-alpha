import unittest

from guardian_authority_daemon import GuardianDaemonConfig, load_config


class GuardianDaemonConfigTests(unittest.TestCase):
    def setUp(self):
        self.env = {
            "ALPHA_GUARDIAN_SOCKET": "/run/alpha-guardian/session.sock",
            "ALPHA_GUARDIAN_GENERATION_STATE": "/var/lib/alpha-guardian/generation.json",
            "ALPHA_GUARDIAN_DESKTOP_UID": "1000",
            "ALPHA_GUARDIAN_ACCESS_GID": "991",
        }

    def test_loads_explicit_absolute_paths_and_numeric_identity(self):
        self.assertEqual(
            load_config(self.env),
            GuardianDaemonConfig(
                "/run/alpha-guardian/session.sock",
                "/var/lib/alpha-guardian/generation.json",
                1000,
                991,
            ),
        )

    def test_missing_identity_or_path_is_rejected(self):
        for key in tuple(self.env):
            with self.subTest(key=key):
                values = dict(self.env)
                del values[key]
                with self.assertRaises(ValueError):
                    load_config(values)

    def test_relative_paths_are_rejected(self):
        values = dict(self.env)
        values["ALPHA_GUARDIAN_SOCKET"] = "run/guardian.sock"
        with self.assertRaises(ValueError):
            load_config(values)

    def test_non_decimal_or_signed_identity_is_rejected(self):
        for invalid in ("", "-1", "+1000", "1000x", "١٠٠٠"):
            with self.subTest(invalid=invalid):
                values = dict(self.env)
                values["ALPHA_GUARDIAN_DESKTOP_UID"] = invalid
                with self.assertRaises(ValueError):
                    load_config(values)


if __name__ == "__main__":
    unittest.main()
