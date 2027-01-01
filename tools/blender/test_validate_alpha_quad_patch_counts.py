from validate_alpha_quad_patch_counts import validate_counts, minimum_quad_patch_counts

def test_minimal_three_boundary_quad_count_identity():
    counts=minimum_quad_patch_counts((32,24,24),0)
    assert counts=={"vertices":80,"edges":122,"faces":41,
                    "boundary_vertices":80,"interior_vertices":0}
    report=validate_counts(counts["vertices"],counts["edges"],counts["faces"])
    assert report["pair_of_pants_count_contract"] is True
    assert report["euler_characteristic"]==-1

def test_one_interior_vertex_preserves_euler_and_quad_identity():
    counts=minimum_quad_patch_counts((32,24,24),1)
    report=validate_counts(counts["vertices"],counts["edges"],counts["faces"])
    assert report["pair_of_pants_count_contract"] is True

def test_wrong_euler_characteristic_rejected():
    report=validate_counts(80,121,41)
    assert report["pair_of_pants_count_contract"] is False

def test_wrong_boundary_total_rejected_by_quad_identity():
    report=validate_counts(80,123,41)
    assert report["all_quad_edge_incidence_identity"] is False

def test_non_three_boundary_contract_rejected():
    report=validate_counts(56,86,31,(32,24))
    assert report["pair_of_pants_count_contract"] is False
