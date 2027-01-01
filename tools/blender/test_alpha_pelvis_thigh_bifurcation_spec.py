"""Tests for the ALPHA pelvis bifurcation topology specification."""
from validate_alpha_pelvis_thigh_bifurcation_spec import validate_spec

DATA = {
    "stage": "TOPOLOGY_LAYOUT_SPECIFICATION_ONLY",
    "geometry_generated": False,
    "source_photos_must_remain_unchanged": True,
    "source_scaffolds_must_remain_unchanged": True,
    "boundary_contract": {
        "connected_patch_count": 1, "boundary_loop_count": 3,
        "pelvis_boundary": {"loop_id": "pelvis_outer", "segments": 32},
        "left_thigh_boundary": {"loop_id": "thigh_left", "segments": 24},
        "right_thigh_boundary": {"loop_id": "thigh_right", "segments": 24},
        "direct_loop_weld_allowed": False, "boundary_loop_caps_allowed": False,
        "boundary_loops_must_remain_distinct": True
    },
    "required_flow_regions": [
        "lower_abdominal_center", "left_inguinal_fan", "right_inguinal_fan",
        "central_groin_bridge", "left_inner_thigh_transition",
        "right_inner_thigh_transition", "left_gluteal_fan", "right_gluteal_fan",
        "left_outer_hip_transition", "right_outer_hip_transition"
    ],
    "topology_constraints": {
        "surface_connected": True, "orientable_surface": True, "genus": 0,
        "boundary_count": 3, "euler_characteristic_expected": -1,
        "extra_boundary_loops_allowed": False, "non_manifold_edges_allowed": False,
        "boundary_vertices_must_have_boundary_degree_two": True,
        "groin_pole_vertices_allowed": False, "n_gon_faces_allowed_in_final_patch": False,
        "triangles_allowed_in_final_patch": False
    },
    "acceptance_gates": {
        "boundary_correspondence_verified": False, "connected_patch_verified": False,
        "orientability_verified": False, "euler_characteristic_verified": False,
        "all_faces_quads_verified": False, "manifold_validation_passed": False,
        "groin_fold_visual_review": False, "inguinal_flow_visual_review": False,
        "gluteal_flow_visual_review": False, "reference_alignment_review": False,
        "deformation_tests_passed": False, "quad_topology_approved": False,
        "rig_ready": False
    }
}

def test_valid_specification():
    assert validate_spec(DATA)["valid"] is True

def test_rejects_direct_weld():
    import copy
    broken = copy.deepcopy(DATA)
    broken["boundary_contract"]["direct_loop_weld_allowed"] = True
    assert validate_spec(broken)["valid"] is False

def test_rejects_wrong_boundary_count():
    import copy
    broken = copy.deepcopy(DATA)
    broken["boundary_contract"]["boundary_loop_count"] = 2
    assert validate_spec(broken)["valid"] is False

def test_rejects_missing_groin_bridge():
    import copy
    broken = copy.deepcopy(DATA)
    broken["required_flow_regions"].remove("central_groin_bridge")
    assert validate_spec(broken)["valid"] is False

def test_keeps_acceptance_gates_closed():
    result = validate_spec(DATA)
    assert result["quad_topology_approved"] is False
    assert result["rig_ready"] is False
    assert result["geometry_generated"] is False

if __name__ == "__main__":
    for test in (test_valid_specification, test_rejects_direct_weld,
                 test_rejects_wrong_boundary_count, test_rejects_missing_groin_bridge,
                 test_keeps_acceptance_gates_closed):
        test()
    print("5 tests passed")
