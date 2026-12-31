"""Create non-destructive anatomical loop guides for ALPHA body retopology.
These curves are placement guides, NOT a retopology mesh or approved edge flow.
Run after build_alpha_body_blockout.py and build_alpha_body_surface_preview.py.
"""
from __future__ import annotations
import json
import math

COLLECTION = "ALPHA_BODY_RETOPO_GUIDES"
PREFIX = "ALPHA_RETOPO_GUIDE_"

# Each guide is a ring center, two in-plane radii, plane orientation, and label.
# Coordinates are provisional scaffold coordinates, not measured anatomy.
GUIDES = [
    ("torso_ribcage", (0.0, 0.0, 4.30), (0.67, 0.34), "horizontal"),
    ("torso_under_chest", (0.0, 0.0, 3.92), (0.59, 0.31), "horizontal"),
    ("torso_waist", (0.0, 0.0, 3.55), (0.55, 0.29), "horizontal"),
    ("pelvis_hip", (0.0, 0.0, 2.95), (0.72, 0.36), "horizontal"),
    ("neck_base", (0.0, 0.0, 5.18), (0.20, 0.19), "horizontal"),
    ("shoulder_L", (-0.68, 0.0, 4.83), (0.24, 0.22), "vertical_x"),
    ("shoulder_R", (0.68, 0.0, 4.83), (0.24, 0.22), "vertical_x"),
    ("elbow_L", (-1.10, 0.0, 4.42), (0.12, 0.12), "vertical_x"),
    ("elbow_R", (1.10, 0.0, 4.42), (0.12, 0.12), "vertical_x"),
    ("wrist_L", (-1.48, 0.0, 4.02), (0.09, 0.09), "vertical_x"),
    ("wrist_R", (1.48, 0.0, 4.02), (0.09, 0.09), "vertical_x"),
    ("hip_L", (-0.34, 0.0, 2.78), (0.20, 0.18), "vertical_x"),
    ("hip_R", (0.34, 0.0, 2.78), (0.20, 0.18), "vertical_x"),
    ("knee_L", (-0.36, 0.0, 1.55), (0.16, 0.15), "vertical_x"),
    ("knee_R", (0.36, 0.0, 1.55), (0.16, 0.15), "vertical_x"),
    ("ankle_L", (-0.37, 0.0, 0.35), (0.11, 0.10), "vertical_x"),
    ("ankle_R", (0.37, 0.0, 0.35), (0.11, 0.10), "vertical_x"),
]

def ring_points(center, radii, plane, segments=32):
    if len(center) != 3 or len(radii) != 2:
        raise ValueError("center must have 3 values and radii 2")
    if any(not isinstance(v, (int, float)) or not math.isfinite(v) for v in (*center, *radii)):
        raise ValueError("ring values must be finite")
    if any(r <= 0 for r in radii):
        raise ValueError("radii must be positive")
    if plane not in ("horizontal", "vertical_x"):
        raise ValueError("unsupported ring plane")
    if not isinstance(segments, int) or segments < 8 or segments > 256:
        raise ValueError("segments must be an integer in [8, 256]")
    cx, cy, cz = center
    a, b = radii
    points = []
    for i in range(segments):
        angle = 2.0 * math.pi * i / segments
        u, v = a * math.cos(angle), b * math.sin(angle)
        points.append((cx + u, cy + v, cz) if plane == "horizontal"
                      else (cx, cy + u, cz + v))
    return points

def build_guides():
    import bpy
    collection = bpy.data.collections.get(COLLECTION)
    if collection is None:
        collection = bpy.data.collections.new(COLLECTION)
        bpy.context.scene.collection.children.link(collection)
    # Replace only generated guide curves; never touch source body or preview.
    for obj in list(collection.objects):
        bpy.data.objects.remove(obj, do_unlink=True)

    for label, center, radii, plane in GUIDES:
        points = ring_points(center, radii, plane)
        curve = bpy.data.curves.new(PREFIX + label, "CURVE")
        curve.dimensions = "3D"
        curve.resolution_u = 1
        spline = curve.splines.new("POLY")
        spline.points.add(len(points) - 1)
        for item, point in zip(spline.points, points):
            item.co = (*point, 1.0)
        spline.use_cyclic_u = True
        obj = bpy.data.objects.new(PREFIX + label, curve)
        collection.objects.link(obj)
        obj["guide_region"] = label
        obj["guide_only"] = True
        obj["anatomy_verified"] = False

    report = {
        "status": "PROVISIONAL_RETOPOLOGY_GUIDES_CREATED",
        "collection": COLLECTION,
        "guide_count": len(GUIDES),
        "segments_per_guide": 32,
        "source_mesh_modified": False,
        "retopology_mesh_created": False,
        "quad_topology_approved": False,
        "rig_ready": False,
        "note": "Ring placement is provisional and requires Blender visual alignment."
    }
    print(json.dumps(report, indent=2))
    return report

if __name__ == "__main__":
    build_guides()
