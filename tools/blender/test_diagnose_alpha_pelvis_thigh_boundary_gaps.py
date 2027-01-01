import math
from diagnose_alpha_pelvis_thigh_boundary_gaps import bbox_gap, nearest_distance_summary, normal_alignment

def test_bbox_gap_separated_axes():
    assert abs(bbox_gap([[0,1],[0,1],[0,1]],[[2,3],[0,1],[0,1]])-1.0)<1e-9

def test_bbox_gap_overlap_is_zero():
    assert bbox_gap([[0,2],[0,2],[0,2]],[[1,3],[1,3],[1,3]])==0.0

def test_nearest_distance_parallel_points():
    a=[(0,0,0),(1,0,0)]
    b=[(0,0,0.25),(1,0,0.25)]
    r=nearest_distance_summary(a,b)
    assert abs(r["symmetric_hausdorff_sampled"]-0.25)<1e-9
    assert abs(r["mean_nearest_distance"]-0.25)<1e-9

def test_nearest_distance_rejects_empty():
    try: nearest_distance_summary([],[(0,0,0)])
    except ValueError: return
    assert False

def test_normal_alignment():
    assert normal_alignment([1,0,0],[0,1,0])==0
    assert normal_alignment([1,0,0],[-1,0,0])==-1
