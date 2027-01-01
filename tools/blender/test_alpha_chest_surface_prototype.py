"""Pure-Python tests for the ALPHA chest surface prototype."""
from build_alpha_chest_surface_prototype import build_chest_surface_geometry, validate_body_params

PARAMS = {
    "breastSize": 0.5,
    "breastFirmness": 0.5,
    "modifiers": {
        "breast-volume-vert": 0.67,
        "breast/breast-point": 0.43,
    },
}

def test_parameter_validation_accepts_ara_values():
    assert validate_body_params(PARAMS) is True

def test_parameter_validation_rejects_missing_modifier():
    broken = {"breastSize": 0.5, "breastFirmness": 0.5, "modifiers": {}}
    try:
        validate_body_params(broken)
    except ValueError:
        pass
    else:
        raise AssertionError("missing breast modifier must be rejected")

def test_geometry_is_quad_grid_with_expected_counts():
    vertices, faces = build_chest_surface_geometry(PARAMS, 24, 64)
    assert len(vertices) == 25 * 64
    assert len(faces) == 24 * 64
    assert all(len(face) == 4 for face in faces)

def test_geometry_contains_only_finite_coordinates():
    vertices, _ = build_chest_surface_geometry(PARAMS)
    assert all(len(v) == 3 and all(__import__("math").isfinite(c) for c in v) for v in vertices)

def test_breast_size_changes_front_surface():
    small = dict(PARAMS, breastSize=0.0)
    large = dict(PARAMS, breastSize=1.0)
    a, _ = build_chest_surface_geometry(small)
    b, _ = build_chest_surface_geometry(large)
    assert a != b

def test_source_parameters_are_not_mutated():
    import copy
    original = copy.deepcopy(PARAMS)
    build_chest_surface_geometry(PARAMS)
    assert PARAMS == original

if __name__ == "__main__":
    for test in (
        test_parameter_validation_accepts_ara_values,
        test_parameter_validation_rejects_missing_modifier,
        test_geometry_is_quad_grid_with_expected_counts,
        test_geometry_contains_only_finite_coordinates,
        test_breast_size_changes_front_surface,
        test_source_parameters_are_not_mutated,
    ):
        test()
    print("6 tests passed")
