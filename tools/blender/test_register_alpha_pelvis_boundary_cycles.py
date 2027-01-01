import math
from register_alpha_pelvis_boundary_cycles import resample_closed_polyline, register_cycles

def test_resampling_keeps_closed_loop_samples():
    pts=[(0,0,0),(2,0,0),(2,2,0),(0,2,0)]
    out=resample_closed_polyline(pts,8)
    assert len(out)==8
    assert out[0]==(0.0,0.0,0.0)
    assert out[2]==(2.0,0.0,0.0)

def test_resampling_rejects_degenerate_loop():
    try: resample_closed_polyline([(1,1,1)]*3,8)
    except ValueError: return
    assert False

def test_registration_finds_phase_shift():
    ref=[(math.cos(2*math.pi*i/12),math.sin(2*math.pi*i/12),0) for i in range(12)]
    cand=ref[4:]+ref[:4]
    result=register_cycles(ref,cand)
    assert result["rms_distance_world"] < 1e-9

def test_registration_finds_reversed_direction():
    ref=[(math.cos(2*math.pi*i/16),math.sin(2*math.pi*i/16),0) for i in range(16)]
    cand=list(reversed(ref))
    result=register_cycles(ref,cand)
    assert result["rms_distance_world"] < 1e-9

def test_registration_reports_nonzero_gap():
    ref=[(math.cos(2*math.pi*i/8),math.sin(2*math.pi*i/8),0) for i in range(8)]
    cand=[(x,y,z+0.25) for x,y,z in ref]
    result=register_cycles(ref,cand)
    assert abs(result["rms_distance_world"]-0.25) < 1e-9
    assert abs(result["max_distance_world"]-0.25) < 1e-9
