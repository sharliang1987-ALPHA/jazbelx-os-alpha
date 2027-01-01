"""Validate the ALPHA pelvis bifurcation specification without generating geometry."""
from __future__ import annotations

EXPECTED_BOUNDARIES = {
    "pelvis_outer": ("pelvis_boundary", 32),
    "thigh_left": ("left_thigh_boundary", 24),
    "thigh_right": ("right_thigh_boundary", 24),
}
REQUIRED_REGIONS = {
    "lower_abdominal_center", "left_inguinal_fan", "right_inguinal_fan",
    "central_groin_bridge", "left_inner_thigh_transition",
    "right_inner_thigh_transition", "left_gluteal_fan", "right_gluteal_fan",
    "left_outer_hip_transition", "right_outer_hip_transition",
}
REQUIRED_GATES = {
    "boundary_correspondence_verified", "connected_patch_verified",
    "orientability_verified", "euler_characteristic_verified",
    "all_faces_quads_verified", "manifold_validation_passed",
    "groin_fold_visual_review", "inguinal_flow_visual_review",
    "gluteal_flow_visual_review", "reference_alignment_review",
    "deformation_tests_passed", "quad_topology_approved", "rig_ready",
}

def validate_spec(data):
    errors = []
    if not isinstance(data, dict):
        return {"valid": False, "errors": ["spec must be an object"]}
    if data.get("stage") != "TOPOLOGY_LAYOUT_SPECIFICATION_ONLY":
        errors.append("stage must remain specification-only")
    if data.get("geometry_generated") is not False:
        errors.append("this block must not claim generated geometry")
    if data.get("source_photos_must_remain_unchanged") is not True:
        errors.append("source photos must remain unchanged")
    if data.get("source_scaffolds_must_remain_unchanged") is not True:
        errors.append("source scaffolds must remain unchanged")
    boundary = data.get("boundary_contract", {})
    if boundary.get("connected_patch_count") != 1 or boundary.get("boundary_loop_count") != 3:
        errors.append("patch must have one connected surface and three boundaries")
    for loop_id, (key, segments) in EXPECTED_BOUNDARIES.items():
        item = boundary.get(key, {})
        if item.get("loop_id") != loop_id or item.get("segments") != segments:
            errors.append(f"boundary mismatch: {loop_id}")
    if boundary.get("direct_loop_weld_allowed") is not False:
        errors.append("direct boundary weld must remain prohibited")
    if boundary.get("boundary_loops_must_remain_distinct") is not True:
        errors.append("three boundary loops must remain distinct")
    if boundary.get("boundary_loop_caps_allowed") is not False:
        errors.append("boundary caps must remain prohibited")
    regions = set(data.get("required_flow_regions", []))
    if not REQUIRED_REGIONS.issubset(regions):
        errors.append("required anatomical flow regions are incomplete")
    topology = data.get("topology_constraints", {})
    expected = {
        "surface_connected": True, "orientable_surface": True, "genus": 0,
        "boundary_count": 3, "euler_characteristic_expected": -1,
        "extra_boundary_loops_allowed": False, "non_manifold_edges_allowed": False,
        "boundary_vertices_must_have_boundary_degree_two": True,
        "groin_pole_vertices_allowed": False, "n_gon_faces_allowed_in_final_patch": False,
        "triangles_allowed_in_final_patch": False,
    }
    for key, value in expected.items():
        if topology.get(key) != value:
            errors.append(f"topology constraint mismatch: {key}")
    gates = data.get("acceptance_gates", {})
    if not REQUIRED_GATES.issubset(gates):
        errors.append("acceptance gates incomplete")
    else:
        for key in REQUIRED_GATES:
            if gates.get(key) is not False:
                errors.append(f"acceptance gate must remain false: {key}")
    return {
        "valid": not errors,
        "errors": errors,
        "geometry_generated": False,
        "mesh_welded": False,
        "anatomy_verified": False,
        "quad_topology_approved": False,
        "rig_ready": False,
    }
