"""Build a provisional quad torso/pelvis loft for ALPHA.
This is a separate modeling scaffold, not final anatomical retopology.
It intentionally leaves open boundaries for future neck and limb transitions.
"""
from __future__ import annotations
import json
import math

COLLECTION = "ALPHA_BODY_RETOPO_MESH"
OBJECT_NAME = "ALPHA_TorsoPelvis_QuadScaffold_v0_1"
SEGMENTS = 32
# z, x-radius, y-radius; provisional guides, not photo-measured anatomy.
RINGS = (
    (5.18, 0.20, 0.19),  # neck transition
    (4.88, 0.78, 0.30),  # shoulder/chest upper transition
    (4.30, 0.72, 0.34),  # ribcage
    (3.92, 0.59, 0.31),  # under chest
    (3.55, 0.55, 0.29),  # waist
    (2.95, 0.72, 0.36),  # pelvis
)

def validate_rings(rings=RINGS, segments=SEGMENTS):
    if not isinstance(segments, int) or segments < 8 or segments > 256:
        raise ValueError("segments must be an integer in [8, 256]")
    if len(rings) < 2:
        raise ValueError("at least two rings are required")
    previous_z = float("inf")
    for ring in rings:
        if len(ring) != 3:
            raise ValueError("each ring must contain z, x-radius, y-radius")
        z, rx, ry = ring
        if any(not isinstance(v, (int, float)) or not math.isfinite(v) for v in ring):
            raise ValueError("ring values must be finite")
        if rx <= 0 or ry <= 0:
            raise ValueError("ring radii must be positive")
        if z >= previous_z:
            raise ValueError("rings must be ordered from top to bottom")
        previous_z = z
    return True

def build_vertices_faces(rings=RINGS, segments=SEGMENTS):
    validate_rings(rings, segments)
    vertices = []
    faces = []
    for z, rx, ry in rings:
        for i in range(segments):
            angle = 2.0 * math.pi * i / segments
            vertices.append((rx * math.cos(angle), ry * math.sin(angle), z))
    for ring_index in range(len(rings) - 1):
        upper = ring_index * segments
        lower = (ring_index + 1) * segments
        for i in range(segments):
            nxt = (i + 1) % segments
            faces.append((upper + i, upper + nxt, lower + nxt, lower + i))
    return vertices, faces

def build_torso_scaffold():
    import bpy
    vertices, faces = build_vertices_faces()
    collection = bpy.data.collections.get(COLLECTION)
    if collection is None:
        collection = bpy.data.collections.new(COLLECTION)
        bpy.context.scene.collection.children.link(collection)
    old = bpy.data.objects.get(OBJECT_NAME)
    if old is not None:
        bpy.data.objects.remove(old, do_unlink=True)
    mesh = bpy.data.meshes.new(OBJECT_NAME + "_Mesh")
    mesh.from_pydata(vertices, [], faces)
    mesh.update()
    obj = bpy.data.objects.new(OBJECT_NAME, mesh)
    collection.objects.link(obj)
    for poly in mesh.polygons:
        poly.use_smooth = True
    obj["alpha_asset_stage"] = "PROVISIONAL_TORSO_PELVIS_QUAD_SCAFFOLD"
    obj["source_preview_modified"] = False
    obj["anatomy_verified"] = False
    obj["quad_topology_approved"] = False
    obj["rig_ready"] = False
    obj["open_boundaries_intentional"] = True
    report = {
        "status": "PROVISIONAL_TORSO_PELVIS_QUAD_SCAFFOLD_CREATED",
        "object": OBJECT_NAME,
        "rings": len(RINGS),
        "segments_per_ring": SEGMENTS,
        "vertices": len(vertices),
        "quad_faces": len(faces),
        "open_end_rings": 2,
        "source_preview_modified": False,
        "quad_topology_approved": False,
        "rig_ready": False
    }
    print(json.dumps(report, indent=2))
    return report

if __name__ == "__main__":
    build_torso_scaffold()
