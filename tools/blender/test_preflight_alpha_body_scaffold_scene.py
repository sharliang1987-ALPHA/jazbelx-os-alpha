from preflight_alpha_body_scaffold_scene import summarize_mesh_counts

def test_counts_all_quads():
    result=summarize_mesh_counts(192,352,[4]*160)
    assert result=={"vertices":192,"edges":352,"faces":160,"quad_faces":160,"non_quad_faces":0}

def test_counts_mixed_faces():
    result=summarize_mesh_counts(8,12,[4,3,5])
    assert result["quad_faces"]==1
    assert result["non_quad_faces"]==2
