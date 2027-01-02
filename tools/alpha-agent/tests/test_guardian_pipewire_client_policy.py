import unittest

from guardian_voice_gate import GuardianVoiceGate, GuardianVoiceSnapshot, VoiceAction
from guardian_pipewire_client_policy import (
    GuardianPipeWireClientPolicy,
    PipeWireClientIdentity,
    PipeWireClientPolicyError,
)


class GuardianPipeWireClientPolicyTests(unittest.TestCase):
    def setUp(self):
        self.now = 5000
        self.gate = GuardianVoiceGate(clock_ms=lambda: self.now, max_snapshot_age_ms=1000)
        self.policy = GuardianPipeWireClientPolicy(voice_worker_uid=986, gate=self.gate)
        self.snapshot = GuardianVoiceSnapshot(
            guardian_healthy=True, user_consent=True,
            microphone_permission=True, microphone_available=True,
            speaker_permission=True, speaker_available=True,
            renderer_permission=True, renderer_available=True,
            captured_monotonic_ms=4990, generation=7,
        )

    def test_identity_uses_pipewire_sec_credentials(self):
        identity = PipeWireClientIdentity.from_properties({
            "pipewire.sec.uid": "986", "pipewire.sec.gid": "986",
            "application.name": "untrusted-spoofed-name",
        })
        self.assertEqual((identity.uid, identity.gid), (986, 986))

    def test_rejects_missing_or_malformed_kernel_peer_credentials(self):
        for props in ({}, {"pipewire.sec.uid": "x", "pipewire.sec.gid": "986"},
                      {"pipewire.sec.uid": True, "pipewire.sec.gid": 986}):
            with self.subTest(props=props):
                with self.assertRaises(PipeWireClientPolicyError):
                    PipeWireClientIdentity.from_properties(props)

    def test_rejects_application_name_spoof_without_trusted_uid(self):
        with self.assertRaises(PipeWireClientPolicyError):
            self.policy.authorize(
                {"application.name": "ALPHA Voice", "pipewire.sec.gid": "986"},
                VoiceAction.LISTEN, self.snapshot)

    def test_rejects_non_voice_process_even_with_alpha_application_name(self):
        with self.assertRaises(PipeWireClientPolicyError):
            self.policy.authorize(
                {"pipewire.sec.uid": "1000", "pipewire.sec.gid": "1000",
                 "application.name": "ALPHA Voice"},
                VoiceAction.LISTEN, self.snapshot)

    def test_capture_policy_requires_exact_guardian_bound_pid(self):
        props = {"pipewire.sec.uid": "1000", "pipewire.sec.gid": "1000",
                 "pipewire.sec.pid": "4321", "application.name": "pw-cat"}
        self.assertTrue(self.policy.authorize_capture(
            props, VoiceAction.LISTEN, self.snapshot,
            expected_uid=1000, expected_pid=4321))

    def test_capture_policy_rejects_another_process_with_same_desktop_uid(self):
        props = {"pipewire.sec.uid": "1000", "pipewire.sec.gid": "1000",
                 "pipewire.sec.pid": "9876", "application.name": "ALPHA Voice"}
        with self.assertRaises(PipeWireClientPolicyError):
            self.policy.authorize_capture(
                props, VoiceAction.LISTEN, self.snapshot,
                expected_uid=1000, expected_pid=4321)

    def test_capture_policy_fails_closed_without_trusted_pipewire_pid(self):
        props = {"pipewire.sec.uid": "1000", "pipewire.sec.gid": "1000"}
        with self.assertRaises(PipeWireClientPolicyError):
            self.policy.authorize_capture(
                props, VoiceAction.LISTEN, self.snapshot,
                expected_uid=1000, expected_pid=4321)

    def test_capture_policy_rejects_stale_guardian_snapshot(self):
        self.now = 7000
        props = {"pipewire.sec.uid": "1000", "pipewire.sec.gid": "1000",
                 "pipewire.sec.pid": "4321"}
        with self.assertRaises(PipeWireClientPolicyError):
            self.policy.authorize_capture(
                props, VoiceAction.LISTEN, self.snapshot,
                expected_uid=1000, expected_pid=4321)

    def test_authorizes_isolated_voice_worker_with_fresh_guardian_consent(self):
        self.assertTrue(self.policy.authorize(
            {"pipewire.sec.uid": "986", "pipewire.sec.gid": "986"},
            VoiceAction.LISTEN, self.snapshot))

    def test_rejects_stale_guardian_snapshot(self):
        self.now = 7000
        with self.assertRaises(PipeWireClientPolicyError):
            self.policy.authorize(
                {"pipewire.sec.uid": "986", "pipewire.sec.gid": "986"},
                VoiceAction.LISTEN, self.snapshot)

    def test_rejects_missing_microphone_consent_or_permission(self):
        from dataclasses import replace
        for snapshot in (replace(self.snapshot, user_consent=False),
                         replace(self.snapshot, microphone_permission=False),
                         replace(self.snapshot, microphone_available=False)):
            with self.subTest(snapshot=snapshot):
                with self.assertRaises(PipeWireClientPolicyError):
                    self.policy.authorize(
                        {"pipewire.sec.uid": "986", "pipewire.sec.gid": "986"},
                        VoiceAction.LISTEN, snapshot)


if __name__ == "__main__":
    unittest.main()
