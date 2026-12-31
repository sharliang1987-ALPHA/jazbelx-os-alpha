import unittest

from alpha_rig_binding import RigFrame
from alpha_rig_executor import AlphaRigExecutor, RigExecutionError


def profile():
    names = [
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
    controls = []
    for name in names:
        kind = "bone" if name.startswith("head_") else (
            "parameter" if name.startswith("eye_aim_") else "blendshape"
        )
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
        "rig_id": "alpha-test-rig",
        "asset": {"mesh": "exports/alpha.glb", "skeleton": "source/alpha.blend"},
        "controls": controls,
        "visemes": visemes,
        "expressions": expressions,
    }


class FakeSink:
    def __init__(self):
        self.applied = []
        self.neutralized = []
        self.accept = True
        self.raise_on_apply = False

    def apply_blendshapes(self, rig_id, values):
        if self.raise_on_apply:
            raise RuntimeError("backend unavailable")
        self.applied.append((rig_id, dict(values)))
        return self.accept

    def neutralize(self, rig_id, reason):
        self.neutralized.append((rig_id, reason))


class RigExecutorTests(unittest.TestCase):
    def setUp(self):
        self.now = 1000
        self.sink = FakeSink()
        self.allowed = True
        self.executor = AlphaRigExecutor(
            profile(), self.sink,
            clock_ms=lambda: self.now,
            authorize_frame=lambda frame: self.allowed,
        )

    def frame(self, **changes):
        values = {
            "rig_id": "alpha-test-rig",
            "offset_ms": 0,
            "gaze": "forward",
            "gesture": "none",
            "controls": (("jaw_open", 0.4), ("mouth_rest", 0.0)),
        }
        values.update(changes)
        return RigFrame(**values)

    def test_applies_validated_facial_controls(self):
        self.executor.apply(self.frame(), expires_monotonic_ms=2000)
        self.assertEqual(self.sink.applied, [
            ("alpha-test-rig", {"jaw_open": 0.4, "mouth_rest": 0.0})
        ])
        self.assertEqual(self.sink.neutralized, [])

    def test_guardian_denial_neutralizes_and_rejects(self):
        self.allowed = False
        with self.assertRaisesRegex(RigExecutionError, "authorization denied"):
            self.executor.apply(self.frame(), expires_monotonic_ms=2000)
        self.assertEqual(self.sink.applied, [])
        self.assertEqual(self.sink.neutralized, [("alpha-test-rig", "rig_frame_rejected")])

    def test_expired_frame_never_reaches_backend(self):
        with self.assertRaisesRegex(RigExecutionError, "expired"):
            self.executor.apply(self.frame(), expires_monotonic_ms=1000)
        self.assertEqual(self.sink.applied, [])
        self.assertEqual(len(self.sink.neutralized), 1)

    def test_wrong_rig_is_rejected(self):
        with self.assertRaisesRegex(RigExecutionError, "another rig"):
            self.executor.apply(self.frame(rig_id="foreign-rig"), expires_monotonic_ms=2000)
        self.assertEqual(self.sink.applied, [])

    def test_out_of_range_value_is_rejected(self):
        with self.assertRaisesRegex(RigExecutionError, "exceeds"):
            self.executor.apply(
                self.frame(controls=(("jaw_open", 1.5),)),
                expires_monotonic_ms=2000,
            )
        self.assertEqual(self.sink.applied, [])

    def test_unsorted_or_duplicate_controls_are_rejected(self):
        with self.assertRaisesRegex(RigExecutionError, "sorted"):
            self.executor.apply(
                self.frame(controls=(("mouth_rest", 0.0), ("jaw_open", 0.4))),
                expires_monotonic_ms=2000,
            )
        self.assertEqual(self.sink.applied, [])

    def test_unmapped_gaze_or_gesture_is_not_silently_dropped(self):
        with self.assertRaisesRegex(RigExecutionError, "motion backend"):
            self.executor.apply(self.frame(gaze="user"), expires_monotonic_ms=2000)
        self.assertEqual(self.sink.applied, [])

    def test_backend_rejection_neutralizes(self):
        self.sink.accept = False
        with self.assertRaisesRegex(RigExecutionError, "rejected"):
            self.executor.apply(self.frame(), expires_monotonic_ms=2000)
        self.assertEqual(len(self.sink.neutralized), 1)

    def test_backend_exception_fails_closed(self):
        self.sink.raise_on_apply = True
        with self.assertRaisesRegex(RigExecutionError, "failed closed"):
            self.executor.apply(self.frame(), expires_monotonic_ms=2000)
        self.assertEqual(len(self.sink.neutralized), 1)

    def test_guard_exception_fails_closed(self):
        executor = AlphaRigExecutor(
            profile(), self.sink,
            clock_ms=lambda: self.now,
            authorize_frame=lambda frame: (_ for _ in ()).throw(RuntimeError("guardian offline")),
        )
        with self.assertRaises(RigExecutionError):
            executor.apply(self.frame(), expires_monotonic_ms=2000)
        self.assertEqual(self.sink.applied, [])
        self.assertEqual(len(self.sink.neutralized), 1)


if __name__ == "__main__":
    unittest.main()
