import unittest

from alpha_motion_contract import AlphaMotionPlanner, MotionExecutionGuard
from alpha_presentation_adapter import PresentationCommand, VisemeEvent
from audio_motion_coordinator import AudioMotionCoordinator, AudioMotionError
from audio_session_clock import AudioSessionClock, AudioSessionState


class AudioMotionCoordinatorTests(unittest.TestCase):
    def setUp(self):
        self.now = 1000
        self.session = AudioSessionClock("audio-1", clock_ms=lambda: self.now)
        self.session.start(0)
        self.command = PresentationCommand(
            plan_id="plan-1",
            turn_id="turn-1",
            mode="speaking",
            emotion="warm",
            gaze="down",
            gesture="small_nod",
            expires_monotonic_ms=5000,
            audio_session_id="audio-1",
            visemes=(
                VisemeEvent(0, "sil"),
                VisemeEvent(80, "aa"),
                VisemeEvent(180, "PP"),
            ),
        )
        self.planner = AlphaMotionPlanner(clock_ms=lambda: self.now)
        self.motion_plan = self.planner.build(self.command)
        self.allowed = True
        self.guardian_checks = []
        self.guard = MotionExecutionGuard(
            clock_ms=lambda: self.now,
            guardian_allows_motion=self.guardian,
        )
        self.coordinator = AudioMotionCoordinator(
            self.command, self.session, self.motion_plan,
            planner=self.planner, execution_guard=self.guard,
        )

    def guardian(self):
        self.guardian_checks.append(self.now)
        return self.allowed

    def test_viseme_and_motion_are_selected_from_same_media_clock(self):
        first = self.coordinator.tick(0, monotonic_time_ms=1000)
        self.assertEqual(first.viseme, VisemeEvent(0, "sil"))
        self.assertEqual(first.motion.offset_ms, 0)
        self.now = 1130
        middle = self.coordinator.tick(130, monotonic_time_ms=1130)
        self.assertEqual(middle.viseme, VisemeEvent(80, "aa"))
        self.assertEqual(middle.motion.offset_ms, 120)
        self.assertEqual(middle.media_time_ms, 130)

    def test_viseme_is_none_before_first_event(self):
        command = PresentationCommand(
            **{**self.command.__dict__, "visemes": (VisemeEvent(50, "aa"),)}
        )
        plan = self.planner.build(command)
        coordinator = AudioMotionCoordinator(
            command, self.session, plan,
            planner=self.planner, execution_guard=self.guard,
        )
        frame = coordinator.tick(0, monotonic_time_ms=1000)
        self.assertIsNone(frame.viseme)

    def test_guardian_is_checked_for_each_tick(self):
        self.coordinator.tick(0, monotonic_time_ms=1000)
        self.now = 1050
        self.coordinator.tick(50, monotonic_time_ms=1050)
        self.assertEqual(len(self.guardian_checks), 2)

    def test_guardian_denial_interrupts_session(self):
        self.allowed = False
        with self.assertRaisesRegex(AudioMotionError, "Guardian denied"):
            self.coordinator.tick(0, monotonic_time_ms=1000)
        self.assertEqual(self.session.state, AudioSessionState.FAILED)

    def test_clock_drift_failure_interrupts_session(self):
        self.now = 1100
        with self.assertRaisesRegex(AudioMotionError, "clock rejected"):
            self.coordinator.tick(0, monotonic_time_ms=1100)
        self.assertEqual(self.session.state, AudioSessionState.FAILED)

    def test_wrong_session_binding_is_rejected(self):
        other = AudioSessionClock("audio-other", clock_ms=lambda: self.now)
        with self.assertRaisesRegex(AudioMotionError, "another audio session"):
            AudioMotionCoordinator(
                self.command, other, self.motion_plan,
                planner=self.planner, execution_guard=self.guard,
            )

    def test_plan_identity_mismatch_is_rejected(self):
        wrong = self.planner.build(PresentationCommand(
            **{**self.command.__dict__, "plan_id": "different"}
        ))
        with self.assertRaisesRegex(AudioMotionError, "identity"):
            AudioMotionCoordinator(
                self.command, self.session, wrong,
                planner=self.planner, execution_guard=self.guard,
            )

    def test_stopped_session_cannot_emit_frames(self):
        self.session.stop()
        with self.assertRaisesRegex(AudioMotionError, "not active"):
            self.coordinator.tick(0, monotonic_time_ms=1000)


if __name__ == "__main__":
    unittest.main()
