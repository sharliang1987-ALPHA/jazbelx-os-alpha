"""Validate the ALPHA pelvis-to-thigh transition design contract.

Read-only schema and safety checks. This does not generate or approve geometry.
"""
from __future__ import annotations

REQUIRED_REGIONS = {
    "lower_abdomen", "left_inguinal_transition", "right_inguinal_transition",
    "central_groin_bridge", "left_gluteal_transition", "right_gluteal_transition",
    "left_thigh_root", "right_thigh_root",
}
REQUIRED_TESTS = {
    "hip_flexion_left_and_right", "hip_extension_left_and_right",
    "hip_abduction_left_and_right", "hip_adduction_left_and_right",
    "pelvis_forward_tilt", "pelvis_backward_tilt",
    "combined_hip_flexion_and_abduction",
}
REQUIRED_GATES = {
    "source_reference_alignment_review", "blender_surface_intersection_review",
    "boundary_loop_correspondence_review", "groin_fold_visual_review",
    "gluteal_flow_visual_review", "deformation_tests_passed",
    "manifold_validation_passed", "quad_topology_approved", "rig_ready",
}

def validate_contract(data):
    if not isinstance(data, dict):
        raise ValueError("contract must be a dictionary")
    errors = []
    if data.get("stage") != "DESIGN_CONTRACT_ONLY":
        errors.append("stage must remain DESIGN_CONTRACT_ONLY")
    for flag in ("anatomy_verified", "photo_dimensions_verified", "quad_topology_approved", "rig_ready"):
        if data.get(flag) is not False:
            errors.append(f"{flag} must remain false")
    if data.get("source_photos_must_remain_unchanged") is not True:
        errors.append("source photos must be protected")
    if data.get("source_body_preview_must_remain_unchanged") is not True:
        errors.append("source body preview must be protected")

    scaffolds = data.get("existing_scaffolds", {})
    if scaffolds.get("torso_boundary_segments") != 32:
        errors.append("torso boundary segment count must match current scaffold (32)")
    if scaffolds.get("thigh_root_segments") != 24:
        errors.append("thigh root segment count must match current scaffold (24)")
    for key in ("torso_pelvis_object", "left_thigh_object", "right_thigh_object",
                "left_hip_guide", "right_hip_guide"):
        if not isinstance(scaffolds.get(key), str) or not scaffolds[key]:
            errors.append(f"missing scaffold reference: {key}")

    transition = data.get("transition_requirements", {})
    required_true = (
        "single_pelvis_shell_branches_to_two_thigh_roots",
        "dedicated_bifurcation_patch_required",
        "thigh_root_loops_must_remain_distinct",
        "groin_bridge_must_be_explicitly_modeled",
        "gluteal_and_inguinal_flow_must_be_reviewed",
    )
    for key in required_true:
        if transition.get(key) is not True:
            errors.append(f"{key} must be true")
    prohibited_false = (
        "direct_torso_ring_to_single_thigh_ring_weld_allowed",
        "direct_32_to_24_loop_weld_allowed",
        "pole_vertices_at_groin_fold_allowed",
        "automatic_geometry_generation_allowed",
    )
    for key in prohibited_false:
        if transition.get(key) is not False:
            errors.append(f"{key} must be false")

    regions = data.get("required_surface_regions")
    if not isinstance(regions, list) or not REQUIRED_REGIONS.issubset(regions):
        errors.append("required surface regions are incomplete")
    elif len(regions) != len(set(regions)):
        errors.append("required surface regions must be unique")

    tests = data.get("required_deformation_tests")
    if not isinstance(tests, list) or not REQUIRED_TESTS.issubset(tests):
        errors.append("required deformation tests are incomplete")
    elif len(tests) != len(set(tests)):
        errors.append("required deformation tests must be unique")

    gates = data.get("acceptance_gates", {})
    if not REQUIRED_GATES.issubset(gates):
        errors.append("acceptance gates are incomplete")
    else:
        for key in REQUIRED_GATES:
            if gates[key] is not False:
                errors.append(f"acceptance gate must remain false until reviewed: {key}")

    shortcuts = data.get("prohibited_shortcuts", [])
    if "extend_elliptical_torso_loft_and_claim_leg_attachment" not in shortcuts:
        errors.append("elliptical loft extension shortcut must be prohibited")
    if "weld_32_vertex_torso_ring_directly_to_24_vertex_thigh_ring" not in shortcuts:
        errors.append("direct 32-to-24 weld shortcut must be prohibited")
    return {"valid": not errors, "errors": errors,
            "geometry_modified": False, "mesh_welded": False,
            "anatomy_verified": False, "quad_topology_approved": False,
            "rig_ready": False}

