from validate_alpha_patch_orientability import analyze_orientability

def test_orientable_quad_strip():
    faces=[(0,1,5,4),(1,2,6,5),(2,3,7,6)]
    result=analyze_orientability(faces)
    assert result["valid_input"] is True
    assert result["orientable"] is True
    assert result["contradiction_count"]==0

def test_reversed_face_can_be_reoriented():
    faces=[(0,1,5,4),(2,1,5,6),(2,3,7,6)]
    result=analyze_orientability(faces)
    assert result["orientable"] is True
    assert result["orientation_flip_assignment"]

def test_invalid_repeated_vertex_face():
    result=analyze_orientability([(0,1,1,2)])
    assert result["valid_input"] is False
    assert result["orientable"] is False

def test_nonmanifold_shared_edge_rejected():
    faces=[(0,1,2),(1,0,3),(0,1,4)]
    result=analyze_orientability(faces)
    assert result["valid_input"] is False
    assert result["orientable"] is False
    assert any("non-manifold" in e for e in result["errors"])

def test_single_open_quad_is_orientable():
    result=analyze_orientability([(0,1,2,3)])
    assert result["orientable"] is True
    assert result["boundary_edge_count"]==4
