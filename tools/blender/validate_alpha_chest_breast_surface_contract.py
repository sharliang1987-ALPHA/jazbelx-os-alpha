"""Read-only validation of ALPHA chest/breast surface design contract."""
from __future__ import annotations

REQUIRED_REGIONS = {
    "upper_thorax", "clavicle_and_deltoid_transition",
    "left_pectoral_transition", "right_pectoral_transition",
    "left_breast_volume", "right_breast_volume", "central_sternal_region",
    "left_inframammary_transition", "right_inframammary_transition",
    "lateral_chest_to_axilla_transition", "lower_ribcage_to_upper_abdomen",
}
REQUIRED_TESTS = {
    "neutral_standing", "arms_down", "arms_forward", "arms_overhead",
    "torso_twist_left_and_right", "torso_flexion_and_extension",
    "shoulder_protraction_and_retraction", "breathing_expansion",
}
REQUIRED_GATES = {
    "canonical_reference_alignment_review", "front_side_three_quarter_visual_review",
    "breast_volume_surface_continuity_review", "sternal_region_continuity_review",
    "inframammary_transition_review", "axillary_transition_review",
    "deformation_tests_passed", "manifold_validation_passed",
    "surface_topology_approved", "rig_ready",
}

def validate_contract(data):
    if not isinstance(data, dict):
        raise ValueError("contract must be a dictionary")
    errors = []
    if data.get("stage") != "DESIGN_CONTRACT_ONLY":
        errors.append("stage must remain DESIGN_CONTRACT_ONLY")
    for key in ("anatomy_verified", "photo_dimensions_verified", "surface_topology_approved", "rig_ready"):
        if data.get(key) is not False:
            errors.append(f"{key} must remain false")
    for key in ("source_photos_must_remain_unchanged", "source_body_preview_must_remain_unchanged"):
        if data.get(key) is not True:
            errors.append(f"{key} must remain true")
    if data.get("existing_torso_object") != "ALPHA_TorsoPelvis_QuadScaffold_v0_1":
        errors.append("existing torso scaffold reference mismatch")
    principles = data.get("design_principles", {})
    required_true = (
        "breast_volumes_integrated_into_torso_surface",
        "sternal_cleavage_region_must_remain_continuous",
        "left_right_symmetry_is_initial_scaffold_only",
        "final_asymmetry_must_follow_reference_evidence",
        "volume_must_follow_ribcage_and_pectoral_transition",
        "inframammary_fold_must_be_modeled_as_surface_transition",
        "nipple_areola_detail_requires_reference_review",
    )
    for key in required_true:
        if principles.get(key) is not True:
            errors.append(f"{key} must be true")
    for key in ("independent_sphere_or_capsule_attachments_allowed", "automatic_anatomy_approval_allowed"):
        if principles.get(key) is not False:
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
                errors.append(f"acceptance gate must remain false: {key}")
    shortcuts = data.get("prohibited_shortcuts", [])
    for shortcut in (
        "attach_two_spheres_to_front_of_torso",
        "use_unreferenced_measurements_as_final_anatomy",
        "create_deep_cleavage_by_intersecting_separate_meshes",
        "modify_canonical_source_photographs",
    ):
        if shortcut not in shortcuts:
            errors.append(f"missing prohibited shortcut: {shortcut}")
    return {
        "valid": not errors, "errors": errors, "geometry_modified": False,
        "anatomy_verified": False, "surface_topology_approved": False, "rig_ready": False,
    }
