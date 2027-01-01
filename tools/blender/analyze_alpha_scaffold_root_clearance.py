"""Pure-Python clearance analysis of provisional pelvis and thigh boundary loops.

This analyzes the exact coordinates emitted by the existing scaffold generators.
It does not inspect a Blender scene or establish anatomical correctness.
"""
from __future__ import annotations
import math
from build_alpha_torso_quad_scaffold import build_vertices_faces, SEGMENTS as TORSO_SEGMENTS
from build_alpha_limb_quad_scaffolds import build_segment_geometry, LIMB_SEGMENTS, SEGMENTS as LIMB_SEGMENTS_COUNT

def _nearest_summary(a,b):
    ab=[min(math.dist(p,q) for q in b) for p in a]
    ba=[min(math.dist(q,p) for p in a) for q in b]
    return {
        "minimum_vertex_pair_distance":min(ab+ba),
        "mean_nearest_vertex_distance":(sum(ab)+sum(ba))/(len(ab)+len(ba)),
        "max_nearest_vertex_distance":max(max(ab),max(ba)),
    }

def analyze():
    torso_vertices,_=build_vertices_faces()
    pelvis=torso_vertices[-TORSO_SEGMENTS:]
    by_name={row[0]:row for row in LIMB_SEGMENTS}
    result={
        "status":"PROVISIONAL_COORDINATE_CLEARANCE_ONLY",
        "units":"generator coordinate units; not centimeters",
        "torso_pelvis_boundary_vertex_count":len(pelvis),
        "thigh_root_boundary_vertex_count":LIMB_SEGMENTS_COUNT,
        "pairs":{},
        "scene_transform_assumption":"identity transforms, matching the builders' newly created objects",
        "anatomy_verified":False,
        "blender_scene_inspected":False,
        "weld_or_patch_created":False,
    }
    for side in ("L","R"):
        row=by_name["Thigh_"+side]
        thigh,_=build_segment_geometry(row[1],row[2],row[3],row[4])
        root=thigh[:LIMB_SEGMENTS_COUNT]
        result["pairs"]["pelvis_to_thigh_"+side]=_nearest_summary(pelvis,root)
    return result

if __name__=="__main__":
    import json
    print(json.dumps(analyze(),indent=2))
