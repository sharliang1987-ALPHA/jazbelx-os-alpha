"""Add provisional eye, eyelid-rim and mouth-cavity geometry to ALPHA blockout.
Run after build_alpha_face_blockout.py and add_alpha_face_feature_blockout.py.
All dimensions are scaffolding values; this is not a likeness-accurate facial model.
"""
from __future__ import annotations
import json, math

COLLECTION_NAME = "ALPHA_FACE_DETAIL_BLOCKOUT"
EYE_CENTERS = ((-0.205, -0.405, 1.035), (0.205, -0.405, 1.035))
EYE_RADIUS = (0.105, 0.060, 0.055)
RIM_RX, RIM_RZ = 0.145, 0.085
RIM_FRONT_Y = -0.454
RIM_BACK_Y = -0.425
RIM_SEGMENTS = 24
MOUTH_CENTER = (0.0, -0.445, 0.530)
MOUTH_RADII = (0.125, 0.025, 0.030)

def eyelid_rim_mesh(cx, cz, segments=RIM_SEGMENTS):
    vertices = []
    for y in (RIM_BACK_Y, RIM_FRONT_Y):
        for i in range(segments):
            angle = 2.0 * math.pi * i / segments
            vertices.append((cx + RIM_RX * math.cos(angle), y,
                             cz + RIM_RZ * math.sin(angle)))
    faces = []
    for i in range(segments):
        j = (i + 1) % segments
        faces.append((i, j, segments + j, segments + i))
    faces.append(tuple(reversed(range(segments))))
    faces.append(tuple(segments + i for i in range(segments)))
    return vertices, faces

def validate_detail_config():
    if RIM_SEGMENTS < 12:
        raise ValueError("Eyelid rim requires at least 12 segments")
    if any(v <= 0 for v in (*EYE_RADIUS, *MOUTH_RADII, RIM_RX, RIM_RZ)):
        raise ValueError("All feature radii must be positive")
    return True

def build_details():
    import bpy
    validate_detail_config()
    collection = bpy.data.collections.get(COLLECTION_NAME)
    if collection is None:
        collection = bpy.data.collections.new(COLLECTION_NAME)
        bpy.context.scene.collection.children.link(collection)
    for obj in list(collection.objects):
        bpy.data.objects.remove(obj, do_unlink=True)
    created = []

    for side, (cx, cy, cz) in zip(("L", "R"), EYE_CENTERS):
        bpy.ops.mesh.primitive_uv_sphere_add(segments=32, ring_count=16,
                                             location=(cx, cy, cz))
        eye = bpy.context.object
        eye.name = f"ALPHA_DETAIL_Eyeball_{side}"
        eye.scale = EYE_RADIUS
        for poly in eye.data.polygons:
            poly.use_smooth = True
        for old_collection in list(eye.users_collection):
            old_collection.objects.unlink(eye)
        collection.objects.link(eye)
        eye["alpha_asset_stage"] = "PROVISIONAL_EYEBALL_VOLUME"
        eye["identity_likeness_verified"] = False
        created.append(eye.name)

        vertices, faces = eyelid_rim_mesh(cx, cz)
        mesh = bpy.data.meshes.new(f"ALPHA_EyelidRim_{side}_Mesh")
        mesh.from_pydata(vertices, [], faces)
        mesh.update()
        rim = bpy.data.objects.new(f"ALPHA_DETAIL_EyelidRim_{side}", mesh)
        collection.objects.link(rim)
        rim["alpha_asset_stage"] = "PROVISIONAL_EYELID_RIM"
        rim["deformation_ready"] = False
        created.append(rim.name)

    bpy.ops.mesh.primitive_uv_sphere_add(segments=32, ring_count=12,
                                         location=MOUTH_CENTER)
    mouth = bpy.context.object
    mouth.name = "ALPHA_DETAIL_MouthCavity_Guide"
    mouth.scale = MOUTH_RADII
    for poly in mouth.data.polygons:
        poly.use_smooth = True
    for old_collection in list(mouth.users_collection):
        old_collection.objects.unlink(mouth)
    collection.objects.link(mouth)
    mouth["alpha_asset_stage"] = "PROVISIONAL_MOUTH_CAVITY"
    mouth["jaw_deformation_ready"] = False
    created.append(mouth.name)

    report = {
        "status": "FACE_DETAIL_BLOCKOUT_CREATED",
        "collection": COLLECTION_NAME,
        "created_object_count": len(created),
        "objects": created,
        "identity_likeness_verified": False,
        "facial_rig_created": False,
        "reference_images_modified": False,
    }
    print(json.dumps(report, indent=2))
    return report

if __name__ == "__main__":
    build_details()
