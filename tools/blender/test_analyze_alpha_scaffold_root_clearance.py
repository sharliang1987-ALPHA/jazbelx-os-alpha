from analyze_alpha_scaffold_root_clearance import analyze

def test_reports_both_thigh_root_clearances():
    result=analyze()
    assert result["status"]=="PROVISIONAL_COORDINATE_CLEARANCE_ONLY"
    assert set(result["pairs"])=={"pelvis_to_thigh_L","pelvis_to_thigh_R"}
    for metrics in result["pairs"].values():
        assert metrics["minimum_vertex_pair_distance"]>0
        assert metrics["mean_nearest_vertex_distance"]>0
        assert metrics["max_nearest_vertex_distance"]>=metrics["minimum_vertex_pair_distance"]

def test_does_not_claim_scene_or_anatomy_validation():
    result=analyze()
    assert result["blender_scene_inspected"] is False
    assert result["anatomy_verified"] is False
    assert result["weld_or_patch_created"] is False
