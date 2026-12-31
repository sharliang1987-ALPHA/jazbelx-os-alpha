import unittest

from alpha_motion_contract import AlphaMotionPlanner, MotionExecutionGuard
from alpha_motion_rig_executor import AlphaMotionRigExecutor, MotionRigExecutionError
from alpha_presentation_adapter import PresentationCommand


FACIAL = [
    "jaw_open", "mouth_funnel", "mouth_pucker",
    "mouth_smile_left", "mouth_smile_right",
    "mouth_frown_left", "mouth_frown_right",
    "lip_upper_raise", "lip_lower_depress",
    "eye_blink_left", "eye_blink_right",
    "eye_aim_horizontal", "eye_aim_vertical",
    "brow_inner_raise_left", "brow_inner_raise_right",
    "brow_outer_raise_left", "brow_outer_raise_right",
    "brow_lower_left", "brow_lower_right",
    "cheek_raise_left", "cheek_raise_right",
    "head_yaw", "head_pitch", "head_roll", "mouth_rest",
]
MOTION = [
    "eye_aim_horizontal", "eye_aim_vertical", "head_yaw", "head_pitch", "head_roll",
    "shoulder_raise_left", "shoulder_raise_right", "elbow_flex_left", "elbow_flex_right",
    "wrist_turn_left", "wrist_turn_right", "hand_open_left", "hand_open_right",
]


def profile(*, omit=(), wrong_kind=()):
    omit = set(omit)
    wrong_kind = set(wrong_kind)
    names = list(dict.fromkeys(FACIAL + MOTION))
    controls = []
    for name in names:
        if name in omit:
            continue
        kind = "parameter" if name.startswith("eye_aim_") else (
            "bone" if name.startswith(("head_", "shoulder_", "elbow_", "wrist_", "hand_")) else "blendshape"
        )
        if name in wrong_kind:
            kind = "blendshape"
        controls.append({"name": name, "kind": kind, "min": -1.0, "max": 1.0})
    visemes = {
        key: ["mouth_rest"] for key in
        ["sil", "PP", "FF", "TH", "DD", "kk", "CH", "SS", "nn", "RR", "aa", "E", "I", "O", "U"]
    }
    expressions = {
        key: ["mouth_rest"] for key in
        ["neutral", "warm", "focused", "concerned", "curious", "joyful", "surprised"]
    }
    return {
        "schema_version": "0.1",
        "rig_id": "alpha-motion-test",
        "asset": {"mesh": "exports/alpha.glb", "skeleton": "source/alpha.blend"},
        "controls": controls, "visemes": visemes, "expressions": expressions,
    }


class FakeMotionSink:
    def __init__(self):
        self.applied = []
        self.neutralized = []
        self.accept = True
        self.raise_on_apply = False

    def apply_pose_channels(self, rig_id, values):
        if self.raise_on_apply:
            raise RuntimeError("pose backend offline")
        self.applied.append((rig_id, dict(values)))
        return self.accept

    def neutralize_pose(self, rig_id, reason):
        self.neutralized.append((rig_id, reason))


class MotionRigExecutorTests(unittest.TestCase):
    def setUp(self):
        self.now = 1000
        self.allowed = True
        self.sink = FakeMotionSink()
        self.planner = AlphaMotionPlanner(clock_ms=lambda: self.now)
        self.guard = MotionExecutionGuard(
            clock_ms=lambda: self.now,
            guardian_allows_motion=lambda: self.allowed,
        )
        self.executor = AlphaMotionRigExecutor(
            profile(), self.sink, guard=self.guard, clock_ms=lambda: self.now,
        )
        command = PresentationCommand(
            plan_id="plan-motion", turn_id="turn-motion", mode="thinking",
            emotion="focused", gaze="down", gesture="small_nod",
            expires_monotonic_ms=5000, audio_session_id=None, visemes=(),
        )
        self.plan = self.planner.build(command)

    def test_maps_semantic_gaze_and_head_motion_to_declared_controls(self):
        frame = self.plan.frames[1]
        self.executor.apply(self.plan, frame)
        self.assertEqual(self.sink.applied, [(
            "alpha-motion-test",
            {"eye_aim_vertical": -0.22, "head_pitch": 0.12},
        )])

    def test_rechecks_guardian_and_neutralizes_on_denial(self):
        self.allowed = False
        with self.assertRaisesRegex(MotionRigExecutionError, "Guardian denied"):
            self.executor.apply(self.plan, self.plan.frames[0])
        self.assertEqual(self.sink.applied, [])
        self.assertEqual(len(self.sink.neutralized), 1)

    def test_rejects_frame_not_in_plan(self):
        from alpha_motion_contract import MotionFrame
        with self.assertRaisesRegex(MotionRigExecutionError, "not part"):
            self.executor.apply(self.plan, MotionFrame(0, (("head_yaw", 0.1),)))
        self.assertEqual(self.sink.applied, [])

    def test_rejects_missing_required_semantic_control(self):
        with self.assertRaisesRegex(MotionRigExecutionError, "invalid rig profile"):
            AlphaMotionRigExecutor(
                profile(omit={"shoulder_raise_left"}), self.sink,
                guard=self.guard, clock_ms=lambda: self.now,
            )
        # Rig contract accepts optional motion channels; omission is detected
        # when a plan actually requests the missing channel.
        reduced = AlphaMotionRigExecutor(
            profile(omit={"shoulder_raise_left"}), self.sink,
            guard=self.guard, clock_ms=lambda: self.now,
        )
        command = PresentationCommand(
            plan_id="shrug", turn_id="t", mode="thinking", emotion="focused",
            gaze="forward", gesture="subtle_shrug", expires_monotonic_ms=5000,
            audio_session_id=None, visemes=(),
        )
        plan = self.planner.build(command)
        with self.assertRaisesRegex(MotionRigExecutionError, "missing or incompatible"):
            reduced.apply(plan, plan.frames[1])
        self.assertEqual(self.sink.applied, [])

    def test_rejects_incompatible_control_kind(self):
        bad = AlphaMotionRigExecutor(
            profile(wrong_kind={"head_pitch"}), self.sink,
            guard=self.guard, clock_ms=lambda: self.now,
        )
        with self.assertRaisesRegex(MotionRigExecutionError, "missing or incompatible"):
            bad.apply(self.plan, self.plan.frames[1])

    def test_rejects_expired_plan(self):
        self.now = self.plan.expires_monotonic_ms
        with self.assertRaisesRegex(MotionRigExecutionError, "expired"):
            self.executor.apply(self.plan, self.plan.frames[0])

    def test_backend_rejection_neutralizes(self):
        self.sink.accept = False
        with self.assertRaisesRegex(MotionRigExecutionError, "rejected"):
            self.executor.apply(self.plan, self.plan.frames[0])
        self.assertEqual(len(self.sink.neutralized), 1)

    def test_backend_exception_fails_closed(self):
        self.sink.raise_on_apply = True
        with self.assertRaisesRegex(MotionRigExecutionError, "failed closed"):
            self.executor.apply(self.plan, self.plan.frames[0])
        self.assertEqual(len(self.sink.neutralized), 1)

    def test_profile_range_is_enforced(self):
        narrow = profile()
        for control in narrow["controls"]:
            if control["name"] == "head_pitch":
                control["min"], control["max"] = -0.05, 0.05
        executor = AlphaMotionRigExecutor(
            narrow, self.sink, guard=self.guard, clock_ms=lambda: self.now,
        )
        with self.assertRaisesRegex(MotionRigExecutionError, "profile range"):
            executor.apply(self.plan, self.plan.frames[1])
        self.assertEqual(self.sink.applied, [])


if __name__ == "__main__":
    unittest.main()
