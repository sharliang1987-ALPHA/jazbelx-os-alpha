import unittest

from audio_session_clock import (
    AudioInterruption, AudioSessionClock, AudioSessionError, AudioSessionState,
)


class AudioSessionClockTests(unittest.TestCase):
    def setUp(self):
        self.now = 1000
        self.cancelled = []
        self.session = AudioSessionClock(
            "audio-1", clock_ms=lambda: self.now,
            max_drift_ms=45, max_sample_age_ms=250,
            on_cancel=self.cancelled.append,
        )

    def test_start_and_clock_mapping(self):
        self.session.start(0)
        self.now = 1040
        sample = self.session.sample(40)
        self.assertEqual(sample.expected_monotonic_time_ms, 1040)
        self.assertEqual(sample.drift_ms, 0)
        self.assertEqual(self.session.state, AudioSessionState.ACTIVE)

    def test_drift_at_limit_is_allowed_and_over_limit_fails_closed(self):
        self.session.start(0)
        self.now = 1045
        self.assertEqual(self.session.sample(0).drift_ms, 45)
        self.now = 1091
        with self.assertRaises(AudioSessionError):
            self.session.sample(0)
        self.assertEqual(self.session.state, AudioSessionState.FAILED)
        self.assertEqual(self.cancelled, ["audio-1"])

    def test_out_of_order_media_timestamp_fails_closed(self):
        self.session.start(10)
        self.now = 1010
        with self.assertRaises(AudioSessionError):
            self.session.sample(9)
        self.assertEqual(self.session.state, AudioSessionState.FAILED)

    def test_stale_sample_fails_closed(self):
        self.session.start()
        with self.assertRaises(AudioSessionError):
            self.session.sample(10, monotonic_time_ms=700)
        self.assertEqual(self.session.state, AudioSessionState.FAILED)

    def test_pause_resume_reanchors_clock_without_counting_pause(self):
        self.session.start(0)
        self.now = 1020
        self.session.sample(20)
        self.session.pause()
        self.now = 9000
        self.session.resume(20)
        self.now = 9020
        self.assertEqual(self.session.sample(40).drift_ms, 0)

    def test_interruption_cancels_once_and_is_terminal(self):
        self.session.start()
        self.assertTrue(self.session.interrupt(AudioInterruption.GUARDIAN_REVOKED))
        self.assertFalse(self.session.stop())
        self.assertFalse(self.session.interrupt(AudioInterruption.DEVICE_LOST))
        self.assertEqual(self.cancelled, ["audio-1"])
        self.assertEqual(self.session.failure_reason, "guardian_revoked")

    def test_stop_is_idempotent(self):
        self.session.start()
        self.assertTrue(self.session.stop())
        self.assertFalse(self.session.stop())
        self.assertEqual(self.cancelled, ["audio-1"])

    def test_completion_is_terminal(self):
        self.session.start()
        self.assertTrue(self.session.complete())
        self.assertEqual(self.session.state, AudioSessionState.COMPLETED)
        self.assertFalse(self.session.complete())

    def test_resume_cannot_move_media_clock_backwards(self):
        self.session.start(100)
        self.session.pause()
        with self.assertRaises(AudioSessionError):
            self.session.resume(99)
        self.assertEqual(self.session.state, AudioSessionState.FAILED)


if __ (name__ == "__main__"):
    unittest.main()
