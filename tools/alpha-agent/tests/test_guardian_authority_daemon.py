import unittest
from types import SimpleNamespace
from unittest.mock import patch

from guardian_authority_daemon import GuardianDaemonConfig, load_config


class GuardianDaemonConfigTests(unittest.TestCase):
    def setUp(self):
        self.env = {
            "ALPHA_GUARDIAN_SOCKET": "/run/alpha-guardian/session.sock",
            "ALPHA_GUARDIAN_GENERATION_STATE": "/var/lib/alpha-guardian/generation.json",
            "ALPHA_GUARDIAN_ACCESS_GROUP": "alpha-guardian",
        }
        self.group = SimpleNamespace(gr_gid=991, gr_mem=["shar"])
        self.accounts = [
            SimpleNamespace(pw_name="shar", pw_uid=1402),
            SimpleNamespace(pw_name="alpha-guardian", pw_uid=998),
        ]
        self.group_patch = patch("guardian_authority_daemon.grp.getgrnam", return_value=self.group)
        self.accounts_patch = patch("guardian_authority_daemon.pwd.getpwall", return_value=self.accounts)
        self.group_patch.start()
        self.accounts_patch.start()
        self.addCleanup(self.group_patch.stop)
        self.addCleanup(self.accounts_patch.stop)

    def test_resolves_actual_desktop_uid_and_group_gid_without_hard_coding(self):
        self.assertEqual(
            load_config(self.env),
            GuardianDaemonConfig(
                "/run/alpha-guardian/session.sock",
                "/var/lib/alpha-guardian/generation.json",
                "alpha-guardian",
                1402,
                991,
                "/run/alpha-voice/1402/guardian-snapshot.sock",
                "/var/lib/alpha-guardian/snapshot-sequence.json",
            ),
        )

    def test_missing_group_or_path_is_rejected(self):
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

    def test_missing_group_is_rejected(self):
        with patch("guardian_authority_daemon.grp.getgrnam", side_effect=KeyError):
            with self.assertRaises(ValueError):
                load_config(self.env)

    def test_zero_or_multiple_desktop_members_fail_closed(self):
        for members in ([], [
            SimpleNamespace(pw_name="shar", pw_uid=1402),
            SimpleNamespace(pw_name="second-user", pw_uid=1403),
        ]):
            with self.subTest(members=members):
                self.group.gr_mem = [entry.pw_name for entry in members]
                self.accounts = members + [
                    SimpleNamespace(pw_name="alpha-guardian", pw_uid=998)
                ]
                with patch("guardian_authority_daemon.pwd.getpwall", return_value=self.accounts):
                    with self.assertRaises(ValueError):
                        load_config(self.env)

    def test_service_account_is_not_selected_as_desktop_peer(self):
        self.group.gr_mem = ["alpha-guardian"]
        self.accounts = [SimpleNamespace(pw_name="alpha-guardian", pw_uid=998)]
        with patch("guardian_authority_daemon.pwd.getpwall", return_value=self.accounts):
            with self.assertRaises(ValueError):
                load_config(self.env)

    def test_malformed_group_name_is_rejected(self):
        for invalid in ("", "alpha guardian", "../guardian"):
            with self.subTest(invalid=invalid):
                values = dict(self.env)
                values["ALPHA_GUARDIAN_ACCESS_GROUP"] = invalid
                with self.assertRaises(ValueError):
                    load_config(values)


if __name__ == "__main__":
    unittest.main()
