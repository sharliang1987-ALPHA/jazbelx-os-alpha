"""Read-only pelvis/thigh boundary gap and orientation diagnostics."""
from __future__ import annotations
import json, math
from inspect_alpha_pelvis_boundary_correspondence import (
    OBJECTS, inspect_boundary_loops, choose_loop,
)
from register_alpha_pelvis_boundary_cycles import loop_points, resample_closed_polyline, SAMPLES

def bbox_gap(a, b):
    """Euclidean separation between axis-aligned bounds; zero if they overlap."""
    sq=0.0
    for (amin,amax),(bmin,bmax) in zip(a,b):
        gap=max(0.0, bmin-amax, amin-bmax)
        sq += gap*gap
    return math.sqrt(sq)

def nearest_distance_summary(a,b):
    if not a or not b: raise ValueError("point sets cannot be empty")
    ab=[min(math.dist(p,q) for q in b) for p in a]
    ba=[min(math.dist(q,p) for p in a) for q in b]
    return {
        "directed_a_to_b_max":max(ab), "directed_b_to_a_max":max(ba),
        "symmetric_hausdorff_sampled":max(max(ab),max(ba)),
        "mean_nearest_distance":(sum(ab)+sum(ba))/(len(ab)+len(ba)),
        "minimum_pair_distance":min(ab+ba),
    }

def normal_alignment(a,b):
    if a is None or b is None: return None
    return sum(x*y for x,y in zip(a,b))

def inspect_scene():
    import bpy
    selected={}
    report={"status":"READ_ONLY_BOUNDARY_GAP_ORIENTATION",
            "sample_count":SAMPLES,"pairs":{},
            "geometry_modified":False,"mesh_welded":False,
            "transforms_applied":False,"patch_created":False,
            "anatomy_verified":False}
    for key,(name,expected,mode) in OBJECTS.items():
        obj=bpy.data.objects.get(name)
        if obj is None or obj.type!="MESH":
            report.setdefault("errors",[]).append("Missing mesh: "+name); continue
        loops=inspect_boundary_loops(obj)
        chosen=choose_loop(loops,mode)
        if len(chosen["vertex_indices"])!=expected:
            report.setdefault("errors",[]).append("Boundary count mismatch: "+key); continue
        points=loop_points(obj,chosen)
        selected[key]={"points":resample_closed_polyline(points),
                       "metrics":chosen["metrics"]}
    for side in ("left_thigh","right_thigh"):
        if "pelvis" not in selected or side not in selected: continue
        p,t=selected["pelvis"],selected[side]
        pm,tm=p["metrics"],t["metrics"]
        report["pairs"]["pelvis_to_"+side]={
            "centroid_distance_world":math.dist(pm["centroid_world"],tm["centroid_world"]),
            "axis_aligned_bounds_gap_world":bbox_gap(pm["bounds_world"],tm["bounds_world"]),
            "sampled_nearest_distances":nearest_distance_summary(p["points"],t["points"]),
            "normal_dot":normal_alignment(pm["normal_world"],tm["normal_world"]),
            "pelvis_normal_world":pm["normal_world"],
            "thigh_normal_world":tm["normal_world"],
            "interpretation":"Proximity and orientation descriptors only; not a weld prescription."
        }
    report["all_three_loops_available"]=len(selected)==3
    report["next_gate"]="Use measured gaps to revise scaffold placement or design a transition patch; do not auto-bridge."
    print(json.dumps(report,indent=2)); return report

if __name__=="__main__": inspect_scene()
