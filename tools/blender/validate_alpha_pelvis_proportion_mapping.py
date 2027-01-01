"""Read-only validation of ALPHA pelvis proportion source mapping."""
from __future__ import annotations

EXPECTED = {
    "muscle": 0.70,
    "weight": 0.40,
    "height": 0.50,
    "proportions": 0.70,
    "modifiers.hip/hip-scale-depth": 0.50,
    "modifiers.buttocks/buttocks-volume": 0.58,
    "modifiers.armslegs/upperleg-fat": 0.32,
    "modifiers.armslegs/upperleg-muscle": 0.44,
    "modifiers.armslegs/lowerleg-fat": 0.32,
    "modifiers.armslegs/lowerleg-muscle": 0.41,
}
REQUIRED_GATES = {
    "source_parameter_match_verified",
    "front_reference_alignment_review",
    "side_reference_alignment_review",
    "rear_reference_alignment_review",
    "three_quarter_reference_alignment_review",
    "pelvis_depth_calibrated",
    "gluteal_volume_calibrated",
    "thigh_root_alignment_review",
    "anatomy_verified",
    "quad_topology_approved",
    "rig_ready",
}

def validate_mapping(data):
    errors = []
    if not isinstance(data, dict):
        return {"valid": False, "errors": ["mapping must be an object"]}
    if data.get("stage") != "REFERENCE_MAPPING_ONLY":
        errors.append("stage must remain REFERENCE_MAPPING_ONLY")
    if data.get("physical_measurements_in_centimeters_available") is not False:
        errors.append("mapping must not claim physical centimeter measurements")
    if data.get("source_photos_must_remain_unchanged") is not True:
        errors.append("source photos must remain unchanged")
    params = data.get("parameters", {})
    for key, expected in EXPECTED.items():
        item = params.get(key)
        if not isinstance(item, dict) or item.get("value") != expected:
            errors.append(f"source parameter mismatch: {key}")
        elif item.get("direct_radius_mapping") is not False:
            errors.append(f"direct radius mapping must remain disabled: {key}")
    scaffold = data.get("existing_provisional_scaffold", {})
    if scaffold.get("coordinate_status") != "provisional_not_photo_measured":
        errors.append("scaffold coordinates must remain marked provisional")
    policy = data.get("mapping_policy", {})
    for key in (
        "normalized_controls_must_not_be_interpreted_as_centimeters",
        "pelvis_depth_must_be_calibrated_against_side_reference",
        "gluteal_volume_must_be_calibrated_against_side_and_rear_references",
        "left_right_asymmetry_requires_reference_evidence",
    ):
        if policy.get(key) is not True:
            errors.append(f"required mapping policy missing: {key}")
    if policy.get("automatic_geometry_generation_allowed") is not False:
        errors.append("automatic geometry generation must remain disabled")
    gates = data.get("acceptance_gates", {})
    if not REQUIRED_GATES.issubset(gates):
        errors.append("acceptance gates incomplete")
    else:
        if gates.get("source_parameter_match_verified") is not True:
            errors.append("source parameter match must be marked verified")
        for key in REQUIRED_GATES - {"source_parameter_match_verified"}:
            if gates.get(key) is not False:
                errors.append(f"visual/anatomical acceptance gate must remain false: {key}")
    return {
        "valid": not errors,
        "errors": errors,
        "geometry_modified": False,
        "automatic_geometry_generated": False,
        "anatomy_verified": False,
        "quad_topology_approved": False,
        "rig_ready": False,
    }
