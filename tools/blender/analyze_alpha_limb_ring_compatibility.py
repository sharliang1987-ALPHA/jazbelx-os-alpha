"""Read-only ring-plane and vertex-phase diagnostics for ALPHA limb junctions.

This module measures compatibility only. It never welds meshes or approves topology.
"""
from __future__ import annotations
import json
import math
from build_alpha_limb_quad_scaffolds import LIMB_SEGMENTS, SEGMENTS, build_segment_geometry
from validate_alpha_limb_junctions import PAIRS

def _dot(a, b):
    return sum(a[i] * b[i] for i in range(3))

def _unit(a):
    length = math.sqrt(_dot(a, a))
    if length <= 1e-12:
        raise ValueError("cannot normalize a zero vector")
    return tuple(x / length for x in a)

def _distance(a, b):
    return math.sqrt(sum((a[i] - b[i]) ** 2 for i in range(3)))

def _rms_correspondence(a, b):
    n = len(a)
    if n != len(b) or n < 3:
        raise ValueError("rings must have equal vertex counts of at least three")
    candidates = []
    for reverse in (False, True):
        ordered = list(reversed(b)) if reverse else list(b)
        for shift in range(n):
            distances = [_distance(a[i], ordered[(i + shift) % n]) for i in range(n)]
            candidates.append((math.sqrt(sum(d*d for d in distances) / n), max(distances), shift, reverse))
    return min(candidates, key=lambda item: item[0])

def inspect_ring_pair(first, second, segments=SEGMENTS):
    """Compare first segment's end ring with second segment's start ring."""
    _, a0, a1, ar0, ar1 = first
    _, b0, b1, br0, br1 = second
    av, _ = build_segment_geometry(a0, a1, ar0, ar1, segments)
    bv, _ = build_segment_geometry(b0, b1, br0, br1, segments)
    ring_a = av[segments:]
    ring_b = bv[:segments]
    incoming = _unit(tuple(a1[i] - a0[i] for i in range(3)))
    outgoing = _unit(tuple(b1[i] - b0[i] for i in range(3)))
    normal_dot = max(-1.0, min(1.0, abs(_dot(incoming, outgoing))))
    plane_angle = math.degrees(math.acos(normal_dot))
    rms, maximum, shift, reversed_order = _rms_correspondence(ring_a, ring_b)
    return {
        "ring_vertex_count": segments,
        "plane_normal_angle_degrees": plane_angle,
        "best_cyclic_phase_rms_distance": rms,
        "best_cyclic_phase_max_distance": maximum,
        "best_phase_shift": shift,
        "best_phase_reversed": reversed_order,
        "rings_coplanar_within_1_degree": plane_angle <= 1.0,
        "ring_coordinates_identical_within_1e-8": maximum <= 1e-8,
        "welded": False,
        "transition_topology_approved": False,
    }

def validate_ring_compatibility(segments=LIMB_SEGMENTS):
    by_name = {item[0]: item for item in segments}
    results = {}
    for label, first_name, second_name in PAIRS:
        if first_name not in by_name or second_name not in by_name:
            raise ValueError(f"missing segment required for {label}")
        results[label] = inspect_ring_pair(by_name[first_name], by_name[second_name])
    return {
        "status": "RING_COMPATIBILITY_DIAGNOSTICS_COMPLETE",
        "junctions": results,
        "junction_count": len(results),
        "all_rings_coplanar_within_1_degree": all(x["rings_coplanar_within_1_degree"] for x in results.values()),
        "all_ring_coordinates_identical": all(x["ring_coordinates_identical_within_1e-8"] for x in results.values()),
        "shoulder_torso_attachment_checked": False,
        "hip_pelvis_attachment_checked": False,
        "mesh_welded": False,
        "anatomy_verified": False,
        "quad_topology_approved": False,
        "rig_ready": False,
        "note": "Metrics describe provisional parametric rings only; Blender mesh evaluation and visual review remain required."
    }

if __name__ == "__main__":
    print(json.dumps(validate_ring_compatibility(), indent=2))
