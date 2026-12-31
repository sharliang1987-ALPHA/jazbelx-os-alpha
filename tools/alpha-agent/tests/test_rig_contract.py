import json
import tempfile
import unittest
from pathlib import Path

from alpha_rig_contract import RigContractError, load_rig_profile, validate_rig_profile


REQUIRED = [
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
    "head_yaw", "head_pitch", "head_roll",
]


def valid_profile():
    controls = []
    for name in REQUIRED + ["mouth_rest"]:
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
    expressions["warm"] = ["mouth_smile_left", "mouth_smile_right"]
    return {
        "schema_version": "0.1",
        "rig_id": "alpha-face-v01",
        "asset": {"mesh": "exports/alpha.glb", "skeleton": "source/alpha.blend"},
        "controls": controls,
        "visemes": visemes,
        "expressions": expressions,
    }


class RigContractTests(unittest.TestCase):
    def test_accepts_complete_profile_and_normalizes_lists(self):
        result = validate_rig_profile(valid_profile())
        self.assertEqual(result["rig_id"], "alpha-face-v01")
        self.assertIsInstance(result["visemes"]["sil"], tuple)
        self.assertEqual(result["visemes"]["sil"], ("mouth_rest",))

    def test_rejects_missing_required_facial_control(self):
        data = valid_profile()
        data["controls"] = [c for c in data["controls"] if c["name"] != "jaw_open"]
        with self.assertRaisesRegex(RigContractError, "missing required facial controls"):
            validate_rig_profile(data)

    def test_rejects_duplicate_control_names(self):
        data = valid_profile()
        data["controls"].append(dict(data["controls"][0]))
        with self.assertRaisesRegex(RigContractError, "duplicate control"):
            validate_rig_profile(data)

    def test_rejects_non_finite_or_inverted_ranges(self):
        for low, high in [(1.0, 1.0), (2.0, 1.0), (float("nan"), 1.0), (0.0, float("inf"))]:
            data = valid_profile()
            data["controls"][0]["min"] = low
            data["controls"][0]["max"] = high
            with self.subTest(low=low, high=high):
                with self.assertRaises(RigContractError):
                    validate_rig_profile(data)

    def test_rejects_asset_path_traversal(self):
        data = valid_profile()
        data["asset"]["mesh"] = "../outside/alpha.glb"
        with self.assertRaisesRegex(RigContractError, "must not escape"):
            validate_rig_profile(data)

    def test_rejects_incomplete_viseme_vocabulary(self):
        data = valid_profile()
        del data["visemes"]["TH"]
        with self.assertRaisesRegex(RigContractError, "viseme map"):
            validate_rig_profile(data)

    def test_rejects_unknown_viseme_control(self):
        data = valid_profile()
        data["visemes"]["aa"] = ["not_a_real_control"]
        with self.assertRaisesRegex(RigContractError, "unknown control"):
            validate_rig_profile(data)

    def test_rejects_non_blendshape_viseme_control(self):
        data = valid_profile()
        data["visemes"]["aa"] = ["head_yaw"]
        with self.assertRaisesRegex(RigContractError, "blendshape controls only"):
            validate_rig_profile(data)

    def test_rejects_duplicate_expression_controls(self):
        data = valid_profile()
        data["expressions"]["joyful"] = ["mouth_rest", "mouth_rest"]
        with self.assertRaisesRegex(RigContractError, "duplicate controls"):
            validate_rig_profile(data)

    def test_loads_profile_from_regular_json_file(self):
        data = valid_profile()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "rig.json"
            path.write_text(json.dumps(data), encoding="utf-8")
            result = load_rig_profile(path)
            self.assertEqual(result["rig_id"], "alpha-face-v01")

    def test_rejects_missing_profile_file(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(RigContractError, "regular, non-symlink"):
                load_rig_profile(Path(directory) / "missing.json")


if __name__ == "__main__":
    unittest.main()
