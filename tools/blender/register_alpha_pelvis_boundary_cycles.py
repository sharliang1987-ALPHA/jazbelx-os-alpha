"""Read-only cyclic registration and gap diagnostics for ALPHA pelvis/thigh loops."""
from __future__ import annotations
import json, math
from inspect_alpha_pelvis_boundary_correspondence import (
    OBJECTS, inspect_boundary_loops, choose_loop,
)

SAMPLES = 96
EPS = 1e-10

def resample_closed_polyline(points, count=SAMPLES):
    if len(points) < 3 or count < 3:
        raise ValueError("closed loop needs at least 3 points and samples")
    lengths = [math.dist(points[i], points[(i+1)%len(points)]) for i in range(len(points))]
    perimeter = sum(lengths)
    if perimeter <= EPS:
        raise ValueError("boundary perimeter is zero")
    cumulative = [0.0]
    for length in lengths:
        cumulative.append(cumulative[-1] + length)
    result = []
    edge = 0
    for k in range(count):
        target = perimeter * k / count
        while edge < len(lengths)-1 and cumulative[edge+1] < target:
            edge += 1
        span = lengths[edge]
        t = 0.0 if span <= EPS else (target-cumulative[edge])/span
        a, b = points[edge], points[(edge+1)%len(points)]
        result.append(tuple(a[j] + t*(b[j]-a[j]) for j in range(3)))
    return result

def register_cycles(reference, candidate):
    """Find cyclic phase and direction minimizing RMS; no transforms are applied."""
    if len(reference) != len(candidate) or len(reference) < 3:
        raise ValueError("registered sample arrays must have equal length >= 3")
    n = len(reference)
    best = None
    for direction in (1, -1):
        for shift in range(n):
            paired = [candidate[(shift + direction*i) % n] for i in range(n)]
            distances = [math.dist(a,b) for a,b in zip(reference,paired)]
            rms = math.sqrt(sum(d*d for d in distances)/n)
            maximum = max(distances)
            item = {"direction": direction, "phase_samples": shift,
                    "rms_distance_world": rms, "max_distance_world": maximum,
                    "mean_distance_world": sum(distances)/n}
            if best is None or (rms, maximum, shift, direction) < (
                best["rms_distance_world"], best["max_distance_world"],
                best["phase_samples"], best["direction"]):
                best = item
    return best

def loop_points(obj, loop):
    return [tuple(float((obj.matrix_world @ obj.data.vertices[i].co)[j]) for j in range(3))
            for i in loop["vertex_indices"]]

def inspect_scene():
    import bpy
    selected, objects = {}, {}
    report = {"status":"READ_ONLY_CYCLIC_REGISTRATION", "sample_count":SAMPLES,
              "pairs":{}, "geometry_modified":False, "mesh_welded":False,
              "vertices_reordered":False, "registration_approved":False,
              "anatomy_verified":False}
    for key,(name,expected,mode) in OBJECTS.items():
        obj=bpy.data.objects.get(name)
        if obj is None or obj.type!="MESH":
            report.setdefault("errors",[]).append("Missing mesh: "+name); continue
        loops=inspect_boundary_loops(obj)
        chosen=choose_loop(loops,mode)
        if len(chosen["vertex_indices"]) != expected:
            report.setdefault("errors",[]).append("Boundary count mismatch: "+key); continue
        selected[key]=resample_closed_polyline(loop_points(obj,chosen))
        objects[key]=chosen
    for side in ("left_thigh","right_thigh"):
        if "pelvis" not in selected or side not in selected: continue
        report["pairs"][f"pelvis_to_{side}"] = register_cycles(selected["pelvis"],selected[side])
        report["pairs"][f"pelvis_to_{side}"]["interpretation"] = (
            "Best cyclic geometric alignment only; not anatomical vertex correspondence."
        )
    report["all_three_loops_available"]=len(selected)==3
    report["next_gate"]="Review world-space gaps and loop orientation; do not build a patch until placement and scale are justified."
    print(json.dumps(report,indent=2)); return report

if __name__=="__main__":
    inspect_scene()
