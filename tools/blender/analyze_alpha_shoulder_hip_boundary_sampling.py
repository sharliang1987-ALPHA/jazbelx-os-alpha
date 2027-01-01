"""Parametric shoulder/hip boundary sampling against the torso loft.

Read-only math preflight. Uses provisional generator parameters, not Blender scene
geometry or photo-measured anatomy. No mesh edits, patches, or welding occur.
"""
from __future__ import annotations
import json
import math
from build_alpha_torso_quad_scaffold import RINGS as TORSO_RINGS, SEGMENTS as TORSO_SEGMENTS
from build_alpha_limb_quad_scaffolds import LIMB_SEGMENTS, SEGMENTS as LIMB_RING_SEGMENTS, build_segment_geometry

REGIONS = {
    "shoulder_L": "ArmUpper_L",
    "shoulder_R": "ArmUpper_R",
    "hip_L": "Thigh_L",
    "hip_R": "Thigh_R",
}

def torso_radii_at_z(z, rings=TORSO_RINGS):
    """Linear interpolation of provisional torso ellipse radii; no extrapolation."""
    if not isinstance(z, (int, float)) or not math.isfinite(z):
        raise ValueError("z must be finite")
    ordered = sorted(rings, key=lambda item: item[0])
    if z < ordered[0][0] or z > ordered[-1][0]:
        return None
    for lower, upper in zip(ordered, ordered[1:]):
        z0, rx0, ry0 = lower
        z1, rx1, ry1 = upper
        if z0 <= z <= z1:
            t = (z - z0) / (z1 - z0)
            return (rx0 + t * (rx1-rx0), ry0 + t * (ry1-ry0))
    z0, rx0, ry0 = ordered[-1]
    return (rx0, ry0) if abs(z-z0) <= 1e-12 else None

def analyze_boundary(segment, torso_rings=TORSO_RINGS, ring_segments=LIMB_RING_SEGMENTS):
    name, start, end, r0, r1 = segment
    vertices, _ = build_segment_geometry(start, end, r0, r1, ring_segments)
    boundary = vertices[:ring_segments]
    samples = []
    outside_domain = 0
    for point in boundary:
        radii = torso_radii_at_z(point[2], torso_rings)
        if radii is None:
            outside_domain += 1
            continue
        rx, ry = radii
        rho = math.sqrt((point[0]/rx)**2 + (point[1]/ry)**2)
        samples.append(rho)
    if not samples:
        return {
            "segment": name, "sample_count": 0, "outside_torso_domain_count": outside_domain,
            "status": "NOT_EVALUABLE_OUTSIDE_TORSO_LOFT_DOMAIN",
            "min_normalized_radius": None, "max_normalized_radius": None,
            "inside_torso_volume_samples": 0, "outside_torso_volume_samples": 0,
            "boundary_fit_approved": False,
        }
    inside = sum(value < 1.0 - 1e-6 for value in samples)
    outside = sum(value > 1.0 + 1e-6 for value in samples)
    near = len(samples) - inside - outside
    if outside_domain:
        status = "PARTIAL_DOMAIN_COVERAGE"
    elif inside and outside:
        status = "MIXED_INTERSECTION_CANDIDATE"
    elif near == len(samples):
        status = "RADIAL_MATCH_CANDIDATE"
    elif inside == len(samples):
        status = "BOUNDARY_INSIDE_TORSO_VOLUME"
    else:
        status = "BOUNDARY_OUTSIDE_TORSO_VOLUME"
    return {
        "segment": name, "sample_count": len(samples),
        "outside_torso_domain_count": outside_domain,
        "min_normalized_radius": min(samples),
        "max_normalized_radius": max(samples),
        "inside_torso_volume_samples": inside,
        "outside_torso_volume_samples": outside,
        "near_surface_samples": near,
        "status": status,
        "boundary_fit_approved": False,
    }

def analyze_all_boundaries(limb_segments=LIMB_SEGMENTS):
    by_name = {item[0]: item for item in limb_segments}
    results = {}
    for region, segment_name in REGIONS.items():
        if segment_name not in by_name:
            results[region] = {"status": "MISSING_SEGMENT", "boundary_fit_approved": False}
        else:
            results[region] = analyze_boundary(by_name[segment_name])
    return {
        "status": "PARAMETRIC_BOUNDARY_SAMPLING_COMPLETE",
        "regions": results,
        "torso_model": "piecewise_linear_elliptical_loft",
        "torso_ring_count": len(TORSO_RINGS),
        "boundary_ring_vertices": LIMB_RING_SEGMENTS,
        "actual_blender_surface_evaluated": False,
        "canonical_photos_used_for_dimensions": False,
        "transition_patch_created": False,
        "mesh_welded": False,
        "anatomy_verified": False,
        "quad_topology_approved": False,
        "rig_ready": False,
        "note": "Normalized radial samples are screening indicators only; they do not prove 3D intersection, contact, or anatomical fit."
    }

if __name__ == "__main__":
    print(json.dumps(analyze_all_boundaries(), indent=2))
