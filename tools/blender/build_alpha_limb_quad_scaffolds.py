"""Build separate provisional quad limb segment scaffolds for ALPHA body retopology.

The generated segments are independent open-ended tubes. They are NOT joined to
the torso/pelvis scaffold and are NOT approved anatomical topology.
Coordinates and radii are provisional; visual alignment in Blender is required.
"""
from __future__ import annotations
import json
import math

COLLECTION = "ALPHA_BODY_RETOPO_MESH"
SEGMENTS = 24
# name, start center, end center, start radius, end radius.
# Circular cross-sections are a neutral construction scaffold, not anatomy.
LIMB_SEGMENTS = (
    ("ArmUpper_L", (-0.68, 0.0, 4.83), (-1.10, 0.0, 4.42), 0.22, 0.13),
    ("ArmFore_L", (-1.10, 0.0, 4.42), (-1.48, 0.0, 4.02), 0.13, 0.085),
    ("ArmUpper_R", (0.68, 0.0, 4.83), (1.10, 0.0, 4.42), 0.22, 0.13),
    ("ArmFore_R", (1.10, 0.0, 4.42), (1.48, 0.0, 4.02), 0.13, 0.085),
    ("Thigh_L", (-0.34, 0.0, 2.78), (-0.36, 0.0, 1.55), 0.20, 0.16),
    ("Shin_L", (-0.36, 0.0, 1.55), (-0.37, 0.0, 0.35), 0.16, 0.105),
    ("Thigh_R", (0.34, 0.0, 2.78), (0.36, 0.0, 1.55), 0.20, 0.16),
    ("Shin_R", (0.36, 0.0, 1.55), (0.37, 0.0, 0.35), 0.16, 0.105),
)

def _finite_vector(value, label):
    if len(value) != 3 or any(not isinstance(v, (int, float)) or not math.isfinite(v) for v in value):
        raise ValueError(f"{label} must contain three finite numbers")

def build_segment_geometry(start, end, start_radius, end_radius, segments=SEGMENTS):
    _finite_vector(start, "start")
    _finite_vector(end, "end")
    if not isinstance(segments, int) or segments < 8 or segments > 256:
        raise ValueError("segments must be an integer in [8, 256]")
    if any(not isinstance(r, (int, float)) or not math.isfinite(r) or r <= 0
           for r in (start_radius, end_radius)):
        raise ValueError("radii must be finite and positive")
    direction = tuple(end[i] - start[i] for i in range(3))
    length = math.sqrt(sum(v * v for v in direction))
    if length <= 1e-8:
        raise ValueError("segment endpoints must be distinct")
    tangent = tuple(v / length for v in direction)
    reference = (0.0, 1.0, 0.0)
    # Avoid a degenerate cross product if a future segment aligns with Y.
    if abs(sum(tangent[i] * reference[i] for i in range(3))) > 0.98:
        reference = (1.0, 0.0, 0.0)
    u = (tangent[1]*reference[2] - tangent[2]*reference[1],
         tangent[2]*reference[0] - tangent[0]*reference[2],
         tangent[0]*reference[1] - tangent[1]*reference[0])
    u_len = math.sqrt(sum(v*v for v in u))
    u = tuple(v/u_len for v in u)
    v = (tangent[1]*u[2] - tangent[2]*u[1],
         tangent[2]*u[0] - tangent[0]*u[2],
         tangent[0]*u[1] - tangent[1]*u[0])
    vertices, faces = [], []
    for center, radius in ((start, start_radius), (end, end_radius)):
        for i in range(segments):
            angle = 2.0 * math.pi * i / segments
            ca, sa = math.cos(angle), math.sin(angle)
            vertices.append(tuple(center[k] + radius*(ca*u[k] + sa*v[k]) for k in range(3)))
    for i in range(segments):
        nxt = (i + 1) % segments
        faces.append((i, nxt, segments+nxt, segments+i))
    return vertices, faces

def build_all_limb_geometry():
    result = {}
    for name, start, end, r0, r1 in LIMB_SEGMENTS:
        result[name] = build_segment_geometry(start, end, r0, r1)
    return result

def build_limb_scaffolds():
    import bpy
    collection = bpy.data.collections.get(COLLECTION)
    if collection is None:
        collection = bpy.data.collections.new(COLLECTION)
        bpy.context.scene.collection.children.link(collection)
    created = []
    for name, start, end, r0, r1 in LIMB_SEGMENTS:
        vertices, faces = build_segment_geometry(start, end, r0, r1)
        object_name = "ALPHA_" + name + "_QuadScaffold_v0_1"
        old = bpy.data.objects.get(object_name)
        if old is not None:
            bpy.data.objects.remove(old, do_unlink=True)
        mesh = bpy.data.meshes.new(object_name + "_Mesh")
        mesh.from_pydata(vertices, [], faces)
        mesh.update()
        obj = bpy.data.objects.new(object_name, mesh)
        collection.objects.link(obj)
        for polygon in mesh.polygons:
            polygon.use_smooth = True
        obj["alpha_asset_stage"] = "PROVISIONAL_OPEN_LIMB_SEGMENT"
        obj["anatomy_verified"] = False
        obj["quad_topology_approved"] = False
        obj["rig_ready"] = False
        obj["open_end_boundaries_intentional"] = True
        obj["connected_to_torso_or_pelvis"] = False
        created.append(object_name)
    report = {
        "status": "PROVISIONAL_LIMB_SEGMENT_SCAFFOLDS_CREATED",
        "objects": created,
        "segment_count": len(created),
        "vertices_per_segment": SEGMENTS * 2,
        "quad_faces_per_segment": SEGMENTS,
        "open_ends_per_segment": 2,
        "connected_to_torso_or_pelvis": False,
        "source_preview_modified": False,
        "anatomy_verified": False,
        "quad_topology_approved": False,
        "rig_ready": False
    }
    print(json.dumps(report, indent=2))
    return report

if __name__ == "__main__":
    build_limb_scaffolds()
