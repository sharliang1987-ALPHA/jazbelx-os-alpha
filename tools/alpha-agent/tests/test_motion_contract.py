import unittest

from alpha_motion_contract import (
    AlphaMotionPlanner,
    BodyMotionPlan,
    MotionContractError,
    MotionExecutionGuard,
    MotionFrame,
)
from alpha_presentation_adapter import PresentationCommand


def command(**changes):
    values = {
        "plan_id": "plan-1",
        "turn_id": "turn-1",
        "mode": "thinking",
        "emotion": "focused",
        "gaze": "display",
        "gesture": "none",
        "expires_monotonic_ms": 5000,
        "audio_session_id": None,
        "visemes": (),
    }
    values.update(changes)
    return PresentationCommand(**values)


class MotionContractTests(unittest.TestCase):
    def setUp(self):
        self.now = 1000
        self.planner = AlphaMotionPlanner(clock_ms=lambda: self.now)

    def test_gaze_maps_to_bounded_semantic_eye_and_head_channels(self):
        plan = self.planner.build(command(gaze="down"))
        self.assertEqual(plan.plan_id, "plan-1")
        self.assertEqual(plan.frames[0].offset_ms, 0)
        self.assertEqual(dict(plan.frames[0].channels), {
            "eye_aim_vertical": -0.22,
            "head_pitch": -0.10,
        })

    def test_small_nod_is_a_time_indexed_neutral_return(self):
        plan = self.planner.build(command(gesture="small_nod"))
        self.assertEqual([frame.offset_ms for frame in plan.frames], [0, 120, 360])
        self.assertEqual(dict(plan.frames[1].channels), {
            "eye_aim_vertical": -0.08,
            "head_pitch": 0.12,
        })
        self.assertEqual(dict(plan.frames[2].channels), {
            "eye_aim_vertical": -0.08,
            "head_pitch": -0.04,
        })

    def test_open_hand_is_bounded_and_returns_to_neutral(self):
        plan = self.planner.build(command(gesture="open_hand"))
        self.assertEqual([frame.offset_ms for frame in plan.frames], [0, 520])
        self.assertEqual(dict(plan.frames[0].channels), {
            "eye_aim_vertical": -0.08,
            "head_pitch": -0.04,
            "hand_open_left": 0.62,
            "hand_open_right": 0.62,
        })
        self.assertEqual(dict(plan.frames[1].channels), {
            "eye_aim_vertical": -0.08,
            "head_pitch": -0.04,
        })

    def test_gaze_is_preserved_across_gesture_keyframes(self):
        plan = self.planner.build(command(gaze="down", gesture="small_nod"))
        self.assertEqual(dict(plan.frames[1].channels), {
            "eye_aim_vertical": -0.22,
            "head_pitch": 0.12,
        })
        self.assertEqual(dict(plan.frames[2].channels), {
            "eye_aim_vertical": -0.22,
            "head_pitch": -0.10,
        })

    def test_expired_presentation_is_rejected(self):
        with self.assertRaisesRegex(MotionContractError, "expired"):
            self.planner.build(command(expires_monotonic_ms=1000))

    def test_plan_lifetime_is_capped(self):
        plan = self.planner.build(command(expires_monotonic_ms=9000))
        self.assertEqual(plan.expires_monotonic_ms, 3000)

    def test_unknown_intent_is_rejected(self):
        with self.assertRaisesRegex(MotionContractError, "unsupported"):
            self.planner.build(command(gesture="wave"))

    def test_execution_guard_rechecks_guardian_for_every_frame(self):
        plan = self.planner.build(command(gesture="small_nod"))
        allowed = [True]
        checks = []
        def guardian():
            checks.append(True)
            return allowed[0]
        guard = MotionExecutionGuard(
            clock_ms=lambda: self.now,
            guardian_allows_motion=guardian,
        )
        self.assertTrue(guard.authorize(plan, plan.frames[0]))
        allowed[0] = False
        self.assertFalse(guard.authorize(plan, plan.frames[1]))
        self.assertEqual(len(checks), 2)

    def test_execution_guard_denies_expired_plan(self):
        plan = self.planner.build(command())
        guard = MotionExecutionGuard(
            clock_ms=lambda: self.now,
            guardian_allows_motion=lambda: True,
        )
        self.now = plan.expires_monotonic_ms
        self.assertFalse(guard.authorize(plan, plan.frames[0]))

    def test_execution_guard_denies_frame_not_in_plan(self):
        plan = self.planner.build(command())
        guard = MotionExecutionGuard(
            clock_ms=lambda: self.now,
            guardian_allows_motion=lambda: True,
        )
        self.assertFalse(guard.authorize(plan, MotionFrame(0, (("head_yaw", 0.1),))))

    def test_guardian_provider_exception_fails_closed(self):
        plan = self.planner.build(command())
        def broken_guardian():
            raise RuntimeError("Guardian unavailable")
        guard = MotionExecutionGuard(
            clock_ms=lambda: self.now,
            guardian_allows_motion=broken_guardian,
        )
        self.assertFalse(guard.authorize(plan, plan.frames[0]))

    def test_plan_and_frames_are_immutable(self):
        plan = self.planner.build(command())
        self.assertIsInstance(plan, BodyMotionPlan)
        self.assertIsInstance(plan.frames, tuple)
        self.assertIsInstance(plan.frames[0].channels, tuple)
        with self.assertRaises(Exception):
            plan.expires_monotonic_ms = 99


if __name__ == "__main__":
    unittest.main()
