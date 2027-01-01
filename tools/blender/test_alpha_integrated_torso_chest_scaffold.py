"""Pure-Python tests for integrated ALPHA torso/chest scaffold."""
import math
from build_alpha_integrated_torso_chest_scaffold import build_geometry, validate_params

PARAMS = {
    "breastSize": 0.5,
    "breastFirmness": 0.5,
    "modifiers": {
        "breast-volume-vert": 0.67,
        "breast/breast-point": 0.43
    }
}

def test_valid_params():
    assert validate_params(PARAMS) is True

def test_rejects_invalid_normalized_value():
    broken = {"breastSize": 1.2, "breastFirmness": 0.5, "modifiers": PARAMS["modifiers"]}
    try:
        validate_params(broken)
    except ValueError:
        pass
    else:
        raise AssertionError("out-of-range value must be rejected")

def test_expected_quad_counts():
    vertices, faces = build_geometry(PARAMS, 48, 64)
    assert len(vertices) == 49*64
    assert len(faces) == 48*64
    assert all(len(face) == 4 for face in faces)

def test_all_coordinates_are_finite():
    vertices, _ = build_geometry(PARAMS)
    assert all(math.isfinite(c) for vertex in vertices for c in vertex)

def test_parameter_change_changes_surface():
    changed = dict(PARAMS, breastSize=0.9)
    assert build_geometry(PARAMS)[0] != build_geometry(changed)[0]

def test_input_is_not_mutated():
    import copy
    before = copy.deepcopy(PARAMS)
    build_geometry(PARAMS)
    assert PARAMS == before

def test_open_top_and_bottom_boundaries_are_preserved():
    vertices, faces = build_geometry(PARAMS, 16, 32)
    assert len(vertices) == 17*32
    assert len(faces) == 16*32
    # Quad strip has no cap faces: every face spans adjacent vertical rows.
    assert all(max(face)//32 - min(face)//32 == 1 for face in faces)

if __name__ == "__main__":
    for test in (
        test_valid_params, test_rejects_invalid_normalized_value,
        test_expected_quad_counts, test_all_coordinates_are_finite,
        test_parameter_change_changes_surface, test_input_is_not_mutated,
        test_open_top_and_bottom_boundaries_are_preserved
    ):
        test()
    print("7 tests passed")
