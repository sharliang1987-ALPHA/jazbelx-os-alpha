"""Read-only vertical coverage diagnostics for ALPHA limb-root rings.

Uses provisional generator parameters only. It identifies the vertical span that
the torso loft would need to cover to include each limb root ring; it does not
design anatomical pelvis/shoulder surfaces or connect meshes.
"""
from __future__ import annotations
import json
import math
from build_alpha_torso_quad_scaffold import RINGS as TORSO_RINGS
from build_alpha_limb_quad_scaffolds import LIMB_SEGMENTS, SEGMENTS, build_segment_geometry

ROOTS = {
    "shoulder_L": "ArmUpper_L",
    "shoulder_R": "ArmUpper_R",
    "hip_L": "Thigh_L",
    "hip_R": "Thigh_R",
}

def ring_vertical_extent(segment, ring_segments=SEGMENTS):
    name, start, end, r0, r1 = segment
    vertices, _ = build_segment_geometry(start, end, r0, r1, ring_segments)
    z_values = [point[2] for point in vertices[:ring_segments]]
    if not z_values or any(not math.isfinite(z) for z in z_values):
        raise ValueError("boundary ring must contain finite Z coordinates")
    return min(z_values), max(z_values)

def evaluate_root_coverage(limb_segments=LIMB_SEGMENTS, torso_rings=TORSO_RINGS, margin=0.05):
    if not isinstance(margin, (int, float)) or not math.isfinite(margin) or margin < 0:
        raise ValueError("margin must be finite and non-negative")
    by_name = {segment[0]: segment for segment in limb_segments}
    torso_min_z = min(ring[0] for ring in torso_rings)
    torso_max_z = max(ring[0] for ring in torso_rings)
    results = {}
    for region, segment_name in ROOTS.items():
        segment = by_name.get(segment_name)
        if segment is None:
            results[region] = {"status": "MISSING_SEGMENT", "coverage_complete": False}
            continue
        ring_min_z, ring_max_z = ring_vertical_extent(segment)
        below = max(0.0, torso_min_z - ring_min_z)
        above = max(0.0, ring_max_z - torso_max_z)
        required_min_z = min(torso_min_z, ring_min_z - margin)
        required_max_z = max(torso_max_z, ring_max_z + margin)
        results[region] = {
            "segment": segment_name,
            "root_ring_min_z": ring_min_z,
            "root_ring_max_z": ring_max_z,
            "torso_domain_min_z": torso_min_z,
            "torso_domain_max_z": torso_max_z,
            "vertical_gap_below_torso_domain": below,
            "vertical_gap_above_torso_domain": above,
            "coverage_complete": below <= 1e-9 and above <= 1e-9,
            "screening_domain_min_z_with_margin": required_min_z,
            "screening_domain_max_z_with_margin": required_max_z,
        }
    return {
        "status": "ROOT_RING_VERTICAL_COVERAGE_ANALYZED",
        "regions": results,
        "recommended_torso_domain_min_z_for_screening": min(
            [torso_min_z] + [
                item["screening_domain_min_z_with_margin"]
                for item in results.values() if "screening_domain_min_z_with_margin" in item
            ]
        ),
        "recommended_torso_domain_max_z_for_screening": max(
            [torso_max_z] + [
                item["screening_domain_max_z_with_margin"]
                for item in results.values() if "screening_domain_max_z_with_margin" in item
            ]
        ),
        "margin": margin,
        "anatomical_extension_approved": False,
        "transition_topology_approved": False,
        "geometry_modified": False,
        "mesh_welded": False,
        "note": "The reported domain is a mathematical coverage target only; it is not an anatomical pelvis/shoulder contour or a mesh-connection instruction."
    }

if __name__ == "__main__":
    print(json.dumps(evaluate_root_coverage(), indent=2))
