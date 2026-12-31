"""Create a neutral editable ALPHA head blockout in Blender.
This is a geometric scaffold only: no facial likeness inference, no reference edits.
Run: blender --background --python tools/blender/build_alpha_face_blockout.py
"""
from __future__ import annotations
import json, math
from pathlib import Path

PROFILE = [
    (0.00, 0.30, 0.25, 0.27, 0.02),
    (0.18, 0.34, 0.31, 0.31, 0.00),
    (0.38, 0.43, 0.39, 0.36, 0.00),
    (0.62, 0.53, 0.43, 0.39, 0.01),
    (0.90, 0.57, 0.42, 0.40, 0.02),
    (1.18, 0.54, 0.39, 0.39, 0.03),
    (1.42, 0.48, 0.36, 0.37, 0.04),
    (1.62, 0.36, 0.31, 0.34, 0.05),
    (1.76, 0.18, 0.18, 0.20, 0.05),
]
SEGMENTS = 32
COLLECTION_NAME = "ALPHA_FACE_BLOCKOUT"
OBJECT_NAME = "ALPHA_Head_Blockout_v0_1"

def validate_profile(profile=PROFILE):
    if len(profile) < 4:
        raise ValueError("Head profile requires at least four rings")
    previous_z = None
    for row in profile:
        if len(row) != 5 or not all(math.isfinite(float(v)) for v in row):
            raise ValueError("Each profile ring must contain five finite numbers")
        z, width, front, back, _center = row
        if width <= 0 or front <= 0 or back <= 0:
            raise ValueError("Ring dimensions must be positive")
        if previous_z is not None and z <= previous_z:
            raise ValueError("Ring heights must be strictly increasing")
        previous_z = z
    return True

def make_vertices(profile=PROFILE, segments=SEGMENTS):
    validate_profile(profile)
    if not isinstance(segments, int) or segments < 8:
        raise ValueError("segments must be an integer >= 8")
    vertices = []
    for z, width, front, back, center_y in profile:
        for index in range(segments):
            angle = 2.0 * math.pi * index / segments
            x = width * math.sin(angle)
            c = math.cos(angle)
            y = center_y - front * c if c >= 0 else center_y - back * c
            vertices.append((x, y, z))
    return vertices

def make_faces(ring_count, segments=SEGMENTS):
    if ring_count < 2 or segments < 3:
        raise ValueError("At least two rings and three segments are required")
    faces = []
    for ring in range(ring_count - 1):
        for index in range(segments):
            a = ring * segments + index
            b = ring * segments + (index + 1) % segments
            c = (ring + 1) * segments + (index + 1) % segments
            d = (ring + 1) * segments + index
            faces.append((a, b, c, d))
    faces.append(tuple(reversed(range(segments))))
    faces.append(tuple((ring_count - 1) * segments + i for i in range(segments)))
    return faces

def build_scene():
    import bpy
    from mathutils import Vector
    vertices, faces = make_vertices(), make_faces(len(PROFILE))
    collection = bpy.data.collections.get(COLLECTION_NAME)
    if collection is None:
        collection = bpy.data.collections.new(COLLECTION_NAME)
        bpy.context.scene.collection.children.link(collection)
    old = bpy.data.objects.get(OBJECT_NAME)
    if old is not None:
        bpy.data.objects.remove(old, do_unlink=True)
    mesh = bpy.data.meshes.new("ALPHA_Head_Blockout_Mesh_v0_1")
    mesh.from_pydata(vertices, [], faces)
    mesh.update()
    obj = bpy.data.objects.new(OBJECT_NAME, mesh)
    collection.objects.link(obj)
    for polygon in mesh.polygons:
        polygon.use_smooth = True
    guides = {
        "GUIDE_eye_line": (0.0, -0.39, 1.02),
        "GUIDE_nose_base": (0.0, -0.43, 0.73),
        "GUIDE_mouth_line": (0.0, -0.42, 0.53),
        "GUIDE_chin": (0.0, -0.28, 0.20),
    }
    for name, location in guides.items():
        marker = bpy.data.objects.get(name)
        if marker is not None:
            bpy.data.objects.remove(marker, do_unlink=True)
        marker = bpy.data.objects.new(name, None)
        marker.empty_display_type = "SPHERE"
        marker.empty_display_size = 0.035
        marker.location = Vector(location)
        marker["status"] = "PROVISIONAL_GUIDE_NOT_REFERENCE_MEASURED"
        collection.objects.link(marker)
    obj["alpha_asset_stage"] = "NEUTRAL_HEAD_BLOCKOUT"
    obj["identity_likeness_verified"] = False
    obj["facial_rig_created"] = False
    obj["reference_images_modified"] = False
    bpy.context.view_layer.objects.active = obj
    obj.select_set(True)
    output = Path(bpy.path.abspath("//")) / "ALPHA_HEAD_BLOCKOUT_v0.1.blend"
    bpy.ops.wm.save_as_mainfile(filepath=str(output))
    report = {
        "status": "BLOCKOUT_CREATED", "object": OBJECT_NAME,
        "vertices": len(vertices), "faces": len(faces),
        "profile_rings": len(PROFILE), "segments": SEGMENTS,
        "identity_likeness_verified": False, "facial_rig_created": False,
        "reference_images_modified": False, "saved_blend": str(output),
    }
    print(json.dumps(report, indent=2))
    return report

if __name__ == "__main__":
    build_scene()
