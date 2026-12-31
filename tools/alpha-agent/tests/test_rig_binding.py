import unittest

from alpha_presentation_adapter import PresentationCommand, VisemeEvent
from alpha_rig_binding import AlphaRigBinding, RigBindingError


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
    visemes["aa"] = ["jaw_open", "lip_lower_depress"]
    expressions = {
        key: ["mouth_rest"] for key in
        ["neutral", "warm", "focused", "concerned", "curious", "joyful", "surprised"]
    }
    expressions["warm"] = ["mouth_smile_left", "mouth_smile_right"]
    return {
        "schema_version": "0.1",
        "rig_id": "alpha-test-rig",
        "asset": {"mesh": "exports/alpha.glb", "skeleton": "source/alpha.blend"},
        "controls": controls,
        "visemes": visemes,
        "expressions": expressions,
    }


def command(**changes):
    values = {
        "plan_id": "plan-1",
        "turn_id": "turn-1",
        "mode": "thinking",
        "emotion": "warm",
        "gaze": "forward",
        "gesture": "none",
        "expires_monotonic_ms": 5000,
        "audio_session_id": None,
        "visemes": (),
    }
    values.update(changes)
    return PresentationCommand(**values)


class RigBindingTests(unittest.TestCase):
    def setUp(self):
        self.binding = AlphaRigBinding(profile())

    def test_maps_expression_to_sorted_bounded_controls(self):
        frames = self.binding.bind(command())
        self.assertEqual(len(frames), 1)
        self.assertEqual(frames[0].rig_id, "alpha-test-rig")
        self.assertEqual(frames[0].offset_ms, 0)
        self.assertEqual(frames[0].gaze, "forward")
        self.assertEqual(frames[0].gesture, "none")
        self.assertEqual(frames[0].controls, (
            ("mouth_smile_left", 1.0),
            ("mouth_smile_right", 1.0),
        ))

    def test_maps_viseme_sequence_with_expression_overlay(self):
        frames = self.binding.bind(command(
            mode="speaking",
            audio_session_id="audio-1",
            visemes=(
                VisemeEvent(0, "sil"),
                VisemeEvent(90, "aa"),
            ),
        ))
        self.assertEqual([frame.offset_ms for frame in frames], [0, 90])
        self.assertIn(("mouth_smile_left", 1.0), frames[1].controls)
        self.assertIn(("jaw_open", 1.0), frames[1].controls)
        self.assertIn(("lip_lower_depress", 1.0), frames[1].controls)

    def test_preserves_gaze_and_gesture_intents_without_claiming_pose_mapping(self):
        frames = self.binding.bind(command(gaze="user", gesture="small_nod"))
        self.assertEqual(frames[0].gaze, "user")
        self.assertEqual(frames[0].gesture, "small_nod")

    def test_rejects_non_speaking_audio_payload(self):
        with self.assertRaisesRegex(RigBindingError, "non-speaking"):
            self.binding.bind(command(audio_session_id="audio-1"))

    def test_rejects_speaking_without_session_id(self):
        with self.assertRaisesRegex(RigBindingError, "requires an audio session"):
            self.binding.bind(command(mode="speaking"))

    def test_rejects_unknown_viseme(self):
        with self.assertRaisesRegex(RigBindingError, "not mapped"):
            self.binding.bind(command(
                mode="speaking",
                audio_session_id="audio-1",
                visemes=(VisemeEvent(0, "unknown"),),
            ))

    def test_rejects_out_of_order_viseme_timestamps(self):
        with self.assertRaisesRegex(RigBindingError, "ordered"):
            self.binding.bind(command(
                mode="speaking",
                audio_session_id="audio-1",
                visemes=(VisemeEvent(100, "aa"), VisemeEvent(50, "E")),
            ))

    def test_empty_speech_sequence_still_has_expression_frame(self):
        frames = self.binding.bind(command(mode="speaking", audio_session_id="audio-1"))
        self.assertEqual(len(frames), 1)
        self.assertEqual(frames[0].offset_ms, 0)

    def test_rejects_unmapped_expression(self):
        with self.assertRaisesRegex(RigBindingError, "not mapped"):
            self.binding.bind(command(emotion="unknown"))

    def test_rejects_mutable_viseme_sequence(self):
        with self.assertRaisesRegex(RigBindingError, "immutable"):
            self.binding.bind(command(
                mode="speaking",
                audio_session_id="audio-1",
                visemes=[VisemeEvent(0, "aa")],
            ))


if __name__ == "__main__":
    unittest.main()
