"""Read-only continuity diagnostics for provisional ALPHA limb segment pairs.

Checks center/radius continuity at elbow and knee endpoints. It does not weld,
create transition patches, or validate shoulder/hip attachment to the torso.
"""
from __future__ import annotations
import json
import math
from build_alpha_limb_quad_scaffolds import LIMB_SEGMENTS

PAIRS = (
    ("Elbow_L", "ArmUpper_L", "ArmFore_L"),
    ("Elbow_R", "ArmUpper_R", "ArmFore_R"),
    ("Knee_L", "Thigh_L", "Shin_L"),
    ("Knee_R", "Thigh_R", "Shin_R"),
)

def _distance(a, b):
    return math.sqrt(sum((a[i] - b[i]) ** 2 for i in range(3)))

def _unit_direction(start, end):
    delta = tuple(end[i] - start[i] for i in range(3))
    length = math.sqrt(sum(v * v for v in delta))
    if length <= 1e-8:
        raise ValueError("segment endpoints must be distinct")
    return tuple(v / length for v in delta)

def _angle_degrees(a, b):
    dot = max(-1.0, min(1.0, sum(a[i] * b[i] for i in range(3))))
    return math.degrees(math.acos(dot))

def inspect_pair(first, second, center_tolerance=1e-8, radius_tolerance=1e-8):
    if center_tolerance < 0 or radius_tolerance < 0:
        raise ValueError("tolerances must be non-negative")
    _, a0, a1, ar0, ar1 = first
    _, b0, b1, br0, br1 = second
    center_gap = _distance(a1, b0)
    radius_gap = abs(ar1 - br0)
    incoming = _unit_direction(a0, a1)
    outgoing = _unit_direction(b0, b1)
    bend_angle = _angle_degrees(incoming, outgoing)
    return {
        "center_gap": center_gap,
        "radius_gap": radius_gap,
        "bend_angle_degrees": bend_angle,
        "center_continuous": center_gap <= center_tolerance,
        "radius_continuous": radius_gap <= radius_tolerance,
        "endpoint_parameters_match": center_gap <= center_tolerance and radius_gap <= radius_tolerance,
        "welded": False,
        "transition_topology_approved": False,
    }

def validate_limb_junctions(segments=LIMB_SEGMENTS):
    by_name = {item[0]: item for item in segments}
    results = {}
    for label, first_name, second_name in PAIRS:
        if first_name not in by_name or second_name not in by_name:
            raise ValueError(f"missing segment required for {label}")
        results[label] = inspect_pair(by_name[first_name], by_name[second_name])
    return {
        "status": "PARAMETRIC_CONTINUITY_CHECK_COMPLETE",
        "junctions": results,
        "junction_count": len(results),
        "all_endpoint_parameters_match": all(x["endpoint_parameters_match"] for x in results.values()),
        "shoulder_torso_attachment_checked": False,
        "hip_pelvis_attachment_checked": False,
        "mesh_welded": False,
        "anatomy_verified": False,
        "quad_topology_approved": False,
        "rig_ready": False,
        "note": "Matching centers and radii do not prove coplanar rings, manifold welding, anatomy, or deformation quality."
    }

if __name__ == "__main__":
    print(json.dumps(validate_limb_junctions(), indent=2))
