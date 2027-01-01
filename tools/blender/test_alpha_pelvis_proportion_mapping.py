"""Tests for read-only ALPHA pelvis proportion mapping."""
from validate_alpha_pelvis_proportion_mapping import validate_mapping

DATA = {
    "stage": "REFERENCE_MAPPING_ONLY",
    "physical_measurements_in_centimeters_available": False,
    "source_photos_must_remain_unchanged": True,
    "parameters": {
        "muscle": {"value": 0.70, "direct_radius_mapping": False},
        "weight": {"value": 0.40, "direct_radius_mapping": False},
        "height": {"value": 0.50, "direct_radius_mapping": False},
        "proportions": {"value": 0.70, "direct_radius_mapping": False},
        "modifiers.hip/hip-scale-depth": {"value": 0.50, "direct_radius_mapping": False},
        "modifiers.buttocks/buttocks-volume": {"value": 0.58, "direct_radius_mapping": False},
        "modifiers.armslegs/upperleg-fat": {"value": 0.32, "direct_radius_mapping": False},
        "modifiers.armslegs/upperleg-muscle": {"value": 0.44, "direct_radius_mapping": False},
        "modifiers.armslegs/lowerleg-fat": {"value": 0.32, "direct_radius_mapping": False},
        "modifiers.armslegs/lowerleg-muscle": {"value": 0.41, "direct_radius_mapping": False}
    },
    "existing_provisional_scaffold": {"coordinate_status": "provisional_not_photo_measured"},
    "mapping_policy": {
        "normalized_controls_must_not_be_interpreted_as_centimeters": True,
        "pelvis_depth_must_be_calibrated_against_side_reference": True,
        "gluteal_volume_must_be_calibrated_against_side_and_rear_references": True,
        "left_right_asymmetry_requires_reference_evidence": True,
        "automatic_geometry_generation_allowed": False
    },
    "acceptance_gates": {
        "source_parameter_match_verified": True,
        "front_reference_alignment_review": False,
        "side_reference_alignment_review": False,
        "rear_reference_alignment_review": False,
        "three_quarter_reference_alignment_review": False,
        "pelvis_depth_calibrated": False,
        "gluteal_volume_calibrated": False,
        "thigh_root_alignment_review": False,
        "anatomy_verified": False,
        "quad_topology_approved": False,
        "rig_ready": False
    }
}

def test_mapping_passes_with_source_values():
    assert validate_mapping(DATA)["valid"] is True

def test_rejects_wrong_hip_depth_value():
    import copy
    broken = copy.deepcopy(DATA)
    broken["parameters"]["modifiers.hip/hip-scale-depth"]["value"] = 0.51
    assert validate_mapping(broken)["valid"] is False

def test_rejects_centimeter_claim():
    import copy
    broken = copy.deepcopy(DATA)
    broken["physical_measurements_in_centimeters_available"] = True
    assert validate_mapping(broken)["valid"] is False

def test_rejects_automatic_geometry_generation():
    import copy
    broken = copy.deepcopy(DATA)
    broken["mapping_policy"]["automatic_geometry_generation_allowed"] = True
    assert validate_mapping(broken)["valid"] is False

def test_keeps_anatomy_and_rig_unapproved():
    result = validate_mapping(DATA)
    assert result["anatomy_verified"] is False
    assert result["quad_topology_approved"] is False
    assert result["rig_ready"] is False

if __name__ == "__main__":
    for test in (
        test_mapping_passes_with_source_values,
        test_rejects_wrong_hip_depth_value,
        test_rejects_centimeter_claim,
        test_rejects_automatic_geometry_generation,
        test_keeps_anatomy_and_rig_unapproved,
    ):
        test()
    print("5 tests passed")
